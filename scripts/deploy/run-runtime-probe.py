import fcntl
import json
import os
from pathlib import Path
import re
import subprocess
import tempfile

ROOT = Path('/data/evocrm-staging')
RESOURCE = 'w3ic7aoj22xbx6ljsb7evu6f'
# The alarm runs in the exec process itself, including while reading stdin.
# Killing the Docker client alone does not stop that process.
PROBE_SECONDS = 210
CLIENT_SECONDS = 225
EXEC_WRAPPER = (
    'import signal, sys; '
    'signal.signal(signal.SIGALRM, signal.SIG_DFL); '
    f'signal.alarm({PROBE_SECONDS}); '
    "exec(compile(sys.stdin.read(), '<runtime-staging-probe>', 'exec'))"
)


def service_container(service):
    result = subprocess.check_output([
        'docker', 'ps', '-q', '--filter', 'label=com.docker.compose.project=' + RESOURCE,
        '--filter', 'label=com.docker.compose.service=' + service,
        '--filter', 'label=com.docker.compose.oneoff=False',
    ], text=True, timeout=15).split()
    if len(result) != 1 or not re.fullmatch(r'[0-9a-f]{12,64}', result[0]):
        raise RuntimeError('Expected exactly one running staging ' + service)
    return result[0]


def processor_container():
    return service_container('evocrm_processor')


def verify_network(processor):
    runtime = service_container('evocrm_bot_runtime')
    network = json.loads(subprocess.check_output(
        ['docker', 'network', 'inspect', RESOURCE], timeout=15))[0]
    if network.get('Name') != RESOURCE or network.get('Internal') is not True or not network.get('Id'):
        raise RuntimeError('Expected internal staging network')
    endpoints = list((network.get('Containers') or {}).keys())
    if not endpoints or any(not re.fullmatch(r'[0-9a-f]{64}', item) for item in endpoints):
        raise RuntimeError('Unexpected staging network endpoints')
    details = json.loads(subprocess.check_output(['docker', 'inspect', *endpoints], timeout=15))
    found = {}
    names = {}
    for container in details:
        labels = container.get('Config', {}).get('Labels') or {}
        networks = container.get('NetworkSettings', {}).get('Networks') or {}
        if (labels.get('com.docker.compose.project') != RESOURCE
                or set(networks) != {RESOURCE}
                or networks[RESOURCE].get('NetworkID') != network['Id']
                or not container.get('State', {}).get('Running')):
            raise RuntimeError('Network contains a non-staging or multi-network container')
        found[container['Id']] = container
        endpoint = networks[RESOURCE]
        names[container['Id']] = {
            value.lower().rstrip('.') for value in
            (endpoint.get('Aliases') or []) + (endpoint.get('DNSNames') or [])
        }
    if set(found) != set(endpoints):
        raise RuntimeError('Incomplete staging network inspection')
    for identifier, service in ((processor, 'evocrm_processor'), (runtime, 'evocrm_bot_runtime')):
        matches = [key for key in found if key.startswith(identifier)]
        if len(matches) != 1:
            raise RuntimeError('Staging service missing from internal network')
        key = matches[0]
        container = found[key]
        owners = [owner for owner, aliases in names.items() if service in aliases]
        if container['Config']['Labels'].get('com.docker.compose.service') != service or owners != [key]:
            raise RuntimeError('Staging service DNS mismatch')


def private_receipt(path, receipt):
    fd, temporary = tempfile.mkstemp(prefix='.probe-', dir=path.parent)
    try:
        with os.fdopen(fd, 'w') as stream:
            json.dump(receipt, stream, indent=2)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, path)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)


def run_probe():
    receipt_path = ROOT / 'runtime-probe-result.json'
    receipt_path.unlink(missing_ok=True)
    metadata = json.loads((ROOT / 'metadata.json').read_text())
    if metadata['service_uuid'] != RESOURCE:
        raise RuntimeError('Not staging')
    container = processor_container()
    verify_network(container)
    secret = json.loads((ROOT / 'synthetic-secrets.private.json').read_text())['bot']
    if not isinstance(secret, str) or not secret:
        raise RuntimeError('Synthetic runtime credential missing')
    env = os.environ.copy()
    env['QA_BOT_SECRET'] = secret
    result = subprocess.run(
        ['docker', 'exec', '-i', '-e', 'QA_BOT_SECRET', container, 'python', '-c', EXEC_WRAPPER],
        input=(ROOT / 'runtime-staging-probe.py').read_text(), env=env,
        capture_output=True, text=True, timeout=CLIENT_SECONDS,
    )
    log_path = ROOT / 'runtime-probe.private.log'
    fd = os.open(log_path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC | os.O_NOFOLLOW, 0o600)
    with os.fdopen(fd, 'w') as log:
        os.fchmod(log.fileno(), 0o600)
        log.write((result.stdout + result.stderr).replace(secret, '[REDACTED]'))
    if result.returncode:
        raise RuntimeError('Synthetic runtime probe failed; private log retained')
    receipt = json.loads(result.stdout.strip())
    if not (isinstance(receipt, dict) and receipt.get('synthetic_runtime_probe') is True
            and receipt.get('all_three_facts_preserved') is True and receipt.get('dedup_verified') is True
            and receipt.get('ai_calls') == 1 and receipt.get('postbacks') == 1):
        raise RuntimeError('Invalid synthetic runtime probe receipt')
    private_receipt(receipt_path, receipt)
    print(json.dumps(receipt))


def main():
    with (ROOT / 'runtime-probe.lock').open('a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        run_probe()


if __name__ == '__main__':
    main()
