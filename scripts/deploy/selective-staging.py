#!/usr/bin/env python3
"""Run the isolated staging cycle for one fixed CRM/frontend manifest."""
import argparse
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import yaml

HERE = Path(__file__).resolve().parent
ROOT = Path('/data/evocrm-staging')
COMPOSE = Path('/data/coolify/services/w3ic7aoj22xbx6ljsb7evu6f/docker-compose.yml')
MODULE = importlib.util.spec_from_file_location('selective_request', HERE / 'selective-request.py')
selective = importlib.util.module_from_spec(MODULE)
MODULE.loader.exec_module(selective)


def image_id(ref):
    return subprocess.check_output(['docker', 'image', 'inspect', ref, '--format', '{{.Id}}'], text=True, timeout=30).strip()


def image_metadata(ref):
    raw = subprocess.check_output(['docker', 'image', 'inspect', ref, '--format', '{{json .Config.Labels}}'],
                                  text=True, timeout=30)
    return json.loads(raw)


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


def run(request, root=ROOT, compose_path=COMPOSE, inspect_image=image_id,
        inspect_metadata=image_metadata, command=subprocess.run):
    selective.validate(request)
    original = yaml.safe_load(compose_path.read_text())
    services = original.get('services', {})
    if not selective.SERVICES.issubset(services):
        raise ValueError('Staging Compose service set is incomplete')
    baseline = {name: inspect_image(services[name]['image']) for name in selective.SERVICES}
    refs = selective.immutable_references(request)
    for ref in refs.values():
        command(['docker', 'pull', ref], check=True, capture_output=True, timeout=600)
    for component, ref in refs.items():
        labels = inspect_metadata(ref)
        if (labels.get('org.opencontainers.image.source') != selective.SOURCE_REPOSITORIES[component] or
                labels.get('org.opencontainers.image.revision') != request[component]['source_sha'] or
                labels.get('io.crcn.component.revision') != request[component]['source_sha']):
            raise ValueError('Candidate image provenance labels do not match the fixed source revision')
    candidate_ids = {name: inspect_image(ref) for name, ref in refs.items()}
    candidate = selective.staging_candidate(request, baseline, candidate_ids)
    path = root / 'selective-candidate.json'
    atomic_json(path, candidate)
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    try:
        cycle = ['python3', str(HERE / 'staging-cycle.py'), '--allow-local-candidate', '--candidate', str(path)]
        if request['schema_version'] == 2:
            cycle.append('--skip-runtime-probe')
        command(cycle,
                check=True, capture_output=True, text=True, timeout=1800)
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
        manifest_sha = hashlib.sha256(json.dumps(request, sort_keys=True, separators=(',', ':')).encode()).hexdigest()
        receipt_dir = root / 'selective-receipts'
        receipt_dir.mkdir(mode=0o700, exist_ok=True)
        os.chmod(receipt_dir, 0o700)
        atomic_json(receipt_dir / (manifest_sha + '.json'), receipt)
        return receipt
    finally:
        command(['python3', str(HERE / 'staging-cycle.py'), '--stop-only'], check=True, timeout=180)


def main():
    os.umask(0o077)
    argparse.ArgumentParser(description=__doc__).parse_args()
    if os.geteuid() != 0:
        raise SystemExit('Staging executor must run as root on the host')
    raw = sys.stdin.read(4097)
    if len(raw) > 4096:
        raise SystemExit('Release manifest too large')
    request = selective.parse(raw)
    manifest = ROOT / 'selective-release-request.json'
    manifest.write_text(json.dumps(request, sort_keys=True))
    os.chmod(manifest, 0o600)
    print(json.dumps(run(request), sort_keys=True))


if __name__ == '__main__':
    try:
        main()
    except Exception as error:
        print(json.dumps({'result': 'failed', 'error_class': type(error).__name__}), file=sys.stderr)
        raise SystemExit(1)
