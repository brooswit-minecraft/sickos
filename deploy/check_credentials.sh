#!/usr/bin/env bash
# Never print the credential contents. Fail before the private bundle is built.
set -euo pipefail
fail() { printf '::error::%s\n' "$1" >&2; exit 1; }
[[ "${HOST:-}" =~ ^[A-Za-z0-9.-]+$ ]] || fail 'Missing or invalid SICKOS_DEPLOY_HOST environment variable'
[[ "${USER:-}" =~ ^[a-z_][a-z0-9_-]*$ ]] || fail 'Missing or invalid SICKOS_DEPLOY_USER environment variable'
[[ "${PORT:-}" =~ ^[0-9]{1,5}$ ]] && (( 10#$PORT >= 1 && 10#$PORT <= 65535 )) || fail 'Invalid SICKOS_DEPLOY_PORT environment variable'
[[ -n "${SSH_KEY:-}" ]] || fail 'Missing protected environment secret SICKOS_DEPLOY_SSH_KEY; verify the selected environment and trigger a fresh run'
[[ -n "${KNOWN_HOSTS:-}" ]] || fail 'Missing protected environment secret SICKOS_DEPLOY_KNOWN_HOSTS; verify the selected environment and trigger a fresh run'
