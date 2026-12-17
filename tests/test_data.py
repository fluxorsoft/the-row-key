from rowkey import data, keys


def test_cards_are_fixed():
    cards = data.cards()
    assert len(cards) == data.N_CARDS == len(set(cards))
    assert {"1042", "2718", "3141"} <= set(cards)
    assert all(len(c) == 4 and c.isdigit() for c in cards)
    assert cards == data.cards()


def test_merchants():
    shops = data.merchants()
    assert [shops[0].merchant_id, shops[-1].merchant_id] == ["m-001", "m-040"]


def test_payments_are_deterministic_and_inside_the_90_days():
    one = data.payments(["1042"])
    assert one == data.payments(["1042"])
    assert one == [p for p in data.payments(["1042", "2718"]) if p.card_id == "1042"]
    assert 180 < len(one) < 360
    assert len({p.key for p in one}) == len(one)
    days = {p.day for p in one}
    assert min(days) >= data.FIRST_DAY.isoformat() and max(days) <= data.LAST_DAY.isoformat()
    assert all(keys.parse_payment_key(p.key) == (p.card_id, p.epoch_ms) for p in one)


def test_profiles():
    profs = data.profiles()
    assert len(profs) == data.N_CARDS
    assert all(0.0 <= float(p.score) <= 1.0 for p in profs)
