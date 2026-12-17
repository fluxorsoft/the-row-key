"""Chapter 16 checks: one admin or data call made as a given identity, from a short-lived token in the environment.
    python ch16_as.py TOKEN_VAR create TABLE | list | droprange TABLE PREFIX"""
import os
import sys

import google.oauth2.credentials
from google.cloud import bigtable

from rowkey.config import INSTANCE, PROJECT

who, action, args = sys.argv[1], sys.argv[2], sys.argv[3:]
cred = google.oauth2.credentials.Credentials(token=os.environ[who])
inst = bigtable.Client(project=PROJECT, admin=True, credentials=cred).instance(INSTANCE)
try:
    if action == "create":
        from google.cloud.bigtable import column_family
        inst.table(args[0]).create(column_families={"f": column_family.MaxVersionsGCRule(1)})
        out = f"created {args[0]}"
    elif action == "list":
        out = "tables: " + ", ".join(sorted(t.table_id for t in inst.list_tables()))
    elif action == "droprange":
        inst.table(args[0]).drop_by_prefix(args[1].encode())
        out = f"dropped rows with prefix {args[1]} in {args[0]}"
    print(f"ALLOWED  {action} {' '.join(args)}: {out}")
except Exception as e:  # noqa: BLE001
    print(f"REFUSED  {action} {' '.join(args)}: {type(e).__name__}: {str(e).splitlines()[0][:200]}")
