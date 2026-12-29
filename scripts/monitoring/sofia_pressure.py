#!/usr/bin/env python3
"""Read only bounded local logs. Never emit log lines, identifiers or credentials."""
import subprocess
import sys
from collections import Counter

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
    if alerts:
        print('sofia-pressure alert=' + ','.join(alerts), file=sys.stderr)
    return int(bool(alerts))


if __name__ == '__main__':
    sys.exit(main())
