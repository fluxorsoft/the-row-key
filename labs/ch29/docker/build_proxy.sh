#!/usr/bin/env bash
# Build the proxy image rowkey-cassandra-proxy:lab from Google's source at a fixed commit.
# Run from the repo root: bash labs/ch29/docker/build_proxy.sh   (about two minutes; once is enough)
set -euo pipefail
. "$(dirname "$0")/../../../scripts/lib.sh"
REPO_URL=https://github.com/GoogleCloudPlatform/cloud-bigtable-ecosystem
COMMIT=d552c21   # proxy v0.2.3, 2026-12-08: the version the book was tested with
WORK="$(mktemp -d)"; trap 'rm -rf "$WORK"' EXIT
git_() { if [ -n "${ROWKEY_CA_BUNDLE:-}" ]; then git -c http.sslCAInfo="$ROWKEY_CA_BUNDLE" "$@"; else git "$@"; fi; }
git_ clone --quiet --filter=blob:none --no-checkout "$REPO_URL" "$WORK/src"
git_ -C "$WORK/src" sparse-checkout set cassandra-bigtable-migration-tools/cassandra-bigtable-proxy
git_ -C "$WORK/src" checkout --quiet "$COMMIT"
SRC="$WORK/src/cassandra-bigtable-migration-tools/cassandra-bigtable-proxy"
secret=(); [ -n "${ROWKEY_CA_BUNDLE:-}" ] && secret=(--secret "id=ca,src=$ROWKEY_CA_BUNDLE")
DOCKER_BUILDKIT=1 docker build -q -t rowkey-cassandra-proxy:lab "${secret[@]}" \
  -f "$REPO/labs/ch29/docker/proxy.Dockerfile" "$SRC"
echo "built rowkey-cassandra-proxy:lab from $REPO_URL at $COMMIT"
