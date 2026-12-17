"""Contracts for the reviewed CRM patch and its build workflow."""
import importlib.util
import json
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

import yaml

ROOT = Path(__file__).resolve().parents[2]
PATH = ROOT / '.github/scripts/crm-candidate-policy.py'
spec = importlib.util.spec_from_file_location('crm_candidate_policy', PATH)
policy = importlib.util.module_from_spec(spec)
spec.loader.exec_module(policy)


class CandidatePolicyTest(unittest.TestCase):
    def test_manifest_requires_reviewed_source_and_gitlink(self):
        with tempfile.TemporaryDirectory() as directory:
            manifest = Path(directory) / 'manifest.json'
            manifest.write_text(json.dumps({'schema_version': 4, 'crm': {'source_sha': policy.CANDIDATE}}))
            with patch.object(policy, 'git', return_value=f'160000 commit {policy.GITLINK}\t{policy.MODULE}'.encode()):
                policy.verify_manifest(manifest)
                manifest.write_text(json.dumps({'schema_version': 4, 'crm': {'source_sha': policy.GITLINK}}))
                with self.assertRaisesRegex(ValueError, 'reviewed candidate'):
                    policy.verify_manifest(manifest)
            with patch.object(policy, 'git', return_value=b'160000 commit wrong'):
                with self.assertRaisesRegex(ValueError, 'gitlink'):
                    policy.verify_manifest(manifest)

    def test_checkout_checks_base_and_both_patch_ids_before_detaching(self):
        def git(*args, **kwargs):
            if args[:2] == ('ls-tree', 'HEAD'):
                return f'160000 commit {policy.GITLINK}\t{policy.MODULE}'.encode()
            if args == ('remote', 'get-url', 'origin'):
                return policy.REMOTE.encode()
            if args == ('rev-parse', 'HEAD'):
                return policy.GITLINK.encode()
            if args == ('rev-parse', policy.CANDIDATE + '^'):
                return policy.BASE.encode()
            return b''

        with patch.object(policy, 'git', side_effect=git) as command:
            with patch.object(policy, 'patch_id', side_effect=[policy.PATCH_ID, 'different']):
                with self.assertRaisesRegex(ValueError, 'approved patch'):
                    policy.checkout()
                self.assertFalse(any(call.args[0] == 'checkout' for call in command.call_args_list))

    def test_candidate_workflow_scans_before_upload_and_binds_source(self):
        workflow = yaml.safe_load((ROOT / '.github/workflows/crm-candidate.yml').read_text())
        self.assertEqual(set(workflow.get('on', workflow.get(True))), {'workflow_dispatch'})
        steps = workflow['jobs']['candidate']['steps']
        scan = next(step for step in steps if step.get('name') == 'Scan CRM image')
        upload = next(step for step in steps if step.get('uses', '').startswith('actions/upload-artifact@'))
        build = next(step for step in steps if step.get('name') == 'Build immutable CRM image')
        self.assertLess(steps.index(build), steps.index(scan))
        self.assertLess(steps.index(scan), steps.index(upload))
        self.assertEqual(scan['with']['exit-code'], '1')
        self.assertEqual(scan['with']['severity'], 'CRITICAL,HIGH')
        self.assertIs(scan['with']['ignore-unfixed'], False)
        self.assertIn('steps.build.outputs.digest', scan['with']['image-ref'])
        self.assertNotIn('continue-on-error', scan)
        self.assertEqual(build['with']['provenance'], 'mode=max')
        self.assertIs(build['with']['sbom'], True)
        self.assertIn('steps.source.outputs.revision', build['with']['labels'])
        for step in steps:
            if 'run' in step:
                result = subprocess.run(['bash', '-n'], input=step['run'], text=True, capture_output=True)
                self.assertEqual(result.returncode, 0, result.stderr)


if __name__ == '__main__':
    unittest.main()
