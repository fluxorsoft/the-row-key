"""Chapter 11: GoogleSQL on Bigtable, through execute_query. What it reads well, and what it refuses."""
import sys

from google.cloud.bigtable.data import DeleteAllFromRow, ReadRowsQuery, RowRange, SetCell
from google.cloud.bigtable.data.execute_query import SqlType

from rowkey import keys, timing
from rowkey.clients import data_client
from rowkey.config import INSTANCE

step = sys.argv[1]
MIDNIGHT = 1_797_465_600_000_000  # 2026-12-17 00:00 UTC, in microseconds


def text(value) -> str:
    """A result value on one line."""
    if isinstance(value, bytes):
        return repr(value)
    if isinstance(value, dict):
        return "{" + ", ".join(f"{text(k)}: {text(v)}" for k, v in value.items()) + "}"
    if isinstance(value, list):
        return "[" + ", ".join(text(v) for v in value) + "]"
    if hasattr(value, "fields"):  # a struct: (timestamp, value)
        return "(" + ", ".join(text(v) for _, v in value.fields) + ")"
    if hasattr(value, "isoformat"):
        return value.strftime("%Y-%m-%d %H:%M:%S")
    return str(value)


def run(client, sql: str, show: int = 3, **kwargs):
    """Print the query, then its first rows; or the error, word for word."""
    print("  " + " ".join(sql.split()))
    if kwargs.get("parameters"):
        print("      with " + ", ".join(f"@{name} = {value!r}" for name, value in kwargs["parameters"].items()))
    try:
        result = client.execute_query(sql, INSTANCE, **kwargs)
        rows = list(result)
    except Exception as err:  # noqa: BLE001
        print(f"      REFUSED: {type(err).__name__}: {str(getattr(err, 'message', err))[:200]}")
        return None
    for row in rows[:show]:
        print("      " + "  ".join(f"{name}={text(value)}" for name, value in row.fields))
    if len(rows) > show:
        print(f"      ... {len(rows)} rows in all")
    return result


