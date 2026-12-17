#!/usr/bin/env python3
"""Build a staging request from verified image artifacts."""
import argparse
import json
import importlib.util
from pathlib import Path
import re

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
    if type(schema_version) is not int or schema_version not in (2, 3, 4):
        raise ValueError('Unsupported artifact request schema')
    request = {'schema_version': schema_version, 'release_sha': release_sha}
    for component in request_module.COMPONENTS[schema_version]:
        artifact = json.loads((Path(directory) / (component + '.json')).read_text())
        if not isinstance(artifact, dict) or set(artifact) != {
                'component', 'image', 'release_sha', 'source_sha', 'source_repository'}:
            raise ValueError('Unexpected component artifact fields')
        image = artifact['image']
        prefix = REPOSITORIES[component] + '@'
        if not isinstance(image, str) or not image.startswith(prefix):
            raise ValueError('Immutable image digest and full source SHA required')
        digest = image[len(prefix):]
        if artifact['component'] != component or artifact['release_sha'] != release_sha:
            raise ValueError('Artifact does not belong to this release')
        if artifact['source_repository'] != SOURCE_REPOSITORIES[component]:
            raise ValueError('Unexpected component source repository')
        if not DIGEST.fullmatch(digest) or not isinstance(artifact['source_sha'], str) or not SHA.fullmatch(artifact['source_sha']):
            raise ValueError('Immutable image digest and full source SHA required')
        request[component] = {'source_sha': artifact['source_sha'], 'digest': digest}
    return validate(request)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('artifact_directory')
    parser.add_argument('release_sha')
    parser.add_argument('--schema-version', type=int, choices=(2, 3, 4), default=3)
    args = parser.parse_args()
    print(json.dumps(build(args.artifact_directory, args.release_sha, args.schema_version),
                     sort_keys=True, separators=(',', ':')))
