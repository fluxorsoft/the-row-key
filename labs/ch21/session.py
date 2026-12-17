"""Chapter 21: create and delete the PAID instance for the load test (one cluster in London, CMEK from chapter 23)."""
import sys
import time

from rowkey.admin import create_instance, delete_instance, describe_instance
from rowkey.config import INSTANCE, PROJECT

KEY = f"projects/{PROJECT}/locations/europe-west2/keyRings/rowkey-ring/cryptoKeys/rowkey-cmek"

if sys.argv[1] == "create":
    s = time.perf_counter()
    create_instance(INSTANCE, {f"{INSTANCE}-c1": {"zone": "europe-west2-b", "nodes": 1, "kms_key": KEY}})
    print(f"instance {INSTANCE}: one cluster in europe-west2-b, 1 node, SSD, encrypted with the chapter 23 key: {time.perf_counter() - s:.0f} s")
    describe_instance(INSTANCE)
elif sys.argv[1] == "drop":
    print(f"deleted {INSTANCE}: {delete_instance(INSTANCE)}")
