import importlib.util
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

spec = importlib.util.spec_from_file_location(
    'production_hooks', Path(__file__).resolve().parents[2] / 'scripts/deploy/production-hooks.py')
hooks = importlib.util.module_from_spec(spec)
spec.loader.exec_module(hooks)


class ProductionHooks(unittest.TestCase):
    def test_worker_diagnostics_never_enter_release_receipt(self):
        with patch.object(hooks.subprocess, 'run') as run:
            for command in (hooks.worker_command('evocrm_auth_sidekiq', 'true'),
                            ['docker', 'restart', 'example']):
                hooks.run(command)
                self.assertEqual(run.call_args.kwargs['stdout'], hooks.subprocess.DEVNULL)
                self.assertTrue(run.call_args.kwargs['check'])

    def test_parse_worker_state_after_startup_logs(self):
        with patch.object(hooks.subprocess, 'check_output',
                          side_effect=['INFO connected\ntrue\n', 'INFO connected\nfalse\n', 'INFO only\n']):
            self.assertTrue(hooks.worker_quiet('example'))
            self.assertFalse(hooks.worker_quiet('example'))
            with self.assertRaises(RuntimeError):
                hooks.worker_quiet('example')

    def test_read_only_migration_status_requires_at_least_one_applied_migration(self):
        self.assertEqual(hooks.migration_status('database: evocrm\n up 20200101000000 CreateContacts'),
                         {'applied': 1, 'pending': 0})

    def test_read_only_migration_status_blocks_pending_or_unparseable_output(self):
        for output in ('database: evocrm\n down 20260101000000 AddField', 'no migration rows'):
            with self.subTest(output=output), self.assertRaises(RuntimeError):
                hooks.migration_status(output)

    def test_processor_requires_exact_single_applied_head(self):
        self.assertEqual(hooks.processor_migration_status('abcd (head)\n', 'abcd (head)'), 'abcd')
        for heads, current in [('abcd (head)', ''), ('abcd (head)', '1234'),
                               ('abcd (head)', '1234 (head)'), ('', ''),
                               ('abcd (head)\n1234 (head)', 'abcd (head)\n1234 (head)')]:
            with self.subTest(heads=heads, current=current), self.assertRaises(RuntimeError):
                hooks.processor_migration_status(heads, current)

    def test_resume_keeps_active_workers_running(self):
        with patch.object(hooks.subprocess, 'check_output', return_value='false\n'), patch.object(hooks, 'run') as run:
            hooks.resume()
        self.assertTrue(run.call_args_list)
        self.assertTrue(all(call.args[0][:2] == ['docker', 'exec'] for call in run.call_args_list))

    def test_resume_restarts_only_quiet_workers(self):
        with patch.object(hooks.subprocess, 'check_output', side_effect=['true\n', 'false\n']), patch.object(hooks, 'run') as run:
            hooks.resume()
        restarts = [call.args[0] for call in run.call_args_list if call.args[0][:2] == ['docker', 'restart']]
        self.assertEqual(restarts, [['docker', 'restart', 'evocrm_auth_sidekiq-' + hooks.RESOURCE]])

    def test_selective_drain_touches_only_crm_worker(self):
        with tempfile.TemporaryDirectory() as directory:
            with patch.object(hooks, 'stores', return_value={'postgres': 'pg', 'redis': 'redis'}), \
                    patch.object(hooks, 'run') as run, patch.object(hooks, 'ROOT', Path(directory)):
                hooks.selective_drain()
        commands = [call.args[0] for call in run.call_args_list]
        self.assertEqual(len(commands), 1)
        self.assertIn('evocrm_crm_sidekiq-' + hooks.RESOURCE, commands[0])
        self.assertNotIn('evocrm_auth_sidekiq-' + hooks.RESOURCE, commands[0])

    def test_selective_resume_touches_only_crm_worker(self):
        with patch.object(hooks.subprocess, 'check_output', return_value='false\n') as check, \
                patch.object(hooks, 'run') as run:
            hooks.selective_resume()
        self.assertEqual(check.call_count, 1)
        self.assertIn('evocrm_crm_sidekiq-' + hooks.RESOURCE, check.call_args.args[0])
        self.assertEqual(run.call_count, 1)
        self.assertIn('evocrm_crm_sidekiq-' + hooks.RESOURCE, run.call_args.args[0])

    def test_migration_rejects_paths_outside_the_private_candidate(self):
        with self.assertRaises(ValueError):
            hooks.migrate('/tmp/untrusted-compose.yml')

    def test_selective_change_preserves_everything_except_target_images(self):
        import copy
        current = {'services': {name: {'image': 'previous', 'environment': {'MODE': 'production'}}
                                for name in ('evocrm_crm', 'evocrm_crm_sidekiq', 'evocrm_frontend', 'postgres')},
                   'volumes': {'database': {}}}
        proposed = copy.deepcopy(current)
        for name in ('evocrm_crm', 'evocrm_crm_sidekiq'):
            proposed['services'][name]['image'] = 'ghcr.io/murilloimparavel/crcn-release-crm@sha256:' + 'a' * 64
        proposed['services']['evocrm_frontend']['image'] = 'ghcr.io/murilloimparavel/crcn-release-frontend@sha256:' + 'b' * 64
        hooks.validate_selective_change(current, proposed)
        for change in ('datastore', 'target_environment', 'volume', 'worker_image'):
            with self.subTest(change=change):
                invalid = copy.deepcopy(proposed)
                if change == 'datastore':
                    invalid['services']['postgres']['image'] = 'changed'
                elif change == 'target_environment':
                    invalid['services']['evocrm_crm']['environment']['MODE'] = 'changed'
                elif change == 'volume':
                    invalid['volumes']['database']['changed'] = True
                else:
                    invalid['services']['evocrm_crm_sidekiq']['image'] = 'ghcr.io/murilloimparavel/crcn-release-crm@sha256:' + 'c' * 64
                with self.assertRaises(ValueError):
                    hooks.validate_selective_change(current, invalid)

    def test_four_component_change_requires_explicit_preflight_and_correct_repositories(self):
        components = {'evocrm_crm': 'crm', 'evocrm_crm_sidekiq': 'crm', 'evocrm_frontend': 'frontend',
                      'evocrm_processor': 'processor', 'evocrm_bot_runtime': 'runtime'}
        current = {'services': {name: {'image': 'previous'} for name in components}}
        proposed = {'services': {name: {'image': 'ghcr.io/murilloimparavel/crcn-release-' + component +
                                        '@sha256:' + 'a' * 64} for name, component in components.items()}}
        with self.assertRaises(ValueError):
            hooks.validate_selective_change(current, proposed)
        hooks.validate_selective_change(current, proposed, four_components=True)
        proposed['services']['evocrm_processor']['image'] = proposed['services']['evocrm_bot_runtime']['image']
        with self.assertRaises(ValueError):
            hooks.validate_selective_change(current, proposed, four_components=True)

    def test_selective_change_rejects_unpinned_images(self):
        current = {'services': {name: {'image': 'previous'}
                                for name in ('evocrm_crm', 'evocrm_crm_sidekiq', 'evocrm_frontend')}}
        with self.assertRaises(ValueError):
            hooks.validate_selective_change(current, current)

    def test_public_smoke_uses_accepted_healthcheck_agent(self):
        from unittest.mock import MagicMock
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / 'datastores-before.private.json').write_text('{}')
            response = MagicMock()
            response.__enter__.return_value.status = 200
            with patch.object(hooks, 'ROOT', root), patch.object(hooks, 'stores', return_value={}), \
                    patch.object(hooks, 'run'), patch.object(hooks.urllib.request, 'urlopen', return_value=response) as request:
                hooks.smoke()
            sent = request.call_args.args[0]
            self.assertEqual(sent.get_header('User-agent'), 'EvoCRM-Healthcheck/1.0')
