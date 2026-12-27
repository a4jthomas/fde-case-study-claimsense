#!/usr/bin/env bash
# Triage every claim that each adjuster's agent key may see, with the Bedrock brain, recording the results through the API.
# Run on the server, from anywhere:  bash deploy/aws/triage-all.sh [keys-file]
#
# The keys file has one `adjuster=agent-key` per line (default deploy/aws/agent-keys.env, git-ignored; keep it chmod 600):
#     alice=clmsn_...
#     bob=clmsn_...
# Each key is an `agent` role key (minted with: ... keys --adjuster NAME --role agent), so each agent only reaches that
# adjuster's claims: the API refuses the rest before the agent or the model sees anything. Keys are passed to the
# container through the environment, never on a command line.
set -euo pipefail
cd "$(dirname "$0")/../.."

KEYS_FILE="${1:-deploy/aws/agent-keys.env}"
BRAIN="${BRAIN:-bedrock}"
COMPOSE=(docker compose -f deploy/aws/docker-compose.prod.yml --env-file deploy/aws/.env)

[ -f "$KEYS_FILE" ] || { echo "No keys file at $KEYS_FILE (see the header of this script)." >&2; exit 2; }

failed=0
while IFS='=' read -r name key || [ -n "$name" ]; do
  name="${name//[[:space:]]/}"; key="${key//[[:space:]]/}"
  case "$name" in ''|\#*) continue ;; esac
  [ -n "$key" ] || { echo "skipping $name: no key" >&2; continue; }

  claims="$(CLAIMSENSE_API_KEY="$key" "${COMPOSE[@]}" run --rm -T -e CLAIMSENSE_API_KEY agent list --api </dev/null | grep -E '^CLM-' || true)"
  [ -n "$claims" ] || { echo "== $name: no claims visible (check the key)" >&2; failed=1; continue; }

  echo "== $name: $(echo "$claims" | wc -l | tr -d ' ') claims, brain=$BRAIN"
  while read -r claim; do
    if CLAIMSENSE_API_KEY="$key" "${COMPOSE[@]}" run --rm -T -e CLAIMSENSE_API_KEY agent run --claim "$claim" --brain "$BRAIN" --api --write >/dev/null </dev/null; then
      echo "   ok      $claim"
    else
      echo "   FAILED  $claim (exit $?)" >&2
      failed=1
    fi
  done <<< "$claims"
done < "$KEYS_FILE"

# docker compose run reads stdin, so every call in the loops above gets </dev/null. Without it the first call swallows
# the rest of the keys file and the claims list, and only one claim is triaged.
# The agent's own audit log must still be an intact chain.
"${COMPOSE[@]}" run --rm -T agent audit verify || failed=1
exit "$failed"
