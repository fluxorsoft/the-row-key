# Copied from the book's chapter 28 example; only the project and instance lines changed (they come from .env).
# card_notes_3_query.py
import asyncio

from google.cloud.bigtable.data import BigtableDataClientAsync

import logging, os
logging.getLogger("google.cloud.bigtable.data._metrics").setLevel(logging.CRITICAL)
PROJECT_ID = os.environ["BT_PROJECT"]
INSTANCE_ID = os.environ["BT_INSTANCE"]

QUESTION = [0.12, -0.80, 0.33, 0.05, -0.41, 0.77, -0.19, 0.60]   # same length as the stored vectors

QUERY = """
SELECT _key, doc['text'] AS note
FROM card_notes
WHERE _key LIKE 'card#1042#note#%'
ORDER BY COSINE_DISTANCE(TO_VECTOR32(doc['embedding']), {question})
LIMIT 3
"""


async def main() -> None:
    async with BigtableDataClientAsync(project=PROJECT_ID) as client:
        async for row in await client.execute_query(QUERY.format(question=QUESTION), INSTANCE_ID):
            print(row["_key"], row["note"])


asyncio.run(main())
