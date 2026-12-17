"""Chapter 10: reading. Point reads, prefix and range scans, reverse scans, filters and their price, paging."""
import base64
import datetime
import sys

from google.cloud.bigtable.data import ReadRowsQuery, RowMutationEntry, RowRange, SetCell
from google.cloud.bigtable.data.row_filters import (CellsColumnLimitFilter, CellsRowLimitFilter, ColumnQualifierRegexFilter,
                                                    ColumnRangeFilter, ConditionalRowFilter, FamilyNameRegexFilter,
                                                    LiteralValueFilter, PassAllFilter, RowFilterChain,
                                                    StripValueTransformerFilter, ValueRangeFilter)

from rowkey import data, keys, schema, timing
from rowkey.clients import admin_client, data_client
from rowkey.config import INSTANCE

WIDE_ROW = "ch10_wide_row"
step = sys.argv[1]


def card_range(card_id: str, start: bytes = b"", end: bytes | None = None) -> RowRange:
    prefix = keys.card_prefix(card_id)
    return RowRange(start_key=prefix + start, end_key=prefix + end if end else keys.prefix_end(prefix))


def when(key: bytes) -> str:
    return f"{keys.from_ms(keys.parse_payment_key(key)[1]):%Y-%m-%d %H:%M}"


def size(rows) -> tuple[int, int]:
    """Cells, and bytes of values, in what came back."""
    return sum(len(r.cells) for r in rows), sum(len(c.value) for r in rows for c in r.cells)


def reversed_ms_text(moment: datetime.datetime) -> bytes:
    return f"{keys.reversed_ms(keys.to_ms(moment)) + 1:013d}".encode()


