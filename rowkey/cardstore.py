"""The card store's two tables, created and loaded the same way in any instance (chapter 6 did it first)."""
import datetime

from google.cloud.bigtable.data import RowMutationEntry, SetCell

from rowkey import data, keys, schema


def create_tables(admin) -> None:
    """payments and card_profile with the families of docs/design.md, in the instance named by BT_INSTANCE."""
    schema.create_table(admin, "payments", {"tx": schema.family(schema.keep_versions(1))})
    schema.create_table(admin, "card_profile", {
        "profile": schema.family(schema.keep_versions(1)),
        "risk": schema.family(schema.either(schema.keep_versions(5), schema.keep_days(90))),
        "vel": schema.sum_family(schema.keep_days(1)),
    })


def payment_entry(p: data.Payment) -> RowMutationEntry:
    at = p.epoch_ms * 1000
    cells = {"amount": keys.pence_to_bytes(p.amount), "currency": p.currency, "merchant": p.merchant, "mcc": p.mcc,
             "channel": p.channel, "country": p.country, "status": p.status}
    return RowMutationEntry(p.key, [SetCell("tx", name, value, timestamp_micros=at) for name, value in cells.items()])


def profile_entries(card_ids: list[str] | None = None) -> list[RowMutationEntry]:
    today = int(datetime.datetime.now(keys.UTC).replace(hour=0, minute=0, second=0, microsecond=0).timestamp()) * 1_000_000
    out = []
    for p in data.profiles():
        if card_ids and p.card_id not in card_ids:
            continue
        cells = [("profile", "segment", p.segment), ("profile", "limit", keys.pence_to_bytes(p.limit)),
                 ("profile", "opened", p.opened), ("profile", "status", p.status),
                 ("risk", "score", p.score), ("risk", "reason", p.reason), ("risk", "model", p.model)]
        out.append(RowMutationEntry(keys.profile_key(p.card_id), [SetCell(f, q, v, timestamp_micros=today) for f, q, v in cells]))
    return out


def load(table, entries: list[RowMutationEntry], size: int = 2000) -> None:
    for i in range(0, len(entries), size):
        table.bulk_mutate_rows(entries[i:i + size])
