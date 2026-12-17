"""Chapter 30: Fernhollow's payments move from Cassandra to Bigtable. Dual write, bulk copy, validate, cut over,
roll back. Runs in the client container (it needs the Cassandra driver and the Bigtable client together).

Usage: python labs/ch30/migration.py <step> [args]
  load                 the old system: Cassandra holds the history (up to 9 Dec)
  translate            the Cassandra row and the Bigtable row side by side; create the target table mig_payments
  app-write FROM TO    the payment application writes the payments of those days, as the switch says
  app-read CARD        the application reads a card's latest 5 payments, from where the switch says
  copy [CARD]          the bulk copy: every row in Cassandra (or one card's) into Bigtable, in batches of 500
  validate             counts and checksums per card, and a sample of rows compared field by field
  drop                 delete the target table
The switch is labs/ch30/switch.json: {"writes": "cassandra" | "both" | "bigtable", "reads": "cassandra" | "bigtable"}.
"""
import collections
import datetime
import hashlib
import json
import os
import random
import sys
import time

from cassandra.cluster import Cluster
from cassandra.query import BatchStatement
from google.api_core import exceptions
from google.cloud.bigtable.data import ReadRowsQuery, RowMutationEntry, RowRange, SetCell

from rowkey import data, keys, schema
from rowkey.clients import admin_client, data_client
from rowkey.config import INSTANCE

TARGET = "mig_payments"
SWITCH = os.path.join(os.path.dirname(__file__), "switch.json")
EPOCH = datetime.datetime(1970, 1, 1)
FIELDS = ("currency", "merchant", "mcc", "channel", "country", "status")
# Twelve cards: the three the book uses by name and nine more. About 3,500 payments in 90 days.
CARDS = ["1042", "2718", "3141"] + [c for c in data.cards() if c not in ("1042", "2718", "3141")][:9]
CUTOFF = "2026-12-10"  # the history that is already in Cassandra when the migration starts ends the day before

step, args = sys.argv[1], sys.argv[2:]
cluster = Cluster(["rowkey-cassandra"], protocol_version=4, connect_timeout=30)
cas = cluster.connect()
cas.default_timeout = 60


def switch() -> dict:
    with open(SWITCH) as f:
        return json.load(f)


def ms_of(paid_at: datetime.datetime) -> int:
    """The driver returns a naive UTC datetime with millisecond precision: whole milliseconds, no float rounding."""
    return (paid_at.replace(tzinfo=None) - EPOCH) // datetime.timedelta(milliseconds=1)


def to_bigtable(r) -> RowMutationEntry:
    """The translation: one Cassandra row (partition card_id, clustering paid_at) to one Bigtable row
    card#<card>#<reversed ms>, family tx. Every cell gets the payment's own time as its timestamp, so the bulk copy
    and the dual write produce the SAME cell for the same payment: running either twice changes nothing."""
    ms = ms_of(r.paid_at)
    ts = ms * 1000
    cells = [SetCell("tx", b"amount", keys.pence_to_bytes(r.amount_pence), timestamp_micros=ts)]
    cells += [SetCell("tx", f.encode(), getattr(r, f).encode(), timestamp_micros=ts) for f in FIELDS]
    return RowMutationEntry(keys.payment_key(r.card_id, ms), cells)


def from_bigtable(row) -> tuple:
    card, ms = keys.parse_payment_key(row.row_key)
    cell = {c.qualifier.decode(): c.value for c in row.cells}
    return (card, ms, keys.pence_from_bytes(cell["amount"])) + tuple(cell[f].decode() for f in FIELDS)


def from_cassandra(r) -> tuple:
    return (r.card_id, ms_of(r.paid_at), r.amount_pence) + tuple(getattr(r, f) for f in FIELDS)


Row = collections.namedtuple("Row", ("card_id", "paid_at", "amount_pence") + FIELDS)
SELECT = "SELECT card_id, paid_at, amount_pence, " + ", ".join(FIELDS) + " FROM fernhollow.payments"

