"""Chapter 29: a small Cassandra application for Fernhollow's card payments, written for Cassandra and run
unchanged against two servers: a real Cassandra 4.1 and the Bigtable proxy adapter.

Usage (in the client container): python labs/ch29/cql_app.py <host>
The only thing that changes between the two runs is the host name.
"""
import datetime
import sys
import time

from cassandra.cluster import Cluster
from cassandra.query import BatchStatement

from rowkey import data

host = sys.argv[1]
cluster = Cluster([host], port=9042, protocol_version=4, connect_timeout=30)
session = cluster.connect()
session.default_timeout = 60

# The table as a Cassandra developer writes it: partition key card_id, clustering column paid_at, newest first
session.execute("""
    CREATE TABLE IF NOT EXISTS fernhollow.cql_payments (
        card_id text, paid_at timestamp, amount_pence bigint, merchant text, channel text, status text, tags set<text>,
        PRIMARY KEY ((card_id), paid_at)
    ) WITH CLUSTERING ORDER BY (paid_at DESC)""")

# Card 1042's payments in the last week of the generated data, written with a prepared statement in batches
week = [p for p in data.payments(["1042"]) if p.day >= "2026-12-10"]
insert = session.prepare("INSERT INTO fernhollow.cql_payments (card_id, paid_at, amount_pence, merchant, channel, status) "
                         "VALUES (?, ?, ?, ?, ?, ?)")
start = time.perf_counter()
for i in range(0, len(week), 10):
    batch = BatchStatement()
    for p in week[i:i + 10]:
        batch.add(insert, (p.card_id, datetime.datetime.fromtimestamp(p.epoch_ms / 1000, datetime.timezone.utc),
                           p.amount, p.merchant, p.channel, p.status))
    session.execute(batch)
print(f"wrote {len(week)} payments of card 1042 (10 to 16 Dec) in {time.perf_counter() - start:.1f} s")


def show(title, cql, *params):
    rows = list(session.execute(session.prepare(cql), params))
    print(f"{title}:")
    for r in rows:
        print("   ", ", ".join(f"{v:%Y-%m-%d %H:%M}" if isinstance(v, datetime.datetime) else str(v) for v in r))
    return rows


latest = show("the latest 3 payments (LIMIT 3: the table says newest first)",
              "SELECT paid_at, amount_pence, merchant FROM fernhollow.cql_payments WHERE card_id = ? LIMIT 3", "1042")
show("payments on 14 Dec (a range on the clustering column)",
     "SELECT paid_at, amount_pence, merchant FROM fernhollow.cql_payments WHERE card_id = ? AND paid_at >= ? AND paid_at < ?",
     "1042", datetime.datetime(2026, 12, 14, tzinfo=datetime.timezone.utc), datetime.datetime(2026, 12, 15, tzinfo=datetime.timezone.utc))
show("count and total for the week",
     "SELECT count(*), sum(amount_pence) FROM fernhollow.cql_payments WHERE card_id = ?", "1042")
newest = max(p.epoch_ms for p in week)
first = latest[0].paid_at.replace(tzinfo=datetime.timezone.utc)
print("the first row returned is the newest payment:", "YES" if int(first.timestamp() * 1000) == newest else
      f"NO (the newest is {datetime.datetime.fromtimestamp(newest / 1000, datetime.timezone.utc):%Y-%m-%d %H:%M})")
cluster.shutdown()
