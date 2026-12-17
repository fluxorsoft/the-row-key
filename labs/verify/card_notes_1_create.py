# Copied from the book's chapter 28 example; only the project and instance lines changed (they come from .env).
# card_notes_1_create.py
from google.cloud import bigtable
from google.cloud.bigtable import column_family

import logging, os
logging.getLogger("google.cloud.bigtable.data._metrics").setLevel(logging.CRITICAL)
PROJECT_ID = os.environ["BT_PROJECT"]
INSTANCE_ID = os.environ["BT_INSTANCE"]
TABLE_ID = "card_notes"

client = bigtable.Client(project=PROJECT_ID, admin=True)
table = client.instance(INSTANCE_ID).table(TABLE_ID)
if not table.exists():
    table.create(column_families={"doc": column_family.MaxVersionsGCRule(1)})
    print("created", TABLE_ID)
else:
    print("table already exists")
