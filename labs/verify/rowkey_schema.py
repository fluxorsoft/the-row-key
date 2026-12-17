"""Verification for chapter 5, section 5.8: a table with a row key schema (card id and reversed time, delimiter #).
Is a key that does not conform refused when written with mutate_row? What does SQL return for it?

Steps: create, write, query, only-nokey, drop. Scratch table vfy_keyschema on the trial instance (free).
"""
import sys

from google.api_core import exceptions
from google.cloud.bigtable.data import DeleteAllFromRow, ReadRowsQuery, SetCell

from rowkey.admin import instance_path, table_admin, types
from rowkey.clients import data_client
from rowkey.config import INSTANCE

T = "vfy_keyschema"
NAME = f"{instance_path(INSTANCE)}/tables/{T}"
ta = table_admin()
step = sys.argv[1]
Type = types.Type


def text_field(name):
    return Type.Struct.Field(field_name=name, type_=Type(string_type=Type.String(
        encoding=Type.String.Encoding(utf8_bytes=Type.String.Encoding.Utf8Bytes()))))


def run(client, sql):
    print(f"  SQL: {sql}")
    try:
        rows = list(client.execute_query(sql, INSTANCE))
        for r in rows:
            print(f"    {dict(r.fields)}")
        print(f"    -> {len(rows)} row(s)")
    except exceptions.GoogleAPICallError as e:
        print(f"    REFUSED: {type(e).__name__}: {e.message}")
    except Exception as e:  # noqa: BLE001 (record whatever the client raises)
        print(f"    FAILED: {type(e).__name__}: {e}")


if step == "create":
    schema = Type.Struct(fields=[text_field("card_id"), text_field("rev_ms")],
                         encoding=Type.Struct.Encoding(delimited_bytes=Type.Struct.Encoding.DelimitedBytes(delimiter=b"#")))
    ta.create_table(parent=instance_path(INSTANCE), table_id=T, table=types.Table(
        column_families={"tx": types.ColumnFamily()}, row_key_schema=schema))
    t = ta.get_table(request={"name": NAME, "view": types.Table.View.SCHEMA_VIEW})
    s = t.row_key_schema
    print(f"{T}: family tx; row key schema fields {[f.field_name for f in s.fields]},"
          f" delimiter {s.encoding.delimited_bytes.delimiter!r}")

elif step == "write":
    with data_client() as client:
        table = client.get_table(INSTANCE, T)
        for key in (b"1042#8202677852243", b"nokey", b"1042#8202677852243#extra", b"#8202677852243"):
            try:
                table.mutate_row(key, [SetCell("tx", "amount", b"1250")])
                print(f"  mutate_row {key!r}: accepted")
            except exceptions.GoogleAPICallError as e:
                print(f"  mutate_row {key!r}: REFUSED: {type(e).__name__}: {e.message}")
        print(f"  rows by read_rows (ignores the schema): {[r.row_key for r in table.read_rows(ReadRowsQuery())]}")

elif step == "query":
    with data_client() as client:
        run(client, f"SELECT _key, card_id, rev_ms FROM {T}")
        run(client, f"SELECT card_id, rev_ms FROM {T} WHERE card_id = '1042'")
        run(client, f"SELECT _key FROM {T}")
        run(client, f"SELECT _key, tx['amount'] AS amount FROM {T} WHERE _key = b'1042#8202677852243'")

elif step == "only-nokey":
    with data_client() as client:
        table = client.get_table(INSTANCE, T)
        for key in (b"1042#8202677852243#extra", b"#8202677852243"):
            table.mutate_row(key, [DeleteAllFromRow()])
        print(f"  rows left: {[r.row_key for r in table.read_rows(ReadRowsQuery())]}")
        run(client, f"SELECT _key, card_id, rev_ms FROM {T}")
        run(client, f"SELECT card_id, rev_ms FROM {T} WHERE card_id = '1042'")
        table.mutate_row(b"nokey", [DeleteAllFromRow()])
        print(f"  nokey deleted; rows left: {[r.row_key for r in table.read_rows(ReadRowsQuery())]}")
        run(client, f"SELECT _key, card_id, rev_ms FROM {T}")

elif step == "drop":
    try:
        ta.delete_table(name=NAME)
        print(f"deleted {T}")
    except exceptions.NotFound:
        print(f"{T}: not there")
