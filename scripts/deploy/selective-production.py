#!/usr/bin/env python3
"""Fail-closed selective promotion for CRM, its worker, and frontend."""
import fcntl
import datetime as dt
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import re
import stat
import subprocess
import sys
import time

HERE = Path(__file__).resolve().parent
ROOT = Path('/data/evocrm-deploy-executor')
STAGING = Path('/data/evocrm-staging')
TARGETS = frozenset(('evocrm_crm', 'evocrm_crm_sidekiq', 'evocrm_frontend'))
CRM_TARGETS = frozenset(('evocrm_crm', 'evocrm_crm_sidekiq'))
CRM_CANDIDATE_SHA = 'acae4d77bdc7700a9316cc8c85c838cb46419b1e'
CRM_BASE_SHA = '82a68ff04442a738f7440797436ab1fb32780781'
INFRASTRUCTURE = frozenset(('postgres', 'redis'))
SERVICE_RESOURCE = 'tzbydmxtjuilf4xq2gow9gcs'


def load_module(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


adapter = load_module('coolify_service', HERE / 'coolify-service.py')
selective = load_module('selective_request', HERE / 'selective-request.py')
executor = load_module('release_executor', HERE / 'release-executor.py')


def read_private_json(path):
    path = Path(path)
    details = path.lstat()
    if not stat.S_ISREG(details.st_mode) or details.st_uid != 0 or stat.S_IMODE(details.st_mode) & 0o077:
        raise ValueError('Evidence file must be a root-owned private regular file')
    return json.loads(path.read_text())


def canonical_hash(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(',', ':')).encode()).hexdigest()


def image_id(reference):
    return subprocess.check_output(['docker', 'image', 'inspect', '--format', '{{.Id}}', reference],
                                   text=True, timeout=30).strip()


def image_metadata(reference):
    raw = subprocess.check_output(['docker', 'image', 'inspect', reference, '--format', '{{json .Config.Labels}}'],
                                  text=True, timeout=30)
    return json.loads(raw)


def running_images(include_targets=False):
    """Read containers belonging to this exact Compose project, including stopped ones."""
    ids = subprocess.check_output(
        ['docker', 'ps', '-aq', '--filter', 'label=com.docker.compose.project=' + SERVICE_RESOURCE],
        text=True, timeout=30).split()
    if not ids:
        raise ValueError('Production Compose containers are missing')
    containers = json.loads(subprocess.check_output(['docker', 'inspect', *ids], text=True, timeout=30))
    images = {}
    names = (selective.SERVICES - CRM_TARGETS) | INFRASTRUCTURE
    if include_targets:
        names |= CRM_TARGETS
    for container in containers:
        labels = container.get('Config', {}).get('Labels') or {}
        name = labels.get('com.docker.compose.service')
        if name not in names:
            continue
        if (labels.get('com.docker.compose.project') != SERVICE_RESOURCE or
                str(labels.get('com.docker.compose.oneoff', '')).lower() != 'false' or
                labels.get('com.docker.compose.container-number') != '1' or
                container.get('State', {}).get('Running') is not True or name in images or
                not re.fullmatch(r'[0-9a-f]{64}', container.get('Id', '')) or
                not container.get('State', {}).get('StartedAt')):
            raise ValueError('Ambiguous or stopped production container: ' + str(name))
        images[name] = (container.get('Image'), container['Id'], container['State']['StartedAt'])
    return images


def verify_rollback_images(document, candidate, inspect_image=image_id, inspect_running=running_images):
    """Match the rehearsed CRM rollback images to production before draining."""
    running = inspect_running(include_targets=True)
    baseline = candidate.get('baseline_images')
    if not isinstance(baseline, dict) or set(baseline) != selective.SERVICES:
        raise ValueError('Exact staging baseline image IDs are required')
    targets = {}
    for name in sorted(CRM_TARGETS):
        reference = document['services'].get(name, {}).get('image')
        if not isinstance(reference, str) or not re.fullmatch(r'[^\s$@]+@sha256:[0-9a-f]{64}', reference):
            raise ValueError('Immutable production rollback image required: ' + name)
        expected = inspect_image(reference)
        if (not isinstance(expected, str) or not selective.DIGEST.fullmatch(expected) or
                baseline[name] != expected or name not in running or running[name][0] != expected):
            raise ValueError('Production and staged rollback image identity differ: ' + name)
        targets[name] = running[name]
    return targets


