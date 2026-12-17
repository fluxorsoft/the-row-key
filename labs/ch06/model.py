"""Chapter 6: the card activity store. Create the tables, load the bank's data, and measure two designs.

Tall (the design): one row per payment,  card#<card>#<reversed_ms>,  seven columns in family tx.
Wide (the rival):  one row per card per day,  card#<card>#<reversed_day>,  one column per payment.
"""
import datetime
import itertools
import sys
import time

from google.cloud.bigtable.data import DeleteAllFromRow, ReadRowsQuery, RowMutationEntry, RowRange, SetCell
from google.cloud.bigtable.data.row_filters import CellsColumnLimitFilter, RowFilterChain, StripValueTransformerFilter

from rowkey import data, keys, schema, timing
from rowkey.clients import admin_client, data_client
from rowkey.config import INSTANCE

WIDE = "ch06_wide"
step = sys.argv[1]


def tall_entry(p: data.Payment) -> RowMutationEntry:
    """One payment, one row. Each cell carries the payment's own time, so loading twice changes nothing."""
    at = p.epoch_ms * 1000
    cells = {"amount": keys.pence_to_bytes(p.amount), "currency": p.currency, "merchant": p.merchant, "mcc": p.mcc,
             "channel": p.channel, "country": p.country, "status": p.status}
    return RowMutationEntry(p.key, [SetCell("tx", name, value, timestamp_micros=at) for name, value in cells.items()])


def wide_key(card_id: str, day: str) -> bytes:
    """One row per card per day; the day is reversed (99999999 - yyyymmdd) so the newest day sorts first."""
    return f"card#{card_id}#{99999999 - int(day.replace('-', '')):08d}".encode()


def wide_cell(p: data.Payment) -> SetCell:
    """One payment, one column: the column name is the reversed time of day, the value is the whole payment."""
    name = f"{86_399_999 - p.epoch_ms % 86_400_000:08d}"
    value = "|".join([str(p.amount), p.currency, p.merchant, p.mcc, p.channel, p.country, p.status])
    return SetCell("tx", name, value, timestamp_micros=p.epoch_ms * 1000)


def wide_entries(payments: list[data.Payment]) -> list[RowMutationEntry]:
    grouped = itertools.groupby(sorted(payments, key=lambda p: (p.card_id, p.day)), key=lambda p: (p.card_id, p.day))
    return [RowMutationEntry(wide_key(card, day), [wide_cell(p) for p in group]) for (card, day), group in grouped]


def load(table, entries: list[RowMutationEntry], label: str) -> None:
    start = time.perf_counter()
    for i in range(0, len(entries), 2000):  # 2,000 rows a request; the limit is 100,000 mutations a request
        table.bulk_mutate_rows(entries[i:i + 2000])
    took = time.perf_counter() - start
    cells = sum(len(e.mutations) for e in entries)
    print(f"{label}: {len(entries):,} rows, {cells:,} cells in {took:.1f} s ({len(entries) / took:,.0f} rows a second)")


def count_rows(table) -> int:
    keys_only = RowFilterChain([CellsColumnLimitFilter(1), StripValueTransformerFilter(True)])
    return sum(1 for _ in table.read_rows_stream(ReadRowsQuery(row_filter=keys_only)))


if step == "create":
    admin = admin_client()
    made = schema.create_table(admin, "payments", {"tx": schema.family(schema.keep_versions(1))})
    print(f"payments: {'created' if made else 'already there'}")
    made = schema.create_table(admin, "card_profile", {
        "profile": schema.family(schema.keep_versions(1)),
        "risk": schema.family(schema.either(schema.keep_versions(5), schema.keep_days(90))),
        "vel": schema.sum_family(schema.keep_days(1)),
    })
    print(f"card_profile: {'created' if made else 'already there'}")
    schema.create_table(admin, WIDE, {"tx": schema.family(schema.keep_versions(1))}, replace=True)
    print(f"{WIDE}: created (the rival design, deleted at the end)")
    sys.exit()

if step == "drop-wide":
    print(f"deleted {WIDE}: {schema.drop_table(admin_client(), WIDE)}")
    sys.exit()

