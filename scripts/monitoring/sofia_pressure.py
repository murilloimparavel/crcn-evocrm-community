#!/usr/bin/env python3
"""Read only bounded local logs. Never emit log lines, identifiers or credentials."""
import subprocess
import sys
from collections import Counter
from pathlib import Path

STACK = 'tzbydmxtjuilf4xq2gow9gcs'
LIMITS = dict(pool_timeout=1, limiter_failure=1, history_429=3, agent_401=1,
              unknown_outcome=1, service_503=2)


def measure(service, lines):
    result = Counter()
    for line in lines:
        if service == 'processor':
            if 'QueuePool limit' in line:
                result['pool_timeout'] += 1
            if '/sessions/' in line and '/events' in line and 'HTTP/1.1" 429' in line:
                result['history_429'] += 1
            if '/a2a/' in line and 'HTTP/1.1" 401' in line:
                result['agent_401'] += 1
            if '/a2a/' in line and 'HTTP/1.1" 503' in line:
                result['service_503'] += 1
        elif service == 'crm_sidekiq':
            if '[SessionSync]' in line and ('Invalid rate-limit' in line or 'Limiter unavailable' in line):
                result['limiter_failure'] += 1
        elif service == 'bot_runtime' and 'event=sofia.quarantine' in line:
            result['unknown_outcome'] += 1
    return result


def delivery_summary():
    sql = Path(__file__).with_name('sofia_delivery.sql').read_text()
    result = subprocess.run(
        ['docker', 'exec', '-i', f'postgres-{STACK}', 'sh', '-c',
         'exec psql -XqAtw -v ON_ERROR_STOP=1 -U "$POSTGRES_USER" -d evocrm'],
        input=sql, capture_output=True, text=True, timeout=8, check=True)
    counts = dict.fromkeys(('sent', 'delivered', 'read', 'failed', 'left_bot', 'waiting', 'waiting_over_5m'), 0)
    for line in result.stdout.splitlines():
        key, _, value = line.partition('|')
        if key not in counts or not value.isdigit():
            raise ValueError('Unexpected summary')
        counts[key] = int(value)
    return counts


def main():
    counts = Counter()
    for service in ('processor', 'crm_sidekiq', 'bot_runtime'):
        try:
            data = subprocess.run(
                ['docker', 'logs', '--since', '3m', '--tail', '15000', f'evocrm_{service}-{STACK}'],
                stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=10, check=True,
                text=True, errors='replace')
            counts.update(measure(service, data.stdout.splitlines()))
        except (OSError, subprocess.SubprocessError):
            print(f'sofia-pressure monitor_failure service={service}', file=sys.stderr)
            return 2
    alerts = [name for name, limit in LIMITS.items() if counts[name] >= limit]
    print('sofia-pressure ' + ' '.join(f'{key}={counts[key]}' for key in LIMITS), flush=True)
    try:
        delivery = delivery_summary()
    except (ValueError, OSError, subprocess.SubprocessError):
        print('sofia-pressure delivery_check_failed', file=sys.stderr)
        return 2
    print('sofia-delivery ' + ' '.join(f'{key}={n}' for key, n in delivery.items()), flush=True)
    alerts.extend(key for key in ('failed', 'waiting_over_5m') if delivery[key])
    if alerts:
        print('sofia-pressure alert=' + ','.join(alerts), file=sys.stderr)
    return int(bool(alerts))


if __name__ == '__main__':
    sys.exit(main())