def verify_crm_base_revision(document, approved_sha, inspect_metadata=image_metadata):
    if not isinstance(approved_sha, str) or not selective.SHA.fullmatch(approved_sha):
        raise ValueError('Approved full CRM base revision is required')
    for name in sorted(CRM_TARGETS):
        reference = document['services'][name]['image']
        labels = inspect_metadata(reference)
        if (not isinstance(labels, dict) or
                labels.get('org.opencontainers.image.revision') != approved_sha or
                labels.get('org.opencontainers.image.source', selective.SOURCE_REPOSITORIES['crm']) !=
                selective.SOURCE_REPOSITORIES['crm'] or
                labels.get('io.crcn.component.revision', approved_sha) != approved_sha):
            raise ValueError('Production CRM base provenance differs from approval: ' + name)


def verify_crm_candidate_policy(request, config):
    if request['crm']['source_sha'] != CRM_CANDIDATE_SHA or config.get('selective_crm_base_sha') != CRM_BASE_SHA:
        raise ValueError('CRM candidate and base must match the reviewed candidate policy')


def verify_drained_targets(document, candidate, snapshot, inspect_image=image_id,
                           inspect_running=running_images):
    try:
        current = verify_rollback_images(document, candidate, inspect_image, inspect_running)
        if current != snapshot:
            raise ValueError('Production CRM containers changed during drain')
    except Exception as error:
        raise adapter.ReconciliationRequired('CRM drain target identity requires reconciliation') from error


def verify_unchanged_images(document, candidate, inspect_image=image_id, inspect_running=running_images):
    """Require the tested staging baseline to match both production configuration and containers."""
    services = document['services']
    running = inspect_running()
    baseline = candidate.get('baseline_images')
    images = candidate.get('images')
    if (not isinstance(baseline, dict) or not isinstance(images, dict) or
            set(baseline) != selective.SERVICES or set(images) != selective.SERVICES):
        raise ValueError('Exact staging baseline and candidate images are required')
    infrastructure = candidate.get('infrastructure_images')
    if (not isinstance(infrastructure, dict) or set(infrastructure) != INFRASTRUCTURE or
            any(not isinstance(value, str) or not selective.DIGEST.fullmatch(value)
                for value in infrastructure.values())):
        raise ValueError('Exact staging infrastructure image IDs are required')
    expected_names = (selective.SERVICES - CRM_TARGETS) | INFRASTRUCTURE
    if set(running) != expected_names:
        raise ValueError('Exact running production containers are required')
    for name in sorted(expected_names):
        reference = services.get(name, {}).get('image')
        immutable = isinstance(reference, str) and re.fullmatch(r'[^\s$@]+@sha256:[0-9a-f]{64}', reference)
        local_infrastructure = (name in INFRASTRUCTURE and isinstance(reference, str) and
                                re.fullmatch(r'[a-zA-Z0-9][a-zA-Z0-9._/:@-]*', reference))
        if not immutable and not local_infrastructure:
            raise ValueError('Immutable production image required: ' + name)
        expected = inspect_image(reference)
        staging_id = infrastructure[name] if name in INFRASTRUCTURE else baseline[name]
        candidate_id = infrastructure[name] if name in INFRASTRUCTURE else images[name]
        if (not isinstance(expected, str) or not selective.DIGEST.fullmatch(expected) or
                staging_id != expected or candidate_id != expected or running[name][0] != expected):
            raise ValueError('Production and staging image identity differ: ' + name)
    return running


