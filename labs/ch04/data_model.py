"""Chapter 4: rows, column families, columns and cells, looked at one word at a time."""
import datetime
import sys

from google.api_core import exceptions
from google.cloud.bigtable.data import ReadRowsQuery, RowMutationEntry, SetCell
from google.cloud.bigtable.data.row_filters import CellsColumnLimitFilter

from rowkey import keys, schema
from rowkey.clients import admin_client, data_client
from rowkey.config import INSTANCE

TABLE = "ch04_cells"
step = sys.argv[1]


def micros(day: int, hour: int = 12) -> int:
    """A cell timestamp is a number of microseconds since 1970. Bigtable keeps it to the millisecond."""
    return int(datetime.datetime(2026, 12, day, hour, tzinfo=keys.UTC).timestamp()) * 1_000_000


def show(row) -> None:
    """Print a row the way Bigtable holds it: family, column, then each cell newest first."""
    print(f"row {row.row_key.decode()}")
    for cell in row.cells:
        when = datetime.datetime.fromtimestamp(cell.timestamp_micros / 1e6, tz=keys.UTC)
        print(f"    {cell.family + chr(58) + cell.qualifier.decode():<14} @ {when:%Y-%m-%d %H:%M}  {cell.value!r}")


if step == "create":
    created = schema.create_table(admin_client(), TABLE, replace=True, families={
        "tx": schema.family(schema.keep_versions(1)),
        "risk": schema.family(schema.keep_versions(3)),
        "notes": schema.family(),  # no rule: every version is kept for ever
    })
    print(f"created {TABLE}: {created}")
    sys.exit()

if step == "drop":
    print(f"deleted {TABLE}: {schema.drop_table(admin_client(), TABLE)}")
    sys.exit()

with data_client() as client:
    table = client.get_table(INSTANCE, TABLE)

    if step == "four-words":
        table.mutate_row(b"card#1042", [
            SetCell("tx", b"amount", b"12.50", timestamp_micros=micros(14)),
            SetCell("tx", b"merchant", b"m-001", timestamp_micros=micros(14)),
            SetCell("risk", b"score", b"0.12", timestamp_micros=micros(14)),
        ])
        row = table.read_row(b"card#1042")
        show(row)
        cell = row.cells[0]
        print("one cell, in full:")
        print(f"    row key   {cell.row_key!r}\n    family    {cell.family!r}\n    column    {cell.qualifier!r}")
        print(f"    timestamp {cell.timestamp_micros} (microseconds since 1970)\n    value     {cell.value!r}")

    elif step == "versions":
        # the same cell written five times, each with its own timestamp: five versions
        for day, score in [(13, b"0.10"), (14, b"0.12"), (15, b"0.35"), (16, b"0.80"), (17, b"0.91")]:
            table.mutate_row(b"card#2718", [SetCell("risk", b"score", score, timestamp_micros=micros(day)),
                                            SetCell("tx", b"status", b"day-%d" % day, timestamp_micros=micros(day)),
                                            SetCell("notes", b"seen", b"day-%d" % day, timestamp_micros=micros(day))])
        row = table.read_row(b"card#2718")
        show(row)
        count = {}
        for cell in row.cells:
            count[cell.family] = count.get(cell.family, 0) + 1
        print(f"versions returned: notes {count['notes']} (no rule), risk {count['risk']} (rule: keep 3), tx {count['tx']} (rule: keep 1)")
        print("the same read, asking for the newest version of each column only:")
        show(table.read_row(b"card#2718", row_filter=CellsColumnLimitFilter(1)))
        # writing again with a timestamp that is already there replaces that version: no sixth version
        table.mutate_row(b"card#2718", [SetCell("notes", b"seen", b"day-17 (rewritten)", timestamp_micros=micros(17))])
        cells = [c for c in table.read_row(b"card#2718").cells if c.family == "notes"]
        print(f"after writing notes:seen again at the same timestamp: {len(cells)} versions, newest = {cells[0].value!r}")

    elif step == "sparse":
        table.bulk_mutate_rows([
            RowMutationEntry(b"card#3141", [SetCell("tx", b"amount", b"3.20", timestamp_micros=micros(17))]),
            RowMutationEntry(b"card#5000", [SetCell("tx", q, v, timestamp_micros=micros(17)) for q, v in [
                (b"amount", b"80.00"), (b"merchant", b"m-002"), (b"channel", b"online"), (b"country", b"FR"),
                (b"device", b"phone"), (b"basket", b"3 items"), (b"refund-of", b"card#5000#2026-12-01")]]),
        ])
        for row in table.read_rows(ReadRowsQuery(row_keys=[b"card#3141", b"card#5000"])):
            print(f"{row.row_key.decode()}: {len(row.cells)} cell(s): {', '.join(c.qualifier.decode() for c in row.cells)}")
        print("card#3141 has no 'device' column at all: nothing is stored for it, not even an empty marker.")
        print("a column nobody declared ('refund-of') was accepted: only the FAMILY has to exist.")
        try:
            table.mutate_row(b"card#3141", [SetCell("offers", b"code", b"X1")])
        except exceptions.GoogleAPICallError as err:
            print(f"a family nobody declared ('offers') is refused: {type(err).__name__}: {err.message}")

    elif step == "bytes":
        as_text, as_int = b"1250", keys.pence_to_bytes(1250)
        table.mutate_row(b"card#6000", [SetCell("tx", b"amount_text", as_text, timestamp_micros=micros(17)),
                                        SetCell("tx", b"amount_int", as_int, timestamp_micros=micros(17))])
        for cell in table.read_row(b"card#6000").cells:
            print(f"{cell.qualifier.decode():<12} {len(cell.value)} bytes  {cell.value!r}")
        print(f"decoded: text -> {as_text.decode()!r}, integer -> {keys.pence_from_bytes(as_int)}")
        print("Bigtable does not know which is which. Read the integer as text and you get:", as_int.decode("latin-1").encode("unicode_escape").decode())
        print("sorting, the reason the encoding matters (a value filter compares bytes):")
        print(f"    as text:    b'900' < b'1250' is {b'900' < b'1250'}   (wrong for numbers: '9' sorts after '1')")
        print(f"    as integer: bytes(900) < bytes(1250) is {keys.pence_to_bytes(900) < keys.pence_to_bytes(1250)}")
        # row keys and column names are bytes too
        table.mutate_row(b"card#6000", [SetCell("notes", keys.pence_to_bytes(20261217), b"a column whose name is 8 raw bytes")])
        odd = [c for c in table.read_row(b"card#6000").cells if c.family == "notes"][0]
        print(f"a column name can be any bytes: {odd.qualifier!r} -> {odd.value.decode()}")

    elif step == "limits":
        def attempt(label, key, qualifier=b"c", value=b"v"):
            try:
                table.mutate_row(key, [SetCell("notes", qualifier, value)])
                print(f"accepted  {label}")
            except exceptions.GoogleAPICallError as err:
                print(f"REFUSED   {label}: {type(err).__name__}: {err.message[:160]}")

        attempt("a row key of 4,096 bytes (4 KB, the limit)", b"k" * 4096)
        attempt("a row key of 4,097 bytes", b"k" * 4097)
        attempt("a column name of 16,384 bytes (16 KB, the limit)", b"limits#1", qualifier=b"q" * 16384)
        attempt("a column name of 16,385 bytes", b"limits#1", qualifier=b"q" * 16385)
        attempt("a value of 10 MB (the recommended most for one cell)", b"limits#2", value=b"x" * 10_000_000)
        attempt("an empty row key", b"")
        attempt("an empty value (the cell exists and holds nothing)", b"limits#3", value=b"")
