"""Fernhollow Bank's cards, merchants and payments, generated from a fixed seed.

Nothing here is real. Every reader who runs this gets the same rows, so the recorded outputs in the labs can
be compared with your own. See docs/design.md for the tables these rows go into.
"""
import datetime
import random
from dataclasses import dataclass

from rowkey import keys

SEED = 20261217
N_CARDS = 200
N_MERCHANTS = 40
DAYS = 90
LAST_DAY = datetime.date(2026, 12, 16)  # the 90 days end here, whenever you run the labs
FIRST_DAY = LAST_DAY - datetime.timedelta(days=DAYS - 1)

_MCC = ["5411", "5812", "5541", "5311", "4111", "5912", "5732", "7011"]  # grocery, restaurant, fuel, ...
_COUNTRY = ["GB"] * 8 + ["FR", "ES", "US", "DE"]
_CHANNEL = ["contactless"] * 5 + ["chip"] * 3 + ["online"] * 2
_SEGMENT = ["standard"] * 6 + ["premium"] * 2 + ["student", "business"]
_REASON = ["none", "none", "none", "velocity", "new-merchant", "foreign", "amount"]
_PER_DAY = [0, 1, 2, 2, 3, 3, 3, 4, 4, 5, 6]  # payments a card makes in a day: 3 on average


@dataclass(frozen=True)
class Merchant:
    merchant_id: str
    mcc: str
    country: str


@dataclass(frozen=True)
class Payment:
    card_id: str
    epoch_ms: int
    amount: int  # pence
    currency: str
    merchant: str
    mcc: str
    channel: str
    country: str
    status: str

    @property
    def key(self) -> bytes:
        return keys.payment_key(self.card_id, self.epoch_ms)

    @property
    def day(self) -> str:
        return keys.from_ms(self.epoch_ms).strftime("%Y-%m-%d")


@dataclass(frozen=True)
class Profile:
    card_id: str
    segment: str
    limit: int  # pence
    opened: str
    status: str
    score: str  # 0.00 to 1.00, as text
    reason: str
    model: str


def cards() -> list[str]:
    """200 four-digit card ids as text. 1042, 2718 and 3141 are always among them: the labs use them by name."""
    rng = random.Random(SEED)
    named = {"1042", "2718", "3141"}
    others = [str(n) for n in rng.sample(range(1000, 10000), N_CARDS) if str(n) not in named]
    return sorted(named | set(others[: N_CARDS - len(named)]))


def merchants() -> list[Merchant]:
    rng = random.Random(SEED + 1)
    return [Merchant(f"m-{n:03d}", rng.choice(_MCC), rng.choice(_COUNTRY)) for n in range(1, N_MERCHANTS + 1)]


def profiles() -> list[Profile]:
    rng = random.Random(SEED + 2)
    out = []
    for card_id in cards():
        segment = rng.choice(_SEGMENT)
        limit = {"standard": 300_000, "premium": 1_000_000, "student": 100_000, "business": 2_500_000}[segment]
        opened = datetime.date(2019, 1, 1) + datetime.timedelta(days=rng.randrange(2800))
        out.append(Profile(card_id, segment, limit, opened.isoformat(), "blocked" if rng.random() < 0.03 else "active",
                           f"{rng.betavariate(1.2, 8):.2f}", rng.choice(_REASON), "fraud-v3"))
    return out


def payments(card_ids: list[str] | None = None) -> list[Payment]:
    """Every payment of the 90 days, card by card and oldest first within a card.

    Each card has its own random stream, so asking for three cards gives the same rows those cards have in the
    full set.
    """
    shops = merchants()
    out = []
    for card_id in card_ids or cards():
        rng = random.Random(f"{SEED}-{card_id}")
        seen = set()
        for d in range(DAYS):
            midnight = datetime.datetime.combine(FIRST_DAY + datetime.timedelta(days=d), datetime.time(), keys.UTC)
            times = sorted(rng.randrange(86_400_000) for _ in range(rng.choice(_PER_DAY)))
            for offset in times:
                ms = keys.to_ms(midnight) + offset
                if ms in seen:
                    continue
                seen.add(ms)
                shop = rng.choice(shops)
                amount = min(250_000, max(50, int(rng.lognormvariate(7.3, 1.0))))  # typically 5 to 50 pounds
                out.append(Payment(card_id, ms, amount, "GBP", shop.merchant_id, shop.mcc, rng.choice(_CHANNEL),
                                   shop.country, "declined" if rng.random() < 0.04 else "approved"))
    return out
