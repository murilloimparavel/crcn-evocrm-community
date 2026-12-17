import json
import os
from pathlib import Path
import re
import subprocess

ROOT = Path('/data/evocrm-staging')
PROJECT = 'w3ic7aoj22xbx6ljsb7evu6f'


def processor_id():
    labels = {'project': PROJECT, 'service': 'evocrm_processor', 'oneoff': 'False'}
    args = ['docker', 'ps', '--no-trunc', '--filter', 'status=running']
    for key, value in labels.items():
        args.extend(['--filter', f'label=com.docker.compose.{key}={value}'])
    ids = subprocess.check_output(args + ['--format', '{{.ID}}'], text=True, timeout=10).splitlines()
    if len(ids) != 1 or not re.fullmatch('[0-9a-f]{64}', ids[0]):
        raise RuntimeError('Expected exactly one running staging processor')
    return ids[0]


def main():
    if json.loads((ROOT / 'metadata.json').read_text())['service_uuid'] != PROJECT:
        raise RuntimeError('Not staging')
    target = processor_id()
    secret = json.loads((ROOT / 'synthetic-secrets.private.json').read_text())['bot']
    if not secret:
        raise RuntimeError('Missing synthetic secret')
    result = subprocess.run(
        ['docker', 'exec', '-i', '-e', 'QA_BOT_SECRET', target, 'python', '-'],
        input=(ROOT / 'runtime-staging-probe.py').read_text(),
        env=dict(os.environ, QA_BOT_SECRET=secret), capture_output=True, text=True, timeout=120)
    (ROOT / 'runtime-probe.private.log').write_text((result.stdout + result.stderr).replace(secret, '[redacted]'))
    if result.returncode:
        raise RuntimeError('Synthetic runtime probe failed; private log retained')
    receipt = json.loads(result.stdout.strip())
    (ROOT / 'runtime-probe-result.json').write_text(json.dumps(receipt, indent=2))
    print(json.dumps(receipt))


if __name__ == '__main__':
    os.umask(0o077)
    main()
