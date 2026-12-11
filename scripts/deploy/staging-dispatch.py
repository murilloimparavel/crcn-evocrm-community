#!/usr/bin/python3
"""Root dispatcher for staging-only deployment operations."""
import os
from pathlib import Path
import sys

ROOT = Path('/data/evocrm-deploy-executor')
if os.geteuid() != 0:
    raise SystemExit(1)
if sys.argv[1:] == ['selective-stage']:
    os.execv('/usr/bin/python3', ['python3', str(ROOT / 'bin/selective-staging.py')])
elif sys.argv[1:] == ['rehearse']:
    os.execv('/usr/bin/python3', ['python3', str(ROOT / 'bin/release-executor.py'), '--rehearse'])
else:
    raise SystemExit('Unsupported staging operation')
