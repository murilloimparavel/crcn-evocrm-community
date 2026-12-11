#!/bin/sh
set -eu
case "${SSH_ORIGINAL_COMMAND:-}" in
  staging-status) exec /usr/bin/sudo -n /usr/local/sbin/evocrm-staging-status-dispatch ;;
  *) printf '%s\n' 'Unsupported staging monitor operation' >&2; exit 1 ;;
esac
