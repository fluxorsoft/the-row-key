# Shared by every lab script: settings from .env, a few helpers. Source it, do not run it.
REPO="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
[ -f "$REPO/.env" ] || { echo "No .env found: copy .env.example to .env and fill it in." >&2; exit 1; }
set -a; . "$REPO/.env"; set +a
[ -n "${GCLOUD_CONFIG:-}" ] && export CLOUDSDK_ACTIVE_CONFIG_NAME="$GCLOUD_CONFIG"
# Client libraries bill API quota to this project (matters when you sign in as a user, not a service account)
export GOOGLE_CLOUD_QUOTA_PROJECT="$BT_PROJECT"
if [ -n "${ROWKEY_CA_BUNDLE:-}" ]; then
  export GRPC_DEFAULT_SSL_ROOTS_FILE_PATH="$ROWKEY_CA_BUNDLE" REQUESTS_CA_BUNDLE="$ROWKEY_CA_BUNDLE"
fi
if [ -x "$REPO/.venv/Scripts/python.exe" ]; then PY="$REPO/.venv/Scripts/python.exe"; else PY="$REPO/.venv/bin/python"; fi

say() { printf '\n== %s\n' "$*"; }
py()  { "$PY" -W ignore "$@"; }
# cbt, pointed at the lab instance; its "creds flag unset" notice is noise
bt()  { cbt -project "$BT_PROJECT" -instance "$BT_INSTANCE" "$@" 2> >(grep -v "creds flag unset" >&2); }
# Everything a lab prints goes through this, so a recorded output never carries your project id
hide_project() {
  local unbuffered=-l; sed --version >/dev/null 2>&1 && unbuffered=-u   # GNU sed says -u, BSD sed says -l
  exec > >(sed "$unbuffered" "s/$BT_PROJECT/your-project-id/g") 2>&1
  trap 'exec >&- 2>&-; wait' EXIT
}
export PYTHONIOENCODING=utf-8
