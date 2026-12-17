"""Chapter 5: the row key is the only index. Sorted order, where writes land, the patterns, and "latest N"."""
import bisect
import collections
import hashlib
import random
import sys
import time

from google.cloud.bigtable.data import DeleteAllFromRow, ReadRowsQuery, RowMutationEntry, RowRange, SetCell

from rowkey import data, keys, schema
from rowkey.clients import admin_client, data_client
from rowkey.config import INSTANCE

TIME_FIRST, CARD_FIRST = "ch05_time_first", "ch05_card_first"
step = sys.argv[1]


def time_first_key(p: data.Payment) -> bytes:
    """The key most people write first: the time, then the card. Do not use it."""
    return f"{p.epoch_ms:013d}#card#{p.card_id}".encode()


def salted_key(p: data.Payment, buckets: int = 8) -> bytes:
    """A salt in front of the time: a small number worked out from the card, so writes spread over 8 places."""
    salt = int(hashlib.md5(p.card_id.encode()).hexdigest(), 16) % buckets
    return f"{salt}#{p.epoch_ms:013d}#card#{p.card_id}".encode()


def hashed_key(p: data.Payment) -> bytes:
    """A hash of the whole key in front: perfectly even, and no range scan means anything any more."""
    plain = f"{p.epoch_ms:013d}#card#{p.card_id}"
    return f"{hashlib.md5(plain.encode()).hexdigest()[:8]}#{plain}".encode()


def bucket_key(p: data.Payment) -> bytes:
    """A time bucket: one row per card per day, the payments as columns in it (chapter 6 measures this one)."""
    return f"card#{p.card_id}#{p.day}".encode()


