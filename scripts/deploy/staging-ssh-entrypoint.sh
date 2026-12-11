#!/bin/sh
set -eu
case "${SSH_ORIGINAL_COMMAND:-}" in
  selective-stage) exec /usr/bin/sudo -n /usr/local/sbin/evocrm-staging-dispatch selective-stage ;;
  rehearse) exec /usr/bin/sudo -n /usr/local/sbin/evocrm-staging-dispatch rehearse ;;
  *) printf '%s\n' 'Unsupported staging operation' >&2; exit 1 ;;
esac
