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
    env = os.environ.copy()
    env['QA_BOT_SECRET'] = secret
    result = subprocess.run(
        ['docker', 'exec', '-i', '-e', 'QA_BOT_SECRET', container, 'python', '-'],
        input=(ROOT / 'runtime-staging-probe.py').read_text(), env=env,
        capture_output=True, text=True, timeout=120,
    )
    (ROOT / 'runtime-probe.private.log').write_text(result.stdout + result.stderr)
    if result.returncode:
        raise RuntimeError('Synthetic runtime probe failed; private log retained')
    receipt = json.loads(result.stdout.strip())
    (ROOT / 'runtime-probe-result.json').write_text(json.dumps(receipt, indent=2))
    print(json.dumps(receipt))


if __name__ == '__main__':
    main()
