#!/usr/bin/env python3
"""Root-owned hooks for the fixed production stack."""
import copy
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import time
import urllib.request
import yaml

ROOT = Path('/data/evocrm-deploy-executor')
RESOURCE = 'tzbydmxtjuilf4xq2gow9gcs'
DIRECTORY = Path('/data/coolify/services') / RESOURCE
WORKERS = ('evocrm_auth_sidekiq', 'evocrm_crm_sidekiq')
SELECTIVE_WORKERS = ('evocrm_crm_sidekiq',)
LOOKUP = "p=Sidekiq::ProcessSet.new.find{|x|x['hostname']==Socket.gethostname}; abort 'worker missing' unless p; "


def run(arguments, timeout=180):
    subprocess.run(arguments, check=True, timeout=timeout)


def worker_command(name, ruby):
    return ['docker', 'exec', name + '-' + RESOURCE, 'bundle', 'exec', 'ruby',
            '-rsidekiq/api', '-rsocket', '-e', LOOKUP + ruby]


def stores():
    return {name: subprocess.check_output(['docker', 'inspect', '--format',
            '{{.Id}} {{.State.StartedAt}}', name + '-' + RESOURCE], text=True).strip()
            for name in ('postgres', 'redis')}


def migration_status(text):
    statuses = re.findall(r'^\s*(up|down)\s+\d+\s+', text, flags=re.MULTILINE)
    if not statuses:
        raise RuntimeError('CRM migration status could not be established')
    if 'down' in statuses:
        raise RuntimeError('Pending CRM migrations block selective promotion')
    return {'applied': statuses.count('up'), 'pending': 0}


def drain():
    (ROOT / 'datastores-before.private.json').write_text(json.dumps(stores()))
    for name in WORKERS:
        run(worker_command(name, """p.quiet!; deadline=Time.now+120; loop do
          current=Sidekiq::ProcessSet.new.find{|x|x['hostname']==Socket.gethostname}
          break if current && current['quiet'].to_s=='true' && current['busy'].to_i==0
          abort 'worker drain timeout' if Time.now>deadline
          sleep 2
        end"""), 150)


def resume():
    for name in WORKERS:
        status = subprocess.check_output(worker_command(name, "puts(p['quiet'].to_s)"), text=True).strip()
        if status == 'true':
            run(['docker', 'restart', name + '-' + RESOURCE], 120)
        run(worker_command(name, "abort 'worker still quiet' if p['quiet'].to_s=='true'"), 45)


def selective_drain():
    (ROOT / 'datastores-before.private.json').write_text(json.dumps(stores()))
    for name in SELECTIVE_WORKERS:
        run(worker_command(name, """p.quiet!; deadline=Time.now+120; loop do
          current=Sidekiq::ProcessSet.new.find{|x|x['hostname']==Socket.gethostname}
          break if current && current['quiet'].to_s=='true' && current['busy'].to_i==0
          abort 'worker drain timeout' if Time.now>deadline
          sleep 2
        end"""), 150)


def selective_resume():
    for name in SELECTIVE_WORKERS:
        status = subprocess.check_output(worker_command(name, "puts(p['quiet'].to_s)"), text=True, timeout=45).strip()
        if status == 'true':
            restart_started = time.time()
            run(['docker', 'restart', name + '-' + RESOURCE], 120)
            wait_for_restarted_worker(name, restart_started)
        else:
            run(worker_command(name, "abort 'worker still quiet' if p['quiet'].to_s=='true'"), 45)


def wait_for_restarted_worker(name, restart_started):
    deadline = time.monotonic() + 120
    ruby = ("abort 'worker not resumed' unless p['started_at'].to_f >= " + str(restart_started)
            + " && p['quiet'].to_s == 'false'")
    while True:
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise RuntimeError('CRM worker did not resume before timeout')
        try:
            result = subprocess.run(worker_command(name, ruby), stdout=subprocess.DEVNULL,
                                    stderr=subprocess.DEVNULL, timeout=min(10, remaining))
            if result.returncode == 0:
                return
        except subprocess.TimeoutExpired:
            pass
        time.sleep(min(2, max(0, deadline - time.monotonic())))


def selective_crm_quiet_check():
    # LOOKUP aborts if the local worker has no matching Sidekiq process entry.
    run(worker_command('evocrm_crm_sidekiq',
        "abort 'CRM worker is not quiet and idle' unless p['quiet'].to_s=='true' && p['busy'].to_s=='0'"), 45)