def verify_staging(request, receipt, candidate, candidate_path, inspect_image=image_id,
                   inspect_metadata=image_metadata, now=None):
    selective.validate(request)
    if request['schema_version'] not in (2, 3, 4):
        raise ValueError('Unsupported production schema')
    manifest_hash = canonical_hash(request)
    if receipt.get('release_manifest_sha256') != manifest_hash:
        raise ValueError('Staging receipt belongs to another release manifest')
    if not all(receipt.get(key) is True for key in ('qa_passed', 'contract_qa_passed', 'rollback_rehearsed', 'stopped')):
        raise ValueError('Staging QA or rollback evidence is incomplete')
    expected_probe = ('passed' if request['schema_version'] in (3, 4) else
                      'skipped-selective-targets-exclude-bot-runtime')
    if receipt.get('runtime_probe') != expected_probe:
        raise ValueError('Unexpected selective runtime-probe scope')
    candidate_bytes = Path(candidate_path).read_bytes()
    if receipt.get('candidate_manifest_sha256') != hashlib.sha256(candidate_bytes).hexdigest():
        raise ValueError('Candidate image map differs from the staging receipt')
    if candidate.get('release_manifest_sha256') != manifest_hash or set(candidate.get('images', {})) != selective.SERVICES:
        raise ValueError('Staging candidate is not bound to the exact release')
    if any(not isinstance(value, str) or not selective.DIGEST.fullmatch(value)
           for value in candidate['images'].values()):
        raise ValueError('Invalid staged image ID')
    if request['schema_version'] == 4:
        if set(candidate) != {'images', 'baseline_images', 'infrastructure_images', 'release_manifest_sha256'}:
            raise ValueError('Unexpected schema 4 candidate fields')
        baseline = candidate.get('baseline_images')
        if (not isinstance(baseline, dict) or set(baseline) != selective.SERVICES or
                any(not isinstance(value, str) or not selective.DIGEST.fullmatch(value)
                    for value in baseline.values())):
            raise ValueError('Exact staging baseline image IDs are required')
        if any(candidate['images'][name] != baseline[name] for name in selective.SERVICES - CRM_TARGETS):
            raise ValueError('Non-target staging image differs from baseline')
        infra = candidate.get('infrastructure_images')
        if (not isinstance(infra, dict) or set(infra) != INFRASTRUCTURE or
                any(not isinstance(value, str) or not selective.DIGEST.fullmatch(value)
                    for value in infra.values())):
            raise ValueError('Exact staging infrastructure image IDs are required')
        if (receipt.get('baseline_images') != baseline or receipt.get('candidate_images') != candidate['images'] or
                receipt.get('infrastructure_images') != infra):
            raise ValueError('Staging receipt does not attest the exact image maps')
        if json.loads(candidate_bytes) != candidate:
            raise ValueError('Staging candidate file differs from its verified image map')
    refs = selective.immutable_references(request)
    for name, reference in refs.items():
        target = 'evocrm_bot_runtime' if name == 'runtime' else 'evocrm_' + name
        expected = inspect_image(reference)
        if candidate['images'].get(target) != expected:
            raise ValueError('Staged image identity does not match the immutable release digest')
        labels = inspect_metadata(reference)
        if (labels.get('org.opencontainers.image.source') != selective.SOURCE_REPOSITORIES[name] or
                labels.get('org.opencontainers.image.revision') != request[name]['source_sha'] or
                labels.get('io.crcn.component.revision') != request[name]['source_sha']):
            raise ValueError('Staged image provenance does not match the fixed source revision')
        if name == 'crm' and candidate['images'].get('evocrm_crm_sidekiq') != expected:
            raise ValueError('CRM web and worker staged images differ')
    started = float(receipt.get('started_at', 0))
    finished = float(receipt.get('finished_at', 0))
    now = time.time() if now is None else now
    if started <= 0 or finished < started or now - finished > 86400 or finished > now + 60:
        raise ValueError('Staging receipt is stale or has invalid timestamps')
    return manifest_hash


