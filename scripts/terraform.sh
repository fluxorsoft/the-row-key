# Terraform in a container, for machines where the provider plugin cannot run natively. Source it after lib.sh.
# Usage: tf <dir> <terraform arguments...>
# It passes a short-lived access token (never written to disk) and, if you set one, your CA bundle.
TF_IMAGE="${TF_IMAGE:-hashicorp/terraform:1.16.5}"
tf() {
  local dir="$1"; shift
  local host_dir="$dir"
  command -v cygpath >/dev/null 2>&1 && host_dir="$(cygpath -w "$dir")"
  local ca=()
  if [ -n "${ROWKEY_CA_BUNDLE:-}" ]; then
    local host_ca="$ROWKEY_CA_BUNDLE"
    command -v cygpath >/dev/null 2>&1 && host_ca="$(cygpath -w "$ROWKEY_CA_BUNDLE")"
    ca=(-v "$host_ca:/certs/ca.pem:ro" -e SSL_CERT_FILE=/certs/ca.pem)
  fi
  GOOGLE_OAUTH_ACCESS_TOKEN="$(gcloud auth print-access-token 2>/dev/null)" MSYS_NO_PATHCONV=1 \
    docker run --rm -i -v "$host_dir:/work" -w /work "${ca[@]}" -e GOOGLE_OAUTH_ACCESS_TOKEN \
    -e TF_VAR_project="$BT_PROJECT" -e TF_IN_AUTOMATION=1 -e TF_CLI_ARGS="-no-color" "$TF_IMAGE" "$@"
}
