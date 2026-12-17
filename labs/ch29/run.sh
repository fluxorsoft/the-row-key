#!/usr/bin/env bash
# Chapter 29, Bigtable for Cassandra users: the Cassandra to Bigtable proxy adapter in a container, pointed at the
# lab instance; a Python CQL application run unchanged against a real Cassandra and against the proxy; the same
# CQL statements sent to both, sorted into what works, what is refused and what is accepted but behaves
# differently; how the proxy stores a CQL table in Bigtable; sizing a Bigtable instance from a Cassandra cluster.
# Needs Docker (about 2 GB of memory for the containers).
# Run from the repo root: bash labs/ch29/run.sh 2>&1 | tee labs/ch29/run.out.txt
# Everything it creates is removed at the end, also when a step fails: three containers and a network, and on the
# instance the tables cql_payments, cql_counts and schema_mapping.
set -euo pipefail
. "$(dirname "$0")/../../scripts/lib.sh"
cd "$REPO"
export PYTHONPATH="$REPO"
. labs/ch29/docker/containers.sh
hide_project

cleanup() {
  stop_containers
  for t in cql_payments cql_counts schema_mapping; do bt deletetable "$t" >/dev/null 2>&1 || true; done
}
trap 'cleanup; exec >&- 2>&-; wait' EXIT

say "0. the containers: a Cassandra 4.1 node, and the proxy pointed at the instance (keyspace fernhollow)"
stop_containers
ensure_client_image
start_network
start_cassandra
start_proxy
docker ps --filter name=rowkey- --format '{{.Names}}  {{.Image}}  {{.Status}}'
wait_cql rowkey-proxy
wait_cql rowkey-cassandra
echo "tables on the instance now (the proxy made schema_mapping when it started): $(bt ls | tr '\n' ' ')"

say "1. a clean start, then the keyspace: Cassandra needs one created; on the proxy the instance is the keyspace"
cql_py labs/ch29/reset.py rowkey-cassandra rowkey-proxy
docker exec rowkey-cassandra cqlsh -e "CREATE KEYSPACE IF NOT EXISTS fernhollow WITH replication = {'class': 'SimpleStrategy', 'replication_factor': 1}"
echo "cqlsh against the proxy: DESCRIBE KEYSPACES"
docker exec rowkey-cassandra cqlsh rowkey-proxy -e "DESCRIBE KEYSPACES" | tr -s ' \n' ' '; echo

say "2. the same CQL application, first against Cassandra"
cql_py labs/ch29/cql_app.py rowkey-cassandra

say "3. ... then against the proxy, unchanged: only the host name differs"
cql_py labs/ch29/cql_app.py rowkey-proxy
echo "cqlsh against the proxy:"
docker exec rowkey-cassandra cqlsh rowkey-proxy -e "SELECT card_id, paid_at, amount_pence FROM fernhollow.cql_payments WHERE card_id = '1042' LIMIT 2"

say "4. the same statements sent to both servers (refusals are expected)"
cql_py labs/ch29/cql_checks.py

say "5. how the proxy stores the CQL tables in Bigtable: the Python clients"
py labs/ch29/bigtable_side.py

say "6. ... and the same with cbt"
bt ls cql_payments
bt read cql_payments count=1 | cat -v   # cat -v shows the key's binary bytes (^@ is 0x00, M-^? is 0xff)

say "7. TRUNCATE through the proxy"
cql_py labs/ch29/truncate.py

say "8. sizing: the figures on Google's page today, then the calculator"
URL=https://docs.cloud.google.com/bigtable/docs/cloud-bigtable-for-cassandra-users.md.txt
ca=(); [ -n "${ROWKEY_CA_BUNDLE:-}" ] && ca=(--cacert "$ROWKEY_CA_BUNDLE")
page="$(curl -sSL "${ca[@]}" "$URL" | tr -s ' \n' ' ')"
for figure in "capacity of 5 TB" "by 3.5 TB" "5 TB \* .70" "divide that metric by 10,000" "16 TB for each node" "500 rows read"; do
  if grep -qF -- "$figure" <<< "$page"; then echo "found on the page: \"${figure//\\/}\""; else echo "NOT FOUND on the page: \"$figure\""; fi
done
py labs/ch29/sizing.py

say "9. remove the lab's CQL tables (through CQL), the proxy's schema_mapping table, and the containers"
cql_py labs/ch29/reset.py rowkey-cassandra rowkey-proxy
stop_containers
bt deletetable schema_mapping
echo "tables on the instance now: $(bt ls | tr '\n' ' ')"
docker ps -a --filter name=rowkey- --format '{{.Names}}' | grep . || echo "no rowkey- containers left"