def verify_backup(request, backup, now=None):
    expected_sha = request['release_sha'] if request['schema_version'] == 3 else request['crm']['source_sha']
    if not isinstance(backup, dict) or backup.get('release_sha') != expected_sha:
        raise ValueError('Backup belongs to a different release revision')
    if not all(backup.get(key) is True for key in
               ('roundtrip_verified', 'database_restore_verified', 'offsite_verified')):
        raise ValueError('Backup, restore or offsite evidence is incomplete')
    verified_at = dt.datetime.fromisoformat(backup['verified_at'])
    now = now or dt.datetime.now(dt.timezone.utc)
    age = (now - verified_at).total_seconds()
    if age < 0 or age > 86400:
        raise ValueError('Backup verification is stale')
    recovered = Path(backup['recovered_path'])
    if recovered.is_symlink() or not recovered.is_file():
        raise ValueError('Verified restored backup artifact is missing or unsafe')
    if backup.get('offsite_verified') is not True:
        raise ValueError('Offsite backup verification is required')


def require_current_main(config, request):
    repository = Path(config['source_repository'])
    origin = subprocess.check_output(['git', '-C', str(repository), 'remote', 'get-url', 'origin'], text=True).strip()
    if origin != 'git@github.com:murilloimparavel/crcn-evocrm-community.git':
        raise ValueError('Unexpected source repository')
    subprocess.run(['git', '-C', str(repository), 'fetch', '--quiet', 'origin', 'main'],
                   check=True, timeout=90)
    main = subprocess.check_output(['git', '-C', str(repository), 'rev-parse', 'origin/main'], text=True).strip()
    if main != request['release_sha']:
        raise ValueError('Obsolete or non-main release')


def verify_baseline(document, targets=TARGETS):
    if not isinstance(document, dict) or not isinstance(document.get('services'), dict):
        raise ValueError('Invalid production Compose')
    services = document['services']
    if not adapter.REQUIRED.issubset(services) or not {'postgres', 'redis'}.issubset(services):
        raise ValueError('Production Compose service set is incomplete')
    for name in targets:
        service = services[name]
        if not adapter.IMAGE.fullmatch(service.get('image', '')) or not service.get('healthcheck'):
            raise ValueError('Selective rollback baseline requires immutable image and healthcheck: ' + name)


def reviewed_hook(config, name):
    command = config.get(name)
    if not isinstance(command, list) or not command or not all(isinstance(value, str) for value in command):
        raise ValueError('Missing reviewed host hook: ' + name)
    executable = Path(command[0])
    details = executable.stat()
    if not executable.is_absolute() or details.st_uid != 0 or details.st_mode & 0o022:
        raise ValueError('Hook executable must be absolute, root-owned and not writable by others')
    return command


def run_hook(config, name, log, *arguments):
    command = reviewed_hook(config, name)
    subprocess.run(command + list(arguments), check=True, stdout=log, stderr=subprocess.STDOUT, timeout=600)


def run_crm_drain_hook(config, name, log):
    try:
        run_hook(config, name, log)
    except Exception as error:
        # A quiet signal may have been sent even if the command failed.
        raise adapter.ReconciliationRequired('CRM drain state requires reconciliation') from error


def write_state(path, release_sha, phase):
    temporary = path.with_suffix('.partial')
    with temporary.open('w') as stream:
        json.dump({'release_sha': release_sha, 'phase': phase, 'at': time.time()}, stream)
        stream.flush()
        os.fsync(stream.fileno())
    os.chmod(temporary, 0o600)
    os.replace(temporary, path)


