# Containers for chapters 29 and 30. Source it after scripts/lib.sh, do not run it.
# Every container is named rowkey-..., has a memory limit, and is removed by stop_containers.
NET=rowkey-net
PROXY_IMAGE=rowkey-cassandra-proxy:lab     # labs/ch29/docker/build_proxy.sh
CLIENT_IMAGE=rowkey-cql-client:lab
CASSANDRA_IMAGE=cassandra:4.1
# Git Bash on Windows: leave container paths alone in docker commands (and only there)
docker() { MSYS_NO_PATHCONV=1 command docker "$@"; }

# A host path in the form docker wants (C:/... on Windows, unchanged elsewhere)
hostpath() { if command -v cygpath >/dev/null; then cygpath -m "$1"; else printf '%s' "$1"; fi; }

# Your application default credentials (gcloud auth application-default login): mounted read-only, never copied
if [ -z "${ADC_FILE:-}" ]; then
  if [ -n "${APPDATA:-}" ]; then ADC_FILE="$APPDATA/gcloud/application_default_credentials.json"
  else ADC_FILE="$HOME/.config/gcloud/application_default_credentials.json"; fi
fi
[ -f "$ADC_FILE" ] || { echo "No application default credentials: run gcloud auth application-default login" >&2; exit 1; }

# Google credentials and, if you need one, the CA bundle, for any container that calls Google APIs
google_env() {
  local args=(-v "$(hostpath "$ADC_FILE"):/adc.json:ro" -e GOOGLE_APPLICATION_CREDENTIALS=/adc.json
              -e "GOOGLE_CLOUD_QUOTA_PROJECT=$BT_PROJECT" -e "BT_PROJECT=$BT_PROJECT" -e "BT_INSTANCE=$BT_INSTANCE")
  if [ -n "${ROWKEY_CA_BUNDLE:-}" ]; then
    args+=(-v "$(hostpath "$ROWKEY_CA_BUNDLE"):/ca.pem:ro" -e SSL_CERT_FILE=/ca.pem -e GRPC_DEFAULT_SSL_ROOTS_FILE_PATH=/ca.pem)
  fi
  printf '%s\n' "${args[@]}"
}

stop_containers() {
  docker rm -f rowkey-proxy rowkey-cassandra >/dev/null 2>&1 || true
  docker network rm "$NET" >/dev/null 2>&1 || true
}

start_network() { docker network inspect "$NET" >/dev/null 2>&1 || docker network create "$NET" >/dev/null; }

# The proxy, pointed at the lab instance: the instance becomes the keyspace "fernhollow"
start_proxy() {
  docker image inspect "$PROXY_IMAGE" >/dev/null 2>&1 || bash "$REPO/labs/ch29/docker/build_proxy.sh"
  mapfile -t env < <(google_env)
  docker run -d --name rowkey-proxy --network "$NET" --memory 256m "${env[@]}" "$PROXY_IMAGE" \
    --project-id "$BT_PROJECT" --instance-id "$BT_INSTANCE" --keyspace-id fernhollow --log-level error >/dev/null
}

# A real Cassandra, one node, small heap. Materialized views are switched on (Cassandra 4.1 ships with them
# off, as experimental), so that the comparison with the proxy is fair.
start_cassandra() {
  docker run -d --name rowkey-cassandra --network "$NET" --memory 1536m -e MAX_HEAP_SIZE=512M -e HEAP_NEWSIZE=128M \
    -e CASSANDRA_CLUSTER_NAME=fernhollow-old --entrypoint bash "$CASSANDRA_IMAGE" -c \
    "sed -i 's/^materialized_views_enabled: false/materialized_views_enabled: true/' /etc/cassandra/cassandra.yaml && exec docker-entrypoint.sh cassandra -f" >/dev/null
}

# Wait until a CQL server answers (the client container tries to connect)
wait_cql() {
  local host=$1 start=$SECONDS
  for _ in $(seq 1 60); do
    if cql_py -c "from cassandra.cluster import Cluster; Cluster(['$host'], protocol_version=4).connect()" >/dev/null 2>&1; then
      echo "$host answers CQL ($((SECONDS - start)) s after the wait began)"; return 0
    fi
    sleep 5
  done
  echo "$host did not answer CQL in 5 minutes" >&2; docker logs --tail 20 "rowkey-${host#rowkey-}" >&2; return 1
}

# Python in the client container, with the repository mounted at /lab (variables named LAB_... are passed in)
cql_py() {
  mapfile -t env < <(google_env)
  for v in $(compgen -e | grep '^LAB_' || true); do env+=(-e "$v=${!v}"); done
  docker run --rm --name "rowkey-client-$$-$RANDOM" --network "$NET" --memory 512m "${env[@]}" \
    -v "$(hostpath "$REPO"):/lab" "$CLIENT_IMAGE" python -W ignore "$@"
}

ensure_client_image() {
  docker image inspect "$CLIENT_IMAGE" >/dev/null 2>&1 && return 0
  local secret=(); [ -n "${ROWKEY_CA_BUNDLE:-}" ] && secret=(--secret "id=ca,src=$ROWKEY_CA_BUNDLE")
  DOCKER_BUILDKIT=1 docker build -q -t "$CLIENT_IMAGE" "${secret[@]}" -f "$REPO/labs/ch29/docker/client.Dockerfile" "$REPO/labs/ch29/docker" >/dev/null
}
