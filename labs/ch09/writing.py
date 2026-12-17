"""Chapter 9: writing. One row, many rows, conditional writes, read-modify-write, counters, timestamps, deletes.

Everything is written for card 0000, which is not one of the bank's 200 cards, and removed at the end.
"""
import datetime
import sys
import time
from concurrent.futures import ThreadPoolExecutor

from google.cloud.bigtable.data import (AddToCell, DeleteAllFromFamily, DeleteAllFromRow, DeleteRangeFromColumn,
                                        MutationsExceptionGroup, ReadRowsQuery, RowMutationEntry, RowRange, SetCell)
from google.cloud.bigtable.data.read_modify_write_rules import AppendValueRule, IncrementRule
from google.cloud.bigtable.data.row_filters import (CellsColumnLimitFilter, ColumnRangeFilter, FamilyNameRegexFilter,
                                                    ColumnQualifierRegexFilter, LiteralValueFilter, RowFilterChain)

from rowkey import data, keys, schema, timing
from rowkey.clients import admin_client, data_client
from rowkey.config import INSTANCE

SCRATCH = "ch09_scratch"
CARD = "0000"
PROFILE_KEY = keys.profile_key(CARD)
step = sys.argv[1]


def payment_cells(p: data.Payment) -> list[SetCell]:
    at = p.epoch_ms * 1000
    cells = {"amount": keys.pence_to_bytes(p.amount), "currency": p.currency, "merchant": p.merchant, "mcc": p.mcc,
             "channel": p.channel, "country": p.country, "status": p.status}
    return [SetCell("tx", name, value, timestamp_micros=at) for name, value in cells.items()]


def show(row, only: str | None = None) -> None:
    for c in row.cells:
        if only and c.family != only:
            continue
        value = keys.pence_from_bytes(c.value) if c.family == "vel" or c.qualifier == b"amount" else c.value.decode()
        print(f"    {c.family + ':' + c.qualifier.decode():<24} {value}")


def one_card_range(card_id: str) -> RowRange:
    prefix = keys.card_prefix(card_id)
    return RowRange(start_key=prefix, end_key=keys.prefix_end(prefix))


admin = admin_client()
if step == "setup":
    schema.create_table(admin, SCRATCH, replace=True, families={
        "tx": schema.family(schema.keep_versions(2)), "n": schema.family(schema.keep_versions(1))})
    print(f"created {SCRATCH} (families tx, n)")
    sys.exit()

