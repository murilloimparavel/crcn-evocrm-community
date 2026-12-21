import copy
import importlib.util
from pathlib import Path
import unittest

p = Path(__file__).resolve().parents[2] / 'scripts/deploy/staging-cycle.py'
spec = importlib.util.spec_from_file_location('staging_cycle', p)
staging = importlib.util.module_from_spec(spec)
spec.loader.exec_module(staging)


class StagingIsolation(unittest.TestCase):
    def setUp(self):
        self.document = {'services': {'app': {'networks': [staging.RESOURCE],
            'volumes': [staging.RESOURCE + '_data:/data'], 'healthcheck': {'test': ['CMD', 'true']},
            'ports': ['127.0.0.1:18080:80']}}, 'volumes': {}}
        self.network = {'Name': staging.RESOURCE, 'Internal': True}

    def test_accepts_internal_stack(self):
        staging.validate(self.document, self.network)

    def test_isolates_compose_without_declared_networks(self):
        document = {'services': {'postgres': {'healthcheck': {'test': ['CMD', 'true']}},
                                 'crm': {'healthcheck': {'test': ['CMD', 'true']}}},
                    'volumes': {'postgres_data': {}, 'crm_data': {}}}
        staging.isolate_compose(document)
        self.assertEqual(document['networks'], {staging.RESOURCE: {'external': True, 'name': staging.RESOURCE}})
        self.assertEqual(document['volumes']['postgres_data']['name'], staging.RESOURCE + '_postgres_data')
        self.assertEqual(document['volumes']['crm_data']['name'], staging.RESOURCE + '_crm_data')
        self.assertEqual(document['services']['postgres']['networks'], [staging.RESOURCE])
        self.assertEqual(document['services']['crm']['networks'], [staging.RESOURCE])
        staging.validate(document, self.network)

    def test_rejects_external_network(self):
        self.network['Internal'] = False
        with self.assertRaises(ValueError): staging.validate(self.document, self.network)

    def test_rejects_public_port(self):
        self.document['services']['app']['ports'] = ['18080:80']
        with self.assertRaises(ValueError): staging.validate(self.document, self.network)

    def test_rejects_production_volume(self):
        self.document['services']['app']['volumes'] = ['production_data:/data']
        with self.assertRaises(ValueError): staging.validate(self.document, self.network)

    def test_rejects_docker_socket(self):
        self.document['services']['app']['volumes'] = ['/var/run/docker.sock:/var/run/docker.sock']
        with self.assertRaises(ValueError): staging.validate(self.document, self.network)

    def test_rejects_external_volume_alias(self):
        self.document['volumes'][staging.RESOURCE + '_data'] = {'name': 'production_data', 'external': True}
        with self.assertRaises(ValueError): staging.validate(self.document, self.network)

    def test_rejects_second_network(self):
        self.document['services']['app']['networks'].append('production')
        with self.assertRaises(ValueError): staging.validate(self.document, self.network)

    def test_rejects_privileged(self):
        self.document['services']['app']['privileged'] = True
        with self.assertRaises(ValueError): staging.validate(self.document, self.network)

    def test_requires_healthcheck(self):
        del self.document['services']['app']['healthcheck']
        with self.assertRaises(ValueError): staging.validate(self.document, self.network)

    def test_rejects_host_pid_namespace(self):
        self.document['services']['app']['pid'] = 'host'
        with self.assertRaises(ValueError): staging.validate(self.document, self.network)

    def test_rejects_added_capabilities(self):
        self.document['services']['app']['cap_add'] = ['SYS_ADMIN']
        with self.assertRaises(ValueError): staging.validate(self.document, self.network)

    def test_rejects_production_container_name(self):
        self.document['services']['app']['container_name'] = 'app-production'
        with self.assertRaises(ValueError): staging.validate(self.document, self.network)

    def test_rejects_named_volume_backed_by_host_bind(self):
        self.document['volumes'][staging.RESOURCE + '_data'] = {'driver_opts': {'type': 'none', 'o': 'bind', 'device': '/production'}}
        with self.assertRaises(ValueError): staging.validate(self.document, self.network)


