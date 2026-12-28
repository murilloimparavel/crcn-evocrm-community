"""One read-only snapshot. Uses standard libpq environment, never prints raw errors."""
import argparse
import json
from pathlib import Path
import subprocess
import sys


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--sla-minutes', type=int, default=10)
    parser.add_argument('--lookback-days', type=int, default=45)
    args = parser.parse_args()
    if not 1 <= args.sla_minutes <= 1440 or not 1 <= args.lookback_days <= 365:
        parser.error('sla must be 1..1440 minutes and lookback 1..365 days')
    try:
        result = subprocess.run(
            ['psql', '-XqAtw', '-v', f'sla_minutes={args.sla_minutes}',
             '-v', f'lookback_days={args.lookback_days}', '-f', str(Path(__file__).with_suffix('.sql'))],
            capture_output=True, check=True, timeout=20, text=True)
        rows = [json.loads(line) for line in result.stdout.splitlines()]
    except (OSError, subprocess.SubprocessError, ValueError):
        print('sofia_unanswered: snapshot unavailable', file=sys.stderr)
        return 2
    alerts = sum(row.get('bucket', 'active') == 'active' for row in rows)
    print(json.dumps({'alerts': alerts, 'conversations': rows}))
    return int(bool(alerts))


if __name__ == '__main__':
    sys.exit(main())
