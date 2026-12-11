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