def migrate(candidate):
    path = Path(candidate)
    if path != ROOT / 'candidate-compose.private.yml' or path.is_symlink():
        raise ValueError('Unexpected candidate file')
    proposed = yaml.safe_load(path.read_text())['services']
    # The Coolify rendered file carries the actual network, mounts and env.
    # Substitute only the already-validated candidate image references.
    effective = yaml.safe_load((DIRECTORY / 'docker-compose.yml').read_text())
    for name in ('evocrm_auth', 'evocrm_crm', 'evocrm_core', 'evocrm_processor'):
        image = proposed[name]['image']
        if not re.fullmatch(r'ghcr\.io/murilloimparavel/crcn-release-[a-z]+@sha256:[a-f0-9]{64}', image):
            raise ValueError('Unexpected candidate image')
        effective['services'][name]['image'] = image
    temporary = ROOT / 'migration-compose.private.yml'
    temporary.write_text(yaml.safe_dump(effective, sort_keys=False))
    compose = ['docker', 'compose', '--project-directory', str(DIRECTORY), '--project-name',
               RESOURCE, '--env-file', str(DIRECTORY / '.env'), '-f', str(temporary)]
    run(compose + ['config', '--quiet'])
    commands = [
        ('evocrm_auth', 'bundle', ['exec', 'rails', 'db:migrate']),
        ('evocrm_crm', 'bundle', ['exec', 'rails', 'db:migrate']),
        ('evocrm_core', 'sh', ['-ec', 'exec ./migrate -database "postgres://${DB_USER}:${DB_PASSWORD}@${DB_HOST}:${DB_PORT}/${DB_NAME}?sslmode=disable&x-migrations-table=evo_core_community_schema_migrations" -path ./migrations up']),
        ('evocrm_processor', 'alembic', ['upgrade', 'head']),
    ]
    for name, entrypoint, arguments in commands:
        run(compose + ['run', '-T', '--rm', '--no-deps', '--entrypoint', entrypoint,
                       name, *arguments], 480)


def processor_migration_status(heads, current):
    expected = re.fullmatch(r'([A-Za-z0-9_]+) \(head\)', heads.strip())
    if not expected or current.strip() != heads.strip():
        raise RuntimeError('Processor migrations pending or Alembic head is ambiguous')
    return expected.group(1)


def validate_selective_change(current, proposed, schema=2, four_components=False):
    if four_components:
        if schema != 2:
            raise ValueError('Conflicting selective schemas')
        schema = 3
    crm_targets = {'evocrm_crm', 'evocrm_crm_sidekiq'}
    if schema not in (2, 3, 4):
        raise ValueError('Unsupported selective schema')
    targets = crm_targets | ({'evocrm_frontend'} if schema in (2, 3) else set())
    if schema == 3:
        targets.update(('evocrm_processor', 'evocrm_bot_runtime'))
    if not isinstance(current, dict) or not isinstance(proposed, dict):
        raise ValueError('Invalid selective Compose')
    if not targets.issubset(current.get('services', {})) or not targets.issubset(proposed.get('services', {})):
        raise ValueError('Missing selective services')
    normalized = copy.deepcopy(proposed)
    patterns = {
        'evocrm_crm': r'ghcr\.io/murilloimparavel/crcn-release-crm@sha256:[a-f0-9]{64}',
        'evocrm_crm_sidekiq': r'ghcr\.io/murilloimparavel/crcn-release-crm@sha256:[a-f0-9]{64}',
        'evocrm_frontend': r'ghcr\.io/murilloimparavel/crcn-release-frontend@sha256:[a-f0-9]{64}',
    }
    if schema == 3:
        patterns.update({
            'evocrm_processor': r'ghcr\.io/murilloimparavel/crcn-release-processor@sha256:[a-f0-9]{64}',
            'evocrm_bot_runtime': r'ghcr\.io/murilloimparavel/crcn-release-runtime@sha256:[a-f0-9]{64}',
        })
    for name in targets:
        image = proposed['services'][name].get('image', '')
        if not isinstance(image, str) or not re.fullmatch(patterns[name], image):
            raise ValueError('Invalid selective image')
        normalized['services'][name]['image'] = current['services'][name].get('image')
    if proposed['services']['evocrm_crm']['image'] != proposed['services']['evocrm_crm_sidekiq']['image']:
        raise ValueError('CRM and worker images differ')
    if normalized != current:
        raise ValueError('Selective preflight changed configuration outside target images')


def private_compose(path, expected):
    if path != expected or path.is_symlink():
        raise ValueError('Unexpected selective Compose path')
    details = path.stat()
    if details.st_uid != 0 or details.st_mode & 0o077 or not path.is_file():
        raise ValueError('Selective Compose must remain private')
    return yaml.safe_load(path.read_text())


