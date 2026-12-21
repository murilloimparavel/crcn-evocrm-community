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

    def test_baseline_requires_exact_rollback_image_and_healthcheck_for_targets(self):
        document = {'services': {name: {'image': 'ghcr.io/murilloimparavel/app@sha256:' + 'a' * 64,
                                         'healthcheck': {'test': ['CMD', 'true']}}
                                 for name in module.adapter.REQUIRED}}
        document['services'].update({name: {'image': 'postgres:16'} for name in ('postgres', 'redis')})
        module.verify_baseline(document)
        del document['services']['evocrm_frontend']['healthcheck']
        with self.assertRaisesRegex(ValueError, 'immutable image and healthcheck'):
            module.verify_baseline(document)

    def crm_only_evidence(self):
        request = {key: self.request[key] for key in ('release_sha', 'crm')}
        request['schema_version'] = 4
        baseline = {name: 'sha256:' + 'a' * 64 for name in module.selective.SERVICES}
        images = dict(baseline)
        for name in module.CRM_TARGETS:
            images[name] = 'sha256:' + 'b' * 64
        infra = {name: 'sha256:' + 'c' * 64 for name in module.INFRASTRUCTURE}
        candidate = {'images': images, 'baseline_images': baseline, 'infrastructure_images': infra,
                     'release_manifest_sha256': module.canonical_hash(request)}
        self.candidate_path.write_text(json.dumps(candidate, sort_keys=True))
        receipt = dict(self.receipt, release_manifest_sha256=module.canonical_hash(request),
                       candidate_manifest_sha256=hashlib.sha256(self.candidate_path.read_bytes()).hexdigest(),
                       runtime_probe='passed', baseline_images=baseline, candidate_images=images,
                       infrastructure_images=infra)
        return request, candidate, receipt

    def test_crm_only_staging_requires_attested_baseline_and_runtime(self):
        request, candidate, receipt = self.crm_only_evidence()
        reference = module.selective.immutable_references(request)['crm']
        inspect = lambda ref: 'sha256:' + 'b' * 64
        metadata = lambda ref: {
            'org.opencontainers.image.source': module.selective.SOURCE_REPOSITORIES['crm'],
            'org.opencontainers.image.revision': request['crm']['source_sha'],
            'io.crcn.component.revision': request['crm']['source_sha']}
        def verify():
            return module.verify_staging(request, receipt, candidate, self.candidate_path, inspect, metadata)
        self.assertEqual(verify(), module.canonical_hash(request))
        self.assertEqual(reference, module.selective.REPOSITORIES['crm'] + '@' + request['crm']['digest'])
        for key in ('baseline_images', 'candidate_images', 'infrastructure_images', 'runtime_probe',
                    'contract_qa_passed', 'rollback_rehearsed', 'stopped'):
            with self.subTest(key=key):
                value = receipt.pop(key)
                with self.assertRaises(ValueError):
                    verify()
                receipt[key] = value
        with self.assertRaisesRegex(ValueError, 'provenance'):
            module.verify_staging(request, receipt, candidate, self.candidate_path, inspect, lambda ref: {})

    def test_crm_only_requires_matching_immutable_compose_and_running_images(self):
        _, candidate, _ = self.crm_only_evidence()
        expected = {**candidate['baseline_images'], **candidate['infrastructure_images']}
        document = {'services': {name: {'image': 'example/' + name + '@' + image}
                                 for name, image in expected.items()}}
        names = (module.selective.SERVICES - module.CRM_TARGETS) | module.INFRASTRUCTURE
        running = {name: (expected[name], 'd' * 64, 'timestamp') for name in names}
        inspect = lambda ref: ref.split('@')[1]
        verify = lambda: module.verify_unchanged_images(document, candidate, inspect, lambda: running)
        snapshot = verify().copy()
        name = 'evocrm_frontend'
        running[name] = ('sha256:' + 'e' * 64, 'd' * 64, 'timestamp')
        with self.assertRaisesRegex(ValueError, 'identity differ'):
            verify()
        running[name] = (expected[name], 'e' * 64, 'timestamp')
        self.assertNotEqual(verify(), snapshot)
        del running['redis']
        with self.assertRaisesRegex(ValueError, 'Exact running'):
            verify()
        running['redis'] = (expected['redis'], 'd' * 64, 'timestamp')
        document['services']['redis']['image'] = 'redis:latest'
        verify_local = lambda: module.verify_unchanged_images(
            document, candidate, lambda ref: expected['redis'] if ref == 'redis:latest' else inspect(ref),
            lambda: running)
        verify_local()
        with self.assertRaisesRegex(ValueError, 'identity differ'):
            module.verify_unchanged_images(document, candidate, lambda ref: 'sha256:' + 'e' * 64,
                                          lambda: running)
        document['services']['redis']['image'] = '${REDIS_IMAGE}'
        with self.assertRaisesRegex(ValueError, 'Immutable production'):
            verify()

    def test_crm_only_compose_changes_only_crm_pair(self):
        request, _, _ = self.crm_only_evidence()
        services = {name: {'image': 'example/' + name + ':old'} for name in module.selective.SERVICES}
        raw = yaml.safe_dump({'services': services})
        result = yaml.safe_load(module.selective.crm_selective_compose(raw, request))['services']
        for name in services:
            expected = dict(services[name])
            if name in module.CRM_TARGETS:
                expected['image'] = module.selective.immutable_references(request)['crm']
            self.assertEqual(result[name], expected)

    def test_rollback_requires_staged_and_running_crm_baseline(self):
        _, candidate, _ = self.crm_only_evidence()
        expected = candidate['baseline_images']['evocrm_crm']
        document = {'services': {name: {'image': 'example/app@' + expected} for name in module.CRM_TARGETS}}
        running = {name: (expected, 'd' * 64, 'timestamp') for name in module.CRM_TARGETS}
        inspect_running = lambda include_targets: running
        inspect_image = lambda ref: ref.split('@')[1]
        verify = lambda: module.verify_rollback_images(document, candidate, inspect_image, inspect_running)
        self.assertEqual(set(verify()), module.CRM_TARGETS)
        running['evocrm_crm_sidekiq'] = ('sha256:' + 'e' * 64, 'd' * 64, 'timestamp')
        with self.assertRaisesRegex(ValueError, 'rollback image identity differ'):
            verify()
        running['evocrm_crm_sidekiq'] = (expected, 'd' * 64, 'timestamp')
        candidate['baseline_images']['evocrm_crm'] = 'sha256:' + 'f' * 64
        with self.assertRaisesRegex(ValueError, 'rollback image identity differ'):
            verify()

    def test_crm_candidate_and_base_match_reviewed_policy(self):
        import runpy
        policy = runpy.run_path(str(path.parents[2] / '.github/scripts/crm-candidate-policy.py'))
        self.assertEqual(module.CRM_CANDIDATE_SHA, policy['CANDIDATE'])
        self.assertEqual(module.CRM_BASE_SHA, policy['BASE'])
        request = {'crm': {'source_sha': module.CRM_CANDIDATE_SHA}}
        config = {'selective_crm_base_sha': module.CRM_BASE_SHA}
        module.verify_crm_candidate_policy(request, config)
        for candidate, base in (('a' * 40, module.CRM_BASE_SHA),
                                (module.CRM_CANDIDATE_SHA, 'b' * 40),
                                (module.CRM_CANDIDATE_SHA, None)):
            with self.subTest(candidate=candidate, base=base), self.assertRaisesRegex(ValueError, 'reviewed candidate policy'):
                module.verify_crm_candidate_policy({'crm': {'source_sha': candidate}},
                                                   {'selective_crm_base_sha': base})

    def test_crm_base_revision_requires_approved_provenance_for_both_targets(self):
        approved = 'a' * 40
        document = {'services': {name: {'image': name} for name in module.CRM_TARGETS}}
        labels = {'org.opencontainers.image.source': module.selective.SOURCE_REPOSITORIES['crm'],
                  'org.opencontainers.image.revision': approved, 'io.crcn.component.revision': approved}
        module.verify_crm_base_revision(document, approved, lambda ref: labels)
        for invalid in (None, '82a68ff', 'main'):
            with self.subTest(approved=invalid), self.assertRaisesRegex(ValueError, 'full CRM base'):
                module.verify_crm_base_revision(document, invalid, lambda ref: labels)
        def mismatch(ref):
            return dict(labels, **{'io.crcn.component.revision': 'b' * 40}) if ref == 'evocrm_crm_sidekiq' else labels
        with self.assertRaisesRegex(ValueError, 'provenance differs'):
            module.verify_crm_base_revision(document, approved, mismatch)

    def test_drained_targets_require_same_container_and_start_time(self):
        _, candidate, _ = self.crm_only_evidence()
        expected = candidate['baseline_images']['evocrm_crm']
        document = {'services': {name: {'image': 'example/app@' + expected} for name in module.CRM_TARGETS}}
        running = {name: (expected, 'd' * 64, 'original-start') for name in module.CRM_TARGETS}
        inspect_image = lambda ref: ref.split('@')[1]
        inspect_running = lambda include_targets: running
        snapshot = module.verify_rollback_images(document, candidate, inspect_image, inspect_running)
        verify = lambda: module.verify_drained_targets(document, candidate, snapshot, inspect_image, inspect_running)
        verify()
        running['evocrm_crm_sidekiq'] = (expected, 'd' * 64, 'restarted')
        with self.assertRaises(module.adapter.ReconciliationRequired):
            verify()
        running['evocrm_crm_sidekiq'] = (expected, 'e' * 64, 'original-start')
        with self.assertRaises(module.adapter.ReconciliationRequired):
            verify()
        del running['evocrm_crm_sidekiq']
        with self.assertRaises(module.adapter.ReconciliationRequired):
            verify()

    def test_drain_and_quiet_check_failures_require_reconciliation(self):
        for hook in ('selective_drain_command', 'selective_crm_quiet_check_command'):
            with self.subTest(hook=hook), patch.object(module, 'run_hook', side_effect=TimeoutError) as command:
                with self.assertRaises(module.adapter.ReconciliationRequired):
                    module.run_crm_drain_hook({}, hook, None)
                command.assert_called_once_with({}, hook, None)
        with patch.object(module, 'run_hook') as command:
            module.run_crm_drain_hook({}, 'selective_crm_quiet_check_command', None)
            command.assert_called_once_with({}, 'selective_crm_quiet_check_command', None)

    def test_preflight_failure_is_retryable_before_drain(self):
        root = Path(self.temp.name)
        token = root / 'token'
        token.write_text('synthetic')
        token.chmod(0o600)
        services = {name: {'image': 'ghcr.io/murilloimparavel/app@sha256:' + 'a' * 64,
                           'healthcheck': {'test': ['CMD', 'true']}}
                    for name in module.adapter.REQUIRED | module.selective.SERVICES}
        services.update({name: {'image': 'example/' + name} for name in module.INFRASTRUCTURE})
        raw = yaml.safe_dump({'services': services})
        original_stat = Path.stat
        def private_stat(path, *args, **kwargs):
            result = original_stat(path, *args, **kwargs)
            if path == token:
                from types import SimpleNamespace
                return SimpleNamespace(st_uid=0, st_mode=result.st_mode)
            return result
        config = {'enabled': True, 'baseline_approved': True, 'selective_enabled': True,
                  'coolify_token_file': str(token), 'coolify_url': 'https://example.invalid'}
        with patch.object(module, 'ROOT', root), patch.object(module, 'STAGING', root), \
             patch.object(module, 'require_current_main'), patch.object(module, 'verify_backup'), \
             patch.object(module, 'verify_staging'), patch.object(module, 'read_private_json', return_value={}), \
             patch.object(module.adapter, 'Coolify') as coolify, patch.object(Path, 'stat', private_stat), \
             patch.object(module, 'run_hook', side_effect=ValueError('preflight failed')) as hook:
            coolify.return_value.current.return_value = raw
            with self.assertRaisesRegex(ValueError, 'preflight failed'):
                module.execute(self.request, config)
            self.assertEqual(hook.call_count, 1)
        state = json.loads((root / 'selective-deployment-state.json').read_text())
        self.assertEqual(state['phase'], 'failed-preflight')

    def test_healthy_is_recorded_only_after_resume(self):
        original_stat = Path.stat
        for outcome, expected_phase in (('success', 'healthy'), ('failure', 'reconciliation-required'),
                                        ('crash', 'resuming'), ('rollback', 'rolled-back'),
                                        ('unverified', 'reconciliation-required')):
            with self.subTest(outcome=outcome):
                root = Path(self.temp.name) / outcome
                root.mkdir()
                token = root / 'token'
                token.write_text('synthetic')
                token.chmod(0o600)
                state_path = root / 'selective-deployment-state.json'
                def private_stat(path, *args, **kwargs):
                    result = original_stat(path, *args, **kwargs)
                    if path == token:
                        from types import SimpleNamespace
                        return SimpleNamespace(st_uid=0, st_mode=result.st_mode)
                    return result
                def hook(config, name, log, *args):
                    if name == 'selective_resume_command':
                        self.assertEqual(json.loads(state_path.read_text())['phase'], 'resuming')
                        if outcome == 'failure':
                            raise ValueError('resume failed')
                        if outcome == 'crash':
                            raise KeyboardInterrupt()
                def promote(*args, **kwargs):
                    if outcome in ('rollback', 'unverified'):
                        if outcome == 'unverified':
                            coolify.return_value.current.return_value = raw + '\n# drift'
                        raise module.adapter.DeploymentError('promotion failed')
                config = {'enabled': True, 'baseline_approved': True, 'selective_enabled': True,
                          'coolify_token_file': str(token), 'coolify_url': 'https://example.invalid'}
                raw = yaml.safe_dump({'services': {name: {'image': 'example/app'}
                                                  for name in module.selective.SERVICES}})
                with patch.object(module, 'ROOT', root), patch.object(module, 'STAGING', root), \
                     patch.object(module, 'require_current_main'), patch.object(module, 'verify_backup'), \
                     patch.object(module, 'verify_staging'), patch.object(module, 'verify_baseline'), \
                     patch.object(module, 'read_private_json', return_value={}), \
                     patch.object(module.adapter, 'Coolify') as coolify, \
                     patch.object(module.adapter, '_promote', side_effect=promote), \
                     patch.object(module.adapter, 'DockerHealth'), \
                     patch.object(Path, 'stat', private_stat), patch.object(module, 'run_hook', side_effect=hook):
                    coolify.return_value.current.return_value = raw
                    if outcome == 'success':
                        module.execute(self.request, config)
                    else:
                        error = (ValueError if outcome == 'failure' else KeyboardInterrupt if outcome == 'crash'
                                 else module.adapter.DeploymentError)
                        with self.assertRaises(error):
                            module.execute(self.request, config)
                self.assertEqual(json.loads(state_path.read_text())['phase'], expected_phase)

    def test_running_images_rejects_replicas_and_stopped_containers(self):
        name = 'evocrm_frontend'
        container = {'Id': 'd' * 64, 'Image': 'sha256:' + 'a' * 64,
                     'Config': {'Labels': {'com.docker.compose.project': module.SERVICE_RESOURCE,
                                            'com.docker.compose.service': name,
                                            'com.docker.compose.oneoff': 'False',
                                            'com.docker.compose.container-number': '1'}},
                     'State': {'Running': True, 'StartedAt': 'timestamp'}}
        for containers in ([container, container], [dict(container, State={'Running': False})]):
            with self.subTest(containers=containers), patch.object(
                    module.subprocess, 'check_output', side_effect=['abc', json.dumps(containers)]):
                with self.assertRaisesRegex(ValueError, 'Ambiguous or stopped'):
                    module.running_images()


if __name__ == '__main__':
    unittest.main()
