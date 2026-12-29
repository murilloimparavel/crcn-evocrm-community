import io
import subprocess
import unittest
from contextlib import redirect_stdout, redirect_stderr
from unittest.mock import patch
from scripts.monitoring import sofia_pressure as monitor


class PressureTest(unittest.TestCase):
    def run_check(self, lines=None, error=None):
        out = io.StringIO()
        with patch.object(monitor, 'delivery_summary', return_value={'failed': 0, 'waiting_over_5m': 0}), \
                patch.object(monitor.subprocess, 'run', side_effect=error,
                          return_value=subprocess.CompletedProcess([], 0, stdout=lines)), \
                redirect_stdout(out), redirect_stderr(out):
            code = monitor.main()
        self.assertNotIn('private-marker', out.getvalue())
        return code

    def test_credential_fallback_is_not_an_outage(self):
        self.assertEqual(self.run_check('INVALID_TOKEN private-marker'), 0)

    def test_pool_limiter_and_quarantine(self):
        for event in ['QueuePool limit', '[SessionSync] Invalid rate-limit configuration',
                      '[SessionSync] Limiter unavailable', 'event=sofia.quarantine',
                      '/a2a/private-marker HTTP/1.1" 401']:
            self.assertEqual(self.run_check(event + ' private-marker'), 1)

    def test_burst_threshold(self):
        event = '/sessions/private-marker/events HTTP/1.1" 429\n'
        self.assertEqual(self.run_check(event * 2), 0)
        self.assertEqual(self.run_check(event * 3), 1)

    def test_monitor_fault(self):
        self.assertEqual(self.run_check(error=subprocess.TimeoutExpired('private-marker', 10)), 2)

    def test_delivery_status(self):
        with patch.object(monitor.subprocess, 'run',
                          return_value=subprocess.CompletedProcess([], 0, stdout='sent|2\nread|1\n')):
            result = monitor.delivery_summary()
            self.assertEqual((result['sent'], result['delivered'], result['read']), (2, 0, 1))

    def test_rejects_unexpected_output(self):
        with patch.object(monitor.subprocess, 'run',
                          return_value=subprocess.CompletedProcess([], 0, stdout='private-marker|1')):
            with self.assertRaises(ValueError):
                monitor.delivery_summary()
