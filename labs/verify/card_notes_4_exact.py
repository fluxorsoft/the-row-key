# Copied from the book's chapter 28 example; only the project and instance lines changed (they come from .env).
# card_notes_4_exact.py
import asyncio
import math
import random
import struct

from google.cloud import bigtable
from google.cloud.bigtable import row_filters
from google.cloud.bigtable.data import BigtableDataClientAsync

import logging, os
logging.getLogger("google.cloud.bigtable.data._metrics").setLevel(logging.CRITICAL)
PROJECT_ID = os.environ["BT_PROJECT"]
INSTANCE_ID = os.environ["BT_INSTANCE"]
TABLE_ID = "card_notes"
PREFIX = b"card#1042#note#"
K = 10


def bytes_to_floats(b: bytes) -> list[float]:
    return list(struct.unpack(">" + "f" * (len(b) // 4), b))


def cosine_distance(a: list[float], b: list[float]) -> float:
    dot = sum(x * y for x, y in zip(a, b))
    return 1.0 - dot / (math.sqrt(sum(x * x for x in a)) * math.sqrt(sum(y * y for y in b)))


def brute_force(question: list[float]) -> list[str]:
    table = bigtable.Client(project=PROJECT_ID).instance(INSTANCE_ID).table(TABLE_ID)
    scored = []
    for row in table.read_rows(start_key=PREFIX, end_key=PREFIX[:-1] + b"$",
                               filter_=row_filters.CellsColumnLimitFilter(1)):
        stored = bytes_to_floats(row.cells["doc"][b"embedding"][0].value)
        scored.append((cosine_distance(stored, question), row.row_key.decode()))
    return [key for _, key in sorted(scored)[:K]]


async def by_sql(question: list[float]) -> list[str]:
    query = f"""
    SELECT _key FROM {TABLE_ID}
    WHERE _key LIKE 'card#1042#note#%'
    ORDER BY COSINE_DISTANCE(TO_VECTOR32(doc['embedding']), {question})
    LIMIT {K}
    """
    async with BigtableDataClientAsync(project=PROJECT_ID) as client:
        return [row["_key"].decode() async for row in await client.execute_query(query, INSTANCE_ID)]


async def main() -> None:
    rng = random.Random(7)
    for trial in range(5):
        question = [round(rng.uniform(-1.0, 1.0), 4) for _ in range(8)]
        expected, got = brute_force(question), await by_sql(question)
        print(trial, "SAME" if expected == got else "DIFFERENT", got[:3])


asyncio.run(main())
