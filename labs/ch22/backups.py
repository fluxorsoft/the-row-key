"""Chapter 22: backup, restore and recovery on the trial instance (free). Never more than two extra tables at a time.

Steps: backups, restore, undelete, policy, drill, cleanup.
"""
import datetime
import sys
import time

from google.api_core import exceptions
from google.cloud.bigtable.data import DeleteAllFromRow, ReadRowsQuery, RowMutationEntry, SetCell
from google.cloud.bigtable.data.row_filters import CellsColumnLimitFilter, StripValueTransformerFilter, RowFilterChain
from google.protobuf import duration_pb2, field_mask_pb2, timestamp_pb2

from rowkey import data, keys, schema
from rowkey.admin import instance_path, table_admin, types
from rowkey.clients import admin_client, data_client
from rowkey.config import INSTANCE

CLUSTER = f"{instance_path(INSTANCE)}/clusters/{INSTANCE}-c1"
ta = table_admin()
step = sys.argv[1]
TEMP = ("ch22_restored", "ch22_undelete")


def tpath(t):
    return f"{instance_path(INSTANCE)}/tables/{t}"


def expire(hours=24):
    ts = timestamp_pb2.Timestamp()
    ts.FromDatetime(datetime.datetime.now(datetime.timezone.utc) + datetime.timedelta(hours=hours))
    return ts


def drop(table):
    """Delete a temporary table, turning deletion protection off first if it is on."""
    try:
        if ta.get_table(request={"name": tpath(table), "view": types.Table.View.FULL}).deletion_protection:
            ta.update_table(table=types.Table(name=tpath(table), deletion_protection=False),
                            update_mask=field_mask_pb2.FieldMask(paths=["deletion_protection"])).result(timeout=300)
        ta.delete_table(name=tpath(table))
        return True
    except exceptions.NotFound:
        return False


def census(client, table):
    """Rows and cells, every version included: a restore must bring back all of it."""
    rows = client.get_table(INSTANCE, table).read_rows(ReadRowsQuery(row_filter=StripValueTransformerFilter(True)))
    return len(rows), sum(len(r.cells) for r in rows)


def timed(label, fn):
    s = time.perf_counter()
    try:
        out = fn()
        print(f"  {label}: {time.perf_counter() - s:.1f} s")
        return out
    except exceptions.GoogleAPICallError as e:
        print(f"  {label}: REFUSED after {time.perf_counter() - s:.1f} s: {type(e).__name__}: {e.message}")
        return None


if step == "backups":
    for bid, kind in (("card_profile-std", types.Backup.BackupType.STANDARD), ("card_profile-hot", types.Backup.BackupType.HOT)):
        try:
            ta.delete_backup(name=f"{CLUSTER}/backups/{bid}")
        except exceptions.NotFound:
            pass
        b = timed(f"create a {kind.name.lower()} backup {bid}", lambda: ta.create_backup(
            parent=CLUSTER, backup_id=bid, backup=types.Backup(source_table=tpath("card_profile"), expire_time=expire(), backup_type=kind)).result(timeout=1800))
        if b:
            print(f"    state {b.state.name}, type {b.backup_type.name}, {b.size_bytes:,} bytes, taken {b.start_time:%H:%M:%S} to {b.end_time:%H:%M:%S} UTC,"
                  f" expires {b.expire_time:%Y-%m-%d %H:%M} UTC")

elif step == "restore":
    with data_client() as client:
        source = census(client, "card_profile")
        print(f"card_profile now: {source[0]} rows, {source[1]} cells (every version)")
        for bid in ("card_profile-std", "card_profile-hot"):
            drop("ch22_restored")
            r = timed(f"restore {bid} to a new table ch22_restored", lambda: ta.restore_table(request={
                "parent": instance_path(INSTANCE), "table_id": "ch22_restored", "backup": f"{CLUSTER}/backups/{bid}"}).result(timeout=1800))
            if r:
                got = census(client, "ch22_restored")
                print(f"    ch22_restored: {got[0]} rows, {got[1]} cells: {'the same as card_profile' if got == source else 'DIFFERENT'}")
                info = ta.get_table(request={"name": tpath("ch22_restored"), "view": types.Table.View.FULL}).restore_info
                print(f"    restore_info: source {info.source_type.name}, backup {info.backup_info.backup.split('/')[-1]},"
                      f" taken from {info.backup_info.source_table.split('/')[-1]}")
        drop("ch22_restored")
        print("  deleted ch22_restored")

