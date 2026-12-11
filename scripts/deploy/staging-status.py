#!/usr/bin/env python3
"""Read-only health/idle status for the fixed isolated staging Compose project."""
import fcntl
import json
import re
import subprocess
import sys
from pathlib import Path

RESOURCE = 'w3ic7aoj22xbx6ljsb7evu6f'
EXECUTOR_ROOT = Path('/data/evocrm-deploy-executor')
EXPECTED_SERVICES = frozenset((
    'evocrm_auth', 'evocrm_auth_sidekiq', 'evocrm_bot_runtime', 'evocrm_core',
    'evocrm_crm', 'evocrm_crm_sidekiq', 'evocrm_frontend', 'evocrm_gateway',
    'evocrm_processor', 'postgres', 'redis',
))
DIGEST = re.compile(r'sha256:[a-f0-9]{64}\Z')
CONTAINER_ID = re.compile(r'[a-f0-9]{12,64}\Z')


def status(active, inspect, worker_ready, cycle_in_progress=False):
    if cycle_in_progress:
        return {'resource': RESOURCE, 'state': 'cycle-in-progress', 'healthy': True}
    if not active:
        return {'resource': RESOURCE, 'state': 'idle', 'healthy': True}
    if set(active) != EXPECTED_SERVICES:
        return {'resource': RESOURCE, 'state': 'partial', 'healthy': False}

    items = {}
    for service, container_id in active.items():
        if not isinstance(container_id, str) or not CONTAINER_ID.fullmatch(container_id):
            raise ValueError('Invalid staging container identity')
        item = inspect(container_id)
        image_id = item.get('Image')
        state = item.get('State') or {}
        health = (state.get('Health') or {}).get('Status', 'unavailable')
        if not isinstance(image_id, str) or not DIGEST.fullmatch(image_id):
            raise ValueError('Invalid staging image identity')
        items[service] = {'image_id': image_id, 'running': state.get('Running') is True,
                          'health': health}
    versions_match = items['evocrm_crm']['image_id'] == items['evocrm_crm_sidekiq']['image_id']
    heartbeat = worker_ready(active['evocrm_crm_sidekiq'])
    healthy = versions_match and heartbeat and all(
        item['running'] and item['health'] == 'healthy' for item in items.values())
    return {'resource': RESOURCE, 'state': 'active', 'services': items,
            'sidekiq_ready': heartbeat, 'healthy': healthy}


def cycle_in_progress():
    path = EXECUTOR_ROOT / 'cycle.lock'
    with path.open('a') as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return True
        fcntl.flock(lock, fcntl.LOCK_UN)
        return False


def active_services():
    output = subprocess.check_output([
        'docker', 'ps', '--filter', 'label=com.docker.compose.project=' + RESOURCE,
        '--format', '{{.ID}} {{.Label "com.docker.compose.service"}}',
    ], text=True, timeout=15)
    active = {}
    for line in output.splitlines():
        parts = line.split()
        if len(parts) != 2 or not CONTAINER_ID.fullmatch(parts[0]) or parts[1] not in EXPECTED_SERVICES:
            raise ValueError('Unexpected running staging container')
        if parts[1] in active:
            raise ValueError('Duplicate running staging service')
        active[parts[1]] = parts[0]
    return active


def docker_inspect(container_id):
    result = subprocess.run(['docker', 'inspect', container_id], check=True,
                            capture_output=True, text=True, timeout=15)
    values = json.loads(result.stdout)
    if len(values) != 1:
        raise ValueError('Unexpected staging container count')
    return values[0]


def sidekiq_ready(container_id):
    code = ("p=Sidekiq::ProcessSet.new.find{|x|x['hostname']==Socket.gethostname}; "
            "abort 'worker missing' unless p; abort 'worker quiet' if p['quiet'].to_s=='true'; puts 'ready'")
    result = subprocess.run(['docker', 'exec', container_id, 'bundle', 'exec', 'ruby',
                             '-rsidekiq/api', '-rsocket', '-e', code],
                            check=True, capture_output=True, text=True, timeout=20)
    return result.stdout.strip() == 'ready'


if __name__ == '__main__':
    try:
        if cycle_in_progress():
            current = status({}, docker_inspect, sidekiq_ready, cycle_in_progress=True)
        else:
            current = status(active_services(), docker_inspect, sidekiq_ready)
            if cycle_in_progress():
                current = status({}, docker_inspect, sidekiq_ready, cycle_in_progress=True)
        print(json.dumps(current, sort_keys=True))
        if not current['healthy']:
            raise SystemExit(1)
    except Exception as error:
        print(json.dumps({'resource': RESOURCE, 'state': 'unknown',
                          'healthy': False, 'error': type(error).__name__}), file=sys.stderr)
        raise SystemExit(1)