with data_client() as client:
    if step == "shape":
        result = run(client, "SELECT * FROM payments LIMIT 2")
        print("  the columns of that result and their types:")
        print("      " + ", ".join(f"{c.column_name} {c.column_type}" for c in result.metadata.columns))
        print("  every table has the same shape in SQL: _key, then one MAP column for each family.")

    elif step == "columns":
        run(client, """SELECT _key, CAST(tx['merchant'] AS STRING) AS merchant, TO_INT64(tx['amount']) AS pence,
                       CAST(tx['status'] AS STRING) AS status FROM payments LIMIT 3""")
        print("  without the casts everything is BYTES; and a text score is not a number until it is cast twice:")
        run(client, "SELECT risk['score'] AS raw, CAST(CAST(risk['score'] AS STRING) AS FLOAT64) AS score FROM card_profile WHERE _key = b'card#1042'")
        run(client, "SELECT CAST(risk['score'] AS FLOAT64) AS score FROM card_profile WHERE _key = b'card#1042'")
        print("  the key is bytes too; its parts come out with string functions. The reversed time, turned back into a time:")
        run(client, """SELECT SPLIT(CAST(_key AS STRING), '#')[OFFSET(1)] AS card,
                       TIMESTAMP_MILLIS(9999999999999 - CAST(SPLIT(CAST(_key AS STRING), '#')[OFFSET(2)] AS INT64)) AS paid_at,
                       TO_INT64(tx['amount']) AS pence FROM payments WHERE _key LIKE 'card#1042#%' LIMIT 3""")

    elif step == "keys":
        run(client, "SELECT _key FROM payments WHERE _key = b'card#1042#8202544563173'")
        run(client, "SELECT _key FROM payments WHERE STARTS_WITH(_key, b'card#1042#') LIMIT 2")
        run(client, "SELECT COUNT(*) AS payments FROM payments WHERE _key LIKE 'card#1042#%'")
        run(client, "SELECT COUNT(*) AS payments FROM payments WHERE _key >= b'card#1042#8203312000000' AND _key < b'card#1042#8203916800000'")
        print("  (that last range is 1 to 7 December for card 1042, as in chapter 10)")
        run(client, "SELECT _key FROM payments WHERE _key LIKE 'card#1042#%' ORDER BY _key DESC LIMIT 2")

    elif step == "versions":
        profile = client.get_table(INSTANCE, "card_profile")
        key = keys.profile_key("0000")  # a card of our own, removed at the end of this step
        profile.mutate_row(key, [SetCell("risk", b"score", score, timestamp_micros=MIDNIGHT + hour * 3_600_000_000)
                                 for hour, score in enumerate([b"0.10", b"0.35", b"0.91"])])
        print("  card 0000 was given three risk scores: 00:00, 01:00 and 02:00 on 17 December")
        run(client, "SELECT _key, risk['score'] AS score FROM card_profile WHERE _key = b'card#0000'")
        run(client, "SELECT _key, risk['score'] AS score FROM card_profile(with_history => TRUE) WHERE _key = b'card#0000'")
        run(client, "SELECT risk['score'] AS score FROM card_profile(with_history => TRUE, latest_n => 2) WHERE _key = b'card#0000'")
        run(client, "SELECT risk['score'] AS score FROM card_profile(as_of => TIMESTAMP('2026-12-17 01:30:00+00')) WHERE _key = b'card#0000'")
        print("  one row for each version (UNPACK adds _timestamp):")
        run(client, """SELECT _timestamp, CAST(score AS STRING) AS score FROM UNPACK((
                       SELECT _key, risk['score'] AS score FROM card_profile(with_history => TRUE) WHERE _key = b'card#0000'))
                       ORDER BY _timestamp""")
        profile.mutate_row(key, [DeleteAllFromRow()])

    elif step == "aggregates":
        run(client, "SELECT COUNT(*) AS payments, COUNT(DISTINCT CAST(tx['merchant'] AS STRING)) AS merchants, SUM(TO_INT64(tx['amount'])) AS pence FROM payments")
        run(client, """SELECT CAST(tx['status'] AS STRING) AS status, COUNT(*) AS payments, ROUND(AVG(TO_INT64(tx['amount'])) / 100, 2) AS average_pounds
                       FROM payments GROUP BY status ORDER BY payments DESC""")
        run(client, """SELECT CAST(tx['merchant'] AS STRING) AS merchant, COUNT(*) AS payments, SUM(TO_INT64(tx['amount'])) AS pence
                       FROM payments WHERE CAST(tx['status'] AS STRING) = 'approved'
                       GROUP BY merchant ORDER BY pence DESC LIMIT 3""")
        run(client, """SELECT CAST(tx['merchant'] AS STRING) AS merchant, COUNT(*) AS payments,
                       RANK() OVER (ORDER BY COUNT(*) DESC) AS place FROM payments GROUP BY merchant ORDER BY place LIMIT 3""")

    elif step == "refused":
        for sql in ["INSERT INTO payments (_key) VALUES ('card#0000#1')",
                    "UPDATE payments SET tx = NULL WHERE TRUE",
                    "DELETE FROM payments WHERE TRUE",
                    "CREATE TABLE refunds (id INT64)",
                    "SELECT p._key FROM payments AS p JOIN card_profile AS c ON c._key = p._key LIMIT 1",
                    "SELECT p._key FROM payments AS p, card_profile AS c LIMIT 1",
                    "SELECT _key FROM payments WHERE _key IN (SELECT _key FROM card_profile) LIMIT 1",
                    "SELECT _key FROM payments UNION ALL SELECT _key FROM card_profile",
                    "WITH big AS (SELECT _key FROM payments) SELECT * FROM big LIMIT 1",
                    "SELECT amount FROM payments LIMIT 1"]:
            run(client, sql)
        print("  accepted, although it looks like a subquery: a query in the FROM clause")
        run(client, "SELECT * FROM (SELECT _key, TO_INT64(tx['amount']) AS pence FROM payments) WHERE pence > 100000 LIMIT 2")

    elif step == "parameters":
        sql = "SELECT COUNT(*) AS payments FROM payments WHERE STARTS_WITH(_key, @prefix) AND TO_INT64(tx['amount']) >= @pence AND CAST(tx['status'] AS STRING) = @status"
        run(client, sql, parameters={"prefix": keys.card_prefix("1042"), "pence": 5000, "status": "approved"})
        run(client, sql, parameters={"prefix": keys.card_prefix("2718"), "pence": 5000, "status": "approved"})
        print("  the types come from the Python values (bytes, int, str). A None has no type, so say it:")
        run(client, "SELECT _key FROM payments WHERE _key = @key", parameters={"key": None})
        run(client, "SELECT COUNT(*) AS matches FROM payments WHERE _key = @key", parameters={"key": None}, parameter_types={"key": SqlType.Bytes()})
        print("  never build the text yourself: a card id typed by a user goes in as a parameter, and cannot change the query.")

    elif step == "measure":
        payments = client.get_table(INSTANCE, "payments")
        prefix = keys.card_prefix("1042")
        one = "SELECT _key, tx FROM payments WHERE _key = @key"
        ten = "SELECT _key, tx FROM payments WHERE STARTS_WITH(_key, @prefix) LIMIT 10"
        results = timing.compare({
            "one payment by key        data API": lambda: payments.read_row(b"card#1042#8202544563173"),
            "one payment by key        SQL": lambda: list(client.execute_query(one, INSTANCE, parameters={"key": b"card#1042#8202544563173"})),
            "latest 10 of a card       data API": lambda: payments.read_rows(ReadRowsQuery(row_ranges=RowRange(start_key=prefix, end_key=keys.prefix_end(prefix)), limit=10)),
            "latest 10 of a card       SQL": lambda: list(client.execute_query(ten, INSTANCE, parameters={"prefix": prefix})),
        }, 50)
        for label, m in results.items():
            print("  " + timing.line(label, m))
        print("  (each execute_query here is two calls to the service: prepare the query, then run it)")
        results = timing.compare({
            "count one card (278 rows)             SQL": lambda: list(client.execute_query("SELECT COUNT(*) FROM payments WHERE STARTS_WITH(_key, @prefix)", INSTANCE, parameters={"prefix": prefix})),
            "totals by merchant, all 53,924 rows   SQL": lambda: list(client.execute_query("SELECT CAST(tx['merchant'] AS STRING) AS m, COUNT(*), SUM(TO_INT64(tx['amount'])) FROM payments GROUP BY m", INSTANCE)),
        }, 10, warm_up=1)
        for label, m in results.items():
            print("  " + timing.line(label, m))
