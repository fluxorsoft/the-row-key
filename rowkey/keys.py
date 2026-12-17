"""Row keys and value encodings for the card activity store (see docs/design.md).

Bigtable stores bytes and sorts rows by the bytes of the key. Everything here exists to make the bytes sort
the way the bank's questions need them to.
"""
import datetime
import struct

MAX_MS = 9_999_999_999_999  # 13 digits: larger than any epoch-millisecond value this century
UTC = datetime.timezone.utc


def reversed_ms(epoch_ms: int) -> int:
    """Newer time, smaller number: so the newest payment sorts first."""
    return MAX_MS - epoch_ms


def payment_key(card_id: str, epoch_ms: int) -> bytes:
    """card#<card_id>#<reversed_ms>, the reversed time zero-padded to 13 digits."""
    return f"card#{card_id}#{reversed_ms(epoch_ms):013d}".encode()


def parse_payment_key(key: bytes) -> tuple[str, int]:
    """The card id and the epoch milliseconds back out of a payment key."""
    _, card_id, rev = key.decode().split("#")
    return card_id, MAX_MS - int(rev)


def profile_key(card_id: str) -> bytes:
    return f"card#{card_id}".encode()


def card_prefix(card_id: str) -> bytes:
    """Every payment of one card starts with this. The trailing # stops card 104 matching card 1042."""
    return f"card#{card_id}#".encode()


def prefix_end(prefix: bytes) -> bytes:
    """The first key after every key with this prefix: the prefix with its last byte plus one."""
    return prefix[:-1] + bytes([prefix[-1] + 1])


def to_ms(when: datetime.datetime) -> int:
    return int(when.timestamp() * 1000)


def from_ms(epoch_ms: int) -> datetime.datetime:
    return datetime.datetime.fromtimestamp(epoch_ms / 1000, tz=UTC)


def pence_to_bytes(pence: int) -> bytes:
    """A 64-bit big-endian signed integer: 8 bytes, the encoding Bigtable's counters and SQL casts expect."""
    return struct.pack(">q", pence)


def pence_from_bytes(raw: bytes) -> int:
    return struct.unpack(">q", raw)[0]


def velocity_bucket(when: datetime.datetime) -> tuple[bytes, int]:
    """The 10-minute counter column a payment falls in, and that bucket's start as a cell timestamp (microseconds).

    The column is pay#<yyyymmddHHM0>. Giving the cell the bucket's own time lets the age rule on the family
    remove old buckets.
    """
    start = when.astimezone(UTC).replace(minute=when.minute - when.minute % 10, second=0, microsecond=0)
    return f"pay#{start:%Y%m%d%H%M}".encode(), int(start.timestamp()) * 1_000_000
