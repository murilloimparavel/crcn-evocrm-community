import json
import subprocess
import sys
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "sofia_monitor.py"
REF = "a" * 24


def event(origin, status, reason, **extra):
    return json.dumps(dict(event="sofia." + origin, status=status, reason=reason, **extra))


class MonitorTest(unittest.TestCase):
    def run_window(self, lines, code):
        p = subprocess.run([sys.executable, str(SCRIPT)], input="\n".join(lines),
                           text=True, capture_output=True, check=False)
        self.assertEqual(p.returncode, code, p.stderr)
        self.assertNotIn("private-marker", p.stdout + p.stderr)
        self.assertNotIn(REF, p.stdout)
        return json.loads(p.stdout)

    def test_t05_deduplicates_first_block_and_persistent_review(self):
        runtime = "WARN sofia.blocked event=sofia.blocked status=409 reason=legacy_pending source_ref=" + REF
        crm = "WARN " + event("crm", 409, "legacy_pending", source_ref=REF, phase="review")
        report = self.run_window([runtime, crm] * 5, 1)
        self.assertEqual(report["matched_sources"], 1)
        self.assertEqual(report["alerts"], {"turn_blocked": 1})

    def test_t06_busy_is_separate_from_permanent_conflict(self):
        rows = [event("processor", 503, "session_busy", batch_ref=REF),
                event("runtime", 503, "processor_session_busy", batch_ref=REF)]
        self.assertEqual(self.run_window(rows, 0)["matched_batches"], 1)
        rows.append(event("processor", 409, "idempotency_expired", batch_ref=REF))
        self.assertEqual(self.run_window(rows, 1)["alerts"], {"conflict": 1})

    def test_t07_does_not_attribute_general_auth_to_bot(self):
        rows = [event("processor", 401, "invalid_or_expired_token", token="private-marker"),
                event("runtime", 401, "processor_unauthorized", batch_ref=REF)]
        self.assertEqual(self.run_window(rows, 1)["alerts"],
                         {"processor_auth_rejected": 1, "runtime_auth_rejected": 1})

    def test_rejects_untrusted_labels_and_bad_input(self):
        rows = [event("processor", 503, "private-marker"), "sofia.crm {",
                event("runtime", 409, "processor_conflict", batch_ref="private-marker"),
                event("crm", 409, ["private-marker"]), "other log"]
        self.assertEqual(self.run_window(rows, 2)["invalid_events"], 4)

    def test_quarantine_alert_without_a_new_customer_message(self):
        log = "WARN sofia.quarantine event=sofia.quarantine reason=dispatch_outcome_unknown batch_ref=" + REF
        report = self.run_window([log, log], 1)
        self.assertEqual(report["alerts"], {"quarantine": 1})
        self.assertEqual(report["matched_batches"], 0)

    def test_t06_grouped_turn_and_recovery(self):
        linked = ["INFO pipeline.turn.started event=sofia.turn reason=started batch_ref=" + REF +
                  " source_ref=" + c*24 for c in "bbc"]
        result = self.run_window(linked + [
            event("runtime", 503, "processor_session_busy", batch_ref=REF),
            "INFO pipeline.turn.completed event=sofia.turn reason=completed batch_ref=" + REF], 0)
        self.assertEqual(result["source_batch_links"], 2)
        self.assertEqual(result["completed_with_transient"], 1)

    def test_processor_logger_suffix(self):
        row = "src.api.a2a_routes - WARNING - " + event("processor", 409,
              "idempotency_in_progress", batch_ref=REF) + " (a2a_routes.py:100)"
        self.assertEqual(self.run_window([row], 0)["observations"],
                         {"sofia.processor.409.idempotency_in_progress": 1})
