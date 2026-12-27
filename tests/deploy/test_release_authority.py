"""The host and GitHub must agree on one production promotion authority."""
import importlib.util
from pathlib import Path
import subprocess
import unittest

import yaml

ROOT = Path(__file__).resolve().parents[2]
DEPLOY = ROOT / 'scripts/deploy'
spec = importlib.util.spec_from_file_location('monitor', DEPLOY / 'selective-status.py')
monitor = importlib.util.module_from_spec(spec)
spec.loader.exec_module(monitor)


class ReleaseAuthorityTest(unittest.TestCase):
    def setUp(self):
        self.images = {name: 'ghcr.io/murilloimparavel/app@sha256:' + 'a' * 64
                       for name in monitor.SERVICES}

    def inspect(self, name):
        service = name.removesuffix('-' + monitor.RESOURCE)
        return {'Image': 'sha256:' + 'b' * 64, 'Config': {'Image': self.images[service]},
                'State': {'Running': True, 'Health': {'Status': 'healthy'}}}

    def test_only_selective_production_can_promote(self):
        workflows = ROOT / '.github/workflows'
        promoters = []
        for file in workflows.glob('*.y*ml'):
            text = file.read_text()
            self.assertNotIn('crm-repull', text)
            self.assertNotIn('COOLIFY_API_TOKEN', text)
            if 'selective-promote' in text:
                promoters.append(file.name)
                document = yaml.safe_load(text)
                self.assertEqual(set(document.get('on', document.get(True))), {'workflow_dispatch'})
                self.assertEqual(document['jobs']['promote']['environment'], 'production')
                self.assertEqual(document['concurrency']['group'], 'evocrm-main-release')
        self.assertEqual(promoters, ['selective-production.yml'])

    def test_legacy_entrypoints_reject_unstaged_promotion(self):
        for name in ('production-dispatch.py', 'ssh-dispatch.py'):
            source = (DEPLOY / name).read_text()
            self.assertNotIn('crm-repull', source)
            self.assertNotIn('bin/release-executor.py', source)
            self.assertIn('selective-promote', source)
        for command in ('', 'crm-repull', 'selective-promote extra'):
            result = subprocess.run(['/bin/sh', str(DEPLOY / 'ssh-entrypoint.sh')],
                                    env={'SSH_ORIGINAL_COMMAND': command}, capture_output=True)
            self.assertEqual(result.returncode, 1)
            self.assertIn(b'Unsupported executor operation', result.stderr)

    def test_healthy_containers_can_still_be_drifted(self):
        approved = dict(self.images)
        self.assertTrue(monitor.verify_live(approved, self.inspect)['healthy'])
        self.images['evocrm_processor'] = 'ghcr.io/murilloimparavel/other@sha256:' + 'c' * 64
        with self.assertRaisesRegex(ValueError, 'Unexpected running image'):
            monitor.verify_live(approved, self.inspect)

    def test_bootstrap_needs_review_and_cannot_override_a_receipt(self):
        state = {'phase': 'healthy'}
        with self.assertRaises(ValueError):
            monitor.approved_images(state, {})
        config = {'approved_initial_images': self.images}
        self.assertEqual(monitor.approved_images(state, config), self.images)
        for override in ({}, dict(self.images, evocrm_crm='latest'),
                         dict(self.images, evocrm_crm_sidekiq=self.images['evocrm_crm'].replace('app@', 'other@'))):
            with self.assertRaises(ValueError):
                monitor.approved_images(dict(state, images=override), config)
        with self.assertRaises(ValueError):
            monitor.approved_images({'phase': 'reconciliation-required'}, config)

    def test_missing_healthcheck_cannot_pass(self):
        def inspect(name):
            entry = self.inspect(name)
            entry['State'].pop('Health')
            return entry
        with self.assertRaisesRegex(ValueError, 'Unhealthy'):
            monitor.verify_live(self.images, inspect)
