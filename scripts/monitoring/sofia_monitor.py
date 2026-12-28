#!/usr/bin/env python3
"""Run the read-only Sofia snapshot and print aggregate counts only."""
import re
import subprocess
import sys
from pathlib import Path


SQL_PATH = Path(__file__).with_name('sofia_monitor.sql')
CONTAINER = 'postgres-tzbydmxtjuilf4xq2gow9gcs'
ROW = re.compile(r'^(active|history)\|([a-z_]+)\|([0-9]+)$')


def main():
    try:
        sql = SQL_PATH.read_text(encoding='utf-8')
        result = subprocess.run(
            ['docker', 'exec', '-i', CONTAINER, 'sh', '-c',
             'exec psql -XqAtw -U "$POSTGRES_USER" -d evocrm'],
            input=sql, capture_output=True, text=True, timeout=30, check=True)
        rows = [line for line in result.stdout.splitlines() if line]
        summaries = []
        alerts = 0
        for line in rows:
            match = ROW.fullmatch(line)
            if not match:
                raise ValueError('invalid aggregate row')
            bucket, reason, count_text = match.groups()
            count = int(count_text)
            summaries.append((bucket, reason, count))
            if bucket == 'active':
                alerts += count
    except (OSError, UnicodeError, ValueError, subprocess.SubprocessError):
        print('sofia-monitor technical_failure', file=sys.stderr)
        return 2

    for bucket, reason, count in summaries:
        print(f'sofia-monitor bucket={bucket} reason={reason} total={count}')
    if not summaries:
        print('sofia-monitor bucket=none reason=none total=0')
    if alerts:
        print(f'sofia-monitor alert_total={alerts}')
        return 1
    print('sofia-monitor alert_total=0')
    return 0


if __name__ == '__main__':
    sys.exit(main())
