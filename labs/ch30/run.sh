#!/usr/bin/env bash
# Chapter 30, migrating to Bigtable: Fernhollow's payments move from a Cassandra table to the book's Bigtable design.
# Translate the model, dual write, bulk copy, validate, a failed write found and repaired, cut over, roll back,
# and the end of dual writes. The target is a temporary table mig_payments on the lab instance, never payments.
# Needs Docker (Cassandra 4.1 in a container, about 1.5 GB of memory).
# Run from the repo root: bash labs/ch30/run.sh 2>&1 | tee labs/ch30/run.out.txt
# Removed at the end, also when a step fails: the Cassandra container, the network and the table mig_payments.
set -euo pipefail
. "$(dirname "$0")/../../scripts/lib.sh"
cd "$REPO"
export PYTHONPATH="$REPO"
. labs/ch29/docker/containers.sh
hide_project
mig() { cql_py labs/ch30/migration.py "$@"; }
set_switch() { printf '{"writes": "%s", "reads": "%s"}\n' "$1" "$2" > labs/ch30/switch.json; echo "SWITCH -> writes: $1, reads: $2"; }
cleanup() {
  set_switch cassandra cassandra > /dev/null
  bt deletetable mig_payments >/dev/null 2>&1 || true
  stop_containers
}
trap 'cleanup; exec >&- 2>&-; wait' EXIT
START=$SECONDS

say "0. a Cassandra 4.1 node in a container, standing in for the bank's old cluster"
stop_containers
ensure_client_image
start_network
start_cassandra
wait_cql rowkey-cassandra
set_switch cassandra cassandra

say "1. the old system: three months of history in Cassandra"
mig load

say "2. before the migration: the application writes to Cassandra and reads from it (10 Dec)"
mig app-write 2026-12-10 2026-12-10
mig app-read 1042

say "3. translate the model: the same payment as a Cassandra row and as a Bigtable row; create the target table"
mig translate

say "4. dual write: every new payment goes to Cassandra first, then to Bigtable; reads stay on Cassandra (11 to 13 Dec)"
set_switch both cassandra
mig app-write 2026-12-11 2026-12-13

say "5. the bulk copy of everything Cassandra holds, while dual writes go on (the overlap is written twice, harmlessly)"
mig copy

say "6. validate: counts, totals and checksums per card, and a sample compared field by field"
mig validate

say "7. a Bigtable write fails during dual write (14 Dec); validation finds it; the card is copied again"
FAILED_KEY="$(py -c "from rowkey import data; print([p for p in data.payments(['2718']) if p.day == '2026-12-14'][0].key.decode())")"
LAB_FAIL_ONE_BIGTABLE_WRITE="$FAILED_KEY" mig app-write 2026-12-14 2026-12-14
mig validate
mig copy 2718
mig validate

say "8. cut over: reads move to Bigtable; writes stay dual, so Cassandra is still complete (15 Dec)"
set_switch both bigtable
mig app-read 1042
mig app-write 2026-12-15 2026-12-15
mig app-read 1042

say "9. roll back: something looks wrong, reads go back to Cassandra; nothing written while cut over is missing"
set_switch both cassandra
mig app-read 1042
echo "... the problem is understood; cut over again"
set_switch both bigtable

say "10. dual writes end: Bigtable only (16 Dec). From here a rollback needs a copy back to Cassandra"
set_switch bigtable bigtable
mig app-write 2026-12-16 2026-12-16
mig app-read 1042
mig validate

say "11. the tools for a real migration (described, not run): checked on Google's pages today"
ca=(); [ -n "${ROWKEY_CA_BUNDLE:-}" ] && ca=(--cacert "$ROWKEY_CA_BUNDLE")
check_page() {
  local url=$1; shift
  local page; page="$(curl -sSL "${ca[@]}" "$url" | tr -s ' \n' ' ')"
  for phrase in "$@"; do
    if grep -qF -- "$phrase" <<< "$page"; then echo "    found: \"$phrase\""; else echo "    NOT FOUND: \"$phrase\""; fi
  done
}
echo "Dataflow template Cassandra to Bigtable (dataflow/docs/guides/templates/provided/cassandra-to-bigtable):"
check_page https://docs.cloud.google.com/dataflow/docs/guides/templates/provided/cassandra-to-bigtable.md.txt \
  "short downtime is acceptable" "The target Bigtable table must exist before running the pipeline" \
  "Cassandra_To_Cloud_Bigtable" "rowKeySeparator" "writetimeCassandraColumnSchema"
echo "Zero downtime with the proxy (bigtable/docs/migrate-from-cassandra):"
check_page https://docs.cloud.google.com/bigtable/docs/migrate-from-cassandra.md.txt \
  "Zero Downtime Migration (ZDM) proxy tool" "Cassandra data migrator" "Enable dual writes to Cassandra and Bigtable" \
  "Validate your migration"

say "12. clean up: the target table, the switch back to its starting value, the container"
mig drop
cleanup
echo "tables on the instance now: $(bt ls | tr '\n' ' ')"
docker ps -a --filter name=rowkey- --format '{{.Names}}' | grep . || echo "no rowkey- containers left"
echo "the whole lab took $((SECONDS - START)) s"
