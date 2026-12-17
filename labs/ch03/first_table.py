"""Chapter 3: the same table from Python. Write one payment, read one card's rows back."""
from google.cloud.bigtable.data import ReadRowsQuery, RowRange, SetCell

from rowkey.clients import data_client
from rowkey.config import INSTANCE

with data_client() as client:
    table = client.get_table(INSTANCE, "first_table")

    # one row = one payment; the row key says whose it is and when
    table.mutate_row(b"card#1042#2026-12-17", [
        SetCell("tx", b"amount", b"80.00"),
        SetCell("tx", b"merchant", b"m-002"),
    ])
    print("written: card#1042#2026-12-17")

    # every row whose key starts with card#1042# : one card's payments, in key order
    query = ReadRowsQuery(row_ranges=RowRange(start_key=b"card#1042#", end_key=b"card#1042$"))
    for row in table.read_rows(query):
        cells = {c.qualifier.decode(): c.value.decode() for c in row.cells}
        print(row.row_key.decode(), cells)