elif step == "undelete":
    admin = admin_client()
    drop("ch22_undelete")
    schema.create_table(admin, "ch22_undelete", {"profile": schema.family(schema.keep_versions(1)), "risk": schema.family(schema.keep_versions(5))})
    with data_client() as client:
        t = client.get_table(INSTANCE, "ch22_undelete")
        t.bulk_mutate_rows([RowMutationEntry(keys.profile_key(c), [SetCell("profile", "status", "active"), SetCell("risk", "score", "0.10")]) for c in data.cards()[:5]])
    ta.create_authorized_view(parent=tpath("ch22_undelete"), authorized_view_id="risk_only", authorized_view=types.AuthorizedView(
        subset_view=types.AuthorizedView.SubsetView(family_subsets={"risk": types.AuthorizedView.FamilySubsets(qualifier_prefixes=[b""])})))
    dp = ta.get_table(request={"name": tpath("ch22_undelete"), "view": types.Table.View.FULL}).deletion_protection
    print(f"ch22_undelete: 5 rows, families profile and risk, an authorized view risk_only; deletion protection {dp}")
    ta.delete_table(name=tpath("ch22_undelete"))
    print("deleted the table")
    try:
        ta.get_table(name=tpath("ch22_undelete"))
    except exceptions.NotFound as e:
        print(f"  get_table now: NotFound: {e.message}")
    timed("undelete_table", lambda: ta.undelete_table(name=tpath("ch22_undelete")).result(timeout=600))
    t = ta.get_table(request={"name": tpath("ch22_undelete"), "view": types.Table.View.FULL})
    print(f"  back: families {sorted(t.column_families)}; deletion protection {t.deletion_protection}")
    with data_client() as client:
        print(f"  rows and cells: {census(client, 'ch22_undelete')}")
    views = [v.name.split("/")[-1] for v in ta.list_authorized_views(parent=tpath("ch22_undelete"))]
    print(f"  authorized views: {views or 'none'}")

elif step == "policy":
    t = tpath("ch22_undelete")

    def show(label):
        x = ta.get_table(request={"name": t, "view": types.Table.View.FULL})
        p, e = x.automated_backup_policy, x.effective_automated_backup_policy
        print(f"  {label}: policy retention {p.retention_period.total_seconds() / 86400 if p.retention_period else 0:g} days,"
              f" frequency {p.frequency.total_seconds() / 3600 if p.frequency else 0:g} h"
              + (f"; effective: retention {e.retention_period.total_seconds() / 86400:g} days, frequency {e.frequency.total_seconds() / 3600:g} h" if e.retention_period else ""))
    show("before")
    policy = types.Table.AutomatedBackupPolicy(retention_period=duration_pb2.Duration(seconds=3 * 86400), frequency=duration_pb2.Duration(seconds=86400))
    r = timed("switch on the automated backup policy (keep 3 days, one a day)", lambda: ta.update_table(
        table=types.Table(name=t, automated_backup_policy=policy), update_mask=field_mask_pb2.FieldMask(paths=["automated_backup_policy"])).result(timeout=300))
    if r:
        show("after")
    timed("switch it off again", lambda: ta.update_table(table=types.Table(name=t), update_mask=field_mask_pb2.FieldMask(paths=["automated_backup_policy"])).result(timeout=300))
    show("now")

elif step == "drill":
    # The drill, timed, on a stand-in for production restored from the backup, so the real card_profile is not touched
    admin = admin_client()
    drop("ch22_undelete")
    with data_client() as client:
        print("set-up: 'production' = ch22_prod, restored from card_profile-std (so the real card_profile is not touched)")
        timed("restore to ch22_prod", lambda: ta.restore_table(request={"parent": instance_path(INSTANCE), "table_id": "ch22_prod",
                                                                    "backup": f"{CLUSTER}/backups/card_profile-std"}).result(timeout=1800))
        prod = client.get_table(INSTANCE, "ch22_prod")
        before = census(client, "ch22_prod")
        lost = data.cards()[:20]
        t0 = time.perf_counter()
        prod.bulk_mutate_rows([RowMutationEntry(keys.profile_key(c), [DeleteAllFromRow()]) for c in lost])
        print(f"the incident at 0 s: a bad job deletes 20 cards' profiles; ch22_prod {before} -> {census(client, 'ch22_prod')}")
        timed("1. restore the latest backup to a new table ch22_restored", lambda: ta.restore_table(request={
            "parent": instance_path(INSTANCE), "table_id": "ch22_restored", "backup": f"{CLUSTER}/backups/card_profile-std"}).result(timeout=1800))
        s = time.perf_counter()
        good = client.get_table(INSTANCE, "ch22_restored").read_rows(ReadRowsQuery(row_keys=[keys.profile_key(c) for c in lost]))
        prod.bulk_mutate_rows([RowMutationEntry(r.row_key, [SetCell(c.family, c.qualifier, c.value, timestamp_micros=c.timestamp_micros) for c in r.cells]) for r in good])
        print(f"  2. copy the {len(good)} lost rows back from ch22_restored: {time.perf_counter() - s:.1f} s")
        after = census(client, "ch22_prod")
        print(f"  3. check: ch22_prod {after}: {'all back' if after == before else 'NOT the same'}")
        print(f"recovered {time.perf_counter() - t0:.0f} s after the incident (the time to notice it is not in this figure)")
    for t in ("ch22_prod", "ch22_restored"):
        drop(t)
    print("deleted ch22_prod and ch22_restored")

elif step == "cleanup":
    admin = admin_client()
    for t in ("ch22_prod", "ch22_restored", "ch22_undelete"):
        if drop(t):
            print(f"deleted table {t}")
    for b in ta.list_backups(parent=CLUSTER):
        if b.name.split("/")[-1] in ("card_profile-std", "card_profile-hot"):
            ta.delete_backup(name=b.name)
            print(f"deleted backup {b.name.split('/')[-1]}")
    print(f"backups of this lab left on {INSTANCE}: {len([b for b in ta.list_backups(parent=CLUSTER) if b.name.split('/')[-1] in ('card_profile-std', 'card_profile-hot')])}")