with data_client() as client:
    payments, profile, wide = (client.get_table(INSTANCE, t) for t in ("payments", "card_profile", WIDE))

    if step == "load":
        everything = data.payments()
        print(f"generated: {len(data.cards())} cards, {len(data.merchants())} merchants, {len(everything):,} payments, "
              f"{data.FIRST_DAY} to {data.LAST_DAY}")
        load(payments, [tall_entry(p) for p in everything], "payments (tall)")
        load(wide, wide_entries(everything), f"{WIDE} (wide) ")
        today = int(datetime.datetime.now(keys.UTC).replace(hour=0, minute=0, second=0, microsecond=0).timestamp()) * 1_000_000
        entries = []
        for p in data.profiles():
            cells = [("profile", "segment", p.segment), ("profile", "limit", keys.pence_to_bytes(p.limit)),
                     ("profile", "opened", p.opened), ("profile", "status", p.status),
                     ("risk", "score", p.score), ("risk", "reason", p.reason), ("risk", "model", p.model)]
            entries.append(RowMutationEntry(keys.profile_key(p.card_id), [SetCell(f, q, v, timestamp_micros=today) for f, q, v in cells]))
        load(profile, entries, "card_profile   ")

    elif step == "look":
        row = payments.read_rows(ReadRowsQuery(row_ranges=RowRange(start_key=keys.card_prefix("1042")), limit=1))[0]
        print(f"payments, the newest row of card 1042:\n    {row.row_key.decode()}")
        for c in row.cells:
            value = keys.pence_from_bytes(c.value) if c.qualifier == b"amount" else c.value.decode()
            print(f"        tx:{c.qualifier.decode():<9} {value}")
        row = wide.read_rows(ReadRowsQuery(row_ranges=RowRange(start_key=keys.card_prefix("1042")), limit=1))[0]
        print(f"{WIDE}, the newest row of card 1042 (the same day):\n    {row.row_key.decode()}")
        for c in row.cells:
            print(f"        tx:{c.qualifier.decode():<9} {c.value.decode()}")
        row = profile.read_row(keys.profile_key("1042"))
        print(f"card_profile:\n    {row.row_key.decode()}")
        for c in row.cells:
            value = keys.pence_from_bytes(c.value) if c.qualifier == b"limit" else c.value.decode()
            print(f"        {c.family + chr(58) + c.qualifier.decode():<16} {value}")
        print(f"rows: payments {count_rows(payments):,}, {WIDE} {count_rows(wide):,}, card_profile {count_rows(profile):,}")

    elif step == "measure":
        cards = itertools.cycle(data.cards()[::7])  # a different card each time, 29 cards in turn

        def card_range(card_id, start=b"", end=None):
            prefix = keys.card_prefix(card_id)
            return RowRange(start_key=prefix + start, end_key=prefix + end if end else keys.prefix_end(prefix))

        # Q2: the latest 10 payments of one card
        def q2_tall():
            return payments.read_rows(ReadRowsQuery(row_ranges=card_range(next(cards)), limit=10))

        def q2_wide():
            # a day row holds 1 to 6 payments, so 10 day rows are sure to hold 10: read 10 rows, keep 10 cells
            rows = wide.read_rows(ReadRowsQuery(row_ranges=card_range(next(cards)), limit=10))
            return [c for r in rows for c in r.cells][:10], sum(len(r.cells) for r in rows)

        # Q3: one card's payments in November 2026
        first, last = datetime.datetime(2026, 11, 1, tzinfo=keys.UTC), datetime.datetime(2026, 12, 1, tzinfo=keys.UTC)

        def q3_tall():
            # reversed time: the range starts just after the END of the period and stops at its START
            start = f"{keys.reversed_ms(keys.to_ms(last)) + 1:013d}".encode()
            end = f"{keys.reversed_ms(keys.to_ms(first)) + 1:013d}".encode()
            return payments.read_rows(ReadRowsQuery(row_ranges=card_range(next(cards), start, end)))

        def q3_wide():
            return wide.read_rows(ReadRowsQuery(row_ranges=card_range(next(cards), b"79738869", b"79738899")))  # 30 Nov back to 1 Nov

        # Q5: the card's risk profile
        def q5():
            return profile.read_row(keys.profile_key(next(cards)))

        # Q1: store one payment (to a card that does not exist, removed afterwards)
        p = data.Payment("0000", keys.to_ms(last), 1250, "GBP", "m-001", "5411", "chip", "GB", "approved")

        def q1_tall():
            payments.mutate_row(p.key, list(tall_entry(p).mutations))

        def q1_wide():
            wide.mutate_row(wide_key("0000", p.day), [wide_cell(p)])

        print("measured from a laptop, the network to the instance included; a different card on every run;")
        print("the calls take turns (100 rounds), so a slow moment on the network hits them all alike")
        n_tall, some_wide = len(q3_tall()), q3_wide()
        notes = {
            "an empty round trip (a row that is not there)": (lambda: profile.row_exists(b"nobody"), ""),
            "Q1 store one payment            tall": (q1_tall, ""),
            "Q1 store one payment            wide": (q1_wide, ""),
            "Q2 latest 10 payments           tall": (q2_tall, "  10 rows, 70 cells"),
            "Q2 latest 10 payments           wide": (q2_wide, f"  10 rows, about {q2_wide()[1]} cells read to keep 10"),
            "Q3 one card, November           tall": (q3_tall, f"  about {n_tall} rows, {7 * n_tall} cells"),
            "Q3 one card, November           wide": (q3_wide, f"  about {len(some_wide)} rows, {sum(len(r.cells) for r in some_wide)} cells"),
            "   one card, all 90 days        tall": (lambda: payments.read_rows(ReadRowsQuery(row_ranges=card_range(next(cards)))), "  about 270 rows, 1,890 cells"),
            "   one card, all 90 days        wide": (lambda: wide.read_rows(ReadRowsQuery(row_ranges=card_range(next(cards)))), "  about 82 rows, 270 cells"),
            "Q5 risk profile (point read)": (q5, "  1 row, 7 cells"),
        }
        results = timing.compare({label: fn for label, (fn, _) in notes.items()}, 100)
        for label, (_, note) in notes.items():
            print(timing.line(label, results[label], note))
        same = sorted(keys.parse_payment_key(r.row_key)[1] for r in payments.read_rows(ReadRowsQuery(row_ranges=card_range("1042", f"{keys.reversed_ms(keys.to_ms(last)) + 1:013d}".encode(), f"{keys.reversed_ms(keys.to_ms(first)) + 1:013d}".encode()))))
        wide_rows = wide.read_rows(ReadRowsQuery(row_ranges=card_range("1042", b"79738869", b"79738899")))
        print(f"check, card 1042 in November: tall {len(same)} payments, wide {sum(len(r.cells) for r in wide_rows)} payments in {len(wide_rows)} rows")
        payments.mutate_row(p.key, [DeleteAllFromRow()])
        wide.mutate_row(wide_key("0000", p.day), [DeleteAllFromRow()])

    elif step == "change":
        # what each design makes of a change to ONE field of ONE payment: a payment is reversed
        newest = payments.read_rows(ReadRowsQuery(row_ranges=RowRange(start_key=keys.card_prefix("3141")), limit=1))[0]
        card, ms = keys.parse_payment_key(newest.row_key)
        print(f"tall: one small write to one cell:   {newest.row_key.decode()}  tx:status = b'{newest.get_cells('tx', b'status')[0].value.decode()}'  (7 bytes or so)")
        day_row = wide.read_rows(ReadRowsQuery(row_ranges=RowRange(start_key=keys.card_prefix("3141")), limit=1))[0]
        cell = day_row.cells[0]
        print(f"wide: read the value, change it in the application, write all of it back:\n      {day_row.row_key.decode()}  tx:{cell.qualifier.decode()} = b'{cell.value.decode()}'  ({len(cell.value)} bytes)")
        print("wide: 'only declined payments' or 'only merchant m-007' cannot be a column filter: the fields are inside the value.")
