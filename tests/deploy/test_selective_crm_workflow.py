"""Contracts for the manually approved CRM-only promotion workflow."""
import os
from pathlib import Path
import subprocess
import tempfile
import unittest

import yaml

ROOT = Path(__file__).resolve().parents[2]
WORKFLOW = ROOT / '.github/workflows/selective-crm-production.yml'


class CRMWorkflowContract(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.text = WORKFLOW.read_text()
        cls.workflow = yaml.safe_load(cls.text)

    def test_manual_only_and_separate_environments(self):
        events = self.workflow.get('on', self.workflow.get(True))
        self.assertEqual(set(events), {'workflow_dispatch'})
        self.assertEqual(set(events['workflow_dispatch']['inputs']),
                         {'staging_run_id', 'confirm_production'})
        self.assertEqual(self.workflow['permissions'], {'contents': 'read', 'actions': 'read'})
        self.assertEqual(self.workflow['concurrency']['group'], 'evocrm-main-release')
        self.assertIs(self.workflow['concurrency']['cancel-in-progress'], False)
        jobs = self.workflow['jobs']
        self.assertEqual(jobs['stage']['environment'], 'staging')
        self.assertEqual(jobs['promote']['environment'], 'production')
        self.assertEqual(set(jobs['promote']['needs']), {'preflight', 'stage'})
        # Allow sequential health checks and rollback to finish on the host.
        self.assertGreaterEqual(jobs['promote']['timeout-minutes'], 180)
        self.assertLessEqual(jobs['promote']['timeout-minutes'], 360)

    def test_candidate_is_bound_to_successful_run_main_and_reviewed_policy(self):
        steps = self.workflow['jobs']['preflight']['steps']
        gate, checkout, download, manifest = steps
        for expected in ('refs/heads/main', '"$CONFIRM" == deploy', '"$ENABLED" == true',
                         'crm-candidate.yml', '.workflow_id == $workflow',
                         '.head_sha == $sha', '.conclusion == "success"',
                         '.head_repository.full_name == $repo', '.event == "workflow_dispatch"'):
            self.assertIn(expected, gate['run'])
        self.assertEqual(checkout['with']['persist-credentials'], False)
        self.assertIn('--name candidate-crm', download['run'])
        for expected in ('--schema-version 4', 'git ls-tree HEAD evo-ai-crm-community',
                         'verify-manifest manifest.json'):
            self.assertIn(expected, manifest['run'])
        auto = yaml.safe_load((ROOT / '.github/workflows/auto-release.yml').read_text())
        images = auto['jobs']['images']['steps']
        scan = next(step for step in images if step.get('name') == 'Scan staging image')
        self.assertEqual(scan['with']['exit-code'], '1')
        self.assertIn('HIGH', scan['with']['severity'])
        self.assertIn('steps.build.outputs.digest', scan['with']['image-ref'])
        self.assertNotIn('continue-on-error', scan)

    def test_stage_receipt_and_production_are_scoped(self):
        stage, cleanup = self.workflow['jobs']['stage']['steps']
        for expected in ('selective-stage', 'release_manifest_sha256', 'rollback_rehearsed',
                         'contract_qa_passed', "== 'passed'", 'baseline_images',
                         'candidate_images', 'infrastructure_images'):
            self.assertIn(expected, stage['run'])
        self.assertIn('staging-status', cleanup['run'])
        self.assertIn('.state == "idle"', cleanup['run'])
        promote = self.workflow['jobs']['promote']['steps'][0]['run']
        for expected in ('selective-promote', 'evocrm_crm_sidekiq',
                         '.result == "healthy"', 'git/ref/heads/main'):
            self.assertIn(expected, promote)
        for script in (stage['run'], cleanup['run'], promote):
            self.assertIn('StrictHostKeyChecking=yes', script)
            self.assertNotIn('StrictHostKeyChecking=no', script)

    def test_shell_syntax_and_stage_receipt_validation(self):
        for job in self.workflow['jobs'].values():
            for step in job['steps']:
                if 'run' in step:
                    self.assertNotIn(chr(92) * 2 + '\n', step['run'],
                                     'Doubled shell continuation')
                    result = subprocess.run(['bash', '-n'], input=step['run'], text=True,
                                            capture_output=True)
                    self.assertEqual(result.returncode, 0, result.stderr)
        stage = self.workflow['jobs']['stage']['steps'][0]['run']
        embedded = stage.split("<<'PYTHON'\n", 1)[1].split('\nPYTHON', 1)[0]
        import hashlib
        import json
        manifest = {'schema_version': 4, 'release_sha': 'a' * 40,
                    'crm': {'source_sha': 'b' * 40, 'digest': 'sha256:' + 'c' * 64}}
        digest = hashlib.sha256(json.dumps(manifest, sort_keys=True, separators=(',', ':')).encode()).hexdigest()
        receipt = {'release_manifest_sha256': digest, 'qa_passed': True,
                   'contract_qa_passed': True, 'rollback_rehearsed': True,
                   'stopped': True, 'runtime_probe': 'passed', 'baseline_images': {},
                   'candidate_images': {}, 'infrastructure_images': {}}
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'receipt.json'
            env = dict(os.environ, MANIFEST=json.dumps(manifest))
            for changes, expected in (({}, 0), ({'release_manifest_sha256': 'wrong'}, 1),
                                      ({'rollback_rehearsed': False}, 1),
                                      ({'runtime_probe': 'skipped'}, 1)):
                path.write_text(json.dumps(dict(receipt, **changes)))
                result = subprocess.run(['python3', '-c', embedded, str(path)], env=env,
                                        capture_output=True, text=True)
                self.assertEqual(result.returncode, expected, result.stderr)

    def test_preflight_executes_with_verified_run(self):
        gate = self.workflow['jobs']['preflight']['steps'][0]['run']
        sha = 'a' * 40
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            gh = root / 'gh'
            gh.write_text("""#!/bin/bash
case "$2" in
  */actions/workflows/crm-candidate.yml) echo 42 ;;
  */git/ref/heads/main) echo "$WORKFLOW_SHA" ;;
  */actions/runs/123) printf '{"workflow_id":42,"repository":{"full_name":"org/repo"},"head_repository":{"full_name":"org/repo"},"head_branch":"main","head_sha":"%s","status":"completed","conclusion":"%s","event":"workflow_dispatch"}' "$WORKFLOW_SHA" "$RUN_CONCLUSION" ;;
  *) exit 1 ;;
esac
""")
            gh.chmod(0o755)
            output = root / 'output'
            env = dict(os.environ, PATH=directory + os.pathsep + os.environ['PATH'],
                       REQUEST_REF='refs/heads/main', CONFIRM='deploy', ENABLED='true',
                       RUN_ID='123', WORKFLOW_SHA=sha, GITHUB_REPOSITORY='org/repo',
                       GITHUB_OUTPUT=str(output), RUN_CONCLUSION='success')
            result = subprocess.run(['bash', '-c', gate], env=env, capture_output=True, text=True)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(output.read_text().strip(), 'sha=' + sha)
            env['RUN_CONCLUSION'] = 'failure'
            result = subprocess.run(['bash', '-c', gate], env=env, capture_output=True, text=True)
            self.assertNotEqual(result.returncode, 0)


if __name__ == '__main__':
    unittest.main()
