#!/usr/bin/env python3
"""Aggregate a bounded window of Sofia events. Never echo source records."""
import json
import re
import sys
from collections import Counter, defaultdict

SOURCES = {
    "sofia.crm": "source_ref",
    "sofia.blocked": "source_ref",
    "sofia.processor": "batch_ref",
    "sofia.runtime": "batch_ref",
    "sofia.quarantine": "batch_ref",
    "sofia.turn": "batch_ref",
}
REASONS = set("""
legacy_pending turn_quarantined unknown_blocked authentication_rejected auth_unexpected_error
dispatch_outcome_unknown result_save_unknown completion_outcome_unknown attempt_limit
session_busy idempotency_storage_unavailable idempotency_payload_mismatch
idempotency_in_progress idempotency_expired idempotency_state_unknown
missing_credential invalid_agent_api_key agent_api_key_validation_unavailable
invalid_or_expired_token auth_service_unavailable auth_network_error
processor_http_permanent processor_unauthorized processor_session_busy
processor_outcome_unknown processor_conflict processor_rate_limited
""".split())
TRANSIENT = {"session_busy", "idempotency_in_progress", "processor_session_busy", "processor_rate_limited"}


def decode(line):
    """Accept JSON events, prefixed logger JSON or the runtime's default slog."""
    line = line.strip()
    if len(line) > 65536:
        return None
    if line.startswith("{"):
        record = json.loads(line)
    elif re.search(r'\b(?:sofia\.(?:runtime|blocked|quarantine)|pipeline\.turn\.(?:started|completed)) event=sofia\.', line):
        record = dict(re.findall(r'(?:^| )(\w+)=([^ ]+)', line))
        if record.get("status", "").isdigit():
            record["status"] = int(record["status"])
    else:
        start = line.find("{")
        if start < 0:
            return None
        record = json.loads(re.sub(r" \((?:a2a_routes|evo_auth)\.py:\d+\)$", "", line[start:]))
    return record if isinstance(record, dict) else None


def summarize(lines):
    counts, alerts, seen = Counter(), Counter(), defaultdict(set)
    rejected = 0
    incidents = set()
    linked, completed, transient = set(), set(), set()
    for line in lines:
        if "sofia." not in line:
            continue
        try:
            row = decode(line)
            if not row:
                raise ValueError
            event = row["event"]
            status = row.get("status")
            ref_kind = SOURCES[event]
            if event == "sofia.turn":
                batch = row["batch_ref"]
                if not re.fullmatch("[a-f0-9]{24}", batch):
                    raise ValueError
                if row["reason"] == "completed":
                    completed.add(batch)
                elif row["reason"] == "started" and re.fullmatch("[a-f0-9]{24}", row["source_ref"]):
                    linked.add((row["source_ref"], batch))
                else:
                    raise ValueError
                continue
            if event == "sofia.quarantine":
                status = "review"
            elif type(status) is not int or not 400 <= status <= 599:
                raise ValueError
            reason = row["reason"]
            if reason not in REASONS:
                raise ValueError
            ref = row.get(ref_kind)
            if (ref is not None or event != "sofia.processor") and not re.fullmatch("[a-f0-9]{24}", ref):
                raise ValueError
        except (ValueError, KeyError, TypeError, RecursionError):
            rejected += 1
            continue
        counts[f"{event}.{status}.{reason}"] += 1
        if ref:
            seen[ref_kind, ref].add(event)
        if event == "sofia.quarantine":
            kind = "quarantine"
        elif event in ("sofia.crm", "sofia.blocked"):
            kind = "turn_blocked"
        elif status == 401:
            kind = "runtime_auth_rejected" if event == "sofia.runtime" else "processor_auth_rejected"
        elif reason in TRANSIENT:
            if ref:
                transient.add(ref)
            continue
        elif status == 409:
            kind = "conflict"
        else:
            kind = "check_processor"
        key = (kind, ref_kind, ref)
        if not ref or key not in incidents:
            alerts[kind] += 1
        if ref:
            incidents.add(key)
    return {
        "observations": dict(counts),
        "alerts": dict(alerts),
        "invalid_events": rejected,
        "source_batch_links": len(linked),
        "completed_batches": len(completed),
        "completed_with_transient": len(completed & transient),
        "matched_sources": sum(k == "source_ref" and len(v) == 2 for (k, _), v in seen.items()),
        "matched_batches": sum({"sofia.runtime", "sofia.processor"} <= v for v in seen.values()),
    }


if __name__ == "__main__":
    result = summarize(sys.stdin)
    print(json.dumps(result, sort_keys=True))
    sys.exit(2 if result["invalid_events"] else int(bool(result["alerts"])))
