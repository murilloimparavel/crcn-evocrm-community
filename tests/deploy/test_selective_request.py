import importlib.util
from pathlib import Path
import unittest

path = Path(__file__).resolve().parents[2] / 'scripts/deploy/selective-request.py'
spec = importlib.util.spec_from_file_location('selective_request', path)
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)


class ManifestTest(unittest.TestCase):
    def setUp(self):
        item = {'source_sha': 'a' * 40, 'digest': 'sha256:' + 'b' * 64}
        self.request = {'schema_version': 2, 'release_sha': 'e' * 40,
                        'crm': dict(item), 'frontend': dict(item)}

    def test_accepts_complete_manifest(self):
        self.assertEqual(module.validate(self.request), self.request)

    def test_immutable_references_use_fixed_repositories(self):
        refs = module.immutable_references(self.request)
        self.assertEqual(refs['crm'], module.REPOSITORIES['crm'] + '@' + self.request['crm']['digest'])
        self.assertEqual(refs['frontend'], module.REPOSITORIES['frontend'] + '@' + self.request['frontend']['digest'])

    def test_duplicate_keys_are_rejected_at_any_depth(self):
        for raw in ('{"schema_version":2,"schema_version":2}',
                    '{"crm":{"digest":"a","digest":"b"}}'):
            with self.subTest(raw=raw), self.assertRaises(ValueError):
                module.parse(raw)

    def test_input_limit_counts_utf8_bytes(self):
        with self.assertRaises(ValueError):
            module.parse('"' + 'é' * 2048 + '"')

    def test_rejects_commands_and_unexpected_components(self):
        for key in ('command', 'postgres'):
            with self.subTest(key=key), self.assertRaises(ValueError):
                module.validate({**self.request, key: 'anything'})

    def test_rejects_unpinned_images_and_missing_component(self):
        for request in ({**self.request, 'frontend': {'source_sha': 'a' * 40, 'digest': 'latest'}},
                        {'schema_version': 2, 'release_sha': 'e' * 40, 'crm': self.request['crm']}):
            with self.subTest(request=request), self.assertRaises(ValueError):
                module.validate(request)

    def test_staging_changes_only_selected_services(self):
        baseline = {name: 'sha256:' + 'c' * 64 for name in module.SERVICES}
        candidates = {'crm': 'sha256:' + 'd' * 64, 'frontend': 'sha256:' + 'e' * 64}
        result = module.staging_candidate(self.request, baseline, candidates)['images']
        self.assertEqual(result['evocrm_crm'], candidates['crm'])
        self.assertEqual(result['evocrm_crm_sidekiq'], candidates['crm'])
        self.assertEqual(result['evocrm_frontend'], candidates['frontend'])
        for name in module.SERVICES - {'evocrm_crm', 'evocrm_crm_sidekiq', 'evocrm_frontend'}:
            self.assertEqual(result[name], baseline[name])
        self.assertEqual(baseline['evocrm_crm'], 'sha256:' + 'c' * 64)

    def test_rejects_baseline_missing_services(self):
        with self.assertRaises(ValueError):
            module.staging_candidate(self.request, {}, {'crm': 'sha256:' + 'd' * 64,
                                                         'frontend': 'sha256:' + 'e' * 64})

    def test_four_component_candidate_and_production_boundary(self):
        request = dict(self.request, schema_version=3,
                       processor={'source_sha': '1' * 40, 'digest': 'sha256:' + '2' * 64},
                       runtime={'source_sha': '3' * 40, 'digest': 'sha256:' + '4' * 64})
        baseline = {name: 'sha256:' + 'a' * 64 for name in module.SERVICES}
        ids = {name: 'sha256:' + str(i + 1) * 64 for i, name in enumerate(('crm', 'frontend', 'processor', 'runtime'))}
        images = module.staging_candidate(request, baseline, ids)['images']
        self.assertEqual(images['evocrm_processor'], ids['processor'])
        self.assertEqual(images['evocrm_bot_runtime'], ids['runtime'])
        self.assertEqual(images['evocrm_crm_sidekiq'], ids['crm'])
        self.assertEqual(images['evocrm_core'], baseline['evocrm_core'])
        with self.assertRaises(ValueError):
            module.staging_candidate(request, baseline, {k: v for k, v in ids.items() if k != 'runtime'})
        import yaml
        services = {name: {'image': image} for name, image in baseline.items()}
        candidate = yaml.safe_load(module.selective_compose(yaml.safe_dump({'services': services}), request))
        changed = {name for name in services if candidate['services'][name] != services[name]}
        self.assertEqual(changed, {'evocrm_crm', 'evocrm_crm_sidekiq', 'evocrm_frontend',
                                   'evocrm_processor', 'evocrm_bot_runtime'})
        with self.assertRaisesRegex(ValueError, 'Missing target service'):
            module.selective_compose('services: {}', request)

    def test_selective_compose_changes_exactly_three_images(self):
        import yaml
        services = {name: {'image': 'example/' + name + ':latest', 'restart': 'always'}
                    for name in module.SERVICES}
        raw = yaml.safe_dump({'services': services}, sort_keys=False)
        candidate = yaml.safe_load(module.selective_compose(raw, self.request))['services']
        changed = {name for name in services if candidate[name] != services[name]}
        self.assertEqual(changed, {'evocrm_crm', 'evocrm_crm_sidekiq', 'evocrm_frontend'})
        self.assertEqual(candidate['evocrm_crm']['image'], module.REPOSITORIES['crm'] + '@' + self.request['crm']['digest'])

    def test_crm_only_manifest_preserves_other_staging_images(self):
        request = {'schema_version': 4, 'release_sha': self.request['release_sha'], 'crm': self.request['crm']}
        self.assertEqual(module.validate(request), request)
        self.assertEqual(module.immutable_references(request), {
            'crm': module.REPOSITORIES['crm'] + '@' + request['crm']['digest']})
        baseline = {name: 'sha256:' + 'c' * 64 for name in module.SERVICES}
        ids = {'crm': 'sha256:' + 'd' * 64}
        images = module.staging_candidate(request, baseline, ids)['images']
        self.assertEqual(set(images), set(baseline))
        for name in baseline:
            self.assertEqual(images[name], ids['crm'] if name in module.CRM_TARGETS else baseline[name])
        with self.assertRaises(ValueError):
            module.staging_candidate(request, baseline, {**ids, 'frontend': ids['crm']})
        with self.assertRaises(ValueError):
            module.staging_candidate(request, baseline, {'crm': 'latest'})

    def test_crm_only_manifest_rejects_extra_components_and_unpinned_values(self):
        request = {'schema_version': 4, 'release_sha': self.request['release_sha'], 'crm': self.request['crm']}
        for invalid in ({**request, 'frontend': self.request['frontend']},
                        {**request, 'release_sha': 'main'},
                        {**request, 'crm': {**request['crm'], 'digest': 'latest'}},
                        {**request, 'crm': {**request['crm'], 'source_sha': 'main'}},
                        {**request, 'crm': {**request['crm'], 'repository': 'other'}},
                        {'schema_version': 4, 'release_sha': request['release_sha']}):
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                module.validate(invalid)

    def test_crm_only_compose_changes_only_fixed_targets(self):
        import yaml
        request = {'schema_version': 4, 'release_sha': self.request['release_sha'], 'crm': self.request['crm']}
        services = {name: {'image': 'example/' + name + ':latest', 'restart': 'always'}
                    for name in module.SERVICES}
        raw = yaml.safe_dump({'services': services}, sort_keys=False)
        candidate = yaml.safe_load(module.crm_selective_compose(raw, request))['services']
        for name, original in services.items():
            expected = ({**original, 'image': module.immutable_references(request)['crm']}
                        if name in module.CRM_TARGETS else original)
            self.assertEqual(candidate[name], expected)
        with self.assertRaises(ValueError):
            module.selective_compose(raw, request)
        with self.assertRaises(ValueError):
            module.crm_selective_compose(raw, self.request)
        del services['evocrm_crm_sidekiq']
        with self.assertRaises(ValueError):
            module.crm_selective_compose(yaml.safe_dump({'services': services}), request)

    def test_evidence_gate_requires_matching_fresh_backup_and_staging(self):
        import datetime as dt
        import hashlib
        import json
        now = dt.datetime.now(dt.timezone.utc)
        backup = {'release_sha': self.request['crm']['source_sha'], 'roundtrip_verified': True,
                  'database_restore_verified': True, 'offsite_verified': True,
                  'verified_at': now.isoformat()}
        manifest_sha = hashlib.sha256(json.dumps(self.request, sort_keys=True, separators=(',', ':')).encode()).hexdigest()
        staging = {'release_manifest_sha256': manifest_sha, 'qa_passed': True,
                   'contract_qa_passed': True, 'rollback_rehearsed': True, 'stopped': True}
        self.assertTrue(module.verify_evidence(self.request, backup, staging, True, now))
        staging['release_manifest_sha256'] = 'f' * 64
        with self.assertRaises(ValueError):
            module.verify_evidence(self.request, backup, staging, True, now)

    def test_evidence_gate_rejects_same_vps_backup_without_offsite_proof(self):
        import datetime as dt
        now = dt.datetime.now(dt.timezone.utc)
        backup = {'release_sha': self.request['crm']['source_sha'], 'roundtrip_verified': True,
                  'database_restore_verified': True, 'offsite_verified': False,
                  'verified_at': now.isoformat()}
        with self.assertRaises(ValueError):
            module.verify_evidence(self.request, backup, {}, True, now)
