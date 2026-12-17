# The paid part of chapter 31: what the change-streams alert needs, created and removed in one session.
# Source it after scripts/lib.sh; then alert_up, alert_down. alert_down is safe to run at any time, as often as you
# like: it removes whatever is there. Run on its own: bash labs/ch31/teardown.sh
CH31_NET=rowkey-ch31-net
CH31_SUBNET=rowkey-ch31-subnet
CH31_BUCKET="$BT_PROJECT-rowkey-ch31"
CH31_TOPIC=rowkey-ch31-risk
CH31_SUB=rowkey-ch31-risk-sub
CH31_SA_NAME=rowkey-ch31-df
CH31_SA="$CH31_SA_NAME@$BT_PROJECT.iam.gserviceaccount.com"
CH31_PROFILE=rowkey-ch31-cs
CH31_JOB=rowkey-ch31-alert   # the second job of the run is rowkey-ch31-alert2
CH31_TEMPLATE="gs://dataflow-templates-$BT_REGION/latest/flex/Bigtable_Change_Streams_to_PubSub"
g() { gcloud --project "$BT_PROJECT" --quiet "$@"; }
# IAM commands print the whole policy (with every member's address): keep it off the screen
quiet() { "$@" > /dev/null 2>&1; }

alert_up() {
  local cluster; cluster="$(g bigtable clusters list --instances "$BT_INSTANCE" --format='value(name.basename())')"
  echo "-- a network for the job's worker: no public IP, so the subnet needs private Google access"
  g compute networks create "$CH31_NET" --subnet-mode=custom > /dev/null 2>&1
  g compute networks subnets create "$CH31_SUBNET" --network "$CH31_NET" --region "$BT_REGION" --range 10.91.0.0/24 \
    --enable-private-ip-google-access > /dev/null 2>&1
  g compute networks subnets describe "$CH31_SUBNET" --region "$BT_REGION" --format='value(name,ipCidrRange,privateIpGoogleAccess)'
  echo "-- a bucket (staging, temp, and the dead-letter folder), a topic and a subscription"
  g storage buckets create "gs://$CH31_BUCKET" --location "$BT_REGION" --uniform-bucket-level-access > /dev/null 2>&1
  g pubsub topics create "$CH31_TOPIC" > /dev/null 2>&1
  g pubsub subscriptions create "$CH31_SUB" --topic "$CH31_TOPIC" --ack-deadline 30 > /dev/null 2>&1
  g storage buckets describe "gs://$CH31_BUCKET" --format='value(name,location)'
  g pubsub subscriptions describe "$CH31_SUB" --format='value(name.basename(),topic.basename())'
  echo "-- the job's own identity, and only what it needs"
  g iam service-accounts create "$CH31_SA_NAME" --display-name "chapter 31 change stream job" > /dev/null 2>&1
  sleep 10  # a new service account takes a few seconds to be usable in policies
  quiet g projects add-iam-policy-binding "$BT_PROJECT" --member "serviceAccount:$CH31_SA" --role roles/dataflow.worker --condition=None
  quiet g bigtable instances add-iam-policy-binding "$BT_INSTANCE" --member "serviceAccount:$CH31_SA" --role roles/bigtable.admin
  quiet g pubsub topics add-iam-policy-binding "$CH31_TOPIC" --member "serviceAccount:$CH31_SA" --role roles/pubsub.publisher
  quiet g pubsub topics add-iam-policy-binding "$CH31_TOPIC" --member "serviceAccount:$CH31_SA" --role roles/pubsub.viewer
  quiet g storage buckets add-iam-policy-binding "gs://$CH31_BUCKET" --member "serviceAccount:$CH31_SA" --role roles/storage.objectAdmin
  echo "$CH31_SA_NAME: dataflow.worker (project), bigtable.admin (instance $BT_INSTANCE only)," \
       "pubsub.publisher + pubsub.viewer (the topic), storage.objectAdmin (the bucket)"
  echo "-- an app profile for the change stream reader: single-cluster routing, single-row transactions"
  g bigtable app-profiles create "$CH31_PROFILE" --instance "$BT_INSTANCE" --route-to "$cluster" --transactional-writes \
    --description "chapter 31 change stream job" > /dev/null 2>&1 || true
  g bigtable app-profiles describe "$CH31_PROFILE" --instance "$BT_INSTANCE" \
    --format='value(name.basename(),singleClusterRouting.clusterId,singleClusterRouting.allowTransactionalWrites)'
  echo "-- the change stream on card_profile, kept for 1 day"
  g bigtable instances tables update card_profile --instance "$BT_INSTANCE" --change-stream-retention-period=1d > /dev/null 2>&1
  g bigtable instances tables describe card_profile --instance "$BT_INSTANCE" --format='value(changeStreamConfig.retentionPeriod)' \
    | sed 's/^/change stream retention: /'
}

