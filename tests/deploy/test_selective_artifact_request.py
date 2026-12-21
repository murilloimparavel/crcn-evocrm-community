import importlib.util
import json
from pathlib import Path
import sys
import subprocess
import tempfile
import unittest

path = Path(__file__).resolve().parents[2] / 'scripts/deploy/selective-artifact-request.py'
sys.path.insert(0, str(path.parent))
spec = importlib.util.spec_from_file_location('selective_artifact_request', path)
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)


class ArtifactRequestTest(unittest.TestCase):
    def setUp(self):
        self.release_sha = 'a' * 40
        self.artifacts = {}
        for index, component in enumerate(('crm', 'frontend', 'processor', 'runtime')):
            self.artifacts[component] = {
                'component': component,
                'image': module.REPOSITORIES[component] + '@sha256:' + str(index + 1) * 64,
                'release_sha': self.release_sha,
                'source_sha': str(index + 3) * 40,
                'source_repository': module.SOURCE_REPOSITORIES[component],
            }

    def write_artifacts(self, directory):
        for component, artifact in self.artifacts.items():
            (Path(directory) / (component + '.json')).write_text(json.dumps(artifact))

    def test_builds_exact_manifest_from_both_release_artifacts(self):
        with tempfile.TemporaryDirectory() as directory:
            self.write_artifacts(directory)
            request = module.build(directory, self.release_sha)
        self.assertEqual(request['schema_version'], 3)
        self.assertEqual(request['release_sha'], self.release_sha)
        self.assertEqual(request['crm']['digest'], self.artifacts['crm']['image'].split('@')[1])
        self.assertEqual(request['frontend']['digest'], self.artifacts['frontend']['image'].split('@')[1])

    def test_no_implicit_downgrade_when_four_component_artifacts_are_missing(self):
        del self.artifacts['processor'], self.artifacts['runtime']
        with tempfile.TemporaryDirectory() as directory:
            self.write_artifacts(directory)
            with self.assertRaises(FileNotFoundError):
                module.build(directory, self.release_sha)
            self.assertEqual(module.build(directory, self.release_sha, 2)['schema_version'], 2)

    def test_rejects_mixed_release_sha_or_repository(self):
        with tempfile.TemporaryDirectory() as directory:
            self.artifacts['frontend']['release_sha'] = 'f' * 40
            self.write_artifacts(directory)
            with self.assertRaisesRegex(ValueError, 'does not belong'):
                module.build(directory, self.release_sha)
        with tempfile.TemporaryDirectory() as directory:
            self.artifacts['frontend']['release_sha'] = self.release_sha
            self.artifacts['crm']['source_repository'] = 'https://github.com/untrusted/repo'
            self.write_artifacts(directory)
            with self.assertRaisesRegex(ValueError, 'Unexpected component source'):
                module.build(directory, self.release_sha)

    def test_rejects_mutable_or_wrong_registry_image(self):
        with tempfile.TemporaryDirectory() as directory:
            self.artifacts['crm']['image'] = 'ghcr.io/untrusted/image:latest'
            self.write_artifacts(directory)
            with self.assertRaisesRegex(ValueError, 'Immutable image digest'):
                module.build(directory, self.release_sha)

    def test_schema_four_requires_only_crm_artifact(self):
        with tempfile.TemporaryDirectory() as directory:
            (Path(directory) / 'crm.json').write_text(json.dumps(self.artifacts['crm']))
            request = module.build(directory, self.release_sha, 4)
            result = subprocess.run([sys.executable, str(path), directory, self.release_sha,
                                     '--schema-version', '4'], check=True, capture_output=True, text=True)
            self.assertEqual(json.loads(result.stdout), request)
        self.assertEqual(request, {'schema_version': 4, 'release_sha': self.release_sha,
                                   'crm': {'source_sha': self.artifacts['crm']['source_sha'],
                                           'digest': self.artifacts['crm']['image'].split('@')[1]}})

    def test_schema_four_rejects_invalid_crm_provenance_and_image(self):
        for field, value, message in (
            ('release_sha', 'f' * 40, 'does not belong'),
            ('source_repository', 'https://github.com/untrusted/repo', 'Unexpected component source'),
            ('source_sha', 'bad', 'Immutable image digest'),
            ('image', 'sha256:' + '1' * 64, 'Immutable image digest'),
            ('image', None, 'Immutable image digest'),
        ):
            with self.subTest(field=field, value=value), tempfile.TemporaryDirectory() as directory:
                artifact = dict(self.artifacts['crm'], **{field: value})
                (Path(directory) / 'crm.json').write_text(json.dumps(artifact))
                with self.assertRaisesRegex(ValueError, message):
                    module.build(directory, self.release_sha, 4)


if __name__ == '__main__':
    unittest.main()
