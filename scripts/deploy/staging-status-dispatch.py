#!/usr/bin/python3
"""Root dispatcher for one read-only staging status command."""
import os
from pathlib import Path
import sys

ROOT = Path('/data/evocrm-deploy-executor')
if os.geteuid() != 0 or sys.argv[1:]:
    raise SystemExit(1)
os.execv('/usr/bin/python3', ['/usr/bin/python3', str(ROOT / 'bin/staging-status.py')])
