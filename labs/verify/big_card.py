"""Verification for chapter 10, section 10.4: does SQL's ORDER BY _key DESC LIMIT 5 stay flat as a card grows,
while reading the whole card grows with it? One test card with 10,000 payments in a scratch table vfy_bigcard
(payments is not touched), keyed and shaped like payments (seven cells a row in family tx).

Steps: load, time, drop.
"""
import datetime
import os
import random
import sys
import time

from google.cloud.bigtable.data import ReadRowsQuery, RowMutationEntry, RowRange, SetCell

from rowkey import keys, schema, timing
from rowkey.clients import admin_client, data_client
from rowkey.config import INSTANCE

T = "vfy_bigcard"
CARD = "0010"
N = 10_000
step = sys.argv[1]
SQL = f"SELECT _key FROM {T} WHERE _key >= @first AND _key < @last ORDER BY _key DESC LIMIT 5"
SQL_PAYMENTS = "SELECT _key FROM payments WHERE _key >= @first AND _key < @last ORDER BY _key DESC LIMIT 5"


def card_range(card):
    p = keys.card_prefix(card)
    return RowRange(start_key=p, end_key=keys.prefix_end(p))


def params(card):
    p = keys.card_prefix(card)
    return {"first": p, "last": keys.prefix_end(p)}


if step == "load":
    made = schema.create_table(admin_client(), T, {"tx": schema.family(schema.keep_versions(1))})
    rnd = random.Random(10)
    start_ms = keys.to_ms(datetime.datetime(2026, 9, 18, tzinfo=keys.UTC))
    entries = []
    for i in range(N):
        ms = start_ms + i * 777_600  # one payment every 13 minutes: 10,000 payments over about 90 days
        entries.append(RowMutationEntry(keys.payment_key(CARD, ms), [
            SetCell("tx", "amount", keys.pence_to_bytes(rnd.randint(100, 20_000)), timestamp_micros=ms * 1000),
            SetCell("tx", "currency", b"GBP", timestamp_micros=ms * 1000),
            SetCell("tx", "merchant", f"m-{rnd.randint(1, 40):03d}".encode(), timestamp_micros=ms * 1000),
            SetCell("tx", "mcc", b"5411", timestamp_micros=ms * 1000),
            SetCell("tx", "channel", b"contactless", timestamp_micros=ms * 1000),
            SetCell("tx", "country", b"GB", timestamp_micros=ms * 1000),
            SetCell("tx", "status", b"approved", timestamp_micros=ms * 1000)]))
    with data_client() as client:
        t = client.get_table(INSTANCE, T)
        s = time.perf_counter()
        for i in range(0, N, 2000):
            t.bulk_mutate_rows(entries[i:i + 2000])
        rows = t.read_rows(ReadRowsQuery(row_ranges=card_range(CARD)))
        print(f"{T}: {'created' if made else 'already there'}; card {CARD}: {len(rows):,} payments,"
              f" {sum(len(r.cells) for r in rows):,} cells, loaded in {time.perf_counter() - s:.1f} s")

elif step == "time":
    runs = int(os.environ.get("RUNS", "5"))
    with data_client() as client:
        big, pay = client.get_table(INSTANCE, T), client.get_table(INSTANCE, "payments")
        sql_keys = [r["_key"] for r in client.execute_query(SQL, INSTANCE, parameters=params(CARD))]
        app_keys = [r.row_key for r in big.read_rows(ReadRowsQuery(row_ranges=card_range(CARD)))[-5:]][::-1]
        print(f"the oldest 5 by SQL and by reading the whole card are the same rows: {sql_keys == app_keys}")
        print(f"  oldest: {sql_keys[0].decode()}  ({keys.from_ms(keys.parse_payment_key(sql_keys[0])[1]):%Y-%m-%d %H:%M} UTC)")
        results = timing.compare({
            f"card {CARD}, 10,000 rows: read the whole card, keep last 5": lambda: big.read_rows(ReadRowsQuery(row_ranges=card_range(CARD)))[-5:],
            f"card {CARD}, 10,000 rows: SQL ORDER BY _key DESC LIMIT 5": lambda: list(client.execute_query(SQL, INSTANCE, parameters=params(CARD))),
            "card 1042, 278 rows (payments): read the whole card, keep last 5": lambda: pay.read_rows(ReadRowsQuery(row_ranges=card_range("1042")))[-5:],
            "card 1042, 278 rows (payments): SQL ORDER BY _key DESC LIMIT 5": lambda: list(client.execute_query(SQL_PAYMENTS, INSTANCE, parameters=params("1042"))),
        }, runs)
        for label, m in results.items():
            print(f"  {label:<66} median {m['median']:7.1f} ms   min {m['min']:7.1f}   max {m['max']:7.1f}   ({m['n']} runs)")

elif step == "drop":
    print(f"deleted {T}: {schema.drop_table(admin_client(), T)}")
