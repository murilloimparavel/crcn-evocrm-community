import importlib.util
import json
from pathlib import Path
import stat
import tempfile
import unittest
from unittest.mock import patch, Mock

path = Path(__file__).resolve().parents[2] / 'scripts/deploy/run-runtime-probe.py'
spec = importlib.util.spec_from_file_location('run_runtime_probe', path)
probe = importlib.util.module_from_spec(spec)
spec.loader.exec_module(probe)


class ProcessorLookup(unittest.TestCase):
    def test_resolves_only_running_processor_from_staging_project(self):
        with patch.object(probe.subprocess, 'check_output', return_value='abc123abc123\n') as query:
            self.assertEqual(probe.processor_container(), 'abc123abc123')
        arguments = query.call_args.args[0]
        self.assertIn('label=com.docker.compose.project=' + probe.RESOURCE, arguments)
        self.assertIn('label=com.docker.compose.service=evocrm_processor', arguments)
        self.assertIn('label=com.docker.compose.oneoff=False', arguments)

    def test_rejects_missing_multiple_or_invalid_results(self):
        for output in ('', 'abc123abc123\ndef456def456\n', '--all\n'):
            with self.subTest(output=output), patch.object(probe.subprocess, 'check_output', return_value=output):
                with self.assertRaises(RuntimeError):
                    probe.processor_container()

    def test_private_log_redacts_secret_even_when_file_already_exists(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / 'metadata.json').write_text(json.dumps({'service_uuid': probe.RESOURCE}))
            (root / 'synthetic-secrets.private.json').write_text(json.dumps({'bot': 'synthetic-secret'}))
            (root / 'runtime-staging-probe.py').write_text('pass')
            log = root / 'runtime-probe.private.log'
            log.write_text('old')
            log.chmod(0o644)
            result = Mock(returncode=1, stdout='', stderr='error synthetic-secret')
            with patch.object(probe, 'ROOT', root), patch.object(probe, 'processor_container', return_value='abc123abc123'), \
                 patch.object(probe.subprocess, 'run', return_value=result):
                with self.assertRaises(RuntimeError):
                    probe.main()
            self.assertEqual(stat.S_IMODE(log.stat().st_mode), 0o600)
            self.assertEqual(log.read_text(), 'error [REDACTED]')