def execute(request, config, inspect_image=image_id):
    selective.validate(request)
    if request['schema_version'] not in (2, 3, 4):
        raise ValueError('Unsupported production schema')
    if request['schema_version'] == 3 and config.get('selective_v3_enabled') is not True:
        raise ValueError('Four-component selective production is not approved')
    if request['schema_version'] == 4:
        verify_crm_candidate_policy(request, config)
    if config.get('enabled') is not True or config.get('baseline_approved') is not True or config.get('selective_enabled') is not True:
        raise ValueError('Selective production activation and baseline are not approved')
    require_current_main(config, request)
    backup = read_private_json(ROOT / 'backup-receipt.private.json')
    staging_receipt = read_private_json(STAGING / 'selective-receipts' / (canonical_hash(request) + '.json'))
    candidate_path = STAGING / 'selective-candidate.json'
    candidate = read_private_json(candidate_path)
    verify_backup(request, backup)
    verify_staging(request, staging_receipt, candidate, candidate_path, inspect_image=inspect_image)
    state_path = ROOT / 'selective-deployment-state.json'
    token_path = Path(config['coolify_token_file'])
    token_stat = token_path.stat()
    if token_stat.st_uid != 0 or stat.S_IMODE(token_stat.st_mode) & 0o077 or token_path.is_symlink():
        raise ValueError('Coolify credentials must remain private on the host')
    client = adapter.Coolify(config['coolify_url'], token_path.read_text().strip(),
                             enabled=True, resource=SERVICE_RESOURCE, application_only=True)
    state_dir = ROOT.resolve()
    preflight_compose = ROOT / 'selective-candidate-compose.private.yml'
    lock_path = ROOT / 'deployment.lock'
    with lock_path.open('a') as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise ValueError('Another deployment owns the resource lock') from None
        if state_path.exists() and read_private_json(state_path).get('phase') not in ('healthy', 'idle', 'failed-preflight', 'rolled-back'):
            raise ValueError('Previous selective deployment requires reconciliation')
        raw = client.current()
        previous = __import__('yaml').safe_load(raw)
        targets = CRM_TARGETS if request['schema_version'] == 4 else frozenset(selective.target_images(request))
        verify_baseline(previous, targets)
        if request['schema_version'] == 4:
            production_snapshot = verify_unchanged_images(previous, candidate, inspect_image=inspect_image)
            rollback_snapshot = verify_rollback_images(previous, candidate, inspect_image=inspect_image)
            verify_crm_base_revision(previous, config.get('selective_crm_base_sha'))
            candidate_raw = selective.crm_selective_compose(raw, request)
        else:
            candidate_raw = selective.selective_compose(raw, request)
        refs = selective.immutable_references(request)
        images = ({name: refs['crm'] for name in targets} if request['schema_version'] == 4 else
                  selective.target_images(request))
        release = {'resource': SERVICE_RESOURCE, 'targets': targets, 'images': images,
                   'expected_compose_sha256': adapter.compose_hash(raw),
                   'previous_compose': raw, 'candidate_compose': candidate_raw}
        def check_unchanged_containers():
            if request['schema_version'] == 4:
                current_snapshot = verify_unchanged_images(previous, candidate, inspect_image=inspect_image)
                if current_snapshot != production_snapshot:
                    raise ValueError('Production containers changed during selective preflight')
        def recheck_production():
            if client.current() != raw:
                raise ValueError('Production Compose changed during selective preflight')
            check_unchanged_containers()
        worker_start_attempted = False
        def before_application(name):
            nonlocal worker_start_attempted
            if name != 'evocrm_crm_sidekiq':
                return
            try:
                check_unchanged_containers()
                run_crm_drain_hook(config, 'selective_crm_quiet_check_command', log)
                current = running_images(include_targets=True)
                if current.get(name) != rollback_snapshot[name]:
                    raise ValueError('CRM worker changed before promotion')
                worker_start_attempted = True
            except Exception as error:
                raise adapter.ReconciliationRequired('CRM worker quiet state requires reconciliation') from error
        def before_rollback():
            if worker_start_attempted:
                raise adapter.ReconciliationRequired('New CRM worker may be consuming jobs; reconcile before rollback')
        previous_compose = ROOT / 'selective-previous-compose.private.yml'
        previous_compose.write_text(raw)
        os.chmod(previous_compose, 0o600)
        preflight_compose.write_text(candidate_raw)
        os.chmod(preflight_compose, 0o600)
        with (ROOT / 'selective-production.private.log').open('a') as log:
            main_verification = lambda: require_current_main(config, request)
            drain_attempted = False
            recovered = False
            try:
                write_state(state_path, request['release_sha'], 'staging-evidence-verified')
                main_verification()
                preflight = ('selective_crm_preflight_command' if request['schema_version'] == 4 else
                             'selective_preflight_command')
                if request['schema_version'] == 4:
                    reviewed_hook(config, 'selective_crm_quiet_check_command')
                run_hook(config, preflight, log, str(preflight_compose),
                         *(['--schema-v3'] if request['schema_version'] == 3 else []))
                verify_backup(request, read_private_json(ROOT / 'backup-receipt.private.json'))
                recheck_production()
                if request['schema_version'] == 4:
                    current_rollback = verify_rollback_images(previous, candidate, inspect_image=inspect_image)
                    if current_rollback != rollback_snapshot:
                        raise ValueError('Production CRM containers changed during selective preflight')
                write_state(state_path, request['release_sha'], 'draining')
                drain_attempted = True
                run_crm_drain_hook(config, 'selective_drain_command', log)
                main_verification()
                recheck_production()
                if request['schema_version'] == 4:
                    verify_drained_targets(previous, candidate, rollback_snapshot, inspect_image=inspect_image)
                    run_crm_drain_hook(config, 'selective_crm_quiet_check_command', log)
                write_state(state_path, request['release_sha'], 'promoting')
                def smoke():
                    run_hook(config, 'smoke_command', log, request['release_sha'])
                health = adapter.DockerHealth(resource=SERVICE_RESOURCE)
                try:
                    if request['schema_version'] == 4:
                        adapter._promote(client, release, health, smoke, state_dir,
                                         before_application=before_application, before_rollback=before_rollback,
                                         before_rollback_application=before_application)
                    else:
                        adapter._promote(client, release, health, smoke, state_dir)
                except adapter.ReconciliationRequired:
                    raise
                except adapter.DeploymentError as error:
                    try:
                        if client.current() != raw:
                            raise ValueError('Previous Compose was not restored')
                        health.wait({name: previous['services'][name]['image'] for name in targets})
                        if request['schema_version'] == 4:
                            verify_rollback_images(previous, candidate, inspect_image=inspect_image)
                            check_unchanged_containers()
                    except Exception as recovery_error:
                        raise adapter.ReconciliationRequired('Promotion recovery could not be verified') from recovery_error
                    recovered = True
                    raise error
                finally:
                    if request['schema_version'] == 4:
                        try:
                            check_unchanged_containers()
                        except Exception as error:
                            raise adapter.ReconciliationRequired(
                                'Non-target containers changed during promotion or rollback') from error
            except adapter.ReconciliationRequired:
                drain_attempted = False
                write_state(state_path, request['release_sha'], 'reconciliation-required')
                raise
            except Exception:
                if not drain_attempted:
                    write_state(state_path, request['release_sha'], 'failed-preflight')
                elif request['schema_version'] == 4:
                    try:
                        check_unchanged_containers()
                    except Exception as error:
                        drain_attempted = False
                        write_state(state_path, request['release_sha'], 'reconciliation-required')
                        raise adapter.ReconciliationRequired('Non-target containers changed during drain') from error
                raise
            finally:
                if drain_attempted:
                    try:
                        write_state(state_path, request['release_sha'], 'resuming')
                        run_hook(config, 'selective_resume_command', log)
                        check_unchanged_containers()
                        if recovered:
                            write_state(state_path, request['release_sha'], 'rolled-back')
                    except Exception:
                        write_state(state_path, request['release_sha'], 'reconciliation-required')
                        raise
            write_state(state_path, request['release_sha'], 'healthy')


def main():
    os.umask(0o077)
    if os.geteuid() != 0:
        raise SystemExit('Selective production executor must run as root on the host')
    raw = sys.stdin.read(4097)
    if len(raw) > 4096:
        raise ValueError('Release manifest too large')
    request = selective.parse(raw)
    config = executor.read_private(ROOT / 'config.json')
    execute(request, config)
    targets = CRM_TARGETS if request['schema_version'] == 4 else frozenset(selective.target_images(request))
    print(json.dumps({'release_sha': request['release_sha'], 'result': 'healthy',
                      'services': sorted(targets)}, sort_keys=True))


if __name__ == '__main__':
    try:
        main()
    except Exception as error:
        print(json.dumps({'result': 'failed', 'error_class': type(error).__name__}), file=sys.stderr)
        raise SystemExit(1)