# alert_launch JOB_NAME FAMILIES_TO_IGNORE
alert_launch() {
  local job=$1 ignore=$2
  local subnet="https://www.googleapis.com/compute/v1/projects/$BT_PROJECT/regions/$BT_REGION/subnetworks/$CH31_SUBNET"
  # the parameters are separated by ";" (gcloud's ^;^ form), because the list of families to ignore has commas in it
  local params="bigtableReadInstanceId=$BT_INSTANCE;bigtableReadTableId=card_profile;bigtableChangeStreamAppProfile=$CH31_PROFILE"
  params+=";pubSubTopic=$CH31_TOPIC;bigtableChangeStreamIgnoreColumnFamilies=$ignore;dlqDirectory=gs://$CH31_BUCKET/dlq/;dlqRetryMinutes=1"
  echo "gcloud dataflow flex-template run $job --region $BT_REGION \\"
  echo "  --template-file-gcs-location $CH31_TEMPLATE \\"
  echo "  --service-account-email $CH31_SA --subnetwork .../$CH31_SUBNET --disable-public-ips \\"
  echo "  --worker-machine-type e2-standard-2 --num-workers 1 --max-workers 1 \\"
  echo "  --staging-location gs://$CH31_BUCKET/staging --temp-location gs://$CH31_BUCKET/temp \\"
  echo "  --parameters '^;^$params'"
  CH31_LAUNCHED=$(date -u +%s)
  CH31_JOB_ID="$(g dataflow flex-template run "$job" --region "$BT_REGION" --template-file-gcs-location "$CH31_TEMPLATE" \
    --service-account-email "$CH31_SA" --subnetwork "$subnet" --disable-public-ips \
    --worker-machine-type e2-standard-2 --num-workers 1 --max-workers 1 \
    --staging-location "gs://$CH31_BUCKET/staging" --temp-location "gs://$CH31_BUCKET/temp" \
    --parameters "^;^$params" --format='value(job.id)')"
  echo "job launched at $(date -u +%H:%M:%S) UTC"
  local state=""
  for _ in $(seq 1 90); do
    state="$(g dataflow jobs describe "$CH31_JOB_ID" --region "$BT_REGION" --format='value(currentState)')"
    case "$state" in JOB_STATE_RUNNING|JOB_STATE_FAILED|JOB_STATE_CANCELLED) break ;; esac
    sleep 10
  done
  echo "job state $state at $(date -u +%H:%M:%S) UTC, $(( $(date -u +%s) - CH31_LAUNCHED )) s after the launch"
  [ "$state" = JOB_STATE_RUNNING ] || { alert_job_errors; return 1; }
}

# How the job's log tells the story of an AddToCell: how many errors, and the two lines that matter
alert_job_log() {
  local id=$1 logs
  logs="$(g logging read "resource.type=dataflow_step AND resource.labels.job_id=$id AND severity>=ERROR" --limit 500 \
    --freshness 1h --format='value(jsonPayload.message,textPayload)' 2>/dev/null)"
  echo "    log lines with UnsupportedEntryException: $(grep -c 'UnsupportedEntryException' <<< "$logs" || true)"
  grep -o -m1 'Cloud Bigtable change stream entry of type [^ ]* is not supported\. The entry was put into a DLQ directory\.' <<< "$logs" | sed 's/^/    /' || true
  grep -o -m1 'encountered error during processing, will be retried ([^)]*)' <<< "$logs" | sed 's/^/    /' || true
  echo "    job state now: $(g dataflow jobs describe "$id" --region "$BT_REGION" --format='value(currentState)')"
}

alert_job_errors() {
  g logging read "resource.type=dataflow_step AND resource.labels.job_id=$CH31_JOB_ID AND severity>=ERROR" \
    --limit 5 --format='value(textPayload,jsonPayload.message)' --freshness 1h | cut -c1-400
}

alert_cancel() {
  local id state
  for id in $(g dataflow jobs list --region "$BT_REGION" --status active --format='value(id,name)' 2>/dev/null | awk -v j="$CH31_JOB" '$2 ~ "^"j {print $1}'); do
    g dataflow jobs cancel "$id" --region "$BT_REGION" > /dev/null 2>&1 || true
    for _ in $(seq 1 60); do
      state="$(g dataflow jobs describe "$id" --region "$BT_REGION" --format='value(currentState)')"
      [ "$state" = JOB_STATE_CANCELLED ] && break
      sleep 10
    done
    echo "dataflow job $id: $state"
  done
}

