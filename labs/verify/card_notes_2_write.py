# Copied from the book's chapter 28 example; only the project and instance lines changed (they come from .env).
# card_notes_2_write.py
import random
import struct

from google.cloud import bigtable

import logging, os
logging.getLogger("google.cloud.bigtable.data._metrics").setLevel(logging.CRITICAL)
PROJECT_ID = os.environ["BT_PROJECT"]
INSTANCE_ID = os.environ["BT_INSTANCE"]
TABLE_ID = "card_notes"
DIMENSIONS = 8


def floats_to_bytes(embedding: list[float]) -> bytes:
    """4-byte big-endian IEEE 754 floats, one after another (what TO_VECTOR32 reads)."""
    return b"".join(struct.pack(">f", x) for x in embedding)


def invented_embedding(seed: int) -> list[float]:
    rng = random.Random(seed)
    return [round(rng.uniform(-1.0, 1.0), 4) for _ in range(DIMENSIONS)]


client = bigtable.Client(project=PROJECT_ID)
table = client.instance(INSTANCE_ID).table(TABLE_ID)

rows = []
for card in ("1042", "2718"):
    for n in range(20):
        # reversed time: a fixed large number minus an invented timestamp, zero padded
        row_key = f"card#{card}#note#{9999999999 - (1797500000 + n):010d}"
        row = table.direct_row(row_key)
        seed = int(card) * 100 + n
        row.set_cell("doc", "text", f"invented dispute note {n} for card {card}")
        row.set_cell("doc", "embedding", floats_to_bytes(invented_embedding(seed)))
        rows.append(row)

statuses = table.mutate_rows(rows)
print("written", sum(1 for s in statuses if s.code == 0), "of", len(rows))
