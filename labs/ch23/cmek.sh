#!/usr/bin/env bash
# Chapter 23, customer-managed encryption keys (CMEK). Run by labs/ch21/run.sh around its PAID instance:
#   key     create the key ring and key in London, let Bigtable's service agent use the key
#   show    what the instance and a table report about their encryption
#   disable disable the key version, then watch what reads do for a few minutes, then enable it again
#   destroy schedule the key version for destruction (the ring and the key name stay: they cannot be deleted)
set -euo pipefail
. "$(dirname "$0")/../../scripts/lib.sh"
cd "$REPO"
export PYTHONPATH="$REPO" BT_INSTANCE="${BT_INSTANCE_PAID:-rowkey-perf}"
hide_project
RING=rowkey-ring KEY=rowkey-cmek LOC=europe-west2
mask() { sed -E 's/[A-Za-z0-9._%+-]+@(gmail|googlemail)\.com/your-account/g; s/service-[0-9]+@/service-PROJECT_NUMBER@/g'; }
kms() { gcloud kms "$@" --project "$BT_PROJECT" 2>&1 | mask; }

case "$1" in
key)
  say "1. a key ring and a key in London, the same region as the cluster"
  gcloud kms keyrings describe "$RING" --location "$LOC" --project "$BT_PROJECT" >/dev/null 2>&1 \
    || kms keyrings create "$RING" --location "$LOC"
  if ! gcloud kms keys describe "$KEY" --keyring "$RING" --location "$LOC" --project "$BT_PROJECT" >/dev/null 2>&1; then
    # one day between "destroy" and the key material really going (the default is 30 days)
    kms keys create "$KEY" --keyring "$RING" --location "$LOC" --purpose encryption --destroy-scheduled-duration 1d
  fi
  if [ "$(gcloud kms keys versions describe 1 --key "$KEY" --keyring "$RING" --location "$LOC" --project "$BT_PROJECT" --format='value(state)')" = DESTROY_SCHEDULED ]; then
    echo "version 1 was scheduled for destruction by an earlier run: restore it and enable it again"
    kms keys versions restore 1 --key "$KEY" --keyring "$RING" --location "$LOC" --format="value(state)"
    kms keys versions enable 1 --key "$KEY" --keyring "$RING" --location "$LOC" --format="value(state)"
  fi
  kms keys describe "$KEY" --keyring "$RING" --location "$LOC" \
    --format="yaml(name.basename(),purpose,primary.state,primary.protectionLevel,primary.algorithm,destroyScheduledDuration)"
  say "2. Bigtable's service agent may encrypt and decrypt with this key (and nothing else)"
  AGENT="$(gcloud beta services identity create --service=bigtableadmin.googleapis.com --project "$BT_PROJECT" --format='value(email)' 2>/dev/null)"
  kms keys add-iam-policy-binding "$KEY" --keyring "$RING" --location "$LOC" \
    --member "serviceAccount:$AGENT" --role roles/cloudkms.cryptoKeyEncrypterDecrypter --format="value(bindings[0].role)"
  kms keys get-iam-policy "$KEY" --keyring "$RING" --location "$LOC" --format="table(bindings.role,bindings.members)"
  ;;
show)
  say "3. what Bigtable reports: the cluster's key, and each table's encryption state"
  py labs/ch23/encryption.py show
  ;;
disable)
  say "4. disable the key version and watch the instance (reads every 15 s for up to 5 minutes)"
  kms keys versions disable 1 --key "$KEY" --keyring "$RING" --location "$LOC" --format="value(state)"
  py labs/ch23/encryption.py watch || true
  kms keys versions enable 1 --key "$KEY" --keyring "$RING" --location "$LOC" --format="value(state)"
  ;;
destroy)
  say "5. schedule the key version for destruction"
  kms keys versions destroy 1 --key "$KEY" --keyring "$RING" --location "$LOC" --format="yaml(state,destroyTime)"
  kms keys versions list --key "$KEY" --keyring "$RING" --location "$LOC" --format="table(name.basename(),state,destroyTime)"
  echo "(a key ring and a key name are permanent in Cloud KMS: only the versions, which hold the key material, go)"
  ;;
esac
