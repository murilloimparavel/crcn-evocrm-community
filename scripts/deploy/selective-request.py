#!/usr/bin/env python3
"""Validate fixed release manifests without executing them."""
import json
import datetime as dt
import hashlib
import re
import sys
import yaml

SHA = re.compile(r'[0-9a-f]{40}\Z')
DIGEST = re.compile(r'sha256:[0-9a-f]{64}\Z')
SERVICES = frozenset(('evocrm_auth', 'evocrm_auth_sidekiq', 'evocrm_crm',
                      'evocrm_crm_sidekiq', 'evocrm_core', 'evocrm_processor',
                      'evocrm_bot_runtime', 'evocrm_frontend', 'evocrm_gateway'))
CRM_TARGETS = frozenset(('evocrm_crm', 'evocrm_crm_sidekiq'))
COMPONENTS = {2: ('crm', 'frontend'),
              3: ('crm', 'frontend', 'processor', 'runtime'),
              4: ('crm',)}
REPOSITORIES = {'crm': 'ghcr.io/murilloimparavel/crcn-release-crm',
                'frontend': 'ghcr.io/murilloimparavel/crcn-release-frontend',
                'processor': 'ghcr.io/murilloimparavel/crcn-release-processor',
                'runtime': 'ghcr.io/murilloimparavel/crcn-release-runtime'}
SOURCE_REPOSITORIES = {
    'crm': 'https://github.com/murilloimparavel/evo-ai-crm-community',
    'frontend': 'https://github.com/murilloimparavel/sofia-central-frontend',
    'processor': 'https://github.com/murilloimparavel/evo-ai-processor-community',
    'runtime': 'https://github.com/murilloimparavel/evo-bot-runtime',
}


def parse(raw):
    def unique_pairs(pairs):
        result = {}
        for key, value in pairs:
            if key in result:
                raise ValueError('Duplicate manifest key')
            result[key] = value
        return result
    if len(raw.encode('utf-8')) > 4096:
        raise ValueError('Manifest too large')
    return validate(json.loads(raw, object_pairs_hook=unique_pairs))


def validate(request):
    if not isinstance(request, dict) or type(request.get('schema_version')) is not int or request['schema_version'] not in COMPONENTS:
        raise ValueError('Unsupported schema')
    components = COMPONENTS[request['schema_version']]
    if set(request) != {'schema_version', 'release_sha', *components}:
        raise ValueError('Unexpected release manifest')
    if not isinstance(request['release_sha'], str) or not SHA.fullmatch(request['release_sha']):
        raise ValueError('Full aggregator release SHA required')
    for component in components:
        item = request[component]
        if not isinstance(item, dict) or set(item) != {'source_sha', 'digest'}:
            raise ValueError('Invalid component manifest')
        if not isinstance(item['source_sha'], str) or not SHA.fullmatch(item['source_sha']):
            raise ValueError('Full source SHA required')
        if not isinstance(item['digest'], str) or not DIGEST.fullmatch(item['digest']):
            raise ValueError('Full image digest required')
    return request


def staging_candidate(request, baseline, candidate_ids):
    """Build a staging-only image map from verified local image IDs."""
    validate(request)
    if not isinstance(baseline, dict) or set(baseline) != SERVICES:
        raise ValueError('Exact baseline service set required')
    components = set(immutable_references(request))
    if not isinstance(candidate_ids, dict) or set(candidate_ids) != components:
        raise ValueError('Exact candidate image IDs required')
    if any(not isinstance(v, str) or not DIGEST.fullmatch(v)
           for v in (*baseline.values(), *candidate_ids.values())):
        raise ValueError('Full local image IDs required')
    images = dict(baseline)
    images['evocrm_crm'] = images['evocrm_crm_sidekiq'] = candidate_ids['crm']
    if 'frontend' in candidate_ids:
        images['evocrm_frontend'] = candidate_ids['frontend']
    if request['schema_version'] == 3:
        images['evocrm_processor'] = candidate_ids['processor']
        images['evocrm_bot_runtime'] = candidate_ids['runtime']
    manifest_sha = hashlib.sha256(json.dumps(request, sort_keys=True, separators=(',', ':')).encode()).hexdigest()
    return {'images': images, 'release_manifest_sha256': manifest_sha}


def verify_evidence(request, backup, staging, recovered_backup, now=None):
    """Fail closed unless fresh backup and staging/rollback receipts match this release."""
    validate(request)
    now = now or dt.datetime.now(dt.timezone.utc)
    if not isinstance(backup, dict) or backup.get('release_sha') != request['crm']['source_sha']:
        raise ValueError('Backup receipt does not match CRM source')
    if not all(backup.get(k) is True for k in ('roundtrip_verified', 'database_restore_verified', 'offsite_verified')):
        raise ValueError('Backup/restore/offsite evidence incomplete')
    verified_at = dt.datetime.fromisoformat(backup['verified_at'])
    age = (now - verified_at).total_seconds()
    if age < 0 or age > 86400 or not recovered_backup:
        raise ValueError('Backup is stale or its restored artifact is missing')
    manifest_sha = hashlib.sha256(json.dumps(request, sort_keys=True, separators=(',', ':')).encode()).hexdigest()
    if not isinstance(staging, dict) or staging.get('release_manifest_sha256') != manifest_sha:
        raise ValueError('Staging receipt belongs to another manifest')
    if not all(staging.get(k) is True for k in ('qa_passed', 'contract_qa_passed', 'rollback_rehearsed', 'stopped')):
        raise ValueError('Staging or rollback evidence incomplete')
    return True


def immutable_references(request):
    """Construct fixed repository references, never accepting caller-supplied paths."""
    validate(request)
    return {name: REPOSITORIES[name] + '@' + request[name]['digest']
            for name in COMPONENTS[request['schema_version']]}


def target_images(request):
    if request.get('schema_version') not in (2, 3):
        raise ValueError('Production supports only schema 2 or 3')
    refs = immutable_references(request)
    targets = {'evocrm_crm': refs['crm'], 'evocrm_crm_sidekiq': refs['crm'],
               'evocrm_frontend': refs['frontend']}
    if request['schema_version'] == 3:
        targets.update(evocrm_processor=refs['processor'], evocrm_bot_runtime=refs['runtime'])
    return targets


def selective_compose(raw, request):
    """Change only the images in the validated release target set."""
    return _compose_with_images(raw, target_images(request))


def crm_selective_compose(raw, request):
    """Change only CRM web and worker images for a schema 4 release."""
    if request.get('schema_version') != 4:
        raise ValueError('CRM-only production supports only schema 4')
    reference = immutable_references(request)['crm']
    return _compose_with_images(raw, {name: reference for name in CRM_TARGETS})


def _compose_with_images(raw, targets):
    document = yaml.safe_load(raw)
    if not isinstance(document, dict) or not isinstance(document.get('services'), dict):
        raise ValueError('Invalid production Compose')
    services = document['services']
    if not set(targets).issubset(services):
        raise ValueError('Missing target service')
    for name in targets:
        if not isinstance(services[name], dict) or not services[name].get('image'):
            raise ValueError('Target service must have an image')
    for name, image in targets.items():
        services[name]['image'] = image
    return yaml.safe_dump(document, sort_keys=False)


if __name__ == '__main__':
    raw = sys.stdin.read(4097)
    if len(raw) > 4096:
        raise SystemExit('Manifest too large')
    parse(raw)
    print('Manifest valid')
