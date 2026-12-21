#!/usr/bin/env python3
"""Checkout approved first-level modules using independent read-only deploy keys."""
import json
import os
from pathlib import Path
import subprocess
import tempfile
import urllib.request

MODULES = (
    'evo-auth-service-community', 'evo-ai-crm-community', 'sofia-central-frontend',
    'evo-ai-processor-community', 'evo-ai-core-service-community', 'evo-bot-runtime',
    'evo-flow-community', 'evolution-api', 'evolution-go', 'crcn-search-api',
)
def selected_modules(environment):
    """Return an explicitly requested subset, or preserve the full checkout default."""
    raw = environment.get('SUBMODULES_TO_CHECKOUT')
    if not raw:
        return MODULES
    try:
        selected = json.loads(raw)
    except json.JSONDecodeError as error:
        raise SystemExit('SUBMODULES_TO_CHECKOUT must be a JSON array') from error
    if (not isinstance(selected, list) or not selected or
            any(not isinstance(module, str) for module in selected) or
            len(selected) != len(set(selected)) or
            any(module not in MODULES for module in selected)):
        raise SystemExit('SUBMODULES_TO_CHECKOUT must contain unique approved module names')
    return tuple(selected)


def main():
    subprocess.run(['bash', '.github/scripts/validate-submodules.sh'], check=True)
    modules = selected_modules(os.environ)
    raw = os.environ.pop('SUBMODULES_SSH_KEYS', '')
    if not raw:
        raise SystemExit('SUBMODULES_SSH_KEYS is missing; read-only module keys are required')
    keys = json.loads(raw)
    if set(keys) != set(MODULES):
        raise SystemExit('Deploy key bundle must contain exactly the approved module set')
    headers = {'Accept': 'application/vnd.github+json'}
    token = os.environ.get('GH_TOKEN')
    if token:
        headers['Authorization'] = 'Bearer ' + token
    request = urllib.request.Request('https://api.github.com/meta', headers=headers)
    with urllib.request.urlopen(request, timeout=20) as response:
        host_keys = json.load(response)['ssh_keys']
    with tempfile.TemporaryDirectory(prefix='crcn-module-keys-') as temporary:
        folder = Path(temporary)
        known_hosts = folder / 'known_hosts'
        known_hosts.write_text(''.join('github.com ' + key + '\n' for key in host_keys))
        config = []
        for module in modules:
            key = folder / module
            key.write_text(keys[module])
            key.chmod(0o600)
            config.append(f'Host github-ci-{module}\n  HostName github.com\n  User git\n'
                          f'  IdentityFile {key}\n  IdentitiesOnly yes\n  HostKeyAlias github.com\n'
                          f'  UserKnownHostsFile {known_hosts}\n  StrictHostKeyChecking yes\n')
        ssh_config = folder / 'config'
        ssh_config.write_text('\n'.join(config))
        subprocess.run(['git', 'submodule', 'init'], check=True)
        for module in modules:
            subprocess.run(['git', 'config', f'submodule.{module}.url',
                            f'git@github-ci-{module}:murilloimparavel/{module}.git'], check=True)
        environment = os.environ.copy()
        # Git invokes GIT_SSH_COMMAND through a shell; shlex.quote handles paths.
        import shlex
        environment['GIT_SSH_COMMAND'] = 'ssh -F ' + shlex.quote(str(ssh_config))
        subprocess.run(['git', '-c', 'protocol.file.allow=never', 'submodule', 'update',
                        '--init', '--depth', '1', '--', *modules], env=environment, check=True)
        if os.environ.get('CHECKOUT_CRM_CANDIDATE') == '1':
            if modules != ('evo-ai-crm-community',):
                raise SystemExit('CRM candidate checkout requires the CRM module alone')
            subprocess.run(['python3', '.github/scripts/crm-candidate-policy.py', 'checkout'],
                           env=environment, check=True)
    print('Approved modules checked out; temporary private keys removed')


if __name__ == '__main__':
    main()
