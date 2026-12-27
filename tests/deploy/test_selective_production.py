import hashlib
import datetime as dt
import importlib.util
import json
from pathlib import Path
import tempfile
import time
import unittest
from unittest.mock import patch
import yaml

path = Path(__file__).resolve().parents[2] / 'scripts/deploy/selective-production.py'
spec = importlib.util.spec_from_file_location('selective_production', path)
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)


class SelectiveProductionGates(unittest.TestCase):
    def setUp(self):
        self.request = {'schema_version': 2, 'release_sha': 'a' * 40,
                        'crm': {'source_sha': 'b' * 40, 'digest': 'sha256:' + 'c' * 64},
                        'frontend': {'source_sha': 'd' * 40, 'digest': 'sha256:' + 'e' * 64}}
        images = {name: 'sha256:' + 'f' * 64 for name in module.selective.SERVICES}
        images['evocrm_crm'] = images['evocrm_crm_sidekiq'] = 'sha256:' + '1' * 64
        images['evocrm_frontend'] = 'sha256:' + '2' * 64
        self.candidate = {'images': images,
                          'release_manifest_sha256': module.canonical_hash(self.request)}
        self.temp = tempfile.TemporaryDirectory()
        self.candidate_path = Path(self.temp.name) / 'candidate.json'
        self.candidate_path.write_text(json.dumps(self.candidate))
        self.addCleanup(self.temp.cleanup)
        self.receipt = {'release_manifest_sha256': module.canonical_hash(self.request),
                        'candidate_manifest_sha256': hashlib.sha256(self.candidate_path.read_bytes()).hexdigest(),
                        'qa_passed': True, 'contract_qa_passed': True,
                        'rollback_rehearsed': True, 'stopped': True,
                        'runtime_probe': 'skipped-selective-targets-exclude-bot-runtime',
                        'started_at': time.time() - 100, 'finished_at': time.time()}

    def test_staging_receipt_requires_current_candidate_and_exact_image_ids(self):
        refs = module.selective.immutable_references(self.request)
        def inspect(reference):
            return self.candidate['images']['evocrm_crm' if reference == refs['crm'] else 'evocrm_frontend']
        def metadata(reference):
            component = 'crm' if reference == refs['crm'] else 'frontend'
            return {'org.opencontainers.image.source': module.selective.SOURCE_REPOSITORIES[component],
                    'org.opencontainers.image.revision': self.request[component]['source_sha'],
                    'io.crcn.component.revision': self.request[component]['source_sha']}
        self.assertEqual(module.verify_staging(self.request, self.receipt, self.candidate,
                                               self.candidate_path, inspect_image=inspect,
                                               inspect_metadata=metadata),
                         self.receipt['release_manifest_sha256'])
        self.receipt['contract_qa_passed'] = False
        with self.assertRaisesRegex(ValueError, 'incomplete'):
            module.verify_staging(self.request, self.receipt, self.candidate,
                                  self.candidate_path, inspect_image=inspect, inspect_metadata=metadata)

    def four_component_request(self):
        return dict(self.request, schema_version=3,
                    processor={'source_sha': '1' * 40, 'digest': 'sha256:' + '2' * 64},
                    runtime={'source_sha': '3' * 40, 'digest': 'sha256:' + '4' * 64})

    def test_v3_requires_runtime_probe_and_exact_processor_and_runtime_images(self):
        request = self.four_component_request()
        refs = module.selective.immutable_references(request)
        ids = {name: 'sha256:' + str(i) * 64 for i, name in enumerate(refs, 1)}
        candidate = module.selective.staging_candidate(request, self.candidate['images'], ids)
        self.candidate_path.write_text(json.dumps(candidate))
        receipt = dict(self.receipt, release_manifest_sha256=module.canonical_hash(request),
                       candidate_manifest_sha256=hashlib.sha256(self.candidate_path.read_bytes()).hexdigest())
        by_ref = {ref: name for name, ref in refs.items()}
        def labels(ref):
            name = by_ref[ref]
            return {'org.opencontainers.image.source': module.selective.SOURCE_REPOSITORIES[name],
                    'org.opencontainers.image.revision': request[name]['source_sha'],
                    'io.crcn.component.revision': request[name]['source_sha']}
        def verify():
            return module.verify_staging(request, receipt, candidate, self.candidate_path,
                                         lambda ref: ids[by_ref[ref]], labels)
        with self.assertRaisesRegex(ValueError, 'runtime-probe'):
            verify()
        receipt['runtime_probe'] = 'passed'
        self.assertEqual(verify(), module.canonical_hash(request))
        for name in ('processor', 'runtime'):
            with patch.dict(ids, {name: 'sha256:' + '9' * 64}), self.assertRaisesRegex(ValueError, 'identity'):
                verify()

    def test_v3_requires_independent_activation(self):
        with patch.object(module, 'require_current_main') as require_main:
            with self.assertRaisesRegex(ValueError, 'Four-component'):
                module.execute(self.four_component_request(), dict(enabled=True, baseline_approved=True,
                                                                   selective_enabled=True))
        require_main.assert_not_called()

    def test_backup_gate_requires_fresh_restore_and_offsite(self):
        recovered = Path(self.temp.name) / 'recovered.dump'
        recovered.write_bytes(b'synthetic backup fixture')
        backup = {'release_sha': self.request['crm']['source_sha'],
                  'roundtrip_verified': True, 'database_restore_verified': True,
                  'offsite_verified': True,
                  'verified_at': dt.datetime.now(dt.timezone.utc).isoformat(),
                  'recovered_path': str(recovered)}
        module.verify_backup(self.request, backup)
        with self.assertRaisesRegex(ValueError, 'different release'):
            module.verify_backup(self.four_component_request(), backup)
        module.verify_backup(self.four_component_request(), dict(backup, release_sha=self.request['release_sha']))
        backup['offsite_verified'] = False
        with self.assertRaisesRegex(ValueError, 'incomplete'):
            module.verify_backup(self.request, backup)

    def test_production_disabled_fails_before_main_or_coolify_access(self):
        with patch.object(module, 'require_current_main') as require_main:
            with self.assertRaisesRegex(ValueError, 'not approved'):
                module.execute(self.request, {'enabled': False, 'baseline_approved': False,
                                              'selective_enabled': False})
        require_main.assert_not_called()

    def test_compose_drift_stops_before_inspecting_or_mutating_containers(self):
        refs = module.selective.target_images(self.four_component_request())
        services = {name: {'image': ref} for name, ref in refs.items()}
        for name in ('evocrm_crm', 'evocrm_crm_sidekiq'):
            services[name]['image'] = 'ghcr.io/murilloimparavel/evo-ai-crm-community@sha256:' + '2' * 64
        with self.assertRaisesRegex(ValueError, 'Compose differs'):
            module.verify_current_release({'services': services}, {'phase': 'healthy', 'images': refs},
                                          {}, lambda _: self.fail('unexpected inspection'))

    def test_successful_receipt_records_the_complete_baseline(self):
        path = Path(self.temp.name) / 'state.json'
        refs = module.selective.target_images(self.four_component_request())
        module.write_state(path, self.request['release_sha'], 'healthy', refs)
        state = json.loads(path.read_text())
        self.assertEqual(module.monitor.approved_images(state, {}), refs)
        self.assertEqual(path.stat().st_mode & 0o777, 0o600)

    def test_baseline_requires_exact_rollback_image_and_healthcheck_for_targets(self):
        document = {'services': {name: {'image': 'ghcr.io/murilloimparavel/app@sha256:' + 'a' * 64,
                                         'healthcheck': {'test': ['CMD', 'true']}}
                                 for name in module.adapter.REQUIRED}}
        document['services'].update({name: {'image': 'postgres:16'} for name in ('postgres', 'redis')})
        module.verify_baseline(document)
        del document['services']['evocrm_frontend']['healthcheck']
        with self.assertRaisesRegex(ValueError, 'immutable image and healthcheck'):
            module.verify_baseline(document)


if __name__ == '__main__':
    unittest.main()
