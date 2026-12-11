import importlib.util
from pathlib import Path
import unittest
from unittest.mock import patch

path = Path(__file__).resolve().parents[2] / 'scripts/deploy/staging-migrate.py'
spec = importlib.util.spec_from_file_location('staging_migrate', path)
migrate = importlib.util.module_from_spec(spec)
spec.loader.exec_module(migrate)


class ReleaseGateVolume(unittest.TestCase):
    def test_writes_gate_to_exact_isolated_staging_volume(self):
        resource = 'w3ic7aoj22xbx6ljsb7evu6f'
        volume = resource + '_release_state'
        with patch.object(migrate.subprocess, 'check_output', return_value='[{"Name":"' + volume + '"}]'), \
             patch.object(migrate.subprocess, 'run') as run:
            migrate.write_release_gate(resource, 'registry.invalid/auth@sha256:' + 'a' * 64)
        args = run.call_args.args[0]
        self.assertTrue(any('src=' + volume in arg for arg in args))
        self.assertEqual(args[args.index('--network') + 1], 'none')
        self.assertIn('test -s /release/migrations-ready', args[-1])

    def test_rejects_volume_name_mismatch(self):
        with patch.object(migrate.subprocess, 'check_output', return_value='[{"Name":"other_release_state"}]'), \
             patch.object(migrate.subprocess, 'run') as run:
            with self.assertRaisesRegex(RuntimeError, 'Unexpected staging release volume'):
                migrate.write_release_gate('w3ic7aoj22xbx6ljsb7evu6f', 'image')
        run.assert_not_called()


if __name__ == '__main__':
    unittest.main()