class StagingFailureCleanup(unittest.TestCase):
    def test_migration_failure_stops_stack_and_records_failure(self):
        import json
        import tempfile
        from unittest.mock import patch
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            compose = root / 'compose.yml'
            (root / 'metadata.json').write_text(json.dumps({'service_uuid': staging.RESOURCE}))
            compose.write_text('services:\n  postgres:\n    networks: [' + staging.RESOURCE + ']\n    healthcheck: {test: [CMD, true]}\n')
            calls = []
            def execute(args, log, timeout=600):
                calls.append(args)
                if args[0] == 'python3':
                    raise RuntimeError('simulated failed migration')
            network = [{'Name': staging.RESOURCE, 'Internal': True}]
            queries = iter([b'abcdef123456\n', b'', b'abcdef123456\n', b''])
            def output(args, **kwargs):
                if args[:3] == ['docker', 'network', 'inspect']:
                    return json.dumps(network).encode()
                if 'label=com.docker.compose.oneoff=True' in args:
                    return b''
                return next(queries)
            with patch.object(staging, 'ROOT', root), patch.object(staging, 'COMPOSE', compose), \
                 patch.object(staging, 'command', side_effect=execute), \
                 patch.object(staging.subprocess, 'check_output', side_effect=output), \
                 patch('sys.argv', ['staging-cycle.py']):
                with self.assertRaisesRegex(RuntimeError, 'failed migration'):
                    staging.main()
            receipt = json.loads((root / 'cycle-result.json').read_text())
            self.assertFalse(receipt['qa_passed'])
            self.assertTrue(receipt['stopped'])
            self.assertEqual(sum('stop' in args for args in calls), 2)
            self.assertFalse(any('down' in args or '--volumes' in args for args in calls))

class CleanupOwnership(unittest.TestCase):
    def test_resolves_container_by_exact_compose_project_and_service_labels(self):
        from unittest.mock import patch
        identifier = 'a' * 64
        with patch.object(staging.subprocess, 'check_output', return_value=(identifier + '\n').encode()) as output:
            self.assertEqual(staging.service_container('postgres'), identifier)
        self.assertEqual(output.call_args.args[0], [
            'docker', 'ps', '-q', '--filter', 'label=com.docker.compose.project=' + staging.RESOURCE,
            '--filter', 'label=com.docker.compose.service=postgres',
        ])

    def test_rejects_ambiguous_staging_service_container(self):
        from unittest.mock import patch
        with patch.object(staging.subprocess, 'check_output', return_value=b'abc123\ndef456\n'):
            with self.assertRaisesRegex(RuntimeError, 'exactly one'):
                staging.service_container('postgres')

    def test_candidate_fingerprint_binds_receipt_to_exact_manifest_bytes(self):
        import hashlib
        import tempfile
        with tempfile.TemporaryDirectory() as directory:
            candidate = Path(directory) / 'candidate.json'
            candidate.write_bytes(b'{"images":{"crm":"sha256:abc"}}')
            self.assertEqual(staging.candidate_fingerprint(candidate), hashlib.sha256(candidate.read_bytes()).hexdigest())

    def test_stops_only_project_scoped_container_ids_and_verifies_empty(self):
        from unittest.mock import patch
        with patch.object(staging, 'command') as command, \
             patch.object(staging.subprocess, 'check_output', side_effect=[b'abcdef123456\n', b'', b'', b'']) as output:
            staging.stop_stack(None)
            command.assert_called_once_with(['docker', 'stop', '--time', '30', 'abcdef123456'], None, 120)
            self.assertIn('label=com.docker.compose.project=' + staging.RESOURCE, output.call_args.args[0])

    def test_invalid_container_identifier_cannot_become_a_docker_flag(self):
        from unittest.mock import patch
        with patch.object(staging, 'command') as command, \
             patch.object(staging.subprocess, 'check_output', return_value=b'--all'):
            with self.assertRaises(RuntimeError): staging.stop_stack(None)
            command.assert_not_called()


class NetworkRecovery(unittest.TestCase):
    def test_missing_network_is_recreated_internal(self):
        import json
        import subprocess
        import tempfile
        from unittest.mock import patch
        network = {'Name': staging.RESOURCE, 'Internal': True}
        with tempfile.TemporaryDirectory() as directory, patch.object(staging, 'ROOT', Path(directory)):
            with patch.object(staging.subprocess, 'check_output', side_effect=[
                    subprocess.CalledProcessError(1, ['docker']), json.dumps([network]).encode()]):
                with patch.object(staging.subprocess, 'run') as run:
                    self.assertEqual(staging.staging_network(), network)
                    run.assert_called_once_with(
                        ['docker', 'network', 'create', '--internal', '--attachable', staging.RESOURCE],
                        check=True, capture_output=True, timeout=30)

    def test_existing_external_network_is_rejected(self):
        import json
        import tempfile
        from unittest.mock import patch
        network = {'Name': staging.RESOURCE, 'Internal': False}
        with tempfile.TemporaryDirectory() as directory, patch.object(staging, 'ROOT', Path(directory)):
            with patch.object(staging.subprocess, 'check_output', return_value=json.dumps([network]).encode()):
                with patch.object(staging.subprocess, 'run') as run:
                    with self.assertRaises(ValueError):
                        staging.staging_network()
                    run.assert_not_called()


