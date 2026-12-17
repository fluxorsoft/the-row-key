# Copied from the book's chapter 28 example; only the project and instance lines changed (they come from .env).
# card_notes_3b_query_param.py
import asyncio

from google.cloud.bigtable.data import BigtableDataClientAsync
from google.cloud.bigtable.data.execute_query import SqlType

import logging, os
logging.getLogger("google.cloud.bigtable.data._metrics").setLevel(logging.CRITICAL)
PROJECT_ID = os.environ["BT_PROJECT"]
INSTANCE_ID = os.environ["BT_INSTANCE"]

QUERY = """
SELECT _key, doc['text'] AS note
FROM card_notes
WHERE STARTS_WITH(_key, @prefix)
ORDER BY COSINE_DISTANCE(TO_VECTOR32(doc['embedding']), @question)
LIMIT 3
"""


async def main() -> None:
    async with BigtableDataClientAsync(project=PROJECT_ID) as client:
        result = await client.execute_query(
            QUERY,
            INSTANCE_ID,
            parameters={
                "prefix": b"card#1042#note#",
                "question": [0.12, -0.80, 0.33, 0.05, -0.41, 0.77, -0.19, 0.60],
            },
            parameter_types={
                "prefix": SqlType.Bytes(),
                "question": SqlType.Array(SqlType.Float32()),
            },
        )
        async for row in result:
            print(row["_key"], row["note"])


asyncio.run(main())
