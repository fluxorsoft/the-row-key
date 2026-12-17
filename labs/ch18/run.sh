#!/usr/bin/env bash
# Chapter 18, planning and deploying: size the card store from measured numbers, then the instance as Terraform
# (a PAID one-node Enterprise instance in London), what the API reports, an autoscaling change, and destroy.
# Run from the repo root: bash labs/ch18/run.sh 2>&1 | tee labs/ch18/run.out.txt
# Cost: one node-hour in London, about USD 0.78 (a node is billed for at least one hour). The instance is
# destroyed at the end, and also if anything fails on the way (see the trap below).
set -euo pipefail
. "$(dirname "$0")/../../scripts/lib.sh"
. "$(dirname "$0")/../../scripts/terraform.sh"
cd "$REPO"
export PYTHONPATH="$REPO"
hide_project
TFD="$REPO/labs/ch18/terraform"
teardown() {
  if gcloud bigtable instances describe rowkey-tf --project "$BT_PROJECT" >/dev/null 2>&1; then
    echo "(teardown) the instance still exists: destroying it"
    tf "$TFD" apply -auto-approve -var protect=false >/dev/null 2>&1 || true
    tf "$TFD" destroy -auto-approve -var protect=false 2>&1 | tail -1 || true
    gcloud bigtable instances delete rowkey-tf --project "$BT_PROJECT" --quiet 2>/dev/null || true
  fi
}
trap 'teardown; exec >&- 2>&-; wait' EXIT

say "1. size the card store from the numbers the earlier labs measured (free: reads the trial instance)"
py labs/ch18/sizing.py

say "2. the instance as code: what Terraform plans to create"
tf "$TFD" init -input=false > /dev/null
# the plan as Terraform prints it, less the values only known after apply and the two derived label maps
tf "$TFD" plan -input=false -out=ch18.plan | sed -n '/^  # /,/^Plan:/p' \
  | awk '/(effective|terraform)_labels/{skip=1} skip&&/^ +}$/{skip=0;next} !skip' | grep -v 'known after apply' | cat -s

say "3. apply (the clock starts: a paid node from here)"
start=$(date +%s)
tf "$TFD" apply -input=false ch18.plan | grep -E 'Creation complete|Apply complete'
echo "apply took $(( $(date +%s) - start )) s"
date -u +"instance created %Y-%m-%d %H:%M UTC"

say "4. what the API reports: edition, storage type, nodes, autoscaling, the app profile, labels"
py -c "from rowkey.admin import describe_instance; describe_instance('rowkey-tf')"
gcloud bigtable instances describe rowkey-tf --project "$BT_PROJECT" --format="yaml(displayName,edition,type,state)"
gcloud bigtable clusters describe rowkey-tf-c1 --instance rowkey-tf --project "$BT_PROJECT" \
  --format="yaml(defaultStorageType,serveNodes,nodeScalingFactor,clusterConfig)"

say "5. change the autoscaling CPU target from 60% to 70%: an in-place update, nothing is replaced"
tf "$TFD" plan -input=false -var cpu_target=70 | grep -E '~ |cpu_target|^Plan:' | grep -v '(known after apply)'
tf "$TFD" apply -input=false -auto-approve -var cpu_target=70 | grep -E 'Modifications complete|Apply complete'
py -c "from rowkey.admin import describe_instance; describe_instance('rowkey-tf')" | grep autoscaling

say "6. destroy while Terraform's deletion protection is on (refused, as it should be)"
tf "$TFD" destroy -input=false -auto-approve -var cpu_target=70 2>&1 | grep -E 'Error|deletion_protection' | head -3 || true

say "7. turn the guard off on purpose, then destroy"
tf "$TFD" apply -input=false -auto-approve -var cpu_target=70 -var protect=false | grep -E 'Apply complete'
start=$(date +%s)
tf "$TFD" destroy -input=false -auto-approve -var cpu_target=70 -var protect=false | grep -E 'Destruction complete|Destroy complete'
echo "destroy took $(( $(date +%s) - start )) s"
date -u +"instance deleted %Y-%m-%d %H:%M UTC"

say "8. check: the instances left in the project"
gcloud bigtable instances list --project "$BT_PROJECT" --format="table(name.basename(),state)"
rm -f "$TFD/ch18.plan"