alert_down() {
  alert_cancel
  # the change stream must be cleared before the table (or the instance) can be deleted: never leave it on
  g bigtable instances tables update card_profile --instance "$BT_INSTANCE" --clear-change-stream-retention-period > /dev/null 2>&1 || true
  echo "card_profile change stream: $(g bigtable instances tables describe card_profile --instance "$BT_INSTANCE" \
    --format='value(changeStreamConfig.retentionPeriod)' | grep . || echo 'off')"
  bt deletetable __change_stream_md_table > /dev/null 2>&1 && echo "deleted the job's metadata table __change_stream_md_table" || true
  g bigtable app-profiles delete "$CH31_PROFILE" --instance "$BT_INSTANCE" --force > /dev/null 2>&1 && echo "deleted app profile $CH31_PROFILE" || true
  g pubsub subscriptions delete "$CH31_SUB" > /dev/null 2>&1 && echo "deleted subscription $CH31_SUB" || true
  g pubsub topics delete "$CH31_TOPIC" > /dev/null 2>&1 && echo "deleted topic $CH31_TOPIC" || true
  g storage rm -r "gs://$CH31_BUCKET" > /dev/null 2>&1 && echo "deleted bucket gs://$CH31_BUCKET" || true
  quiet g bigtable instances remove-iam-policy-binding "$BT_INSTANCE" --member "serviceAccount:$CH31_SA" --role roles/bigtable.admin \
    && echo "removed bigtable.admin on $BT_INSTANCE from $CH31_SA_NAME" || true
  quiet g projects remove-iam-policy-binding "$BT_PROJECT" --member "serviceAccount:$CH31_SA" --role roles/dataflow.worker --condition=None \
    && echo "removed dataflow.worker on the project from $CH31_SA_NAME" || true
  g iam service-accounts delete "$CH31_SA" > /dev/null 2>&1 && echo "deleted service account $CH31_SA_NAME" || true
  for _ in 1 2 3 4 5 6; do  # the subnet is in use until the worker VM has gone
    g compute networks subnets delete "$CH31_SUBNET" --region "$BT_REGION" > /dev/null 2>&1 && { echo "deleted subnet $CH31_SUBNET"; break; }
    g compute networks subnets describe "$CH31_SUBNET" --region "$BT_REGION" > /dev/null 2>&1 || break
    sleep 20
  done
  g compute networks delete "$CH31_NET" > /dev/null 2>&1 && echo "deleted network $CH31_NET" || true
}

# Everything the alert part could have left, listed: the proof that it is gone
alert_listing() {
  echo "active Dataflow jobs:        $(g dataflow jobs list --region "$BT_REGION" --status active --format='value(name)' | tr '\n' ' ' | grep . || echo none)"
  echo "networks rowkey-ch31-*:      $(g compute networks list --format='value(name)' | grep '^rowkey-ch31' | tr '\n' ' ' | grep . || echo none)"
  echo "subnets rowkey-ch31-*:       $(g compute networks subnets list --format='value(name)' | grep '^rowkey-ch31' | tr '\n' ' ' | grep . || echo none)"
  echo "buckets *-rowkey-ch31:       $(g storage buckets list --format='value(name)' 2>/dev/null | grep 'rowkey-ch31' | tr '\n' ' ' | grep . || echo none)"
  echo "topics rowkey-ch31-*:        $(g pubsub topics list --format='value(name.basename())' | grep '^rowkey-ch31' | tr '\n' ' ' | grep . || echo none)"
  echo "subscriptions rowkey-ch31-*: $(g pubsub subscriptions list --format='value(name.basename())' | grep '^rowkey-ch31' | tr '\n' ' ' | grep . || echo none)"
  echo "service account $CH31_SA_NAME: $(g iam service-accounts list --format='value(email)' | grep -c "^$CH31_SA_NAME@" | sed 's/^0$/none/')"
  echo "project bindings for it:     $(g projects get-iam-policy "$BT_PROJECT" --format=json | grep -c "$CH31_SA_NAME@" | sed 's/^0$/none/')"
  echo "instance bindings for it:    $(g bigtable instances get-iam-policy "$BT_INSTANCE" --format=json | grep -c "$CH31_SA_NAME@" | sed 's/^0$/none/')"
  echo "app profiles:                $(g bigtable app-profiles list --instance "$BT_INSTANCE" --format='value(name.basename())' | tr '\n' ' ')"
  echo "card_profile change stream:  $(g bigtable instances tables describe card_profile --instance "$BT_INSTANCE" --format='value(changeStreamConfig.retentionPeriod)' | grep . || echo off)"
}
