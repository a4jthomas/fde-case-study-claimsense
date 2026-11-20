#!/usr/bin/env bash
# Load schema.sql and the three seed CSVs into the local Postgres container.
# Idempotent: drops and recreates the claimsense schema each time.
set -euo pipefail
cd "$(dirname "$0")"

PSQL="docker compose exec -T claimsense-db psql -U claimsense -d claimsense -q -v ON_ERROR_STOP=1"

$PSQL -c "DROP SCHEMA IF EXISTS claimsense CASCADE;"
$PSQL < schema.sql

for t in policies claims documents; do
  $PSQL -c "\copy claimsense.${t} FROM STDIN WITH (FORMAT csv, HEADER true)" < "seed/data/claimsense_${t}.csv"
done

$PSQL -c "SELECT 'policies' t, count(*) FROM claimsense.policies
          UNION ALL SELECT 'claims', count(*) FROM claimsense.claims
          UNION ALL SELECT 'documents', count(*) FROM claimsense.documents;"
