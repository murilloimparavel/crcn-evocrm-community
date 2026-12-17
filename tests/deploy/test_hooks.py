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

    def test_selective_resume_waits_for_fresh_worker_after_restart(self):
        with patch.object(hooks.subprocess, 'check_output', return_value='true\n'), \
                patch.object(hooks, 'run') as run, patch.object(hooks.time, 'time', return_value=123.0), \
                patch.object(hooks, 'wait_for_restarted_worker') as wait:
            hooks.selective_resume()
        run.assert_called_once_with(['docker', 'restart', 'evocrm_crm_sidekiq-' + hooks.RESOURCE], 120)
        wait.assert_called_once_with('evocrm_crm_sidekiq', 123.0)

    def test_restarted_worker_wait_retries_until_fresh_and_active(self):
        import subprocess
        results = [subprocess.CompletedProcess([], 1), subprocess.CompletedProcess([], 0)]
        with patch.object(hooks.subprocess, 'run', side_effect=results) as run, \
                patch.object(hooks.time, 'sleep') as sleep:
            hooks.wait_for_restarted_worker('evocrm_crm_sidekiq', 123.0)
        self.assertEqual(run.call_count, 2)
        sleep.assert_called_once_with(2)
        ruby = run.call_args.args[0][-1]
        self.assertIn("p['started_at'].to_f >= 123.0", ruby)
        self.assertIn("p['quiet'].to_s == 'false'", ruby)

    def test_restarted_worker_wait_times_out(self):
        import subprocess
        with patch.object(hooks.subprocess, 'run', return_value=subprocess.CompletedProcess([], 1)), \
                patch.object(hooks.time, 'monotonic', side_effect=[0, 0, 121, 121]), \
                patch.object(hooks.time, 'sleep'):
            with self.assertRaisesRegex(RuntimeError, 'before timeout'):
                hooks.wait_for_restarted_worker('evocrm_crm_sidekiq', 123.0)

    def test_crm_quiet_check_requires_local_worker_quiet_and_idle(self):
        with patch.object(hooks, 'run') as run:
            hooks.selective_crm_quiet_check()
        command, timeout = run.call_args.args
        self.assertEqual(command[:3], ['docker', 'exec', 'evocrm_crm_sidekiq-' + hooks.RESOURCE])
        ruby = command[-1]
        self.assertIn("abort 'worker missing' unless p", ruby)
        self.assertIn("p['quiet'].to_s=='true' && p['busy'].to_s=='0'", ruby)
        self.assertNotIn('quiet!', ruby)
        self.assertEqual(timeout, 45)

    def test_crm_quiet_check_dispatches_without_arguments(self):
        with patch.object(hooks.os, 'geteuid', return_value=0), \
                patch.object(hooks.sys, 'argv', ['hooks', 'selective-crm-quiet-check']), \
                patch.object(hooks, 'selective_crm_quiet_check') as check:
            hooks.main()
        check.assert_called_once_with()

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

    def test_schema_four_allows_only_matching_crm_images(self):
        import copy
        current = {'services': {name: {'image': 'previous', 'environment': {'MODE': 'production'}}
                                for name in ('evocrm_crm', 'evocrm_crm_sidekiq', 'evocrm_frontend', 'postgres')},
                   'volumes': {'database': {}}}
        proposed = copy.deepcopy(current)
        for name in ('evocrm_crm', 'evocrm_crm_sidekiq'):
            proposed['services'][name]['image'] = 'ghcr.io/murilloimparavel/crcn-release-crm@sha256:' + 'a' * 64
        hooks.validate_selective_change(current, proposed, schema=4)
        # Schema 2 still requires a pinned frontend image.
        with self.assertRaises(ValueError):
            hooks.validate_selective_change(current, proposed)
        for change in ('frontend', 'datastore', 'environment', 'volume', 'worker', 'unpinned'):
            with self.subTest(change=change):
                invalid = copy.deepcopy(proposed)
                if change == 'frontend':
                    invalid['services']['evocrm_frontend']['image'] = 'ghcr.io/murilloimparavel/crcn-release-frontend@sha256:' + 'b' * 64
                elif change == 'datastore':
                    invalid['services']['postgres']['image'] = 'changed'
                elif change == 'environment':
                    invalid['services']['evocrm_crm']['environment']['MODE'] = 'changed'
                elif change == 'volume':
                    invalid['volumes']['database']['changed'] = True
                elif change == 'worker':
                    invalid['services']['evocrm_crm_sidekiq']['image'] = 'ghcr.io/murilloimparavel/crcn-release-crm@sha256:' + 'c' * 64
                else:
                    invalid['services']['evocrm_crm']['image'] = 'latest'
                with self.assertRaises(ValueError):
                    hooks.validate_selective_change(current, invalid, schema=4)
        with self.assertRaises(ValueError):
            hooks.validate_selective_change(current, proposed, schema=3)

    def test_crm_preflight_dispatches_schema_four(self):
        with patch.object(hooks.os, 'geteuid', return_value=0), \
                patch.object(hooks.sys, 'argv', ['hooks', 'selective-crm-preflight', 'candidate']), \
                patch.object(hooks, 'selective_preflight') as preflight:
            hooks.main()
        preflight.assert_called_once_with('candidate', schema=4)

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
