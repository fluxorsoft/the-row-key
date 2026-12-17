# Chapter 21: a load generator next to the instance. Source it after lib.sh; it defines:
#   loadgen_up       a bucket, a network with private Google access, a service account, a small Spot VM in London
#   remote <args>    run labs/ch21/loadtest.py on the VM with these arguments and print its output
#   loadgen_down     delete all of it again
# The VM has no public address and no SSH: it reaches Bigtable and Cloud Storage through private Google access,
# installs nothing from the internet (the Python packages come from the bucket) and takes its work from the bucket.
LG_ZONE=europe-west2-b
LG_BUCKET="$BT_PROJECT-rowkey-ch21"
LG_SA="rowkey-loadgen@$BT_PROJECT.iam.gserviceaccount.com"
LG_MACHINE="${LG_MACHINE:-e2-standard-4}"
LG_N=0

loadgen_up() {
  local wheels="${TMPDIR:-/tmp}/rowkey-wheels"
  if [ ! -d "$wheels" ]; then   # Linux wheels for the VM's Python 3.11, downloaded here once
    local cert=(); [ -n "${ROWKEY_CA_BUNDLE:-}" ] && cert=(--cert "$ROWKEY_CA_BUNDLE")
    "$PY" -m pip download -q "${cert[@]}" --only-binary=:all: --platform manylinux2014_x86_64 --platform manylinux_2_17_x86_64 \
      --platform manylinux_2_28_x86_64 --python-version 3.11 --implementation cp -d "$wheels" google-cloud-bigtable==2.52.0
  fi
  gcloud storage buckets create "gs://$LG_BUCKET" --project "$BT_PROJECT" --location europe-west2 --uniform-bucket-level-access -q 2>/dev/null || true
  (cd "$wheels" && gcloud storage cp -q ./*.whl "gs://$LG_BUCKET/wheels/") >/dev/null 2>&1
  gcloud storage cp -q rowkey/*.py "gs://$LG_BUCKET/code/rowkey/" >/dev/null 2>&1
  gcloud storage cp -q labs/ch21/loadtest.py labs/ch21/vm_agent.py "gs://$LG_BUCKET/code/" >/dev/null 2>&1
  echo "bucket gs://$LG_BUCKET: $(gcloud storage ls "gs://$LG_BUCKET/wheels/" | wc -l) wheels and the load test"
  gcloud compute networks create rowkey-net --project "$BT_PROJECT" --subnet-mode custom -q >/dev/null 2>&1
  gcloud compute networks subnets create rowkey-subnet --project "$BT_PROJECT" --network rowkey-net --region europe-west2 \
    --range 10.91.0.0/24 --enable-private-ip-google-access -q >/dev/null 2>&1
  echo "network rowkey-net, subnet 10.91.0.0/24 with private Google access (no NAT, no firewall rule opened)"
  gcloud iam service-accounts create rowkey-loadgen --project "$BT_PROJECT" --display-name "ch21 load generator" -q >/dev/null 2>&1 || true
  sleep 10
  gcloud storage buckets add-iam-policy-binding "gs://$LG_BUCKET" --member "serviceAccount:$LG_SA" --role roles/storage.objectAdmin -q >/dev/null 2>&1
  gcloud bigtable instances add-iam-policy-binding "$BT_INSTANCE" --project "$BT_PROJECT" --member "serviceAccount:$LG_SA" \
    --role roles/bigtable.user -q >/dev/null 2>&1
  echo "service account rowkey-loadgen: objectAdmin on the bucket, bigtable.user on $BT_INSTANCE (nothing on the project)"
  cat > "${TMPDIR:-/tmp}/rowkey-startup.sh" <<EOS
#!/bin/bash
mkdir -p /opt/lt && cd /opt/lt
gcloud storage cp -q -r gs://$LG_BUCKET/wheels gs://$LG_BUCKET/code .
python3 -c "import zipfile, glob; [zipfile.ZipFile(w).extractall('/opt/lt/site') for w in glob.glob('/opt/lt/wheels/*.whl')]"
export PYTHONPATH=/opt/lt/site:/opt/lt/code BT_PROJECT=$BT_PROJECT BT_INSTANCE=$BT_INSTANCE
nohup python3 /opt/lt/code/vm_agent.py $LG_BUCKET > /var/log/rowkey-agent.log 2>&1 &
EOS
  gcloud compute instances create rowkey-loadgen --project "$BT_PROJECT" --zone "$LG_ZONE" --machine-type "$LG_MACHINE" \
    --provisioning-model SPOT --instance-termination-action DELETE --no-address --subnet rowkey-subnet \
    --service-account "$LG_SA" --scopes cloud-platform --image-family debian-12 --image-project debian-cloud \
    --metadata-from-file startup-script="${TMPDIR:-/tmp}/rowkey-startup.sh" -q >/dev/null 2>&1
  date -u +"VM rowkey-loadgen ($LG_MACHINE, Spot, no public address) created %H:%M UTC; waiting for it to report ready"
  for _ in $(seq 60); do
    gcloud storage cat "gs://$LG_BUCKET/ready" 2>/dev/null && return 0
    sleep 10
  done
  echo "the VM did not report ready in 10 minutes"; return 1
}

remote() {
  LG_N=$(date +%s%N | cut -c1-13)
  local name; name="cmd$LG_N.json"
  "$PY" -c "import json, sys; print(json.dumps(sys.argv[1:]))" "$@" | gcloud storage cp -q - "gs://$LG_BUCKET/cmd/$name" >/dev/null 2>&1
  for _ in $(seq 400); do
    if gcloud storage cat "gs://$LG_BUCKET/out/$name.txt" 2>/dev/null; then return 0; fi
    sleep 5
  done
  echo "no result for $name after 33 minutes"; return 1
}

loadgen_down() {
  gcloud bigtable instances remove-iam-policy-binding "$BT_INSTANCE" --project "$BT_PROJECT" --member "serviceAccount:$LG_SA" \
    --role roles/bigtable.user -q >/dev/null 2>&1 || true
  gcloud compute instances delete rowkey-loadgen --project "$BT_PROJECT" --zone "$LG_ZONE" -q >/dev/null 2>&1 || true
  gcloud compute networks subnets delete rowkey-subnet --project "$BT_PROJECT" --region europe-west2 -q >/dev/null 2>&1 || true
  gcloud compute networks delete rowkey-net --project "$BT_PROJECT" -q >/dev/null 2>&1 || true
  gcloud storage rm -q -r "gs://$LG_BUCKET" >/dev/null 2>&1 || true
  gcloud iam service-accounts delete "$LG_SA" --project "$BT_PROJECT" -q >/dev/null 2>&1 || true
  echo "load generator removed: VM, subnet, network, bucket, service account"
}
