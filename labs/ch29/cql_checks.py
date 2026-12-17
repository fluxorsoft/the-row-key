"""Chapter 29: the same CQL statements sent to a real Cassandra 4.1 and to the Bigtable proxy adapter, side by side.

Usage (in the client container): python labs/ch29/cql_checks.py
Each check prints one line when both servers agree, two when they do not. At the end the checks are sorted into
three lists: works, refused by the proxy, and accepted by the proxy but not doing what Cassandra does.
"""
import datetime
import time

from cassandra import ConsistencyLevel
from cassandra.cluster import Cluster
from cassandra.query import BatchStatement, SimpleStatement

UTC = datetime.timezone.utc
servers, clusters = {}, []
for label, host in (("cassandra", "rowkey-cassandra"), ("proxy", "rowkey-proxy")):
    cluster = Cluster([host], port=9042, protocol_version=4, connect_timeout=30)
    clusters.append(cluster)
    s = cluster.connect()
    s.default_timeout = 60
    servers[label] = s

results = []  # (check, cassandra outcome, proxy outcome)
T = "fernhollow.cql_payments"


def run(session, cql, params=None, cl=None):
    stmt = SimpleStatement(cql, consistency_level=cl) if cl is not None else cql
    rows = session.execute(stmt, params) if params else session.execute(stmt)
    return [tuple(r) for r in rows]


def outcome(fn):
    try:
        return "ok", fn()
    except Exception as err:  # noqa: BLE001
        msg = str(err).replace("\n", " ")
        msg = msg.split('message="', 1)[-1].rstrip('"}')  # keep the server's own message
        return "REFUSED", f"{type(err).__name__}: {msg[:120]}"


def check(name, fn, show=lambda r: r, quiet=False):
    out = {}
    for label, s in servers.items():
        status, value = outcome(lambda: fn(s))
        out[label] = (status, show(value) if status == "ok" else value)
    results.append((name, out["cassandra"], out["proxy"]))
    if quiet:
        return out
    if out["cassandra"] == out["proxy"]:
        print(f"  {name:<47} both      {fmt(out['proxy'])}")
    else:
        print(f"  {name:<47} cassandra {fmt(out['cassandra'])}")
        print(f"  {'':<47} proxy     {fmt(out['proxy'])}")


def fmt(o):
    status, value = o
    return f"{status}: {value}" if value not in (None, [], "") else status


def ts(day, hour):
    return datetime.datetime(2026, 12, day, hour, tzinfo=UTC)


print("-- statements")
check("CREATE KEYSPACE", lambda s: run(s, "CREATE KEYSPACE IF NOT EXISTS bank WITH replication = "
                                          "{'class': 'SimpleStrategy', 'replication_factor': 1}"))
check("ALTER TABLE ADD, then DROP", lambda s: (run(s, f"ALTER TABLE {T} ADD country text"), run(s, f"ALTER TABLE {T} DROP country"))[1])
check("UPDATE one column", lambda s: run(s, f"UPDATE {T} SET status = 'disputed' WHERE card_id = '1042' AND paid_at = %s", (ts(14, 9),)))
check("add to a set (a collection)", lambda s: (run(s, f"UPDATE {T} SET tags = tags + {{'travel'}} WHERE card_id = '1042' AND paid_at = %s", (ts(14, 9),)),
                                               run(s, f"SELECT tags FROM {T} WHERE card_id = '1042' AND paid_at = %s", (ts(14, 9),)))[1])


def batch_two(s):
    ins = s.prepare(f"INSERT INTO {T} (card_id, paid_at, amount_pence, merchant) VALUES (?, ?, ?, ?)")
    b = BatchStatement()
    b.add(ins, ("2718", ts(15, 8), 320, "m-001"))
    b.add(ins, ("2718", ts(16, 8), 4500, "m-002"))
    s.execute(b)
    return run(s, f"SELECT count(*) FROM {T} WHERE card_id = '2718'")


check("a batch of two prepared INSERTs", batch_two)
check("INSERT ... IF NOT EXISTS on an existing row", lambda s: run(s, f"INSERT INTO {T} (card_id, paid_at, amount_pence) VALUES ('2718', %s, 1) IF NOT EXISTS", (ts(15, 8),)),
      show=lambda r: [r[0][0]])
check("UPDATE ... IF amount_pence = 320, then read", lambda s: (
    run(s, f"UPDATE {T} SET amount_pence = 321 WHERE card_id = '2718' AND paid_at = %s IF amount_pence = 320", (ts(15, 8),)),
    run(s, f"SELECT amount_pence FROM {T} WHERE card_id = '2718' AND paid_at = %s", (ts(15, 8),))),
      show=lambda r: f"[applied] row: {[x[0] for x in r[0]] or 'none'}, amount now {r[1][0][0]}")
check("count and sum, GROUP BY the partition key", lambda s: run(s, f"SELECT card_id, count(*), sum(amount_pence) FROM {T} WHERE card_id IN ('2718') GROUP BY card_id"))
check("filter on a non-key column, no ALLOW FILTERING", lambda s: run(s, f"SELECT card_id FROM {T} WHERE merchant = 'm-002'"), show=lambda r: f"{len(r)} rows")
check("the same with ALLOW FILTERING", lambda s: run(s, f"SELECT card_id FROM {T} WHERE merchant = 'm-002' ALLOW FILTERING"), show=lambda r: f"{len(r)} rows")
check("DELETE one row", lambda s: (run(s, f"DELETE FROM {T} WHERE card_id = '2718' AND paid_at = %s", (ts(16, 8),)),
                                   run(s, f"SELECT count(*) FROM {T} WHERE card_id = '2718'"))[1])
