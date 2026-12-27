#!/usr/bin/env python3
"""Read-only release monitor for all five coordinated application services."""
import json
import re
import subprocess
import sys
from pathlib import Path

RESOURCE = 'tzbydmxtjuilf4xq2gow9gcs'
SERVICES = ('evocrm_crm', 'evocrm_crm_sidekiq', 'evocrm_frontend',
            'evocrm_processor', 'evocrm_bot_runtime')
DIGEST = re.compile(r'sha256:[a-f0-9]{64}\Z')


def status(inspect):
    items = {}
    for service in SERVICES:
        item = inspect(service + '-' + RESOURCE)
        image_id = item.get('Image')
        running = item.get('State', {}).get('Running') is True
        health = item.get('State', {}).get('Health', {}).get('Status', 'unavailable')
        if not isinstance(image_id, str) or not DIGEST.fullmatch(image_id):
            raise ValueError('Invalid active image identity')
        items[service] = {'image_id': image_id, 'running': running,
                          'health': health, 'ref': item.get('Config', {}).get('Image', '')}
    versions = {items[name]['image_id'] for name in SERVICES[:2]}
    if len(versions) != 1:
        raise ValueError('CRM and worker versions differ')
    return {'services': items, 'healthy': all(
        item['running'] and item['health'] == 'healthy'
        for item in items.values())}


def approved_images(state, config):
    # Older receipts lack image refs. Bootstrap only from a reviewed host map.
    if state.get('phase') not in ('healthy', 'idle'):
        raise ValueError('Deployment state requires reconciliation')
    refs = state.get('images', config.get('approved_initial_images'))
    if not isinstance(refs, dict) or set(refs) != set(SERVICES):
        raise ValueError('Missing approved five-service baseline')
    if any(not isinstance(ref, str) or not re.fullmatch(
            r'ghcr\.io/murilloimparavel/[a-z0-9._-]+@sha256:[a-f0-9]{64}', ref)
           for ref in refs.values()) or refs['evocrm_crm'] != refs['evocrm_crm_sidekiq']:
        raise ValueError('Invalid approved image map')
    return refs


def verify_live(expected, inspect):
    observed = status(inspect)
    if not observed['healthy']:
        raise ValueError('Unhealthy production baseline')
    for name, ref in expected.items():
        if observed['services'][name]['ref'] != ref:
            raise ValueError('Unexpected running image for ' + name)
    return observed


def docker_inspect(name):
    result = subprocess.run(['docker', 'inspect', name], check=True,
                            capture_output=True, text=True, timeout=15)
    values = json.loads(result.stdout)
    if len(values) != 1:
        raise ValueError('Unexpected container count')
    return values[0]


if __name__ == '__main__':
    try:
        root = Path('/data/evocrm-deploy-executor')
        state_file = root / 'selective-deployment-state.json'
        state = json.loads(state_file.read_text()) if state_file.exists() else {'phase': 'idle'}
        config = {} if 'images' in state else json.loads((root / 'config.json').read_text())
        print(json.dumps(verify_live(approved_images(state, config), docker_inspect), sort_keys=True))
    except Exception as error:
        print(json.dumps({'healthy': False, 'error': type(error).__name__}), file=sys.stderr)
        raise SystemExit(1)
