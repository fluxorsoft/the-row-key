"""Is Bigtable's nearest-neighbour search in SQL exact? Write known vectors, ask SQL for the 10 nearest, and compare
with a brute-force calculation in Python over the same vectors. If every query returns the same rows in the same
order with the same distances, the search behaved exactly on this data."""
import math
import random
import struct
import sys

from google.cloud.bigtable.data import RowMutationEntry, SetCell

from rowkey.clients import admin_client, data_client
from rowkey.config import INSTANCE

TABLE, DIM, CARDS, NOTES = "knn_test", 64, 20, 250    # 5,000 rows of 64-dimension vectors
rnd = random.Random(20261217)


def vec():
    return [rnd.uniform(-1, 1) for _ in range(DIM)]


def pack(v):          # how the KNN page says to store a vector: 4-byte big-endian floats, one after another
    return struct.pack(f">{len(v)}f", *v)


def f32(v):           # what Bigtable compares: the stored float32 values, not Python's float64 originals
    return list(struct.unpack(f">{len(v)}f", pack(v)))


def cosine(a, b):
    dot = sum(x * y for x, y in zip(a, b))
    return 1 - dot / (math.sqrt(sum(x * x for x in a)) * math.sqrt(sum(y * y for y in b)))


def euclid(a, b):
    return math.sqrt(sum((x - y) ** 2 for x, y in zip(a, b)))


admin = admin_client()
t = admin.instance(INSTANCE).table(TABLE)
if "--setup" in sys.argv:
    from google.cloud.bigtable import column_family
    if t.exists():
        t.delete()
    t.create(column_families={"e": column_family.MaxVersionsGCRule(1)})
    rows = {}
    with data_client() as c:
        table = c.get_table(INSTANCE, TABLE)
        batch = []
        for card in range(CARDS):
            for n in range(NOTES):
                key = f"note#{1000 + card}#{n:04d}"
                v = vec()
                batch.append(RowMutationEntry(key.encode(), [SetCell("e", b"v", pack(v))]))
                if len(batch) == 500:
                    table.bulk_mutate_rows(batch)
                    batch = []
        if batch:
            table.bulk_mutate_rows(batch)
    print(f"wrote {CARDS * NOTES} rows, {DIM} dimensions each")
    sys.exit()

# read every stored vector back (the ground truth is what is stored, not what we meant to store)
stored = {}
with data_client() as c:
    for r in c.get_table(INSTANCE, TABLE).read_rows(__import__("google.cloud.bigtable.data", fromlist=["ReadRowsQuery"]).ReadRowsQuery()):
        stored[r.row_key.decode()] = list(struct.unpack(f">{DIM}f", r.cells[0].value))
    print(f"read back {len(stored)} rows")

    trials, same_rows, same_order, worst = 0, 0, 0, 0.0
    for fn_name, fn in (("COSINE_DISTANCE", cosine), ("EUCLIDEAN_DISTANCE", euclid)):
        for prefix in ("note#", "note#1007#"):           # the whole table, and one card's notes (a key range)
            for _ in range(10):
                q = f32(vec())
                lit = "[" + ", ".join(repr(x) for x in q) + "]"
                sql = (f"SELECT _key, {fn_name}(TO_VECTOR32(e['v']), {lit}) AS d FROM `{TABLE}` "
                       f"WHERE _key LIKE '{prefix}%' ORDER BY d LIMIT 10")
                got = [(r["_key"].decode(), r["d"]) for r in c.execute_query(sql, INSTANCE)]
                cand = [(k, fn(v, q)) for k, v in stored.items() if k.startswith(prefix)]
                want = sorted(cand, key=lambda kv: kv[1])[:10]
                trials += 1
                same_rows += {k for k, _ in got} == {k for k, _ in want}
                same_order += [k for k, _ in got] == [k for k, _ in want]
                worst = max(worst, max(abs(a[1] - b[1]) for a, b in zip(sorted(got, key=lambda x: x[0]), sorted(want, key=lambda x: x[0]))) if {k for k, _ in got} == {k for k, _ in want} else 1.0)
            print(f"{fn_name:18} prefix {prefix:11} candidates {len(cand):5}: done")
print(f"queries {trials}; same 10 rows {same_rows}/{trials}; same order {same_order}/{trials}; "
      f"largest distance difference {worst:.2e}")