if step == "load":
    cas.execute("CREATE KEYSPACE IF NOT EXISTS fernhollow WITH replication = {'class': 'SimpleStrategy', 'replication_factor': 1}")
    cas.execute("DROP TABLE IF EXISTS fernhollow.payments")
    cas.execute("""CREATE TABLE fernhollow.payments (
        card_id text, paid_at timestamp, amount_pence bigint, currency text, merchant text, mcc text, channel text,
        country text, status text, PRIMARY KEY ((card_id), paid_at)) WITH CLUSTERING ORDER BY (paid_at DESC)""")
    history = [p for p in data.payments(CARDS) if p.day < CUTOFF]
    ins = cas.prepare("INSERT INTO fernhollow.payments (card_id, paid_at, amount_pence, " + ", ".join(FIELDS) +
                      ") VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)")
    start = time.perf_counter()
    for card in CARDS:  # a batch holds one partition: the efficient kind of batch in Cassandra
        rows = [p for p in history if p.card_id == card]
        for i in range(0, len(rows), 50):
            b = BatchStatement()
            for p in rows[i:i + 50]:
                b.add(ins, (p.card_id, keys.from_ms(p.epoch_ms), p.amount, p.currency, p.merchant, p.mcc, p.channel, p.country, p.status))
            cas.execute(b)
    print(f"Cassandra fernhollow.payments: {len(history):,} payments of {len(CARDS)} cards, {history and min(p.day for p in history)}"
          f" to 2026-12-09, loaded in {time.perf_counter() - start:.1f} s")

elif step == "translate":
    r = cas.execute(SELECT + " WHERE card_id = '1042' LIMIT 1").one()
    entry = to_bigtable(r)
    print("one row in Cassandra (partition key card_id, clustering column paid_at DESC):")
    print(f"    card_id={r.card_id!r} paid_at={r.paid_at:%Y-%m-%d %H:%M:%S.%f}"[:-3] + f" amount_pence={r.amount_pence} "
          + " ".join(f"{f}={getattr(r, f)!r}" for f in FIELDS))
    print("the same payment in Bigtable (one row key, newest first by reversed time; family tx):")
    print(f"    row key {entry.row_key.decode()}")
    print("    " + ", ".join(f"tx:{m.qualifier.decode()}={keys.pence_from_bytes(m.new_value) if m.qualifier == b'amount' else m.new_value.decode()}"
                             for m in entry.mutations) + f"   (cell timestamp = paid_at, {entry.mutations[0].timestamp_micros})")
    created = schema.create_table(admin_client(), TARGET, {"tx": schema.family(schema.keep_versions(1))})
    print(f"target table {TARGET}: {'created' if created else 'already there'}, family tx (keep 1 version)")

elif step == "app-write":
    # The payment application. Cassandra stays the system of record until the switch says otherwise: it is written
    # first; a failed Bigtable write does not fail the payment, it is logged for repair.
    first, last = args
    todo = [p for p in data.payments(CARDS) if first <= p.day <= last]
    sw = switch()
    fail_key = os.environ.get("LAB_FAIL_ONE_BIGTABLE_WRITE")  # the lab's way of making one Bigtable write fail
    ins = cas.prepare("INSERT INTO fernhollow.payments (card_id, paid_at, amount_pence, " + ", ".join(FIELDS) +
                      ") VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)")
    failed, start = [], time.perf_counter()
    bt = data_client() if sw["writes"] in ("both", "bigtable") else None
    table = bt.get_table(INSTANCE, TARGET) if bt else None
    for p in todo:
        when = keys.from_ms(p.epoch_ms)
        if sw["writes"] in ("cassandra", "both"):
            cas.execute(ins, (p.card_id, when, p.amount, p.currency, p.merchant, p.mcc, p.channel, p.country, p.status))
        if table:
            entry = to_bigtable(Row(p.card_id, when.replace(tzinfo=None), p.amount, *(getattr(p, f) for f in FIELDS)))
            try:
                if fail_key and entry.row_key.decode() == fail_key:
                    raise exceptions.ServiceUnavailable("simulated: Bigtable did not answer in time")
                table.mutate_row(entry.row_key, list(entry.mutations))
            except exceptions.GoogleAPICallError as err:
                failed.append(entry.row_key.decode())
                print(f"    Bigtable write FAILED for {entry.row_key.decode()} ({err.message}): the payment is in Cassandra, logged for repair")
    if bt:
        bt.close()
    took = time.perf_counter() - start
    print(f"switch {sw}: {len(todo)} payments of {first} to {last} written in {took:.1f} s "
          f"({1000 * took / max(1, len(todo)):.0f} ms a payment); failed Bigtable writes: {len(failed)}")

