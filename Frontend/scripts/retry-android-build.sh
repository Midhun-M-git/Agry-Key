#!/usr/bin/env bash
# Keep the original Gradle diagnostics and exit code. Only retry rate limits
# or temporary server failures when resolving Maven dependencies.
set -euo pipefail
log=$(mktemp)
trap 'rm -f "$log"' EXIT
for delay in 30 90 0; do
  if "$@" 2>&1 | tee "$log"; then
    exit 0
  else
    status=$?
  fi
  if [[ "$delay" == 0 ]] || ! grep -Eq 'Could not (GET|HEAD).*https://(repo.maven.apache.org|dl.google.com)/.*Received status code (429|502|503|504)( |$)' "$log"; then
    exit "$status"
  fi
  echo "::warning::Dependency service temporarily unavailable. Retrying in ${delay}s."
  sleep "$delay"
done
