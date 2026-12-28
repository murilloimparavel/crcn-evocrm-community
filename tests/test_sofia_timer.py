import importlib.util
import subprocess
import sys
import unittest
from pathlib import Path
from unittest.mock import patch


ROOT = Path(__file__).resolve().parents[1]
MONITOR = ROOT / 'scripts/monitoring/sofia_monitor.py'
spec = importlib.util.spec_from_file_location('sofia_monitor', MONITOR)
sofia_monitor = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = sofia_monitor
spec.loader.exec_module(sofia_monitor)


class SofiaMonitorTests(unittest.TestCase):
    @patch.object(sofia_monitor.subprocess, 'run')
    def test_active_aggregate_is_alert_and_logs_counts_only(self, run):
        run.return_value = subprocess.CompletedProcess([], 0,
                                                       'active|send_failed|2\nhistory|no_delivery|4\n', '')
        with patch('builtins.print') as output:
            code = sofia_monitor.main()
        self.assertEqual(code, 1)
        rendered = '\n'.join(call.args[0] for call in output.call_args_list)
        self.assertIn('bucket=active reason=send_failed total=2', rendered)
        self.assertIn('bucket=history reason=no_delivery total=4', rendered)
        self.assertNotIn('conversation', rendered)
        self.assertEqual(run.call_args.kwargs['input'],
                         (ROOT / 'scripts/monitoring/sofia_monitor.sql').read_text())

    @patch.object(sofia_monitor.subprocess, 'run')
    def test_history_only_is_not_alert(self, run):
        run.return_value = subprocess.CompletedProcess([], 0, 'history|no_delivery|4\n', '')
        with patch('builtins.print'):
            self.assertEqual(sofia_monitor.main(), 0)

    @patch.object(sofia_monitor.subprocess, 'run')
    def test_technical_failure_is_distinct_and_does_not_echo_error(self, run):
        run.side_effect = subprocess.CalledProcessError(1, ['docker'], stderr='secret detail')
        with patch('builtins.print') as output:
            self.assertEqual(sofia_monitor.main(), 2)
        self.assertEqual(output.call_args.args[0], 'sofia-monitor technical_failure')

    def test_timer_runs_at_five_minute_interval(self):
        timer = (ROOT / 'scripts/monitoring/sofia-monitor.timer').read_text()
        self.assertIn('OnUnitActiveSec=5min', timer)


if __name__ == '__main__':
    unittest.main()
