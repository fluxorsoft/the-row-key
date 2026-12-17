"""Chapter 22, the part that needs a second region: a backup copied to another region and another instance, a
restore from the copy, and a deletion that replication faithfully copies (then put right from the backup).

Runs inside the chapter 19 session, on its PAID two-cluster instance (BT_INSTANCE). The trial instance rowkey-lab
is the source of one cross-instance copy.
"""
import datetime
import sys
import time

from google.api_core import exceptions
from google.cloud.bigtable.data import ReadRowsQuery, RowMutationEntry, RowRange, SetCell
from google.cloud.bigtable.data.row_filters import CellsColumnLimitFilter
from google.protobuf import timestamp_pb2

from rowkey import data, keys
from rowkey.admin import instance_path, table_admin, types
from rowkey.clients import data_client
from rowkey.config import INSTANCE

LAB = "rowkey-lab"
LON, BEL = f"{instance_path(INSTANCE)}/clusters/{INSTANCE}-lon", f"{instance_path(INSTANCE)}/clusters/{INSTANCE}-bel"
LAB_CLUSTER = f"{instance_path(LAB)}/clusters/{LAB}-c1"
ta = table_admin()
step = sys.argv[1]


def expire(days=1):
    ts = timestamp_pb2.Timestamp()
    ts.FromDatetime(datetime.datetime.now(datetime.timezone.utc) + datetime.timedelta(days=days))
    return ts


def timed(label, fn):
    s = time.perf_counter()
    try:
        out = fn()
        print(f"  {label}: {time.perf_counter() - s:.0f} s")
        return out
    except exceptions.GoogleAPICallError as e:
        print(f"  {label}: REFUSED after {time.perf_counter() - s:.0f} s: {type(e).__name__}: {e.message}")
        return None


def count(table, card=None):
    q = ReadRowsQuery(row_filter=CellsColumnLimitFilter(1))
    if card:
        p = keys.card_prefix(card)
        q = ReadRowsQuery(row_ranges=RowRange(start_key=p, end_key=keys.prefix_end(p)), row_filter=CellsColumnLimitFilter(1))
    return sum(1 for _ in table.read_rows_stream(q))


if step == "copies":
    print("a standard backup of payments, made in London (kept 3 days), then copied to Belgium (another region, kept 2 days)")
    b = timed("create backup payments-bk in the London cluster", lambda: ta.create_backup(
        parent=LON, backup_id="payments-bk", backup=types.Backup(source_table=f"{instance_path(INSTANCE)}/tables/payments",
                                                                 expire_time=expire(3), backup_type=types.Backup.BackupType.STANDARD)).result(timeout=1800))
    if b:
        print(f"    state {b.state.name}, {b.size_bytes:,} bytes, type {b.backup_type.name}")
    c = timed("copy it to the Belgium cluster", lambda: ta.copy_backup(
        parent=BEL, backup_id="payments-bk-bel", source_backup=f"{LON}/backups/payments-bk", expire_time=expire(2)).result(timeout=1800))
    if c:
        print(f"    copy: {c.name.split('/clusters/')[1]}, source {c.source_backup.split('/instances/')[1]}")
    print("a backup made on the free trial instance, copied to this paid instance")
    timed("create backup card_profile-bk on rowkey-lab", lambda: ta.create_backup(
        parent=LAB_CLUSTER, backup_id="card_profile-bk-x", backup=types.Backup(
            source_table=f"{instance_path(LAB)}/tables/card_profile", expire_time=expire(3))).result(timeout=1800))
    x = timed("copy it to the Belgium cluster of the paid instance", lambda: ta.copy_backup(
        parent=BEL, backup_id="card_profile-from-lab", source_backup=f"{LAB_CLUSTER}/backups/card_profile-bk-x",
        expire_time=expire(2)).result(timeout=1800))
    if x:
        print(f"    copy: {x.name.split('/clusters/')[1]}, {x.size_bytes:,} bytes")
    timed("delete the backup on rowkey-lab again", lambda: ta.delete_backup(name=f"{LAB_CLUSTER}/backups/card_profile-bk-x"))

elif step == "mistake":
    card = data.cards()[0]
    with data_client() as client:
        lon = client.get_table(INSTANCE, "payments", app_profile_id="lon-only")
        bel = client.get_table(INSTANCE, "payments", app_profile_id="bel-only")
        print(f"card {card} before: {count(lon, card)} payments read in London, {count(bel, card)} in Belgium")
        s = time.perf_counter()
        ta.drop_row_range(request={"name": f"{instance_path(INSTANCE)}/tables/payments", "row_key_prefix": keys.card_prefix(card)})
        print(f"the mistake: every payment of card {card} deleted by prefix (drop_row_range), {time.perf_counter() - s:.1f} s")
        ta_token = ta.generate_consistency_token(name=f"{instance_path(INSTANCE)}/tables/payments").consistency_token
        while not ta.check_consistency(name=f"{instance_path(INSTANCE)}/tables/payments", consistency_token=ta_token).consistent:
            time.sleep(0.1)
        print(f"after replication caught up: {count(lon, card)} in London, {count(bel, card)} in Belgium."
              " The second region copied the delete: replication is not a backup")
        print("the recovery drill: restore the Belgium copy of the backup to a new table, copy the card's rows back")
        drill = time.perf_counter()
        r = timed("restore payments-bk-bel to table payments_restored", lambda: ta.restore_table(request={
            "parent": instance_path(INSTANCE), "table_id": "payments_restored", "backup": f"{BEL}/backups/payments-bk-bel"}).result(timeout=1800))
        if r:
            restored = client.get_table(INSTANCE, "payments_restored", app_profile_id="lon-only")
            print(f"    payments_restored: {count(restored):,} rows; card {card}: {count(restored, card)}")
            p = keys.card_prefix(card)
            s = time.perf_counter()
            entries = [RowMutationEntry(row.row_key, [SetCell(c.family, c.qualifier, c.value, timestamp_micros=c.timestamp_micros) for c in row.cells])
                       for row in restored.read_rows(ReadRowsQuery(row_ranges=RowRange(start_key=p, end_key=keys.prefix_end(p))))]
            lon.bulk_mutate_rows(entries)
            print(f"  copy card {card}'s {len(entries)} rows back into payments: {time.perf_counter() - s:.1f} s")
            print(f"card {card} after the drill: {count(lon, card)} in London, {count(bel, card)} in Belgium;"
                  f" the whole drill took {time.perf_counter() - drill:.0f} s")
        try:
            r2 = ta.restore_table(request={"parent": instance_path(INSTANCE), "table_id": "card_profile_from_lab",
                                           "backup": f"{BEL}/backups/card_profile-from-lab"}).result(timeout=1800)
            n = count(client.get_table(INSTANCE, "card_profile_from_lab", app_profile_id="lon-only"))
            print(f"the copy that came from the trial instance, restored here: card_profile_from_lab with {n} rows")
        except exceptions.GoogleAPICallError as e:
            print(f"restore of the copy from the trial instance: {type(e).__name__}: {e.message}")

elif step == "list":
    for cl in (LON, BEL):
        try:
            for b in ta.list_backups(parent=cl):
                print(f"  backup {b.name.split('/clusters/')[1]}: {b.state.name}, {b.size_bytes:,} bytes, expires {b.expire_time:%Y-%m-%d %H:%M} UTC")
        except exceptions.NotFound:
            pass
    print(f"  backups left on rowkey-lab: {len(list(ta.list_backups(parent=LAB_CLUSTER)))}")