with data_client() as client:
    payments, profile, scratch = (client.get_table(INSTANCE, t) for t in ("payments", "card_profile", SCRATCH))
    now = datetime.datetime.now(keys.UTC)

    def stored() -> int:
        return len(payments.read_rows(ReadRowsQuery(row_ranges=one_card_range(CARD), row_filter=CellsColumnLimitFilter(1))))

    if step == "single":
        p = data.Payment(CARD, keys.to_ms(datetime.datetime(2026, 12, 17, 9, 30, tzinfo=keys.UTC)), 1250, "GBP", "m-001", "5411", "chip", "GB", "approved")
        payments.mutate_row(p.key, payment_cells(p))
        print(f"mutate_row: one request, one row, 7 cells, all or nothing\n  {p.key.decode()}")
        show(payments.read_row(p.key))
        print(timing.line("the same write again, 50 times", timing.measure(lambda: payments.mutate_row(p.key, payment_cells(p)), 50)))

    elif step == "batch":
        base = keys.to_ms(datetime.datetime(2026, 12, 17, 10, 0, tzinfo=keys.UTC))
        good = [data.Payment(CARD, base + i * 60_000, 500 + i, "GBP", "m-002", "5812", "contactless", "GB", "approved") for i in range(4)]
        payments.bulk_mutate_rows([RowMutationEntry(p.key, payment_cells(p)) for p in good])
        print(f"bulk_mutate_rows: 4 rows in one request. Rows of card {CARD} now stored: {stored()}")

        def attempt(label, bad_entry):
            later = [RowMutationEntry(keys.payment_key(CARD, p.epoch_ms + 3_600_000), payment_cells(p)) for p in good]
            print(f"{label}:")
            try:
                payments.bulk_mutate_rows(later[:2] + [bad_entry] + later[2:])
            except MutationsExceptionGroup as group:
                print(f"    raised {type(group).__name__}: {group.message}")
                for failed in group.exceptions[:3]:
                    cause = failed.__cause__
                    print(f"    row {failed.index}: {type(cause).__name__}: {str(getattr(cause, 'message', cause))[:140]}")
                print(f"    ... rows of card {CARD} now stored: {stored()}")

        attempt("4 new good rows and, third in the request, a row that names a family that does not exist",
                RowMutationEntry(keys.payment_key(CARD, base - 1), [SetCell("nosuch", b"amount", b"1")]))
        attempt("the same 4 good rows and a row key of 5,000 bytes",
                RowMutationEntry(b"k" * 5000, [SetCell("tx", b"amount", b"1")]))
        print("a batch is not a transaction: rows are applied one by one and the error lists each row that failed.")
        print("Here, though, one row with a mistake in it had the whole request refused: the good rows were not written.")

    elif step == "conditional":
        profile.mutate_row(PROFILE_KEY, [SetCell("profile", b"status", b"active"), SetCell("profile", b"segment", b"standard")])
        is_active = RowFilterChain([FamilyNameRegexFilter("profile"), ColumnQualifierRegexFilter(b"status"),
                                    CellsColumnLimitFilter(1), LiteralValueFilter(b"active")])

        def block(who: bytes) -> bool:
            """Block the card only if it is active now. The check and the write are one step on the server."""
            return profile.check_and_mutate_row(PROFILE_KEY, is_active, true_case_mutations=[
                SetCell("profile", b"status", b"blocked"), SetCell("profile", b"blocked_by", who)])

        print(f"fraud check A tries to block card {CARD}: the condition matched = {block(b'check-A')}")
        print(f"fraud check B tries a moment later:      the condition matched = {block(b'check-B')}")
        show(profile.read_row(PROFILE_KEY), only="profile")
        print("only A's write happened: B's condition (status = active) was no longer true.")
        print("profile:status is listed twice: the family keeps 1 version, but the old one stays until a compaction.")
        print("That is why the condition takes the newest version first (CellsColumnLimitFilter(1)) and only then compares the value.")
        print(timing.line("check_and_mutate_row, 50 times", timing.measure(lambda: block(b"again"), 50)))

    elif step == "rmw":
        row = scratch.read_modify_write_row(b"card#0000", [IncrementRule("n", b"logins", 1), AppendValueRule("tx", b"tags", b"travel;")])
        row = scratch.read_modify_write_row(b"card#0000", [IncrementRule("n", b"logins", 5), AppendValueRule("tx", b"tags", b"online;")])
        print("read_modify_write_row twice: +1 then +5 on n:logins, two appends to tx:tags. The call returns the new cells:")
        for c in row.cells:
            print(f"    {c.family}:{c.qualifier.decode():<8} {keys.pence_from_bytes(c.value) if c.family == 'n' else c.value.decode()}")
        print("an ordinary family: the first increment made the cell (an empty cell counts as 0); the value is 8 big-endian bytes.")

    elif step == "counters":
        # Q4. Every payment adds 1 to the card's counter for its 10-minute bucket. Family vel is a SUM aggregate:
        # AddToCell sends "+1" and Bigtable does the adding. Nothing is read first.
        this_bucket, this_ts = keys.velocity_bucket(now)
        last_bucket, last_ts = keys.velocity_bucket(now - datetime.timedelta(minutes=10))
        profile.mutate_row(PROFILE_KEY, [DeleteAllFromFamily("vel")])
        for _ in range(3):
            profile.mutate_row(PROFILE_KEY, [AddToCell("vel", last_bucket, 1, timestamp_micros=last_ts)])
        for _ in range(4):
            profile.mutate_row(PROFILE_KEY, [AddToCell("vel", this_bucket, 1, timestamp_micros=this_ts)])
        print(f"7 payments counted: 3 in bucket {last_bucket.decode()}, 4 in bucket {this_bucket.decode()}")

        def recent_payments() -> int:
            """Q4: this bucket and the one before it, in one point read of two columns."""
            only = RowFilterChain([FamilyNameRegexFilter("vel"), ColumnRangeFilter("vel", start_qualifier=last_bucket, end_qualifier=this_bucket, inclusive_end=True)])
            row = profile.read_row(PROFILE_KEY, row_filter=only)
            return sum(keys.pence_from_bytes(c.value) for c in row.cells) if row else 0

        show(profile.read_row(PROFILE_KEY, row_filter=FamilyNameRegexFilter("vel")))
        print(f"Q4, payments of card {CARD} in the current and the previous 10-minute bucket: {recent_payments()}")
        results = timing.compare({"count one payment (AddToCell)": lambda: profile.mutate_row(PROFILE_KEY, [AddToCell("vel", b"pay#timing", 1, timestamp_micros=this_ts)]),
                                  "Q4 read the two buckets": recent_payments}, 100)
        for label, m in results.items():
            print(timing.line(label, m))

        # the reason for a server-side counter: 8 writers at once, 400 increments
        profile.mutate_row(PROFILE_KEY, [DeleteAllFromFamily("vel"), SetCell("profile", b"count_by_hand", keys.pence_to_bytes(0))])

        def add_on_server(_):
            profile.mutate_row(PROFILE_KEY, [AddToCell("vel", this_bucket, 1, timestamp_micros=this_ts)])

        def add_in_application(_):
            current = keys.pence_from_bytes(profile.read_row(PROFILE_KEY).get_cells("profile", b"count_by_hand")[0].value)
            profile.mutate_row(PROFILE_KEY, [SetCell("profile", b"count_by_hand", keys.pence_to_bytes(current + 1))])

        with ThreadPoolExecutor(8) as pool:
            list(pool.map(add_on_server, range(400)))
            list(pool.map(add_in_application, range(400)))
        row = profile.read_row(PROFILE_KEY, row_filter=CellsColumnLimitFilter(1))
        print("400 increments from 8 threads at once:")
        print(f"    AddToCell on the aggregate family:         counter = {keys.pence_from_bytes(row.get_cells('vel', this_bucket)[0].value)}")
        print(f"    read, add 1 in the application, write back: counter = {keys.pence_from_bytes(row.get_cells('profile', b'count_by_hand')[0].value)}  (lost updates)")
        try:
            profile.mutate_row(PROFILE_KEY, [SetCell("vel", b"pay#set", keys.pence_to_bytes(5))])
            print("SetCell on the aggregate family: accepted")
        except Exception as err:  # noqa: BLE001
            print(f"SetCell on the aggregate family is refused: {type(err).__name__}: {str(getattr(err, 'message', err))[:200]}")

    elif step == "timestamps":
        t1, t2 = 1_797_500_000_000_000, 1_797_500_060_000_000  # two moments, a minute apart, in microseconds
        scratch.mutate_row(b"card#0000#ts", [SetCell("tx", b"status", b"settled (the later event)", timestamp_micros=t2)])
        scratch.mutate_row(b"card#0000#ts", [SetCell("tx", b"status", b"authorised (arrived late)", timestamp_micros=t1)])
        cells = scratch.read_row(b"card#0000#ts").cells
        print("two writes, the OLDER event written last. Newest first means newest TIMESTAMP, not last written:")
        for c in cells:
            print(f"    @ {c.timestamp_micros}  {c.value.decode()}")
        for label, cell in [("timestamp given by the application", SetCell("tx", b"s", b"v", timestamp_micros=t1)),
                            ("no timestamp (the client library stamps its own clock)", SetCell("tx", b"s", b"v")),
                            ("timestamp -1 (the server stamps it on arrival)", SetCell("tx", b"s", b"v", timestamp_micros=-1))]:
            print(f"    {label:<56} safe to retry: {cell.is_idempotent()}")
        scratch.mutate_row(b"card#0000#srv", [SetCell("tx", b"s", b"v", timestamp_micros=-1)])
        stamped = scratch.read_row(b"card#0000#srv").cells[0].timestamp_micros
        print(f"the server's stamp: {stamped} (microseconds; this table keeps milliseconds, so it ends in 000: {stamped % 1000 == 0})")
        try:
            scratch.mutate_row(b"card#0000#ts", [SetCell("tx", b"s", b"v", timestamp_micros=t1 + 1)])
            print("a timestamp that is not a whole millisecond: accepted")
        except Exception as err:  # noqa: BLE001
            print(f"a timestamp that is not a whole millisecond is refused: {type(err).__name__}: {str(getattr(err, 'message', err))[:160]}")

    elif step == "deletes":
        base = [SetCell("tx", b"amount", b"12.50", timestamp_micros=1000), SetCell("tx", b"amount", b"13.00", timestamp_micros=2000),
                SetCell("tx", b"merchant", b"m-001", timestamp_micros=1000), SetCell("n", b"logins", b"7", timestamp_micros=1000)]

        def cells_left(key=b"card#0000#del"):
            row = scratch.read_row(key)
            return "(no row)" if row is None else ", ".join(f"{c.family}:{c.qualifier.decode()}@{c.timestamp_micros}" for c in row.cells)

        scratch.mutate_row(b"card#0000#del", base)
        print(f"start:                                   {cells_left()}")
        scratch.mutate_row(b"card#0000#del", [DeleteRangeFromColumn("tx", b"amount", start_timestamp_micros=0, end_timestamp_micros=2000)])
        print(f"delete tx:amount versions before @2000:  {cells_left()}")
        scratch.mutate_row(b"card#0000#del", [DeleteRangeFromColumn("tx", b"merchant")])
        print(f"delete the column tx:merchant:           {cells_left()}")
        scratch.mutate_row(b"card#0000#del", [DeleteAllFromFamily("tx")])
        print(f"delete the family tx from this row:      {cells_left()}")
        scratch.mutate_row(b"card#0000#del", [DeleteAllFromRow()])
        print(f"delete the row:                          {cells_left()}")
        print("a row with no cells does not exist: there is nothing to 'keep empty'.")

        # many rows at once: DropRowRange deletes every row with a key prefix. It is an ADMIN call.
        three = data.payments(["1042", "2718", "3141"])
        scratch.bulk_mutate_rows([RowMutationEntry(p.key, payment_cells(p)) for p in three])

        def count(card_id):
            return len(scratch.read_rows(ReadRowsQuery(row_ranges=one_card_range(card_id), row_filter=CellsColumnLimitFilter(1))))

        print(f"three cards loaded into {SCRATCH}: 1042 has {count('1042')} rows, 2718 has {count('2718')}, 3141 has {count('3141')}")
        start = time.perf_counter()
        admin.table_admin_client.drop_row_range(request={"name": schema.table_name(SCRATCH), "row_key_prefix": keys.card_prefix("1042")})
        print(f"drop_row_range(prefix card#1042#) took {time.perf_counter() - start:.2f} s: 1042 has {count('1042')} rows, 2718 has {count('2718')}, 3141 has {count('3141')}")
        start = time.perf_counter()
        doomed = scratch.read_rows(ReadRowsQuery(row_ranges=one_card_range("2718"), row_filter=CellsColumnLimitFilter(1)))
        scratch.bulk_mutate_rows([RowMutationEntry(r.row_key, [DeleteAllFromRow()]) for r in doomed])
        print(f"the data API way, read the keys then delete each row, took {time.perf_counter() - start:.2f} s: 2718 has {count('2718')} rows")

    elif step == "cleanup":
        rows = payments.read_rows(ReadRowsQuery(row_ranges=one_card_range(CARD), row_filter=CellsColumnLimitFilter(1)))
        if rows:
            payments.bulk_mutate_rows([RowMutationEntry(r.row_key, [DeleteAllFromRow()]) for r in rows])
        profile.mutate_row(PROFILE_KEY, [DeleteAllFromRow()])
        print(f"card {CARD} removed: {len(rows)} payment rows and its profile row")
        print(f"deleted {SCRATCH}: {schema.drop_table(admin, SCRATCH)}")