check("DELETE ... USING TIMESTAMP", lambda s: run(s, f"DELETE FROM {T} USING TIMESTAMP 1797500000000000 WHERE card_id = '2718' AND paid_at = %s", (ts(15, 8),)))
check("a counter table and an increment", lambda s: (
    run(s, "CREATE TABLE IF NOT EXISTS fernhollow.cql_counts (card_id text PRIMARY KEY, payments counter)"),
    run(s, "UPDATE fernhollow.cql_counts SET payments = payments + 1 WHERE card_id = '1042'"),
    run(s, "UPDATE fernhollow.cql_counts SET payments = payments + 1 WHERE card_id = '1042'"),
    run(s, "SELECT payments FROM fernhollow.cql_counts WHERE card_id = '1042'"))[-1])
check("CREATE INDEX (dropped again)", lambda s: (run(s, f"CREATE INDEX IF NOT EXISTS by_merchant_ix ON {T} (merchant)"),
                                                 run(s, "DROP INDEX IF EXISTS fernhollow.by_merchant_ix"))[1])
check("CREATE MATERIALIZED VIEW (dropped again)", lambda s: (
    run(s, "CREATE MATERIALIZED VIEW IF NOT EXISTS fernhollow.by_merchant AS SELECT * FROM "
           f"{T} WHERE merchant IS NOT NULL AND card_id IS NOT NULL AND paid_at IS NOT NULL PRIMARY KEY (merchant, card_id, paid_at)"),
    run(s, "DROP MATERIALIZED VIEW IF EXISTS fernhollow.by_merchant"))[1])
check("CREATE TYPE (a user-defined type)", lambda s: run(s, "CREATE TYPE IF NOT EXISTS fernhollow.address (street text, city text)"))

print("-- column types (ALTER TABLE ADD, dropped again when accepted)")
for cql_type in ("int", "double", "boolean", "uuid", "blob", "list<text>", "map<text, bigint>",
                 "decimal", "date", "time", "inet", "smallint", "tinyint", "varint", "duration", "frozen<list<text>>"):
    col = "x_" + "".join(c for c in cql_type if c.isalnum())[:12]
    out = check(f"a column of type {cql_type}", lambda s: (run(s, f"ALTER TABLE {T} ADD {col} {cql_type}"),
                                                           run(s, f"ALTER TABLE {T} DROP {col}"))[1], quiet=True)
    if out["proxy"][0] == "ok":
        print(f"  {cql_type:<18} accepted by both")
    else:
        print(f"  {cql_type:<18} cassandra {out['cassandra'][0]}, proxy {fmt(out['proxy'])}")

print("-- accepted, but does it do what Cassandra does?")
check("INSERT ... USING TTL 5, read 8 s later", lambda s: (
    run(s, f"INSERT INTO {T} (card_id, paid_at, amount_pence) VALUES ('9000', %s, 100) USING TTL 5", (ts(16, 12),)),
    time.sleep(8), run(s, f"SELECT count(*) FROM {T} WHERE card_id = '9000'"))[-1])
check("INSERT ... USING TIMESTAMP, then WRITETIME()", lambda s: (
    run(s, f"INSERT INTO {T} (card_id, paid_at, amount_pence) VALUES ('9001', %s, 100) USING TIMESTAMP 1797500000000000", (ts(16, 12),)),
    run(s, f"SELECT writetime(amount_pence) FROM {T} WHERE card_id = '9001'"))[-1])
check("LIMIT 1 on a DESC table: which payment?", lambda s: run(s, f"SELECT paid_at FROM {T} WHERE card_id = '1042' LIMIT 1"),
      show=lambda r: f"{r[0][0]:%Y-%m-%d %H:%M}")
check("ORDER BY paid_at DESC, LIMIT 1", lambda s: run(s, f"SELECT paid_at FROM {T} WHERE card_id = '1042' ORDER BY paid_at DESC LIMIT 1"),
      show=lambda r: f"{r[0][0]:%Y-%m-%d %H:%M}")
for cl in ("ONE", "LOCAL_QUORUM", "ALL", "THREE", "EACH_QUORUM"):
    check(f"a write at consistency {cl}", lambda s: run(s, f"UPDATE {T} SET status = 'approved' WHERE card_id = '1042' AND paid_at = %s",
                                                         (ts(14, 9),), cl=getattr(ConsistencyLevel, cl)))

# Sort the checks into the chapter's three lists
works, refused, differs = [], [], []
for name, cas, prx in results:
    if prx[0] == "REFUSED" and cas[0] == "ok":
        refused.append(name)
    elif prx == cas or (prx[0] == "REFUSED" and cas[0] == "REFUSED"):
        works.append(name + (" (both refuse)" if prx[0] == "REFUSED" else ""))
    else:
        differs.append(name)
print(f"\nWORKS THE SAME ({len(works)}): " + "; ".join(works))
print(f"\nREFUSED BY THE PROXY ({len(refused)}): " + "; ".join(refused))
print(f"\nACCEPTED BY THE PROXY, DIFFERENT RESULT ({len(differs)}): " + "; ".join(differs))
for cluster in clusters:
    cluster.shutdown()
