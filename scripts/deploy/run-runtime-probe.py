import json
import os
from pathlib import Path
import re
import subprocess

ROOT = Path('/data/evocrm-staging')
RESOURCE = 'w3ic7aoj22xbx6ljsb7evu6f'


def processor_container():
    result = subprocess.check_output([
        'docker', 'ps', '-q', '--filter', 'label=com.docker.compose.project=' + RESOURCE,
        '--filter', 'label=com.docker.compose.service=evocrm_processor',
        '--filter', 'label=com.docker.compose.oneoff=False',
    ], text=True, timeout=15).split()
    if len(result) != 1 or not re.fullmatch(r'[0-9a-f]{12,64}', result[0]):
        raise RuntimeError('Expected exactly one running staging processor')
    return result[0]


def main():
    metadata = json.loads((ROOT / 'metadata.json').read_text())
    if metadata['service_uuid'] != RESOURCE:
        raise RuntimeError('Not staging')
    container = processor_container()
    secret = json.loads((ROOT / 'synthetic-secrets.private.json').read_text())['bot']
    if not isinstance(secret, str) or not secret:
        raise RuntimeError('Synthetic runtime credential missing')
    env = os.environ.copy()
    env['QA_BOT_SECRET'] = secret
    result = subprocess.run(
        ['docker', 'exec', '-i', '-e', 'QA_BOT_SECRET', container, 'python', '-'],
        input=(ROOT / 'runtime-staging-probe.py').read_text(), env=env,
        capture_output=True, text=True, timeout=120,
    )
    log_path = ROOT / 'runtime-probe.private.log'
    fd = os.open(log_path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC | os.O_NOFOLLOW, 0o600)
    with os.fdopen(fd, 'w') as log:
        os.fchmod(log.fileno(), 0o600)
        log.write((result.stdout + result.stderr).replace(secret, '[REDACTED]'))
    if result.returncode:
        raise RuntimeError('Synthetic runtime probe failed; private log retained')
    receipt = json.loads(result.stdout.strip())
    (ROOT / 'runtime-probe-result.json').write_text(json.dumps(receipt, indent=2))
    print(json.dumps(receipt))


if __name__ == '__main__':
    main()
