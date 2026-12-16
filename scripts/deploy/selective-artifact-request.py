#!/usr/bin/env python3
"""Build the selective request from verified image artifacts."""
import json
import importlib.util
from pathlib import Path
import re
import sys

REQUEST_MODULE = importlib.util.spec_from_file_location(
    'selective_request', Path(__file__).with_name('selective-request.py'))
request_module = importlib.util.module_from_spec(REQUEST_MODULE)
REQUEST_MODULE.loader.exec_module(request_module)
REPOSITORIES = request_module.REPOSITORIES
SOURCE_REPOSITORIES = request_module.SOURCE_REPOSITORIES
validate = request_module.validate

SHA = re.compile(r'[0-9a-f]{40}\Z')
DIGEST = re.compile(r'sha256:[0-9a-f]{64}\Z')
def build(directory, release_sha, schema_version=3):
    if not isinstance(release_sha, str) or not SHA.fullmatch(release_sha):
        raise ValueError('Full aggregator release SHA required')
    request = {'schema_version': schema_version, 'release_sha': release_sha}
    components = ('crm', 'frontend') if schema_version == 2 else ('crm', 'frontend', 'processor', 'runtime')
    for component in components:
        artifact = json.loads((Path(directory) / (component + '.json')).read_text())
        if not isinstance(artifact, dict) or set(artifact) != {
                'component', 'image', 'release_sha', 'source_sha', 'source_repository'}:
            raise ValueError('Unexpected component artifact fields')
        digest = artifact['image'].removeprefix(REPOSITORIES[component] + '@')
        if artifact['component'] != component or artifact['release_sha'] != release_sha:
            raise ValueError('Artifact does not belong to this release')
        if artifact['source_repository'] != SOURCE_REPOSITORIES[component]:
            raise ValueError('Unexpected component source repository')
        if not DIGEST.fullmatch(digest) or not isinstance(artifact['source_sha'], str) or not SHA.fullmatch(artifact['source_sha']):
            raise ValueError('Immutable image digest and full source SHA required')
        request[component] = {'source_sha': artifact['source_sha'], 'digest': digest}
    return validate(request)


if __name__ == '__main__':
    if len(sys.argv) not in (3, 4) or (len(sys.argv) == 4 and sys.argv[3] not in ('2', '3')):
        raise SystemExit('Usage: selective-artifact-request.py ARTIFACT_DIRECTORY RELEASE_SHA [2|3]')
    print(json.dumps(build(sys.argv[1], sys.argv[2], int(sys.argv[3]) if len(sys.argv) == 4 else 3), sort_keys=True, separators=(',', ':')))
