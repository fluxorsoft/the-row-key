"""Verification for chapter 22: after a table is deleted and undeleted, does its authorized view come back, and
does the view's IAM grant? Scratch table vfy_undelete with view risk_only and one grant (rowkey-fraud,
roles/bigtable.reader on the view). Never payments or card_profile.

Steps: setup, delete-undelete, watch, drop.
"""
import os
import sys
import time

from google.api_core import exceptions
from google.cloud.bigtable.data import RowMutationEntry, SetCell
from google.iam.v1 import policy_pb2
from google.protobuf import field_mask_pb2

from rowkey import keys
from rowkey.admin import instance_path, table_admin, types
from rowkey.clients import data_client
from rowkey.config import INSTANCE, PROJECT

T, VIEW = "vfy_undelete", "risk_only"
NAME = f"{instance_path(INSTANCE)}/tables/{T}"
VIEW_NAME = f"{NAME}/authorizedViews/{VIEW}"
FRAUD_SA = f"serviceAccount:rowkey-fraud@{PROJECT}.iam.gserviceaccount.com"
ta = table_admin()
step = sys.argv[1]


def now():
    return time.strftime("%H:%M:%S", time.gmtime())


def grants(resource):
    try:
        policy = ta.get_iam_policy(request={"resource": resource})
    except exceptions.GoogleAPICallError as e:
        return f"get_iam_policy refused: {type(e).__name__}: {e.message}"
    found = [f"{b.role} for rowkey-fraud" for b in policy.bindings if FRAUD_SA in b.members]
    return ", ".join(found) or "no grant for rowkey-fraud"


def state(label):
    views = [v.name.split("/")[-1] for v in ta.list_authorized_views(parent=NAME)]
    line = f"  {now()} UTC {label}: authorized views {views or 'none'}"
    if VIEW in views:
        line += f"; grant on {VIEW}: {grants(VIEW_NAME)}"
    else:
        try:
            ta.get_authorized_view(name=VIEW_NAME)
            line += f"; get_authorized_view {VIEW}: FOUND although not listed"
        except exceptions.GoogleAPICallError as e:
            line += f"; get_authorized_view {VIEW}: {type(e).__name__}"
    print(line, flush=True)
    return VIEW in views


def drop():
    try:
        t = ta.get_table(request={"name": NAME, "view": types.Table.View.FULL})
    except exceptions.NotFound:
        print(f"{T}: not there")
        return
    if t.deletion_protection:
        ta.update_table(table=types.Table(name=NAME, deletion_protection=False),
                        update_mask=field_mask_pb2.FieldMask(paths=["deletion_protection"])).result(timeout=300)
    ta.delete_table(name=NAME)
    print(f"deleted {T} (deletion protection turned off first: {t.deletion_protection})")


if step == "setup":
    ta.create_table(parent=instance_path(INSTANCE), table_id=T, table=types.Table(column_families={
        "profile": types.ColumnFamily(gc_rule=types.GcRule(max_num_versions=1)),
        "risk": types.ColumnFamily(gc_rule=types.GcRule(max_num_versions=1))}))
    with data_client() as client:
        client.get_table(INSTANCE, T).bulk_mutate_rows([RowMutationEntry(keys.profile_key(f"{c:04d}"), [
            SetCell("profile", "status", b"active"), SetCell("risk", "score", b"0.10")]) for c in range(1, 6)])
    ta.create_authorized_view(parent=NAME, authorized_view_id=VIEW, authorized_view=types.AuthorizedView(
        subset_view=types.AuthorizedView.SubsetView(family_subsets={"risk": types.AuthorizedView.FamilySubsets(
            qualifier_prefixes=[b""])}))).result(timeout=120)
    policy = ta.get_iam_policy(request={"resource": VIEW_NAME})
    policy.bindings.append(policy_pb2.Binding(role="roles/bigtable.reader", members=[FRAUD_SA]))
    ta.set_iam_policy(request={"resource": VIEW_NAME, "policy": policy})
    print(f"{T}: 5 rows, families profile and risk; authorized view {VIEW} (family risk)")
    state("before the delete")

elif step == "delete-undelete":
    ta.delete_table(name=NAME)
    print(f"  {now()} UTC deleted {T}")
    s = time.perf_counter()
    ta.undelete_table(name=NAME).result(timeout=600)
    t = ta.get_table(request={"name": NAME, "view": types.Table.View.FULL})
    print(f"  {now()} UTC undeleted in {time.perf_counter() - s:.1f} s; families {sorted(t.column_families)};"
          f" deletion protection {t.deletion_protection}")
    state("straight after the undelete")

elif step == "watch":
    minutes = int(os.environ.get("MINUTES", "15"))
    for m in range(1, minutes + 1):
        time.sleep(60)
        if state(f"{m} min after") and os.environ.get("STOP_WHEN_FOUND"):
            break

elif step == "drop":
    drop()
