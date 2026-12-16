from pathlib import Path
import runpy
import unittest
from unittest.mock import patch

probe = runpy.run_path(str(Path(__file__).resolve().parents[2] / 'scripts/deploy/run-runtime-probe.py'))


class ProcessorTest(unittest.TestCase):
    @patch('subprocess.check_output')
    def test_exact_running_staging_service(self, docker):
        docker.return_value = 'a' * 64 + '\n'
        self.assertEqual(probe['processor_id'](), 'a' * 64)
        args = docker.call_args[0][0]
        self.assertEqual([args[i + 1] for i, arg in enumerate(args) if arg == '--filter'], [
            'status=running', 'label=com.docker.compose.project=w3ic7aoj22xbx6ljsb7evu6f',
            'label=com.docker.compose.service=evocrm_processor', 'label=com.docker.compose.oneoff=False'])

    @patch('subprocess.check_output')
    @patch('subprocess.run')
    def test_fail_closed(self, execute, docker):
        for output in ('', 'a' * 64 + '\n' + 'b' * 64, 'short'):
            docker.return_value = output
            with self.assertRaises(RuntimeError):
                probe['processor_id']()
        execute.assert_not_called()
