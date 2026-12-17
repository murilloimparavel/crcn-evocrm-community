import hashlib
import importlib.util
import json
import fcntl
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
from concurrent.futures import ThreadPoolExecutor
import unittest
from unittest.mock import patch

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

    def test_success_requires_receipt_for_exact_manifest_and_cycle_owned_cleanup(self):
        calls = []
        def cmd(args, **kwargs):
            calls.append(args)
            if '--candidate' in args:
                fds = kwargs['pass_fds']
                self.assertEqual(len(fds), 2)
                self.assertEqual(int(args[args.index('--cycle-lock-fd') + 1]), fds[1])
                self.assertEqual(os.fstat(fds[1]).st_ino, (self.root / 'cycle.lock').stat().st_ino)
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
        self.assertFalse(any('--stop-only' in call for call in calls))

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

    def test_crm_only_requires_attested_images_and_runtime_probe(self):
        self.request = {'schema_version': 4, 'release_sha': 'e' * 40,
                        'crm': {'source_sha': 'a' * 40, 'digest': 'sha256:' + 'b' * 64}}
        with self.compose.open('a') as stream:
            stream.write('  postgres: {image: ref-postgres}\n  redis: {image: ref-redis}\n')
        baseline = {name: 'sha256:' + format(i + 1, '064x')
                    for i, name in enumerate(sorted(module.selective.SERVICES))}
        infrastructure = {'postgres': 'sha256:' + '1' * 64, 'redis': 'sha256:' + '2' * 64}
        candidate_id = 'sha256:' + 'f' * 64
        production = {name: {'image_id': image, 'container_id': format(i + 1, '064x'), 'reference': 'prod-' + name}
                      for i, (name, image) in enumerate({**baseline, **infrastructure}.items())}

        def inspect(ref):
            return {**baseline, **infrastructure}[ref.removeprefix('ref-')] if ref.startswith('ref-') else candidate_id

        def metadata(ref):
            return {'org.opencontainers.image.source': module.selective.SOURCE_REPOSITORIES['crm'],
                    'org.opencontainers.image.revision': 'a' * 40, 'io.crcn.component.revision': 'a' * 40}

        def command(bad=None):
            def execute(args, **kwargs):
                if '--candidate' in args:
                    self.assertNotIn('--skip-runtime-probe', args)
                    path = Path(args[args.index('--candidate') + 1])
                    candidate = json.loads(path.read_text())
                    self.assertEqual(candidate['baseline_images'], baseline)
                    self.assertEqual(candidate['infrastructure_images'], infrastructure)
                    expected = dict(baseline, evocrm_crm=candidate_id, evocrm_crm_sidekiq=candidate_id)
                    self.assertEqual(candidate['images'], expected)
                    receipt = {'candidate_manifest_sha256': hashlib.sha256(path.read_bytes()).hexdigest(),
                               'release_manifest_sha256': candidate['release_manifest_sha256'],
                               'baseline_images': candidate['baseline_images'], 'candidate_images': candidate['images'],
                               'infrastructure_images': candidate['infrastructure_images'],
                               'qa_passed': True, 'contract_qa_passed': True, 'rollback_rehearsed': True,
                               'stopped': True, 'runtime_probe': 'passed'}
                    if bad:
                        receipt.pop(bad)
                    (self.root / 'cycle-result.json').write_text(json.dumps(receipt))
                return subprocess.CompletedProcess(args, 0)
            return execute

        receipt = module.run(self.request, self.root, self.compose, inspect, metadata, command(), lambda: production)
        self.assertEqual(receipt['baseline_images'], baseline)
        for field in ('baseline_images', 'candidate_images', 'infrastructure_images', 'runtime_probe'):
            with self.subTest(field=field), self.assertRaises(RuntimeError):
                module.run(self.request, self.root, self.compose, inspect, metadata, command(field), lambda: production)
        snapshots = iter([production, dict(production, postgres=dict(production['postgres'], container_id='changed'))])
        with self.assertRaisesRegex(RuntimeError, 'Production changed'):
            module.run(self.request, self.root, self.compose, inspect, metadata, command(), lambda: next(snapshots))

    def test_production_snapshot_checks_container_identity_and_reference(self):
        lock = self.root / 'deployment.lock'
        lock.touch()
        names = sorted(module.selective.SERVICES | module.INFRASTRUCTURE)
        containers = {name: format((i + 1) << 240, '064x') for i, name in enumerate(names)}
        images = {name: 'sha256:' + format(i + 1, '064x') for i, name in enumerate(names)}

        def docker(args, **kwargs):
            if args[1] == 'ps':
                name = args[-1].split('=')[-1]
                return containers[name][:12] + '\n'
            name = next(name for name in names if containers[name].startswith(args[-1]))
            return json.dumps([containers[name], images[name], 'prod-' + name, True,
                               module.PRODUCTION_RESOURCE, name, 'False'])

        with patch.object(module, 'PRODUCTION_LOCK', lock), patch.object(module.subprocess, 'check_output', side_effect=docker), \
                patch.object(module, 'image_id', side_effect=lambda ref, **kwargs: images[ref.removeprefix('prod-')]):
            result = module.production_snapshot()
            self.assertEqual({name: item['image_id'] for name, item in result.items()}, images)
        with patch.object(module, 'PRODUCTION_LOCK', lock), patch.object(module.subprocess, 'check_output', side_effect=docker), \
                patch.object(module, 'image_id', return_value='sha256:' + 'f' * 64):
            with self.assertRaisesRegex(RuntimeError, 'mismatch'):
                module.production_snapshot()

    def test_crm_only_rejects_extra_staging_service(self):
        self.request = {'schema_version': 4, 'release_sha': 'e' * 40,
                        'crm': {'source_sha': 'a' * 40, 'digest': 'sha256:' + 'b' * 64}}
        with self.compose.open('a') as stream:
            stream.write('  postgres: {image: ref-postgres}\n  redis: {image: ref-redis}\n  unexpected: {image: other}\n')
        with self.assertRaisesRegex(ValueError, 'exact service set'):
            module.run(self.request, self.root, self.compose)

    def test_cycle_failure_never_stops_another_owner(self):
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
        self.assertFalse(any('--stop-only' in call for call in calls))

    def test_rejects_image_with_wrong_source_provenance(self):
        def cmd(args, **kwargs):
            return subprocess.CompletedProcess(args, 0)
        with self.assertRaisesRegex(ValueError, 'provenance'):
            module.run(self.request, self.root, self.compose,
                       lambda ref: 'sha256:' + 'f' * 64,
                       lambda ref: {}, cmd)

    def test_concurrent_cycle_cannot_replace_candidate_or_stop_owner(self):
        started = threading.Event()
        release = threading.Event()
        calls = []

        def metadata(ref):
            component = 'crm' if 'crcn-release-crm@' in ref else 'frontend'
            sha = self.request[component]['source_sha']
            return {'org.opencontainers.image.source': module.selective.SOURCE_REPOSITORIES[component],
                    'org.opencontainers.image.revision': sha, 'io.crcn.component.revision': sha}

        def cmd(args, **kwargs):
            calls.append(args)
            if '--candidate' in args:
                path = Path(args[args.index('--candidate') + 1])
                candidate = json.loads(path.read_text())
                started.set()
                if not release.wait(5):
                    raise TimeoutError('Test did not release staging cycle')
                (self.root / 'cycle-result.json').write_text(json.dumps({
                    'candidate_manifest_sha256': hashlib.sha256(path.read_bytes()).hexdigest(),
                    'release_manifest_sha256': candidate['release_manifest_sha256'],
                    'qa_passed': True, 'contract_qa_passed': True,
                    'rollback_rehearsed': True, 'stopped': True,
                    'runtime_probe': 'skipped-selective-targets-exclude-bot-runtime'}))
            return subprocess.CompletedProcess(args, 0)

        def run(request):
            return module.run(request, self.root, self.compose,
                              lambda ref: 'sha256:' + 'f' * 64, metadata, cmd)

        with ThreadPoolExecutor(max_workers=1) as executor:
            owner = executor.submit(run, self.request)
            try:
                self.assertTrue(started.wait(5))
                candidate = (self.root / 'selective-candidate.json').read_bytes()
                manifest = (self.root / 'selective-release-request.json').read_bytes()
                before = list(calls)
                with self.assertRaisesRegex(RuntimeError, 'Another selective staging cycle'):
                    run(dict(self.request, release_sha='9' * 40))
                self.assertEqual(calls, before)
                self.assertEqual((self.root / 'selective-candidate.json').read_bytes(), candidate)
                self.assertEqual((self.root / 'selective-release-request.json').read_bytes(), manifest)
            finally:
                release.set()
            self.assertTrue(owner.result(timeout=5)['stopped'])
        self.assertEqual(sum('--stop-only' in call for call in calls), 0)

    def test_timeout_records_reconciliation_without_stopping(self):
        calls = []
        def cmd(args, **kwargs):
            calls.append(args)
            if '--candidate' in args:
                self.assertEqual(kwargs['timeout'], module.CYCLE_TIMEOUT)
                raise module.CycleUncertain('Still running')
            return subprocess.CompletedProcess(args, 0)
        def metadata(ref):
            component = 'crm' if 'crcn-release-crm@' in ref else 'frontend'
            sha = self.request[component]['source_sha']
            return {'org.opencontainers.image.source': module.selective.SOURCE_REPOSITORIES[component],
                    'org.opencontainers.image.revision': sha, 'io.crcn.component.revision': sha}
        with self.assertRaises(module.CycleUncertain):
            module.run(self.request, self.root, self.compose, lambda ref: 'sha256:' + 'f' * 64, metadata, cmd)
        records = list(self.root.glob('selective-reconciliation-*.json'))
        self.assertEqual(len(records), 1)
        record = json.loads(records[0].read_text())
        self.assertEqual(record['state'], 'cycle-may-still-be-running')
        self.assertEqual(record['candidate_manifest_sha256'], hashlib.sha256((self.root / 'selective-candidate.json').read_bytes()).hexdigest())
        self.assertFalse(any('--stop-only' in call for call in calls))

    def test_cycle_budget_reserves_preparation_snapshot_and_workflow_margin(self):
        self.assertGreaterEqual(module.CYCLE_TIMEOUT, 4200)
        self.assertEqual(module.PREPARATION_TIMEOUT + module.CYCLE_TIMEOUT + module.SNAPSHOT_TIMEOUT
                         + module.WORKFLOW_MARGIN, module.WORKFLOW_TIMEOUT)

    def test_expired_preparation_never_starts_cycle(self):
        def forbidden_command(*args, **kwargs):
            self.fail('No command should run after preparation expires')

        with patch.object(module.time, 'monotonic', side_effect=[0, module.PREPARATION_TIMEOUT + 1]):
            with self.assertRaisesRegex(TimeoutError, 'preparation exceeded'):
                module.run(self.request, self.root, self.compose, lambda ref: 'sha256:' + 'f' * 64,
                           lambda ref: {}, forbidden_command)

    def test_independent_cycle_blocks_snapshot_and_all_writes(self):
        def forbidden_command(*args, **kwargs):
            self.fail('No commands should run while another cycle owns the lock')
        with (self.root / 'cycle.lock').open('a') as lock:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            # A nonexistent Compose file proves the snapshot is never read.
            with self.assertRaisesRegex(RuntimeError, 'Another staging cycle is running'):
                module.run(self.request, self.root, self.root / 'missing.yml',
                           forbidden_command, forbidden_command, forbidden_command)
        self.assertFalse((self.root / 'selective-candidate.json').exists())
        self.assertFalse((self.root / 'selective-release-request.json').exists())

    def test_timed_out_child_keeps_lock_until_exit(self):
        ready = self.root / 'ready'
        release = self.root / 'release'
        script = ('import os, time; from pathlib import Path; '
                  f'Path({str(ready)!r}).write_text(str(os.getpid())); '
                  f'p=Path({str(release)!r}); end=time.monotonic()+5; '
                  'exec("while not p.exists() and time.monotonic() < end: time.sleep(0.01)")')
        try:
            with module.selective_lock(self.root) as fd, module.cycle_lock(self.root) as cycle_fd:
                with self.assertRaises(module.CycleUncertain):
                    module.execute_command([sys.executable, '-c', script], check=True, timeout=0.5, pass_fds=(fd, cycle_fd))
            self.assertTrue(ready.exists())
            with self.assertRaisesRegex(RuntimeError, 'Another selective staging cycle'):
                with module.selective_lock(self.root):
                    pass
            with self.assertRaisesRegex(RuntimeError, 'Another staging cycle is running'):
                with module.cycle_lock(self.root):
                    pass
        finally:
            release.touch()
            with (self.root / 'cycle.lock').open('a') as lock:
                fcntl.flock(lock, fcntl.LOCK_EX)
        with module.selective_lock(self.root), module.cycle_lock(self.root):
            pass


if __name__ == '__main__':
    unittest.main()
