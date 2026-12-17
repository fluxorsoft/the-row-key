"""Chapter 29: the same CQL tables seen from the Bigtable side, with the Python clients (run on your machine).

Usage: python labs/ch29/bigtable_side.py
"""
from google.cloud.bigtable.data import ReadRowsQuery, RowRange
from google.cloud import bigtable_admin_v2 as adm

from rowkey import schema
from rowkey.clients import admin_client, data_client
from rowkey.config import INSTANCE

admin = admin_client().table_admin_client


def family_words(fam: adm.ColumnFamily) -> str:
    if adm.Type.pb(fam.value_type).WhichOneof("kind") == "aggregate_type":
        return "aggregate (SUM of 64-bit integers)"
    return schema.describe_gc(fam.gc_rule) if adm.GcRule.pb(fam.gc_rule).WhichOneof("rule") else "no GC rule"


print("-- the tables the proxy made, as the admin API describes them")
for table_id in ("cql_payments", "cql_counts", "schema_mapping"):
    t = admin.get_table(name=schema.table_name(table_id))
    fams = ", ".join(f"{name}: {family_words(f)}" for name, f in sorted(t.column_families.items()))
    key = [f"{f.field_name} ({adm.Type.pb(f.type_).WhichOneof('kind').replace('_type', '')})" for f in t.row_key_schema.fields]
    print(f"{table_id:<15} families {fams}")
    print(f"{'':<15} row key schema: {' + '.join(key) if key else 'none (plain bytes)'}"
          f"{', ordered-code bytes' if key else ''}; deletion protection {'on' if t.deletion_protection else 'off'}")

with data_client() as client:
    payments = client.get_table(INSTANCE, "cql_payments")
    print("\n-- the first row of card 1042 (data API: the row key is bytes)")
    prefix = b"1042\x00\x01"
    for row in payments.read_rows(ReadRowsQuery(row_ranges=RowRange(prefix, prefix[:-1] + b"\x02"), limit=1)):
        print(f"key {row.row_key!r}")
        for c in row.cells:
            value = int.from_bytes(c.value, "big", signed=True) if c.qualifier == b"amount_pence" else c.value.decode()
            print(f"    {c.family}:{c.qualifier.decode() or '(empty)':<13} = {value!r:<14} timestamp {c.timestamp_micros}")

    print("\n-- the same table through GoogleSQL: the key's parts are columns, so ORDER BY can put newest first")
    sql = ("SELECT card_id, paid_at, TO_INT64(cf1['amount_pence']) AS amount_pence FROM cql_payments "
           "WHERE card_id = '1042' ORDER BY paid_at DESC LIMIT 3")
    print("   ", sql)
    for r in client.execute_query(sql, INSTANCE):
        print(f"    {r['card_id']}  {r['paid_at']:%Y-%m-%d %H:%M}  {r['amount_pence']}")

    print("\n-- the rows written USING TTL 5 (card 9000) and USING TIMESTAMP (card 9001), read now")
    for card in (b"9000", b"9001"):
        for row in payments.read_rows(ReadRowsQuery(row_ranges=RowRange(card + b"\x00\x01", card + b"\x00\x02"))):
            ts = {c.timestamp_micros for c in row.cells}
            print(f"    card {card.decode()}: still there, {len(row.cells)} cells, cell timestamp(s) {sorted(ts)}")

    print("\n-- the counter column, as Bigtable stores it")
    for row in client.get_table(INSTANCE, "cql_counts").read_rows(ReadRowsQuery(limit=1)):
        for c in row.cells:
            if c.family == "payments":
                print(f"    key {row.row_key!r}: {c.family}:{c.qualifier.decode() or '(empty)'} = {int.from_bytes(c.value, 'big')}")

    print("\n-- schema_mapping: the CQL schema, one row per column")
    mapped = set()
    for row in client.get_table(INSTANCE, "schema_mapping").read_rows(ReadRowsQuery(row_ranges=RowRange(b"cql_payments#", b"cql_payments$"))):
        f = {c.qualifier.decode(): c.value.decode() for c in row.cells}
        print(f"    {row.row_key.decode():<27} {f['ColumnType']:<10} {f['KeyType']:<15} precedence {f['PK_Precedence']}"
              f"{'  collection' if f['IsCollection'] == 'true' else ''}")
        mapped.add(f["ColumnName"])
    left = sorted(set(admin.get_table(name=schema.table_name("cql_payments")).column_families) - mapped - {"cf1"})
    print(f"    families of cql_payments with no column in schema_mapping: {', '.join(left) or 'none'}")