def selective_preflight(candidate, schema=2):
    proposed = private_compose(Path(candidate), ROOT / 'selective-candidate-compose.private.yml')
    original = private_compose(ROOT / 'selective-previous-compose.private.yml',
                               ROOT / 'selective-previous-compose.private.yml')
    validate_selective_change(original, proposed, schema)
    before = stores()
    # Coolify renders networks, mounts and environment separately from its source Compose.
    # Run the read-only migration check using that effective configuration.
    effective = yaml.safe_load((DIRECTORY / 'docker-compose.yml').read_text())
    effective['services']['evocrm_crm']['image'] = proposed['services']['evocrm_crm']['image']
    if schema == 4:
        effective['services']['evocrm_crm_sidekiq']['image'] = proposed['services']['evocrm_crm_sidekiq']['image']
    if schema == 3:
        effective['services']['evocrm_processor']['image'] = proposed['services']['evocrm_processor']['image']
    temporary = ROOT / 'selective-migration-compose.private.yml'
    temporary.write_text(yaml.safe_dump(effective, sort_keys=False))
    try:
        compose = ['docker', 'compose', '--project-directory', str(DIRECTORY), '--project-name',
                   RESOURCE, '--env-file', str(DIRECTORY / '.env'), '-f', str(temporary)]
        log_path = ROOT / 'selective-migration-status.private.log'
        with log_path.open('w') as log:
            result = subprocess.run(compose + ['run', '-T', '--rm', '--no-deps', '--entrypoint', 'bundle',
                                    'evocrm_crm', 'exec', 'rails', 'db:migrate:status'],
                                    stdout=log, stderr=subprocess.STDOUT, timeout=300)
        if result.returncode:
            raise RuntimeError('Read-only migration status check failed')
        result_status = migration_status(log_path.read_text(errors='replace'))
        if schema == 3:
            alembic = compose + ['run', '-T', '--rm', '--no-deps', '--entrypoint', 'alembic', 'evocrm_processor']
            with log_path.open('a') as log:
                heads, current = (subprocess.check_output(alembic + [operation], stderr=log,
                                                          text=True, timeout=120)
                                  for operation in ('heads', 'current'))
            result_status['processor_head'] = processor_migration_status(heads, current)
        if stores() != before:
            raise RuntimeError('Datastore containers changed during read-only migration preflight')
        print(json.dumps({**result_status, 'migration_preflight': 'read-only'}))
    finally:
        temporary.unlink(missing_ok=True)


def smoke():
    before = json.loads((ROOT / 'datastores-before.private.json').read_text())
    if stores() != before:
        raise RuntimeError('Datastore container restarted during deployment')
    run(['docker', 'exec', 'evocrm_gateway-' + RESOURCE, 'wget', '-q', '-O',
         '/dev/null', 'http://127.0.0.1:3030/ready'], 30)
    for url in ('https://crm.caldasindica.com',):
        request = urllib.request.Request(url, headers={'User-Agent': 'EvoCRM-Healthcheck/1.0'})
        with urllib.request.urlopen(request, timeout=20) as response:
            if response.status != 200:
                raise RuntimeError('Public smoke check failed')


def main():
    os.umask(0o077)
    if os.geteuid() != 0:
        raise ValueError('Use the installed executor')
    operation, *arguments = sys.argv[1:]
    if operation == 'drain' and not arguments:
        drain()
    elif operation == 'resume' and not arguments:
        resume()
    elif operation == 'selective-drain' and not arguments:
        selective_drain()
    elif operation == 'selective-resume' and not arguments:
        selective_resume()
    elif operation == 'selective-crm-quiet-check' and not arguments:
        selective_crm_quiet_check()
    elif operation == 'migrate' and len(arguments) == 1:
        migrate(arguments[0])
    elif operation == 'selective-preflight' and len(arguments) == 1:
        selective_preflight(arguments[0])
    elif operation == 'selective-preflight' and len(arguments) == 2 and arguments[1] == '--schema-v3':
        selective_preflight(arguments[0], schema=3)
    elif operation == 'selective-crm-preflight' and len(arguments) == 1:
        selective_preflight(arguments[0], schema=4)
    elif operation == 'smoke' and len(arguments) == 1 and re.fullmatch('[a-f0-9]{40}', arguments[0]):
        smoke()
    else:
        raise ValueError('Unsupported hook operation')


if __name__ == '__main__':
    main()