class CycleLock(unittest.TestCase):
    def setUp(self):
        import tempfile
        from unittest.mock import patch
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.root = Path(self.directory.name)
        self.root_patch = patch.object(staging, 'ROOT', self.root)
        self.root_patch.start()
        self.addCleanup(self.root_patch.stop)

    def test_inherited_exclusive_lock_is_retained(self):
        import fcntl
        with (self.root / 'cycle.lock').open('a') as owner:
            fcntl.flock(owner, fcntl.LOCK_EX)
            with staging.cycle_lock(owner.fileno()):
                pass
            with self.assertRaises(BlockingIOError):
                with staging.cycle_lock():
                    pass

    def test_rejects_unlocked_or_wrong_inode(self):
        with (self.root / 'cycle.lock').open('a') as unlocked, (self.root / 'other').open('a') as other:
            with self.assertRaisesRegex(ValueError, 'not held'):
                with staging.cycle_lock(unlocked.fileno()):
                    pass
            with self.assertRaisesRegex(ValueError, 'does not match'):
                with staging.cycle_lock(other.fileno()):
                    pass

    def test_rejects_another_open_description_of_same_inode(self):
        import fcntl
        with (self.root / 'cycle.lock').open('a') as owner, (self.root / 'cycle.lock').open('a') as forged:
            fcntl.flock(owner, fcntl.LOCK_EX)
            with self.assertRaisesRegex(ValueError, 'another descriptor'):
                with staging.cycle_lock(forged.fileno()):
                    pass

    def test_normal_lock_is_released_after_failure(self):
        with self.assertRaisesRegex(RuntimeError, 'failure'):
            with staging.cycle_lock():
                raise RuntimeError('failure')
        with staging.cycle_lock():
            pass


