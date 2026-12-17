"""Chapter 13: garbage collection and the life of the data. The rules, what a read returns before the rules have
been applied, a rule changed afterwards, and erasing one card everywhere."""
import datetime
import sys
import time

from google.cloud import bigtable_admin_v2 as adm
from google.cloud.bigtable.data import (AddToCell, DeleteAllFromRow, ReadRowsQuery, RowMutationEntry, RowRange, SetCell)
from google.cloud.bigtable.data.row_filters import (CellsColumnLimitFilter, FamilyNameRegexFilter, RowFilterChain,
                                                    PassAllFilter, RowFilterUnion, TimestampRangeFilter)
from google.protobuf import field_mask_pb2

from rowkey import data, keys, schema
from rowkey.clients import admin_client, data_client
from rowkey.config import INSTANCE

GC_TABLE = "ch13_gc"
ROW = b"card#0000"
HOUR = datetime.timedelta(hours=1)


def removed(rule: adm.GcRule, place: int, age: datetime.timedelta) -> bool:
    """What a rule says about one cell: place 0 is the newest version of its column. True = may be removed."""
    kind = adm.GcRule.pb(rule).WhichOneof("rule")
    if kind == "max_num_versions":
        return place >= rule.max_num_versions
    if kind == "max_age":
        return age > rule.max_age
    if kind == "union":
        return any(removed(r, place, age) for r in rule.union.rules)
    if kind == "intersection":
        return all(removed(r, place, age) for r in rule.intersection.rules)
    return False


def read_filter(rule: adm.GcRule, now: datetime.datetime):
    """The read filter that hides exactly what the rule would remove."""
    kind = adm.GcRule.pb(rule).WhichOneof("rule")
    if kind == "max_num_versions":
        return CellsColumnLimitFilter(rule.max_num_versions)
    if kind == "max_age":
        return TimestampRangeFilter(start=now - rule.max_age)
    if kind == "union":         # removed if ANY rule says so: a cell must pass every filter
        return RowFilterChain([read_filter(r, now) for r in rule.union.rules])
    if kind == "intersection":  # removed only if ALL rules say so: a cell may pass any one filter
        return RowFilterUnion([read_filter(r, now) for r in rule.intersection.rules])
    return PassAllFilter(True)


step = sys.argv[1]
admin = admin_client()
tables = admin.table_admin_client


def families() -> dict:
    return tables.get_table(name=schema.table_name(GC_TABLE)).column_families


if step == "create":
    one_hour = schema.keep_days(1 / 24)
    made = schema.create_table(admin, GC_TABLE, replace=True, families={
        "v": schema.family(schema.keep_versions(2)),
        "a": schema.family(one_hour),
        "u": schema.family(schema.either(schema.keep_versions(2), one_hour)),
        "i": schema.family(schema.both(schema.keep_versions(2), one_hour)),
        "k": schema.family(),
    })
    print(f"created {GC_TABLE}: {made}")
    for name, fam in sorted(families().items()):
        print(f"    {name}  {schema.describe_gc(fam.gc_rule)}")

elif step == "design":
    for table_id in ("payments", "card_profile"):
        for name, fam in sorted(tables.get_table(name=schema.table_name(table_id)).column_families.items()):
            print(f"    {table_id + '.' + name:<22} {schema.describe_gc(fam.gc_rule)}")

elif step == "retighten":
    # a rule changed on a family that already holds data
    before = schema.describe_gc(families()["k"].gc_rule)
    tables.modify_column_families(request=adm.ModifyColumnFamiliesRequest(name=schema.table_name(GC_TABLE), modifications=[
        adm.ModifyColumnFamiliesRequest.Modification(id="k", update=adm.ColumnFamily(gc_rule=schema.keep_versions(1)),
                                                     update_mask=field_mask_pb2.FieldMask(paths=["gc_rule"]))]))
    print(f"family k: {before} -> {schema.describe_gc(families()['k'].gc_rule)}  (one call, no warning, no confirmation)")
    with data_client() as client:
        row = client.get_table(INSTANCE, GC_TABLE).read_row(ROW, row_filter=FamilyNameRegexFilter("k"))
        print(f"read straight after the change: {len(row.cells)} cells still returned from k")
    print("the new rule covers the cells written BEFORE it: 4 of the 6 may now be removed at the next compaction.")
    print("Nothing in the answer says when that will be.")

