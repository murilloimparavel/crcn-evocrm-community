#!/usr/bin/env python3
"""Run the isolated staging cycle for one fixed release manifest."""
import argparse
from contextlib import contextmanager
import fcntl
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import threading
import time
import yaml

HERE = Path(__file__).resolve().parent
ROOT = Path('/data/evocrm-staging')
COMPOSE = Path('/data/coolify/services/w3ic7aoj22xbx6ljsb7evu6f/docker-compose.yml')
MODULE = importlib.util.spec_from_file_location('selective_request', HERE / 'selective-request.py')
selective = importlib.util.module_from_spec(MODULE)
MODULE.loader.exec_module(selective)
INFRASTRUCTURE = frozenset(('postgres', 'redis'))
PRODUCTION_RESOURCE = 'tzbydmxtjuilf4xq2gow9gcs'
PRODUCTION_LOCK = Path('/data/evocrm-deploy-executor/deployment.lock')
WORKFLOW_TIMEOUT = 85 * 60
PREPARATION_TIMEOUT = 300
SNAPSHOT_TIMEOUT = 120
WORKFLOW_MARGIN = 180
CYCLE_TIMEOUT = WORKFLOW_TIMEOUT - PREPARATION_TIMEOUT - SNAPSHOT_TIMEOUT - WORKFLOW_MARGIN


def image_id(ref, timeout=30):
    return subprocess.check_output(['docker', 'image', 'inspect', ref, '--format', '{{.Id}}'], text=True, timeout=timeout).strip()


def image_metadata(ref):
    raw = subprocess.check_output(['docker', 'image', 'inspect', ref, '--format', '{{json .Config.Labels}}'],
                                  text=True, timeout=30)
    return json.loads(raw)


def production_snapshot():
    """Read the running production image identities while deployment is locked."""
    snapshot = {}
    deadline = time.monotonic() + SNAPSHOT_TIMEOUT

    def remaining(limit):
        seconds = deadline - time.monotonic()
        if seconds <= 0:
            raise TimeoutError('Production snapshot exceeded its deadline')
        return min(limit, seconds)

    template = ('[{{json .Id}},{{json .Image}},{{json .Config.Image}},{{json .State.Running}},'
                '{{json (index .Config.Labels "com.docker.compose.project")}},'
                '{{json (index .Config.Labels "com.docker.compose.service")}},'
                '{{json (index .Config.Labels "com.docker.compose.oneoff")}}]')
    with PRODUCTION_LOCK.open('r') as lock:
        fcntl.flock(lock, fcntl.LOCK_SH | fcntl.LOCK_NB)
        for name in sorted(selective.SERVICES | INFRASTRUCTURE):
            identifiers = subprocess.check_output([
                'docker', 'ps', '-q', '--filter', 'label=com.docker.compose.project=' + PRODUCTION_RESOURCE,
                '--filter', 'label=com.docker.compose.service=' + name,
            ], text=True, timeout=remaining(15)).split()
            if len(identifiers) != 1 or not re.fullmatch('[0-9a-f]{12,64}', identifiers[0]):
                raise RuntimeError('Expected one running production container: ' + name)
            raw = subprocess.check_output(['docker', 'inspect', '--format', template, identifiers[0]],
                                          text=True, timeout=remaining(15))
            container, image, reference, running, project, service, oneoff = json.loads(raw)
            if (not isinstance(container, str) or not re.fullmatch('[0-9a-f]{64}', container)
                    or not container.startswith(identifiers[0]) or not isinstance(image, str)
                    or not selective.DIGEST.fullmatch(image) or not isinstance(reference, str)
                    or not re.fullmatch('[a-zA-Z0-9][a-zA-Z0-9._/:@-]{0,511}', reference)
                    or running is not True or project != PRODUCTION_RESOURCE or service != name
                    or str(oneoff).lower() != 'false' or image_id(reference, timeout=remaining(30)) != image):
                raise RuntimeError('Production container identity or image reference mismatch: ' + name)
            snapshot[name] = {'container_id': container, 'image_id': image, 'reference': reference}
        if len({item['container_id'] for item in snapshot.values()}) != len(snapshot):
            raise RuntimeError('Duplicate production container identity')
    return snapshot


