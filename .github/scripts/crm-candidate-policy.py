#!/usr/bin/env python3
"""Verify the reviewed CRM candidate without changing the aggregator gitlink."""
import argparse
import json
from pathlib import Path
import subprocess

MODULE = 'evo-ai-crm-community'
GITLINK = '53074bb1b587092840cda510caa4c1058e50c536'
BASE = '82a68ff04442a738f7440797436ab1fb32780781'
CANDIDATE = 'acae4d77bdc7700a9316cc8c85c838cb46419b1e'
APPROVED_COMMIT = 'ee44a31d9a32e0b87630399183b493dea5f0ec67'
PATCH_ID = '10dc72c1f72dfc86e9eda6aa7caf3edf01162468'
REMOTE = 'git@github-ci-evo-ai-crm-community:murilloimparavel/evo-ai-crm-community.git'


def git(*args, cwd=None, data=None):
    return subprocess.run(['git', *args], cwd=cwd, input=data, capture_output=True,
                          check=True).stdout


def verify_gitlink():
    entry = git('ls-tree', 'HEAD', '--', MODULE).decode().strip()
    if entry != f'160000 commit {GITLINK}\t{MODULE}':
        raise ValueError('CRM gitlink differs from the reviewed policy')


def patch_id(parent, commit, directory):
    diff = git('diff', '--no-ext-diff', '--binary', parent, commit, cwd=directory)
    result = git('patch-id', '--stable', cwd=directory, data=diff).decode().split()
    if len(result) != 2:
        raise ValueError('Expected one nonempty patch')
    return result[0]


def checkout():
    verify_gitlink()
    directory = Path(MODULE)
    origin = git('remote', 'get-url', 'origin', cwd=directory).decode().strip()
    if origin != REMOTE:
        raise ValueError('Unexpected CRM checkout remote')
    if git('rev-parse', 'HEAD', cwd=directory).decode().strip() != GITLINK:
        raise ValueError('Unexpected initial CRM checkout')
    # The helper supplies a read-only SSH key for this fixed repository.
    git('fetch', '--no-tags', '--depth=2', REMOTE, CANDIDATE, APPROVED_COMMIT, cwd=directory)
    if git('rev-parse', CANDIDATE + '^', cwd=directory).decode().strip() != BASE:
        raise ValueError('CRM candidate does not have the reviewed production base')
    if (patch_id(BASE, CANDIDATE, directory) != PATCH_ID or
            patch_id(APPROVED_COMMIT + '^', APPROVED_COMMIT, directory) != PATCH_ID):
        raise ValueError('CRM candidate differs from the approved patch')
    git('checkout', '--detach', CANDIDATE, cwd=directory)
    if git('rev-parse', 'HEAD', cwd=directory).decode().strip() != CANDIDATE:
        raise ValueError('Unexpected checked out CRM revision')


def verify_manifest(path):
    verify_gitlink()
    manifest = json.loads(Path(path).read_text())
    if manifest.get('schema_version') != 4 or manifest.get('crm', {}).get('source_sha') != CANDIDATE:
        raise ValueError('CRM manifest differs from the reviewed candidate')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest='command', required=True)
    commands.add_parser('checkout')
    manifest = commands.add_parser('verify-manifest')
    manifest.add_argument('path')
    args = parser.parse_args()
    if args.command == 'checkout':
        checkout()
    else:
        verify_manifest(args.path)
