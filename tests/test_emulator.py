"""The card store against the Bigtable emulator: no project, no sign-in, no cost.

Start the emulator, then:  BIGTABLE_EMULATOR_HOST=localhost:8086 python -m pytest tests/test_emulator.py
Without that variable every test here is skipped. The emulator has no SQL, no views and no permissions:
those need a real instance.
"""
import os

import pytest

pytestmark = pytest.mark.skipif(not os.environ.get("BIGTABLE_EMULATOR_HOST"), reason="BIGTABLE_EMULATOR_HOST is not set")
os.environ.setdefault("BT_PROJECT", "local-project")
os.environ.setdefault("BT_INSTANCE", "local-instance")

TABLE = "payments_test"


@pytest.fixture(scope="module")
def table():
    from google.cloud.bigtable.data import RowMutationEntry, SetCell

    from rowkey import data, keys, schema
    from rowkey.clients import admin_client, data_client
    from rowkey.config import INSTANCE

    admin = admin_client()
    schema.create_table(admin, TABLE, {"tx": schema.family(schema.keep_versions(1)), "vel": schema.sum_family()}, replace=True)
    with data_client() as client:
        t = client.get_table(INSTANCE, TABLE)
        t.bulk_mutate_rows([RowMutationEntry(p.key, [
            SetCell("tx", b"amount", keys.pence_to_bytes(p.amount), timestamp_micros=p.epoch_ms * 1000),
            SetCell("tx", b"status", p.status, timestamp_micros=p.epoch_ms * 1000)]) for p in data.payments(["1042", "2718"])])
        yield t
    schema.drop_table(admin, TABLE)


def test_latest_five_are_the_newest(table):
    from google.cloud.bigtable.data import ReadRowsQuery, RowRange

    from rowkey import data, keys

    prefix = keys.card_prefix("1042")
    rows = table.read_rows(ReadRowsQuery(row_ranges=RowRange(start_key=prefix, end_key=keys.prefix_end(prefix)), limit=5))
    expected = sorted(data.payments(["1042"]), key=lambda p: p.epoch_ms, reverse=True)[:5]
    assert [r.row_key for r in rows] == [p.key for p in expected]
    assert keys.pence_from_bytes(rows[0].get_cells("tx", b"amount")[0].value) == expected[0].amount


def test_one_card_does_not_leak_into_another(table):
    from google.cloud.bigtable.data import ReadRowsQuery, RowRange

    from rowkey import data, keys

    prefix = keys.card_prefix("2718")
    rows = table.read_rows(ReadRowsQuery(row_ranges=RowRange(start_key=prefix, end_key=keys.prefix_end(prefix))))
    assert len(rows) == len(data.payments(["2718"]))
    assert all(r.row_key.startswith(prefix) for r in rows)


def test_conditional_write_only_when_the_row_exists(table):
    from google.cloud.bigtable.data import SetCell
    from google.cloud.bigtable.data.row_filters import PassAllFilter

    from rowkey import data, keys

    real = data.payments(["1042"])[0].key
    flag = [SetCell("tx", b"disputed", b"yes")]
    assert table.check_and_mutate_row(real, PassAllFilter(True), true_case_mutations=flag) is True
    assert table.check_and_mutate_row(keys.payment_key("9999", 1), PassAllFilter(True), true_case_mutations=flag) is False
    assert table.read_row(keys.payment_key("9999", 1)) is None


def test_counter_adds_up(table):
    from google.cloud.bigtable.data import AddToCell

    from rowkey import keys

    for _ in range(3):
        table.mutate_row(b"card#1042", [AddToCell("vel", b"pay#202612171430", 1, timestamp_micros=0)])
    cell = table.read_row(b"card#1042").get_cells("vel", b"pay#202612171430")[0]
    assert keys.pence_from_bytes(cell.value) == 3


def test_missing_family_is_refused(table):
    from google.api_core import exceptions
    from google.cloud.bigtable.data import SetCell

    with pytest.raises(exceptions.GoogleAPICallError):
        table.mutate_row(b"card#1042", [SetCell("nosuch", b"c", b"v")])