def atomic_json(path, data):
    fd, name = tempfile.mkstemp(prefix='.selective-stage-', dir=path.parent)
    try:
        with os.fdopen(fd, 'w') as stream:
            json.dump(data, stream, sort_keys=True)
            stream.flush()
            os.fsync(stream.fileno())
        os.chmod(name, 0o600)
        os.replace(name, path)
    finally:
        if os.path.exists(name):
            os.unlink(name)


@contextmanager
def selective_lock(root):
    # Keep the lock file in place so all processes lock the same inode.
    fd = os.open(root / 'selective-staging.lock', os.O_CREAT | os.O_RDWR, 0o600)
    try:
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as error:
            raise RuntimeError('Another selective staging cycle is running') from error
        yield fd
    finally:
        os.close(fd)


@contextmanager
def cycle_lock(root):
    # Use the same lock inode as staging-cycle before reading the baseline.
    fd = os.open(root / 'cycle.lock', os.O_CREAT | os.O_RDWR, 0o600)
    try:
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as error:
            raise RuntimeError('Another staging cycle is running') from error
        yield fd
    finally:
        os.close(fd)


class CycleUncertain(TimeoutError):
    """The cycle may still be running and owns its cleanup."""


def execute_command(args, **kwargs):
    if 'pass_fds' not in kwargs:
        return subprocess.run(args, **kwargs)
    # The cycle owns restoration under its own lock. Keep the selective lock
    # inherited until it exits, even if the caller or SSH session disappears.
    timeout = kwargs.pop('timeout')
    check = kwargs.pop('check', False)
    process = subprocess.Popen(args, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                               start_new_session=True, **kwargs)
    try:
        status = process.wait(timeout=timeout)
    except subprocess.TimeoutExpired as error:
        # Reap the child if this caller remains alive after reporting timeout.
        threading.Thread(target=process.wait, daemon=True).start()
        raise CycleUncertain('Staging cycle exceeded its deadline and may still be running') from error
    result = subprocess.CompletedProcess(args, status)
    if check:
        result.check_returncode()
    return result


def run(request, root=ROOT, compose_path=COMPOSE, inspect_image=image_id,
        inspect_metadata=image_metadata, command=execute_command, snapshot=production_snapshot):
    with selective_lock(root) as lock_fd, cycle_lock(root) as cycle_fd:
        return run_locked(request, root, compose_path, inspect_image, inspect_metadata, command, lock_fd, cycle_fd, snapshot)


