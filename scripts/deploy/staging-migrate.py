#!/usr/bin/env python3
"""Run ordered migrations only for the recorded synthetic staging resource."""
import json
import os
from pathlib import Path
import subprocess
import sys

FOLDER = Path('/data/evocrm-staging')
PRODUCTION = 'tzbydmxtjuilf4xq2gow9gcs'


def write_release_gate(resource, image):
    volume_name = resource + '_release_state'
    volumes = json.loads(subprocess.check_output(['docker', 'volume', 'inspect', volume_name], text=True))
    if len(volumes) != 1 or volumes[0].get('Name') != volume_name:
        raise RuntimeError('Unexpected staging release volume')
    subprocess.run([
        'docker', 'run', '--rm', '--network', 'none', '--user', '0:0', '--entrypoint', 'sh',
        '--mount', 'type=volume,src=' + volume_name + ',dst=/release', image, '-ec',
        'date -u > /release/migrations-ready; chmod 644 /release/migrations-ready; test -s /release/migrations-ready',
    ], check=True)


def main():
    os.umask(0o077)
    metadata = json.loads((FOLDER / 'metadata.json').read_text())
    resource = metadata['service_uuid']
    if resource == PRODUCTION:
        raise RuntimeError('Production migration is not allowed by this staging executor')
    network = json.loads(subprocess.check_output(['docker', 'network', 'inspect', resource], text=True))[0]
    if network['Internal'] is not True or network['Name'] != resource:
        raise RuntimeError('Staging network is not isolated')
    directory = Path('/data/coolify/services') / resource
    compose = ['docker', 'compose', '--project-name', resource, '--env-file', str(directory / '.env'),
               '-f', str(directory / 'docker-compose.yml')]
    commands = [
        ('auth', 'evocrm_auth', 'bundle', ['exec', 'rails', 'db:migrate']),
        ('crm', 'evocrm_crm', 'bundle', ['exec', 'rails', 'db:migrate']),
        ('core', 'evocrm_core', 'sh', ['-ec', 'exec ./migrate -database "postgres://${DB_USER}:${DB_PASSWORD}@${DB_HOST}:${DB_PORT}/${DB_NAME}?sslmode=disable&x-migrations-table=evo_core_community_schema_migrations" -path ./migrations up']),
        ('processor', 'evocrm_processor', 'alembic', ['upgrade', 'head']),
    ]
    receipts = []
    for name, service, entrypoint, args in commands:
        path = FOLDER / (name + '-migration.private.log')
        with path.open('w') as stream:
            result = subprocess.run(compose + ['run', '-T', '--rm', '--no-deps', '--entrypoint', entrypoint, service, *args],
                                    stdout=stream, stderr=subprocess.STDOUT)
        receipts.append({'module': name, 'exit': result.returncode})
        (FOLDER / 'migration-results.json').write_text(json.dumps(receipts, indent=2))
        print(json.dumps(receipts[-1]), flush=True)
        if result.returncode:
            raise SystemExit(result.returncode)
    config = json.loads(subprocess.check_output(compose + ['config', '--format', 'json'], text=True))
    image = config['services']['evocrm_auth']['image']
    write_release_gate(resource, image)
    print(json.dumps({'ordered_migrations_passed': True, 'release_gate_opened_for_staging_only': True}))

if __name__=='__main__':main()
