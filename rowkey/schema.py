"""Small helpers over the admin API, so the labs can say what they mean in one line."""
import datetime

from google.api_core import exceptions
from google.cloud import bigtable_admin_v2 as adm
from google.protobuf import duration_pb2

from rowkey.config import INSTANCE, PROJECT

PARENT = f"projects/{PROJECT}/instances/{INSTANCE}"


def table_name(table_id: str) -> str:
    return f"{PARENT}/tables/{table_id}"


def keep_versions(n: int) -> adm.GcRule:
    return adm.GcRule(max_num_versions=n)


def keep_days(days: float) -> adm.GcRule:
    return adm.GcRule(max_age=duration_pb2.Duration(seconds=int(datetime.timedelta(days=days).total_seconds())))


def either(*rules: adm.GcRule) -> adm.GcRule:
    """Union: a cell is removed when ANY of the rules says so."""
    return adm.GcRule(union=adm.GcRule.Union(rules=list(rules)))


def both(*rules: adm.GcRule) -> adm.GcRule:
    """Intersection: a cell is removed only when ALL of the rules say so."""
    return adm.GcRule(intersection=adm.GcRule.Intersection(rules=list(rules)))


def family(gc_rule: adm.GcRule | None = None) -> adm.ColumnFamily:
    return adm.ColumnFamily(gc_rule=gc_rule) if gc_rule else adm.ColumnFamily()


def sum_family(gc_rule: adm.GcRule | None = None) -> adm.ColumnFamily:
    """An aggregate family: every cell is a 64-bit counter that Bigtable adds to on the server."""
    int64 = adm.Type(int64_type=adm.Type.Int64(
        encoding=adm.Type.Int64.Encoding(big_endian_bytes=adm.Type.Int64.Encoding.BigEndianBytes())))
    fam = adm.ColumnFamily(value_type=adm.Type(aggregate_type=adm.Type.Aggregate(input_type=int64, sum=adm.Type.Aggregate.Sum())))
    if gc_rule:
        fam.gc_rule = gc_rule
    return fam


def drop_table(admin, table_id: str) -> bool:
    """Delete a table if it is there. True if something was deleted."""
    try:
        admin.table_admin_client.delete_table(name=table_name(table_id))
        return True
    except exceptions.NotFound:
        return False


def create_table(admin, table_id: str, families: dict[str, adm.ColumnFamily], replace: bool = False) -> bool:
    """Create a table with its column families. True if it was created, False if it was already there."""
    if replace:
        drop_table(admin, table_id)
    try:
        admin.table_admin_client.create_table(parent=PARENT, table_id=table_id, table=adm.Table(column_families=families))
        return True
    except exceptions.AlreadyExists:
        return False


def describe_gc(rule: adm.GcRule) -> str:
    """A GC rule in words."""
    kind = adm.GcRule.pb(rule).WhichOneof("rule")
    if kind == "max_num_versions":
        return f"keep {rule.max_num_versions} version(s)"
    if kind == "max_age":
        seconds = rule.max_age.total_seconds()
        for unit, size in (("day", 86400), ("hour", 3600), ("minute", 60)):
            if seconds >= size:
                return f"keep {seconds / size:g} {unit}(s)"
        return f"keep {seconds:g} second(s)"
    if kind == "union":
        return "(" + " OR ".join(describe_gc(r) for r in rule.union.rules) + ")"
    if kind == "intersection":
        return "(" + " AND ".join(describe_gc(r) for r in rule.intersection.rules) + ")"
    return "keep everything"
