#!/usr/bin/env bash
# Verification for chapter 29, section 29.6: does a schema change made through one proxy reach a second proxy on
# the same instance and keyspace, and when? Two proxy containers (rowkey-proxy-a, rowkey-proxy-b) from the lab's
# image, on the lab's Docker network; both are removed at the end, with the network and the proxy's tables.
#   bash labs/verify/run_ch29_two_proxies.sh 2>&1 | tee labs/verify/run_ch29_two_proxies.out.txt
set -euo pipefail
. "$(dirname "$0")/../../scripts/lib.sh"
cd "$REPO"
export PYTHONPATH="$REPO"
. labs/ch29/docker/containers.sh
hide_project
cleanup() {
  docker rm -f rowkey-proxy-a rowkey-proxy-b >/dev/null 2>&1 || true
  stop_containers
  for t in vfy_schema schema_mapping; do bt deletetable "$t" >/dev/null 2>&1 || true; done
}
trap 'cleanup; exec >&- 2>&-; wait' EXIT
# One at a time: started at the same moment, the second proxy exits with "schema_mapping is still being created"
# (run_ch29_two_proxies.first.out.txt), so B starts only once A answers.
start_one() {
  mapfile -t env < <(google_env)
  docker run -d --name "rowkey-proxy-$1" --network "$NET" --memory 256m "${env[@]}" "$PROXY_IMAGE" \
    --project-id "$BT_PROJECT" --instance-id "$BT_INSTANCE" --keyspace-id fernhollow --log-level info >/dev/null
}

say "0. two proxies from the same image ($PROXY_IMAGE), same instance, same keyspace fernhollow"
cleanup
ensure_client_image
start_network
start_one a
wait_cql rowkey-proxy-a
start_one b
wait_cql rowkey-proxy-b
echo "proxy version in the image's log: $(docker logs rowkey-proxy-a 2>&1 | grep -io -m1 'version[^,}]*' || echo 'not printed')"
echo "what each proxy says about metadata refresh when it starts:"
for p in a b; do docker logs "rowkey-proxy-$p" 2>&1 | grep -i -m2 'refresh' | sed "s/^/  $p: /" || echo "  $p: nothing about refresh"; done

say "1. schema changes through A, used through B"
cql_py labs/verify/two_proxies.py

say "2. B's log lines about refreshes and schema (the last few)"
docker logs rowkey-proxy-b 2>&1 | grep -iE 'refresh|schema|vfy_schema' | tail -8 | cut -c1-300 || true

say "3. remove the containers, the network and the proxy's tables"
cleanup
docker ps -a --filter name=rowkey- --format '{{.Names}}' | grep . || echo "no rowkey- containers left"
docker network ls --format '{{.Name}}' | grep -x rowkey-net || echo "no rowkey-net network left"
echo "tables on the instance now: $(bt ls | tr '\n' ' ')"
