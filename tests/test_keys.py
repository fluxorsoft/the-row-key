import datetime

from rowkey import keys


def test_payment_key_round_trip():
    key = keys.payment_key("1042", 1_797_000_000_123)
    assert key == b"card#1042#8202999999876"
    assert keys.parse_payment_key(key) == ("1042", 1_797_000_000_123)


def test_newer_payment_sorts_first():
    older, newer = keys.payment_key("1042", 1_797_000_000_000), keys.payment_key("1042", 1_797_000_060_000)
    assert newer < older


def test_prefix_keeps_cards_apart():
    assert not keys.payment_key("1042", 1).startswith(keys.card_prefix("104"))
    assert keys.card_prefix("1042") < keys.payment_key("1042", 1) < keys.prefix_end(keys.card_prefix("1042"))


def test_pence_is_eight_big_endian_bytes():
    assert keys.pence_to_bytes(1250) == b"\x00\x00\x00\x00\x00\x00\x04\xe2"
    assert keys.pence_from_bytes(keys.pence_to_bytes(-5)) == -5
    # big-endian integers sort like numbers (for amounts that are not negative); text does not
    assert keys.pence_to_bytes(900) < keys.pence_to_bytes(1250)
    assert b"900" > b"1250"


def test_velocity_bucket():
    when = datetime.datetime(2026, 12, 17, 14, 37, 12, tzinfo=keys.UTC)
    column, micros = keys.velocity_bucket(when)
    assert column == b"pay#202612171430"
    assert micros == int(datetime.datetime(2026, 12, 17, 14, 30, tzinfo=keys.UTC).timestamp()) * 1_000_000
