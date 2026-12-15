import hashlib
import importlib.util
import json
from pathlib import Path
import subprocess
import tempfile
import unittest

path = Path(__file__).resolve().parents[2] / 'scripts/deploy/selective-staging.py'
spec = importlib.util.spec_from_file_location('selective_staging', path)
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)


class SelectiveStagingTest(unittest.TestCase):
    def setUp(self):
        self.request = {'schema_version': 2, 'release_sha': 'e' * 40,
                        'crm': {'source_sha': 'a' * 40, 'digest': 'sha256:' + 'b' * 64},
                        'frontend': {'source_sha': 'c' * 40, 'digest': 'sha256:' + 'd' * 64}}
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.compose = self.root / 'compose.yml'
        self.compose.write_text('services:\n' + ''.join(f'  {name}: {{image: ref-{name}}}\n' for name in module.selective.SERVICES))
        self.addCleanup(self.temp.cleanup)

    def test_success_requires_receipt_for_exact_manifest_and_stops(self):
        calls = []
        def cmd(args, **kwargs):
            calls.append(args)
            if '--candidate' in args:
                self.assertTrue(kwargs.get('capture_output'))
                self.assertTrue(kwargs.get('text'))
                candidate = json.loads(Path(args[args.index('--candidate') + 1]).read_text())
                atomic = hashlib.sha256(Path(args[args.index('--candidate') + 1]).read_bytes()).hexdigest()
                self.assertEqual(candidate['release_manifest_sha256'], hashlib.sha256(json.dumps(self.request, sort_keys=True, separators=(',', ':')).encode()).hexdigest())
                (self.root / 'cycle-result.json').write_text(json.dumps({
                    'candidate_manifest_sha256': atomic,
                    'release_manifest_sha256': candidate['release_manifest_sha256'],
                    'qa_passed': True, 'contract_qa_passed': True,
                    'rollback_rehearsed': True, 'stopped': True,
                    'runtime_probe': 'skipped-selective-targets-exclude-bot-runtime'}))
            return subprocess.CompletedProcess(args, 0)
        metadata = lambda ref: {
            'org.opencontainers.image.source': module.selective.SOURCE_REPOSITORIES['crm' if 'crcn-release-crm@' in ref else 'frontend'],
            'org.opencontainers.image.revision': self.request['crm' if 'crcn-release-crm@' in ref else 'frontend']['source_sha'],
            'io.crcn.component.revision': self.request['crm' if 'crcn-release-crm@' in ref else 'frontend']['source_sha'],
        }
        receipt = module.run(self.request, self.root, self.compose,
                             lambda ref: 'sha256:' + ('e' if 'crcn-release-crm@' in ref else 'f') * 64,
                             metadata, cmd)
        self.assertTrue(receipt['rollback_rehearsed'])
        manifest_sha = hashlib.sha256(json.dumps(self.request, sort_keys=True, separators=(',', ':')).encode()).hexdigest()
        stored = json.loads((self.root / 'selective-receipts' / (manifest_sha + '.json')).read_text())
        self.assertEqual(stored['release_manifest_sha256'], manifest_sha)
        self.assertTrue(any('--skip-runtime-probe' in call for call in calls))
        self.assertTrue(any('--stop-only' in call for call in calls))

    def test_four_component_release_requires_runtime_probe(self):
        self.request.update(schema_version=3,
                            processor={'source_sha': '1' * 40, 'digest': 'sha256:' + '2' * 64},
                            runtime={'source_sha': '3' * 40, 'digest': 'sha256:' + '4' * 64})
        calls = []
        def cmd(args, **kwargs):
            calls.append(args)
            if '--candidate' in args:
                self.assertNotIn('--skip-runtime-probe', args)
                path = Path(args[args.index('--candidate') + 1])
                candidate = json.loads(path.read_text())
                (self.root / 'cycle-result.json').write_text(json.dumps({
                    'candidate_manifest_sha256': hashlib.sha256(path.read_bytes()).hexdigest(),
                    'release_manifest_sha256': candidate['release_manifest_sha256'],
                    'qa_passed': True, 'contract_qa_passed': True,
                    'rollback_rehearsed': True, 'stopped': True, 'runtime_probe': 'passed'}))
            return subprocess.CompletedProcess(args, 0)
        def metadata(ref):
            component = next(name for name, repo in module.selective.REPOSITORIES.items() if ref.startswith(repo + '@'))
            sha = self.request[component]['source_sha']
            return {'org.opencontainers.image.source': module.selective.SOURCE_REPOSITORIES[component],
                    'org.opencontainers.image.revision': sha, 'io.crcn.component.revision': sha}
        module.run(self.request, self.root, self.compose, lambda ref: 'sha256:' + 'f' * 64, metadata, cmd)
        self.assertTrue(any('--candidate' in call for call in calls))

    def test_failure_still_requests_staging_stop(self):
        calls = []
        def cmd(args, **kwargs):
            calls.append(args)
            if '--candidate' in args:
                raise subprocess.CalledProcessError(1, args)
            return subprocess.CompletedProcess(args, 0)
        metadata = lambda ref: {
            'org.opencontainers.image.source': module.selective.SOURCE_REPOSITORIES['crm' if 'crcn-release-crm@' in ref else 'frontend'],
            'org.opencontainers.image.revision': self.request['crm' if 'crcn-release-crm@' in ref else 'frontend']['source_sha'],
            'io.crcn.component.revision': self.request['crm' if 'crcn-release-crm@' in ref else 'frontend']['source_sha'],
        }
        with self.assertRaises(subprocess.CalledProcessError):
            module.run(self.request, self.root, self.compose,
                       lambda ref: 'sha256:' + 'f' * 64, metadata, cmd)
        self.assertTrue(any('--stop-only' in call for call in calls))

    def test_rejects_image_with_wrong_source_provenance(self):
        def cmd(args, **kwargs):
            return subprocess.CompletedProcess(args, 0)
        with self.assertRaisesRegex(ValueError, 'provenance'):
            module.run(self.request, self.root, self.compose,
                       lambda ref: 'sha256:' + 'f' * 64,
                       lambda ref: {}, cmd)


if __name__ == '__main__':
    unittest.main()