with data_client() as client:
    payments, profile = client.get_table(INSTANCE, "payments"), client.get_table(INSTANCE, "card_profile")
    newest = data.payments(["1042"])[-1]

    if step == "point":
        row = payments.read_row(newest.key)
        print(f"read_row({newest.key.decode()}): {len(row.cells)} cells, amount {keys.pence_from_bytes(row.get_cells('tx', b'amount')[0].value)} pence at {row.get_cells('tx', b'merchant')[0].value.decode()}")
        print(f"read_row of a key that is not there: {payments.read_row(b'card#1042#0000000000000')}")
        print(f"row_exists: {payments.row_exists(newest.key)} and {payments.row_exists(b'card#1042#0000000000000')}")
        twenty = [keys.profile_key(c) for c in data.cards()[:20]]
        rows = profile.read_rows(ReadRowsQuery(row_keys=twenty))
        print(f"20 keys in ONE request: {len(rows)} rows back, in key order")
        results = timing.compare({
            "point read, one payment (7 cells)": lambda: payments.read_row(newest.key),
            "row_exists": lambda: payments.row_exists(newest.key),
            "20 profiles, one request": lambda: profile.read_rows(ReadRowsQuery(row_keys=twenty)),
            "20 profiles, 20 requests": lambda: [profile.read_row(k) for k in twenty],
        }, 50)
        for label, m in results.items():
            print(timing.line(label, m))

    elif step == "scans":
        rows = payments.read_rows(ReadRowsQuery(row_ranges=card_range("1042")))
        print(f"prefix scan card#1042#: {len(rows)} rows, newest {when(rows[0].row_key)}, oldest {when(rows[-1].row_key)}")
        first, last = datetime.datetime(2026, 12, 1, tzinfo=keys.UTC), datetime.datetime(2026, 12, 8, tzinfo=keys.UTC)
        week = payments.read_rows(ReadRowsQuery(row_ranges=card_range("1042", reversed_ms_text(last), reversed_ms_text(first))))
        print(f"range scan, card 1042, 1 to 7 December: {len(week)} rows, from {when(week[0].row_key)} back to {when(week[-1].row_key)}")
        print(f"    start key {(keys.card_prefix('1042') + reversed_ms_text(last)).decode()}  (just after the END of the week: time runs backwards in this key)")
        print(f"    end key   {(keys.card_prefix('1042') + reversed_ms_text(first)).decode()}")
        several = payments.read_rows(ReadRowsQuery(row_ranges=RowRange(start_key=b"card#1042#", end_key=b"card#1100#"), row_filter=CellsRowLimitFilter(1)))
        cards = sorted({keys.parse_payment_key(r.row_key)[0] for r in several})
        print(f"range scan card#1042# to card#1100#: {len(several)} rows of {len(cards)} cards ({', '.join(cards)})")
        two = payments.read_rows(ReadRowsQuery(row_ranges=[card_range("1042"), card_range("3141")], limit=400))
        print(f"two ranges in one request (cards 1042 and 3141), limit 400: {len(two)} rows")
        results = timing.compare({
            "prefix scan, one card (about 270 rows)": lambda: payments.read_rows(ReadRowsQuery(row_ranges=card_range("1042"))),
            "range scan, one card, one week": lambda: payments.read_rows(ReadRowsQuery(row_ranges=card_range("1042", reversed_ms_text(last), reversed_ms_text(first)))),
            "latest 10 (prefix, limit 10)": lambda: payments.read_rows(ReadRowsQuery(row_ranges=card_range("1042"), limit=10)),
        }, 50)
        for label, m in results.items():
            print(timing.line(label, m))

    elif step == "reverse":
        from google.cloud.bigtable_v2 import BigtableClient
        from google.cloud.bigtable_v2.types import FeatureFlags, ReadRowsRequest, RowSet
        from google.cloud.bigtable_v2.types import RowRange as RawRowRange

        # the question: the card's FIRST five payments. The key puts the newest first, so they are the LAST five rows.
        prefix = keys.card_prefix("1042")
        everything = payments.read_rows(ReadRowsQuery(row_ranges=card_range("1042")))
        print(f"without a reverse scan: read all {len(everything)} rows, keep the last 5. Oldest: {when(everything[-1].row_key)}")
        print(f"ReadRowsQuery has no 'reversed' option in this client version: {[n for n in dir(ReadRowsQuery) if 'rev' in n.lower()]}")
        raw = BigtableClient()  # the generated client underneath the data client
        request = ReadRowsRequest(table_name=schema.table_name("payments"), rows_limit=5, reversed=True, rows=RowSet(
            row_ranges=[RawRowRange(start_key_closed=prefix, end_key_open=keys.prefix_end(prefix))]))
        try:
            list(raw.read_rows(request=request))
        except Exception as err:  # noqa: BLE001
            print(f"the request field exists, but the service refuses this client: {type(err).__name__}: {err.message}")

        def reverse_scan():
            """Tell the service this caller can take a reverse scan (a feature flag the Python client does not send yet)."""
            flag = base64.urlsafe_b64encode(FeatureFlags.serialize(FeatureFlags(reverse_scans=True))).decode()
            found = []
            for response in raw.read_rows(request=request, metadata=[("bigtable-features", flag)]):
                found += [chunk.row_key for chunk in response.chunks if chunk.row_key]
            return found

        print("with the feature flag sent by hand (a workaround, not a supported call):")
        for key in reverse_scan():
            print(f"    {key.decode()}   {when(key)}")
        sql = "SELECT _key FROM payments WHERE _key >= @first AND _key < @last ORDER BY _key DESC LIMIT 5"
        params = {"first": prefix, "last": keys.prefix_end(prefix)}
        rows = [r["_key"] for r in client.execute_query(sql, INSTANCE, parameters=params)]
        print(f"the supported way from Python today is SQL (chapter 11): ORDER BY _key DESC LIMIT 5 -> oldest {when(rows[0])}")
        results = timing.compare({
            "read the whole card, keep the last 5": lambda: payments.read_rows(ReadRowsQuery(row_ranges=card_range("1042")))[-5:],
            "reverse scan, limit 5 (feature flag)": reverse_scan,
            "SQL ORDER BY _key DESC LIMIT 5": lambda: list(client.execute_query(sql, INSTANCE, parameters=params)),
        }, 50)
        for label, m in results.items():
            print(timing.line(label, m))

    elif step == "filters":
        one = card_range("1042")
        status = RowFilterChain([ColumnQualifierRegexFilter(b"status"), LiteralValueFilter(b"declined")])
        hundred_pounds = RowFilterChain([ColumnQualifierRegexFilter(b"amount"),
                                         ValueRangeFilter(start_value=keys.pence_to_bytes(10_000), end_value=keys.pence_to_bytes(2**62))])
        choices = {
            "no filter": None,
            "family tx": FamilyNameRegexFilter("tx"),
            "columns amount and merchant (regex)": ColumnQualifierRegexFilter(b"amount|merchant"),
            "newest cell of each column": CellsColumnLimitFilter(1),
            "keys only (first cell, value stripped)": RowFilterChain([CellsRowLimitFilter(1), StripValueTransformerFilter(True)]),
            "status = declined": status,
            "status = declined, whole row": ConditionalRowFilter(status, true_filter=PassAllFilter(True)),
            "amount of 100.00 or more (value range)": hundred_pounds,
        }
        print("one card (278 rows); each filter runs on the server, the table shows what comes back")
        print(f"    {'filter':<40} {'rows':>5} {'cells':>6} {'value bytes':>12}")
        for label, f in choices.items():
            rows = payments.read_rows(ReadRowsQuery(row_ranges=one, row_filter=f))
            cells, nbytes = size(rows)
            print(f"    {label:<40} {len(rows):>5} {cells:>6} {nbytes:>12,}")
        row = payments.read_rows(ReadRowsQuery(row_ranges=one, row_filter=status, limit=1))[0]
        print(f"'status = declined' returns only the cell that matched: {[(c.qualifier.decode(), c.value.decode()) for c in row.cells]}")
        row = payments.read_rows(ReadRowsQuery(row_ranges=one, row_filter=hundred_pounds, limit=1))[0]
        print(f"the value range compares bytes, which works because amounts are big-endian integers: first match {keys.pence_from_bytes(row.cells[0].value)} pence")

        def in_the_app():
            rows = payments.read_rows(ReadRowsQuery(row_ranges=one))
            return [r for r in rows if r.get_cells("tx", b"status")[0].value == b"declined"]

        whole_row = choices["status = declined, whole row"]
        print("the price of a filter. One card:")
        results = timing.compare({
            "  no filter (278 rows back)": lambda: payments.read_rows(ReadRowsQuery(row_ranges=one)),
            "  filter in the application": in_the_app,
            "  status = declined on the server": lambda: payments.read_rows(ReadRowsQuery(row_ranges=one, row_filter=whole_row)),
        }, 50)
        for label, m in results.items():
            print(timing.line(label, m))
        print("the whole table: a filter saves the sending, not the reading. Bigtable still reads all 53,924 rows to find the few")
        declined = payments.read_rows(ReadRowsQuery(row_filter=whole_row))
        results = timing.compare({
            "  every row, no filter (53,924 back)": lambda: payments.read_rows(ReadRowsQuery()),
            f"  status = declined ({len(declined):,} back)": lambda: payments.read_rows(ReadRowsQuery(row_filter=whole_row)),
            "  keys only (53,924 back)": lambda: payments.read_rows(ReadRowsQuery(row_filter=choices["keys only (first cell, value stripped)"])),
        }, 5, warm_up=1)
        for label, m in results.items():
            print(timing.line(label, m))

    elif step == "paging":
        page_size, start, inclusive, page = 100, keys.card_prefix("1042"), True, 0
        end = keys.prefix_end(keys.card_prefix("1042"))
        print(f"card 1042's payments, {page_size} rows a page: the next page starts just after the last key of this one")
        while True:
            rows = payments.read_rows(ReadRowsQuery(limit=page_size, row_ranges=RowRange(start_key=start, end_key=end, start_is_inclusive=inclusive)))
            if not rows:
                break
            page += 1
            print(f"    page {page}: {len(rows):>3} rows, {when(rows[0].row_key)} back to {when(rows[-1].row_key)}; resume after {rows[-1].row_key.decode()}")
            start, inclusive = rows[-1].row_key, False
            if len(rows) < page_size:
                break
        stream = payments.read_rows_stream(ReadRowsQuery(row_ranges=card_range("1042")))
        first_three = [next(stream).row_key.decode() for _ in range(3)]
        print(f"or let the client stream them (read_rows_stream): rows arrive as you loop, first three {first_three}")

    elif step == "wide-row":
        # one row with a column for each of card 1042's payments: paging through CELLS, not rows
        admin = admin_client()
        schema.create_table(admin, WIDE_ROW, {"p": schema.family(schema.keep_versions(1))}, replace=True)
        wide = client.get_table(INSTANCE, WIDE_ROW)
        mine = data.payments(["1042"])
        wide.bulk_mutate_rows([RowMutationEntry(b"card#1042", [
            SetCell("p", f"{keys.reversed_ms(p.epoch_ms):013d}", keys.pence_to_bytes(p.amount), timestamp_micros=p.epoch_ms * 1000) for p in mine])])
        print(f"one row, {len(wide.read_row(b'card#1042').cells)} columns (one for each payment of card 1042)")
        last, page = None, 0
        while True:
            columns = ColumnRangeFilter("p", start_qualifier=last, inclusive_start=False) if last else FamilyNameRegexFilter("p")
            row = wide.read_row(b"card#1042", row_filter=RowFilterChain([columns, CellsRowLimitFilter(100)]))
            if row is None:
                break
            page += 1
            last = row.cells[-1].qualifier
            print(f"    page {page}: {len(row.cells):>3} cells, columns {row.cells[0].qualifier.decode()} to {last.decode()}")
        print(f"deleted {WIDE_ROW}: {schema.drop_table(admin, WIDE_ROW)}")