elif step == "app-read":
    card, sw = args[0], switch()
    start = time.perf_counter()
    if sw["reads"] == "cassandra":
        rows = [from_cassandra(r) for r in cas.execute(SELECT + " WHERE card_id = %s LIMIT 5", (card,))]
    else:
        with data_client() as bt:
            rows = [from_bigtable(r) for r in bt.get_table(INSTANCE, TARGET).read_rows(
                ReadRowsQuery(row_ranges=RowRange(keys.card_prefix(card), keys.prefix_end(keys.card_prefix(card))), limit=5))]
    took = (time.perf_counter() - start) * 1000
    print(f"reads from {sw['reads']}: card {card}'s latest 5 payments ({took:.0f} ms, connection included)")
    for c, ms, amount, *rest in rows:
        print(f"    {keys.from_ms(ms):%Y-%m-%d %H:%M}  {amount:>6} pence  {rest[1]}")

elif step == "copy":
    # The bulk copy: read Cassandra in token order (the whole table, page by page), write Bigtable in batches.
    only = args[0] if args else None
    stmt = cas.prepare(SELECT + (" WHERE card_id = ?" if only else ""))
    stmt.fetch_size = 500
    rows_done, batches, start = 0, 0, time.perf_counter()
    batch = []
    with data_client() as bt:
        table = bt.get_table(INSTANCE, TARGET)
        for r in cas.execute(stmt, (only,) if only else None):
            batch.append(to_bigtable(r))
            if len(batch) == 500:
                table.bulk_mutate_rows(batch)
                rows_done, batches, batch = rows_done + len(batch), batches + 1, []
        if batch:
            table.bulk_mutate_rows(batch)
            rows_done, batches = rows_done + len(batch), batches + 1
    took = time.perf_counter() - start
    print(f"copied {rows_done:,} rows{' of card ' + only if only else ''} in {batches} batch(es) in {took:.1f} s"
          f" ({rows_done / took:,.0f} rows a second)")

elif step == "validate":
    start = time.perf_counter()
    c_rows = {}
    for r in cas.execute(SELECT):
        c_rows.setdefault(r.card_id, []).append(from_cassandra(r))
    b_rows = {}
    with data_client() as bt:
        table = bt.get_table(INSTANCE, TARGET)
        for row in table.read_rows(ReadRowsQuery()):
            t = from_bigtable(row)
            b_rows.setdefault(t[0], []).append(t)

        def digest(rows):
            return hashlib.sha256(repr(sorted(rows)).encode()).hexdigest()[:12]

        bad = 0
        print(f"    {'card':<6}{'Cassandra':>10}{'Bigtable':>10}{'pence C':>12}{'pence B':>12}  checksum")
        for card in CARDS:
            c, b = c_rows.get(card, []), b_rows.get(card, [])
            same = digest(c) == digest(b)
            bad += not same
            if not same or card in ("1042", "2718", "3141"):
                print(f"    {card:<6}{len(c):>10,}{len(b):>10,}{sum(x[2] for x in c):>12,}{sum(x[2] for x in b):>12,}  "
                      f"{'same ' + digest(c) if same else 'DIFFERENT ' + digest(c) + ' / ' + digest(b)}")
        total_c, total_b = sum(map(len, c_rows.values())), sum(map(len, b_rows.values()))
        print(f"    all {len(CARDS)} cards: Cassandra {total_c:,} rows, Bigtable {total_b:,} rows; "
              f"{len(CARDS) - bad} cards identical, {bad} different"
              f"{' (the cards not shown are identical)' if len(CARDS) - bad > 3 else ''}")
        # a sample, field by field: read each sampled payment from Bigtable by its own key
        everything = sorted(x for rows in c_rows.values() for x in rows)
        sample = random.Random(30).sample(everything, 25)
        equal = 0
        for want in sample:
            got = table.read_row(keys.payment_key(want[0], want[1]))
            equal += got is not None and from_bigtable(got) == want
        print(f"    sample of 25 payments, 9 fields each, read back by key: {equal} of 25 equal")
    print(f"    validation took {time.perf_counter() - start:.1f} s")

elif step == "drop":
    print(f"{TARGET}: {'deleted' if schema.drop_table(admin_client(), TARGET) else 'not there'}")

cluster.shutdown()
