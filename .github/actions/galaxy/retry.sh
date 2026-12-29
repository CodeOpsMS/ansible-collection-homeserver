#!/usr/bin/env bash
# For Galaxy reads only. Never retry a publish, lint or test command.
set -euo pipefail
log=$(mktemp)
trap 'rm -f "$log"' EXIT
transient='HTTP (Code: *|Error +)?(429|500|502|503|504)\b|timed out|connection (reset|refused)|temporary failure in name resolution'

for delay in 10 20 40 0; do
  if ansible-galaxy collection "$@" --timeout 30 >"$log" 2>&1; then
    cat "$log"
    exit 0
  else
    status=$?
  fi
  cat "$log" >&2
  if ! grep -Eiq "$transient" "$log"; then
    exit "$status"
  fi
  if (( delay == 0 )); then
    echo 'outage=true' >> "$GITHUB_OUTPUT"
    echo '::warning::Galaxy unavailable after four attempts'
    exit "$status"
  fi
  echo "::warning::Transient Galaxy error. Retrying in ${delay}s"
  sleep "$delay"
done