def ranges_of(sorted_keys: list[bytes], parts: int = 10) -> list[bytes]:
    """Split points that cut the keys into equal parts, as Bigtable cuts a big table into tablets."""
    return [sorted_keys[len(sorted_keys) * i // parts] for i in range(1, parts)]


def landing(name: str, make_key, history: list[data.Payment], incoming: list[data.Payment]) -> None:
    """Cut the existing rows into 10 equal ranges, then count which range each new write falls in."""
    splits = ranges_of(sorted(make_key(p) for p in history))
    hits = collections.Counter(bisect.bisect_right(splits, make_key(p)) for p in incoming)
    bars = " ".join(f"{100 * hits.get(i, 0) / len(incoming):3.0f}%" for i in range(10))
    print(f"{name:<34} {bars}   busiest range takes {100 * max(hits.values()) / len(incoming):.0f}%")


if step == "create":
    admin = admin_client()
    for table_id in (TIME_FIRST, CARD_FIRST):
        schema.create_table(admin, table_id, {"tx": schema.family(schema.keep_versions(1))}, replace=True)
        print(f"created {table_id}")
    sys.exit()

if step == "drop":
    admin = admin_client()
    for table_id in (TIME_FIRST, CARD_FIRST):
        print(f"deleted {table_id}: {schema.drop_table(admin, table_id)}")
    sys.exit()

if step == "patterns":
    p = data.payments(["1042"])[-1]
    when = keys.from_ms(p.epoch_ms)
    print(f"one payment: card {p.card_id}, {when:%Y-%m-%d %H:%M:%S}.{p.epoch_ms % 1000:03d} UTC, at {p.merchant}")
    for name, key in [
        ("time first (avoid)", time_first_key(p)),
        ("field promotion: card first", f"card#{p.card_id}#{p.epoch_ms:013d}".encode()),
        ("  + reversed timestamp (the design)", p.key),
        ("salted time (8 buckets)", salted_key(p)),
        ("hashed", hashed_key(p)),
        ("reversed value (card id backwards)", f"card#{p.card_id[::-1]}#{p.epoch_ms:013d}".encode()),
        ("time bucket: card and day", bucket_key(p)),
    ]:
        print(f"    {name:<38} {key.decode()}")
    print(f"the reversed timestamp is {keys.MAX_MS} - {p.epoch_ms} = {keys.reversed_ms(p.epoch_ms)}; parsed back: {keys.parse_payment_key(p.key)}")
    sys.exit()

if step == "landing":
    everything = data.payments()
    last_day = data.LAST_DAY.isoformat()
    history = [p for p in everything if p.day < last_day]
    incoming = [p for p in everything if p.day == last_day]
    print(f"{len(history)} payments already stored (89 days), cut into 10 equal key ranges; then the last day's {len(incoming)} payments arrive.")
    print("share of the new writes landing in each range, first range on the left:")
    landing("time first", time_first_key, history, incoming)
    landing("card first, reversed time (design)", lambda p: p.key, history, incoming)
    landing("salted time (8 buckets)", salted_key, history, incoming)
    landing("hashed", hashed_key, history, incoming)
    sys.exit()

with data_client() as client:
    time_first, card_first = client.get_table(INSTANCE, TIME_FIRST), client.get_table(INSTANCE, CARD_FIRST)

    if step == "sorted":
        written = [b"card#9", b"card#10", b"card#1042", b"Card#1042", b"card#1042#2026-12-17", b"card#104", b"card#0009", b"card#0010", b"card-1042", b"card#"]
        random.Random(5).shuffle(written)
        print("written in this order:", ", ".join(k.decode() for k in written))
        card_first.bulk_mutate_rows([RowMutationEntry(k, [SetCell("tx", b"x", b"")]) for k in written])
        print("read back (Bigtable's order, byte by byte):")
        for row in card_first.read_rows(ReadRowsQuery()):
            print(f"    {row.row_key.decode():<22} {row.row_key.hex(' ')}")
        print("card#10 comes before card#9: keys are compared as bytes, not as numbers. Pad numbers (card#0009, card#0010).")
        for k in written:
            card_first.mutate_row(k, [DeleteAllFromRow()])

    elif step == "burst":
        # the same payments into both tables, in the order they happened, as fast as one client can send them
        stream = sorted(data.payments(), key=lambda p: p.epoch_ms)
        for table, make_key in ((time_first, time_first_key), (card_first, lambda p: p.key)):
            start = time.perf_counter()
            for i in range(0, len(stream), 2000):
                table.bulk_mutate_rows([RowMutationEntry(make_key(p), [
                    SetCell("tx", b"amount", keys.pence_to_bytes(p.amount), timestamp_micros=p.epoch_ms * 1000),
                    SetCell("tx", b"merchant", p.merchant, timestamp_micros=p.epoch_ms * 1000)]) for p in stream[i:i + 2000]])
            took = time.perf_counter() - start
            print(f"{table.table_id}: {len(stream)} rows in {took:.1f} s = {len(stream) / took:,.0f} rows a second")

    elif step == "tablets":
        for table in (time_first, card_first):
            samples = table.sample_row_keys()
            print(f"{table.table_id}: {len(samples)} sample(s) from Bigtable")
            for key, offset in samples:
                print(f"    up to {key.decode() or '(the end of the table)':<28} offset_bytes = {offset:,}")

    elif step == "latest":
        prefix = keys.card_prefix("1042")
        one_card = RowRange(start_key=prefix, end_key=keys.prefix_end(prefix))
        print("card first with the time REVERSED: the first 5 rows of the card are its 5 newest payments")
        for row in card_first.read_rows(ReadRowsQuery(row_ranges=one_card, limit=5)):
            card, ms = keys.parse_payment_key(row.row_key)
            print(f"    {row.row_key.decode()}   {keys.from_ms(ms):%Y-%m-%d %H:%M:%S}   {keys.pence_from_bytes(row.get_cells('tx', b'amount')[0].value) / 100:8.2f}")
        total = len(card_first.read_rows(ReadRowsQuery(row_ranges=one_card)))
        print(f"rows read from Bigtable: 5 of the card's {total}")
        print("time first: there is no prefix for 'card 1042'. Its newest payments are found by reading from the end and throwing rows away:")
        rows = time_first.read_rows(ReadRowsQuery())
        mine = [r.row_key.decode() for r in rows if r.row_key.endswith(b"#card#1042")][-5:]
        print(f"    rows read: {len(rows)} (the whole table), rows kept: 5, for example {mine[-1]}")
