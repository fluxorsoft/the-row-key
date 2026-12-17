#!/usr/bin/env bash
# Verification for chapter 16: the items the chapter had only from the documentation, run on the lab instance.
# Uses the service accounts rowkey-deployer and rowkey-fraud and leaves no binding, table or role behind.
set -uo pipefail
. "$(dirname "$0")/../../scripts/lib.sh"
cd "$REPO"
export PYTHONPATH="$REPO"
hide_project
SA() { echo "rowkey-$1@$BT_PROJECT.iam.gserviceaccount.com"; }
token() { gcloud auth print-access-token --impersonate-service-account="$(SA "$1")" 2>/dev/null; }
as() { py labs/verify/ch16_as.py "$@"; }
wait_iam() { echo "(waiting 130 s for the IAM change to take effect)"; sleep 130; }
TABLES="projects/$BT_PROJECT/instances/$BT_INSTANCE/tables"

say "1. the set-up commands of 16.3 and 16.4, exactly as printed, with throwaway names"
gcloud iam service-accounts create rowkey-check --project="$BT_PROJECT" 2>&1 | tail -1
gcloud iam roles create rowKeyCheck --project="$BT_PROJECT" --file="$REPO/labs/verify/deployer-role.yaml" --format="value(name,stage)" 2>&1 | tail -1
gcloud bigtable instances add-iam-policy-binding "$BT_INSTANCE" --project="$BT_PROJECT" \
  --member="serviceAccount:$(SA check)" --role="projects/$BT_PROJECT/roles/rowKeyCheck" --format="value(etag)" >/dev/null 2>&1 \
  && echo "binding added: projects/your-project-id/roles/rowKeyCheck on $BT_INSTANCE"
gcloud bigtable instances remove-iam-policy-binding "$BT_INSTANCE" --project="$BT_PROJECT" \
  --member="serviceAccount:$(SA check)" --role="projects/$BT_PROJECT/roles/rowKeyCheck" >/dev/null 2>&1 && echo "binding removed"
gcloud iam roles delete rowKeyCheck --project="$BT_PROJECT" --quiet >/dev/null 2>&1 && echo "role deleted"
gcloud iam service-accounts delete "$(SA check)" --project="$BT_PROJECT" --quiet 2>&1 | tail -1

say "2. limit 2: the fraud identity (user on the authorized view only) tries a bulk delete on the table"
echo "(the prefix matches no row, so nothing would be lost if it were allowed)"
export TOK_FRAUD=$(token fraud)
as TOK_FRAUD droprange card_profile "card#none#"

say "3. a condition on table names: the deployer role, only for tables whose names begin cards_"
COND="resource.type == \"bigtableadmin.googleapis.com/Table\" && resource.name.startsWith(\"$TABLES/cards_\")"
gcloud bigtable instances add-iam-policy-binding "$BT_INSTANCE" --project="$BT_PROJECT" --member="serviceAccount:$(SA deployer)" \
  --role="projects/$BT_PROJECT/roles/rowKeySchemaDeployer" --condition="expression=$COND,title=cards-tables-only" >/dev/null 2>&1 \
  && echo "binding added with condition: cards-tables-only"
wait_iam
export TOK_DEPLOYER=$(token deployer)
as TOK_DEPLOYER create cards_test
as TOK_DEPLOYER create other_test
as TOK_DEPLOYER list

say "4. the same with the Instance clause added"
gcloud bigtable instances remove-iam-policy-binding "$BT_INSTANCE" --project="$BT_PROJECT" --member="serviceAccount:$(SA deployer)" \
  --role="projects/$BT_PROJECT/roles/rowKeySchemaDeployer" --condition="expression=$COND,title=cards-tables-only" >/dev/null 2>&1
COND2="($COND) || resource.type == \"bigtableadmin.googleapis.com/Instance\""
gcloud bigtable instances add-iam-policy-binding "$BT_INSTANCE" --project="$BT_PROJECT" --member="serviceAccount:$(SA deployer)" \
  --role="projects/$BT_PROJECT/roles/rowKeySchemaDeployer" --condition="expression=$COND2,title=cards-tables-and-instance" >/dev/null 2>&1 \
  && echo "binding replaced with condition: cards-tables-and-instance"
wait_iam
export TOK_DEPLOYER=$(token deployer)
as TOK_DEPLOYER create cards_test2
as TOK_DEPLOYER create other_test2
as TOK_DEPLOYER list
gcloud bigtable instances remove-iam-policy-binding "$BT_INSTANCE" --project="$BT_PROJECT" --member="serviceAccount:$(SA deployer)" \
  --role="projects/$BT_PROJECT/roles/rowKeySchemaDeployer" --condition="expression=$COND2,title=cards-tables-and-instance" >/dev/null 2>&1 \
  && echo "binding removed"
for t in cards_test other_test cards_test2 other_test2; do bt deletetable "$t" 2>/dev/null && echo "deleted $t"; done

say "5. the audit filter of 16.8: schema changes in the last day NOT made by the deployer (who made them: masked)"
FILTER="logName=\"projects/$BT_PROJECT/logs/cloudaudit.googleapis.com%2Factivity\"
protoPayload.serviceName=\"bigtableadmin.googleapis.com\"
NOT protoPayload.authenticationInfo.principalEmail=\"$(SA deployer)\""
gcloud logging read "$FILTER" --project="$BT_PROJECT" --freshness=1d --limit=200 \
  --format="value(protoPayload.methodName)" 2>&1 | sed 's/.*\.//' | sort | uniq -c | sort -rn | head -12
echo "-- and the deployer's own changes, which the filter leaves out:"
gcloud logging read "logName=\"projects/$BT_PROJECT/logs/cloudaudit.googleapis.com%2Factivity\" protoPayload.serviceName=\"bigtableadmin.googleapis.com\" protoPayload.authenticationInfo.principalEmail=\"$(SA deployer)\"" \
  --project="$BT_PROJECT" --freshness=1d --limit=200 --format="value(protoPayload.methodName)" 2>&1 | sed 's/.*\.//' | sort | uniq -c | sort -rn