else:
    with data_client() as client:
        gc = client.get_table(INSTANCE, GC_TABLE)
        payments, profile = client.get_table(INSTANCE, "payments"), client.get_table(INSTANCE, "card_profile")
        now = datetime.datetime.now(keys.UTC).replace(microsecond=0)

        if step == "write":
            # six cells in every family. score: now, 10 and 20 minutes old, 2 hours old. reason: 2 and 3 hours old.
            def ago(**kw):
                return int((now - datetime.timedelta(**kw)).timestamp()) * 1_000_000

            cells = [(b"score", "now", ago()), (b"score", "10 min", ago(minutes=10)), (b"score", "20 min", ago(minutes=20)),
                     (b"score", "2 h", ago(hours=2)), (b"reason", "2 h", ago(hours=2)), (b"reason", "3 h", ago(hours=3))]
            gc.mutate_row(ROW, [SetCell(f, column, label, timestamp_micros=at) for f in "vauik" for column, label, at in cells])
            gc.mutate_row(b"written", [SetCell("k", b"at", now.isoformat())])
            print("written to each of the 5 families, 6 cells:")
            print("    column score:  4 versions, timestamped now, 10 minutes ago, 20 minutes ago, 2 hours ago")
            print("    column reason: 2 versions, timestamped 2 hours ago and 3 hours ago")
            print("three of the six are older than an hour the moment they arrive: a late write is judged by its timestamp, not by when it came.")

        elif step == "read":
            row = gc.read_row(ROW)
            written = datetime.datetime.fromisoformat(gc.read_row(b"written").cells[0].value.decode())
            waited = now - written
            print(f"read {int(waited.total_seconds() // 3600)} h {int(waited.total_seconds() % 3600 // 60)} min after the cells were written")
            print(f"    {'family':<8}{'rule':<42}{'returned':>9}{'rule keeps':>12}{'with the read filter':>22}")
            for name, fam in sorted(families().items()):
                cells = [c for c in row.cells if c.family == name] if row else []
                kept, place = [], {}
                for c in cells:  # newest first within each column: a cell's place is counted in its own column
                    place[c.qualifier] = place.get(c.qualifier, -1) + 1
                    if not removed(fam.gc_rule, place[c.qualifier], now - datetime.datetime.fromtimestamp(c.timestamp_micros / 1e6, keys.UTC)):
                        kept.append(c)
                filtered = gc.read_row(ROW, row_filter=RowFilterChain([FamilyNameRegexFilter(name), read_filter(fam.gc_rule, now)]))
                seen = {(c.qualifier, c.timestamp_micros) for c in filtered.cells} if filtered else set()
                twice = " (some twice)" if filtered and len(filtered.cells) > len(seen) else ""
                print(f"    {name:<8}{schema.describe_gc(fam.gc_rule):<42}{len(cells):>9}{len(kept):>12}{str(len(seen)) + twice:>22}")
            old = [f"{c.qualifier.decode()} @ {c.value.decode()}" for c in (row.cells if row else []) if c.family == "a" and now - datetime.datetime.fromtimestamp(c.timestamp_micros / 1e6, keys.UTC) > HOUR]
            print(f"cells older than an hour still served from family a (keep 1 hour): {old or 'none'}")

        elif step == "erase-setup":
            # card 0000 gets a full life: a copy of card 1042's payments, a profile, a risk score, a counter
            mine = [data.Payment("0000", p.epoch_ms, p.amount, p.currency, p.merchant, p.mcc, p.channel, p.country, p.status) for p in data.payments(["1042"])]
            payments.bulk_mutate_rows([RowMutationEntry(p.key, [
                SetCell("tx", n, v, timestamp_micros=p.epoch_ms * 1000) for n, v in
                {"amount": keys.pence_to_bytes(p.amount), "currency": p.currency, "merchant": p.merchant, "mcc": p.mcc,
                 "channel": p.channel, "country": p.country, "status": p.status}.items()]) for p in mine])
            bucket, at = keys.velocity_bucket(now)
            profile.mutate_row(keys.profile_key("0000"), [SetCell("profile", b"segment", b"standard"), SetCell("risk", b"score", b"0.42"),
                                                          AddToCell("vel", bucket, 3, timestamp_micros=at)])
            print(f"card 0000 created: {len(mine)} payments, a profile row with a risk score and a counter")

        if step in ("erase-setup", "erase"):
            def where_is_it() -> dict:
                prefix = keys.card_prefix("0000")
                rows = payments.read_rows(ReadRowsQuery(row_ranges=RowRange(start_key=prefix, end_key=keys.prefix_end(prefix)), row_filter=CellsColumnLimitFilter(1)))
                row = profile.read_row(keys.profile_key("0000"))
                fraud = client.get_authorized_view(INSTANCE, "card_profile", "fraud_view").read_row(keys.profile_key("0000"))
                risk = list(client.execute_query("SELECT score FROM card_risk WHERE card_id = '0000'", INSTANCE))
                total = list(client.execute_query("SELECT SUM(payments) AS n FROM merchant_daily", INSTANCE))[0]["n"]
                return {"payments rows": len(rows), "card_profile cells": len(row.cells) if row else 0,
                        "fraud_view cells": len(fraud.cells) if fraud else 0, "card_risk rows": len(risk),
                        "payments counted in merchant_daily": total}

            if step == "erase-setup":
                start = time.perf_counter()
                while where_is_it()["payments counted in merchant_daily"] < 53_924 + 278 and time.perf_counter() - start < 300:
                    time.sleep(2)
            if step == "erase":
                start = time.perf_counter()
                tables.drop_row_range(request={"name": schema.table_name("payments"), "row_key_prefix": keys.card_prefix("0000")})
                print(f"payments: drop_row_range(prefix card#0000#) took {time.perf_counter() - start:.2f} s")
                profile.mutate_row(keys.profile_key("0000"), [DeleteAllFromRow()])
                print("card_profile: the row card#0000 deleted (all three families)")
                start = time.perf_counter()
                while where_is_it()["payments counted in merchant_daily"] > 53_924 and time.perf_counter() - start < 600:
                    time.sleep(1)
                print(f"merchant_daily: back to the bank's own 53,924 payments {time.perf_counter() - start:.0f} s later, by itself")
            for place, count in where_is_it().items():
                print(f"    {place:<36} {count:>7,}")
