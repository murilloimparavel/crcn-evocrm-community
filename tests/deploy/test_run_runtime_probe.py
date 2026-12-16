import importlib.util
from pathlib import Path
import unittest
from unittest.mock import patch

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

    def test_rejects_missing_multiple_or_invalid_results(self):
        for output in ('', 'abc123abc123\ndef456def456\n', '--all\n'):
            with self.subTest(output=output), patch.object(probe.subprocess, 'check_output', return_value=output):
                with self.assertRaises(RuntimeError):
                    probe.processor_container()
