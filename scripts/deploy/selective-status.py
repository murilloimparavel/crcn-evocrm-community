#!/usr/bin/env python3
"""Read-only status for the selective CRM/frontend release monitor."""
import json
import re
import subprocess
import sys

RESOURCE = 'tzbydmxtjuilf4xq2gow9gcs'
SERVICES = ('evocrm_crm', 'evocrm_crm_sidekiq', 'evocrm_frontend')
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
        item['running'] and item['health'] in ('healthy', 'unavailable')
        for item in items.values())}


def docker_inspect(name):
    result = subprocess.run(['docker', 'inspect', name], check=True,
                            capture_output=True, text=True, timeout=15)
    values = json.loads(result.stdout)
    if len(values) != 1:
        raise ValueError('Unexpected container count')
    return values[0]


if __name__ == '__main__':
    try:
        print(json.dumps(status(docker_inspect), sort_keys=True))
    except Exception as error:
        print(json.dumps({'healthy': False, 'error': type(error).__name__}), file=sys.stderr)
        raise SystemExit(1)