class ImageIdentityRehearsal(unittest.TestCase):
    def test_verifies_running_image_id(self):
        from unittest.mock import patch
        with patch.object(staging, 'inspect_service', return_value={'Image': 'sha256:actual'}):
            staging.verify_image_ids({'crm': 'sha256:actual'})
            with self.assertRaisesRegex(RuntimeError, 'image ID mismatch'):
                staging.verify_image_ids({'crm': 'sha256:other'})

    def test_receipt_records_verified_images_and_restores_compose(self):
        import json
        import tempfile
        from unittest.mock import patch
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            baseline = {name: 'sha256:' + 'a' * 64 for name in staging.REQUIRED}
            candidate = {name: 'sha256:' + 'b' * 64 for name in staging.REQUIRED}
            infrastructure = {'postgres': 'sha256:' + 'c' * 64, 'redis': 'sha256:' + 'd' * 64}
            services = {name: {'image': 'sha256:' + 'e' * 64, 'environment': {'STAGING_ONLY': 'yes'},
                               'healthcheck': {'test': ['CMD', 'true']}}
                        for name in (baseline | infrastructure)}
            compose = root / 'compose.yml'
            original = staging.yaml.safe_dump({'services': services})
            compose.write_text(original)
            (root / 'metadata.json').write_text(json.dumps({'service_uuid': staging.RESOURCE}))
            manifest = root / 'candidate.json'
            manifest.write_text(json.dumps({'images': candidate, 'baseline_images': baseline,
                                            'infrastructure_images': infrastructure}))
            def inspect(name):
                service = staging.yaml.safe_load(compose.read_text())['services'][name]
                self.assertEqual(service['environment'], {'STAGING_ONLY': 'yes'})
                image = service['image']
                return {'Image': image, 'Config': {'Image': image},
                        'State': {'Running': True, 'Health': {'Status': 'healthy'}}}
            with patch.object(staging, 'ROOT', root), patch.object(staging, 'COMPOSE', compose), \
                 patch.object(staging, 'staging_network', return_value={'Name': staging.RESOURCE, 'Internal': True}), \
                 patch.object(staging, 'stop_stack'), patch.object(staging, 'command'), \
                 patch.object(staging, 'api_routes', return_value={'GET /api/v1/test'}), \
                 patch.object(staging, 'inspect_service', side_effect=inspect), patch.object(staging.time, 'sleep'), \
                 patch('sys.argv', ['staging-cycle.py', '--allow-local-candidate', '--candidate', str(manifest)]):
                staging.main()
            receipt = json.loads((root / 'cycle-result.json').read_text())
            self.assertTrue(receipt['qa_passed'])
            self.assertEqual(receipt['runtime_probe'], 'passed')
            self.assertEqual(receipt['baseline_images'], baseline)
            self.assertEqual(receipt['candidate_images'], candidate)
            self.assertEqual(receipt['infrastructure_images'], infrastructure)
            self.assertEqual(compose.read_text(), original)

            def mismatched_inspect(name):
                details = inspect(name)
                if details['Image'] == candidate.get(name):
                    details['Image'] = 'sha256:' + 'f' * 64
                return details
            with patch.object(staging, 'ROOT', root), patch.object(staging, 'COMPOSE', compose), \
                 patch.object(staging, 'staging_network', return_value={'Name': staging.RESOURCE, 'Internal': True}), \
                 patch.object(staging, 'stop_stack'), patch.object(staging, 'command'), \
                 patch.object(staging, 'api_routes', return_value={'GET /api/v1/test'}), \
                 patch.object(staging, 'inspect_service', side_effect=mismatched_inspect), \
                 patch.object(staging.time, 'sleep'), \
                 patch('sys.argv', ['staging-cycle.py', '--allow-local-candidate', '--candidate', str(manifest)]):
                with self.assertRaisesRegex(RuntimeError, 'image ID mismatch'):
                    staging.main()
            failed = json.loads((root / 'cycle-result.json').read_text())
            self.assertFalse(failed['qa_passed'])
            self.assertTrue(failed['stopped'])
            self.assertNotIn('candidate_images', failed)
            self.assertEqual(compose.read_text(), original)


class ProcessCleanup(unittest.TestCase):
    def test_timeout_kills_child_that_ignores_term(self):
        import os
        import subprocess
        import sys
        import tempfile
        import time
        with tempfile.TemporaryDirectory() as directory:
            pid_file = Path(directory) / 'child.pid'
            child = ('import os, signal, time; signal.signal(signal.SIGTERM, signal.SIG_IGN); '
                     f'open({str(pid_file)!r}, "w").write(str(os.getpid())); time.sleep(30)')
            parent = ('import subprocess, sys, time; '
                      f'subprocess.Popen([sys.executable, "-c", {child!r}]); time.sleep(30)')
            with self.assertRaises(subprocess.TimeoutExpired):
                staging.command([sys.executable, '-c', parent], subprocess.DEVNULL, 1)
            self.assertTrue(pid_file.exists())
            pid = int(pid_file.read_text())
            time.sleep(0.1)
            status = subprocess.run(['ps', '-p', str(pid), '-o', 'stat='], capture_output=True, text=True)
            self.assertTrue(not status.stdout.strip() or status.stdout.strip().startswith('Z'), status.stdout)

    def test_removes_only_scoped_one_offs_and_checks_again(self):
        from unittest.mock import patch
        with patch.object(staging, 'command') as command, \
             patch.object(staging.subprocess, 'check_output', side_effect=[
                 b'abcdef123456\n', b'123456abcdef\n', b'', b'']) as output:
            staging.stop_stack(None)
            self.assertEqual(command.call_args_list[0].args[0], ['docker', 'stop', '--time', '30', 'abcdef123456'])
            self.assertEqual(command.call_args_list[1].args[0], ['docker', 'rm', '123456abcdef'])
            self.assertIn('label=com.docker.compose.project=' + staging.RESOURCE, output.call_args_list[1].args[0])
            self.assertIn('label=com.docker.compose.oneoff=True', output.call_args_list[1].args[0])

    def test_remaining_one_off_fails_cleanup(self):
        from unittest.mock import patch
        with patch.object(staging, 'command'), \
             patch.object(staging.subprocess, 'check_output', side_effect=[b'', b'123456abcdef', b'123456abcdef']):
            with self.assertRaisesRegex(RuntimeError, 'one-off containers remain'):
                staging.stop_stack(None)