def run_locked(request, root, compose_path, inspect_image, inspect_metadata, command, lock_fd, cycle_fd, snapshot):
    preparation_deadline = time.monotonic() + PREPARATION_TIMEOUT
    selective.validate(request)
    atomic_json(root / 'selective-release-request.json', request)
    original = yaml.safe_load(compose_path.read_text())
    services = original.get('services', {})
    if not selective.SERVICES.issubset(services):
        raise ValueError('Staging Compose service set is incomplete')
    if request['schema_version'] == 4 and set(services) != selective.SERVICES | INFRASTRUCTURE:
        raise ValueError('CRM-only staging requires the exact service set including infrastructure')
    production = None
    if request['schema_version'] != 4:
        baseline = {name: inspect_image(services[name]['image']) for name in selective.SERVICES}
    refs = selective.immutable_references(request)
    for ref in refs.values():
        remaining = preparation_deadline - time.monotonic()
        if remaining <= 0:
            raise TimeoutError('Staging preparation exceeded its deadline')
        command(['docker', 'pull', ref], check=True, capture_output=True, timeout=remaining)
    for component, ref in refs.items():
        labels = inspect_metadata(ref)
        if (labels.get('org.opencontainers.image.source') != selective.SOURCE_REPOSITORIES[component] or
                labels.get('org.opencontainers.image.revision') != request[component]['source_sha'] or
                labels.get('io.crcn.component.revision') != request[component]['source_sha']):
            raise ValueError('Candidate image provenance labels do not match the fixed source revision')
    candidate_ids = {name: inspect_image(ref) for name, ref in refs.items()}
    if request['schema_version'] == 4:
        production = snapshot()
        if set(production) != selective.SERVICES | INFRASTRUCTURE:
            raise RuntimeError('Incomplete production snapshot')
        baseline = {name: production[name]['image_id'] for name in selective.SERVICES}
    candidate = selective.staging_candidate(request, baseline, candidate_ids)
    if request['schema_version'] == 4:
        # The cycle verifies the actual running images against both maps before
        # attesting them. The candidate file hash binds both to this release.
        candidate['baseline_images'] = baseline
        infrastructure = {name: production[name]['image_id'] for name in INFRASTRUCTURE}
        if any(not isinstance(value, str) or not selective.DIGEST.fullmatch(value)
               for value in infrastructure.values()):
            raise ValueError('Full infrastructure image IDs required')
        candidate['infrastructure_images'] = infrastructure
    path = root / 'selective-candidate.json'
    atomic_json(path, candidate)
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    cycle = ['python3', str(HERE / 'staging-cycle.py'), '--cycle-lock-fd', str(cycle_fd),
             '--allow-local-candidate', '--candidate', str(path)]
    if request['schema_version'] == 2:
        cycle.append('--skip-runtime-probe')
    if time.monotonic() >= preparation_deadline:
        raise TimeoutError('Staging preparation exceeded its deadline')
    try:
        command(cycle,
                check=True, timeout=CYCLE_TIMEOUT, pass_fds=(lock_fd, cycle_fd))
    except CycleUncertain:
        atomic_json(root / ('selective-reconciliation-' + digest + '.json'), {
            'state': 'cycle-may-still-be-running', 'candidate_manifest_sha256': digest,
            'release_manifest_sha256': candidate['release_manifest_sha256'],
            'receipt_path': str(root / 'cycle-result.json'),
        })
        raise
    else:
        receipt_path = root / 'cycle-result.json'
        receipt = json.loads(receipt_path.read_text())
        if receipt.get('candidate_manifest_sha256') != digest:
            raise RuntimeError('Staging receipt belongs to another candidate file')
        manifest_sha = hashlib.sha256(json.dumps(request, sort_keys=True, separators=(',', ':')).encode()).hexdigest()
        if receipt.get('release_manifest_sha256') != manifest_sha:
            raise RuntimeError('Staging receipt belongs to another release manifest')
        if not all(receipt.get(k) is True for k in ('qa_passed', 'contract_qa_passed', 'rollback_rehearsed', 'stopped')):
            raise RuntimeError('Staging QA/rollback/cleanup gate failed')
        expected_probe = ('skipped-selective-targets-exclude-bot-runtime' if request['schema_version'] == 2 else 'passed')
        if receipt.get('runtime_probe') != expected_probe:
            raise RuntimeError('Staging receipt has unexpected runtime-probe scope')
        if request['schema_version'] == 4:
            if (receipt.get('baseline_images') != candidate['baseline_images'] or
                    receipt.get('candidate_images') != candidate['images'] or
                    receipt.get('infrastructure_images') != candidate['infrastructure_images']):
                raise RuntimeError('Staging receipt does not attest the exact image maps')
            if snapshot() != production:
                raise RuntimeError('Production changed during staging rehearsal')
        manifest_sha = hashlib.sha256(json.dumps(request, sort_keys=True, separators=(',', ':')).encode()).hexdigest()
        receipt_dir = root / 'selective-receipts'
        receipt_dir.mkdir(mode=0o700, exist_ok=True)
        os.chmod(receipt_dir, 0o700)
        atomic_json(receipt_dir / (manifest_sha + '.json'), receipt)
        return receipt


def main():
    os.umask(0o077)
    argparse.ArgumentParser(description=__doc__).parse_args()
    if os.geteuid() != 0:
        raise SystemExit('Staging executor must run as root on the host')
    raw = sys.stdin.read(4097)
    if len(raw) > 4096:
        raise SystemExit('Release manifest too large')
    request = selective.parse(raw)
    print(json.dumps(run(request), sort_keys=True))


if __name__ == '__main__':
    try:
        main()
    except Exception as error:
        print(json.dumps({'result': 'failed', 'error_class': type(error).__name__}), file=sys.stderr)
        raise SystemExit(1)
