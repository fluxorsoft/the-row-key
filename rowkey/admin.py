"""The generated admin clients (instances, clusters, app profiles, backups) and a readable summary of an instance.

The labs of Part 5 use these, because they carry every field the service has (edition, autoscaling, encryption,
priorities, Data Boost) under the names the API uses.
"""
from google.cloud.bigtable_admin_v2 import BigtableInstanceAdminClient, BigtableTableAdminClient, types

from rowkey.config import PROJECT


def instance_admin() -> BigtableInstanceAdminClient:
    return BigtableInstanceAdminClient()


def table_admin() -> BigtableTableAdminClient:
    return BigtableTableAdminClient()


def instance_path(instance: str) -> str:
    return f"projects/{PROJECT}/instances/{instance}"


def describe_instance(instance: str) -> None:
    """Print what the API reports for an instance, its clusters and its app profiles."""
    ia = instance_admin()
    inst = ia.get_instance(name=instance_path(instance))
    print(f"instance {instance}: edition {inst.edition.name}, type {inst.type_.name}, state {inst.state.name}")
    if inst.labels:
        print("  labels: " + ", ".join(f"{k}={v}" for k, v in sorted(inst.labels.items())))
    for c in ia.list_clusters(parent=inst.name).clusters:
        auto = c.cluster_config.cluster_autoscaling_config
        line = (f"  cluster {c.name.split('/')[-1]}: zone {c.location.split('/')[-1]}, {c.default_storage_type.name},"
                f" {c.serve_nodes} node(s), {c.node_scaling_factor.name}, state {c.state.name}")
        print(line)
        if auto.autoscaling_limits.max_serve_nodes:
            print(f"    autoscaling: min {auto.autoscaling_limits.min_serve_nodes}, max {auto.autoscaling_limits.max_serve_nodes},"
                  f" CPU target {auto.autoscaling_targets.cpu_utilization_percent}%,"
                  f" storage target {auto.autoscaling_targets.storage_utilization_gib_per_node} GiB a node")
        else:
            print("    autoscaling: off (manual node count)")
        if c.encryption_config.kms_key_name:
            print(f"    encryption: customer-managed key {c.encryption_config.kms_key_name}")
    for p in ia.list_app_profiles(parent=inst.name):
        print(f"  app profile {p.name.split('/')[-1]}: {routing(p)}")


def routing(p: types.AppProfile) -> str:
    if "data_boost_isolation_read_only" in p:
        return "Data Boost (read only, " + p.data_boost_isolation_read_only.compute_billing_owner.name + ")"
    if "multi_cluster_routing_use_any" in p:
        ids = list(p.multi_cluster_routing_use_any.cluster_ids)
        out = "multi-cluster, any of " + (", ".join(ids) if ids else "all clusters")
    else:
        s = p.single_cluster_routing
        out = f"single cluster {s.cluster_id}, single-row transactions {'allowed' if s.allow_transactional_writes else 'not allowed'}"
    prio = p.standard_isolation.priority.name if "standard_isolation" in p else "PRIORITY_UNSPECIFIED"
    return out + f", priority {prio}"


def create_instance(instance: str, clusters: dict[str, dict], edition=types.Instance.Edition.ENTERPRISE,
                    labels: dict | None = None) -> types.Instance:
    """Create a PAID instance. clusters: {cluster_id: {"zone": ..., "nodes": n, "kms_key": optional}}."""
    ia = instance_admin()
    made = {}
    for cid, c in clusters.items():
        cluster = types.Cluster(location=f"projects/{PROJECT}/locations/{c['zone']}", serve_nodes=c.get("nodes", 1),
                                default_storage_type=types.StorageType.SSD)
        if c.get("kms_key"):
            cluster.encryption_config = types.Cluster.EncryptionConfig(kms_key_name=c["kms_key"])
        made[cid] = cluster
    op = ia.create_instance(parent=f"projects/{PROJECT}", instance_id=instance, clusters=made,
                            instance=types.Instance(display_name=instance, type_=types.Instance.Type.PRODUCTION,
                                                    edition=edition, labels=labels or {"book": "the-row-key"}))
    return op.result(timeout=900)


def delete_instance(instance: str) -> bool:
    """Delete a paid instance, first clearing what blocks it: change streams and deletion protection on tables.
    True if an instance was deleted, False if there was none."""
    from google.api_core import exceptions
    from google.protobuf import field_mask_pb2

    ta = table_admin()
    try:
        names = [t.name for t in ta.list_tables(parent=instance_path(instance))]
    except exceptions.NotFound:
        return False
    for name in names:
        t = ta.get_table(request={"name": name, "view": types.Table.View.FULL})
        fields = []
        if t.change_stream_config.retention_period:
            fields.append("change_stream_config")
        if t.deletion_protection:
            fields.append("deletion_protection")
        if fields:
            ta.update_table(table=types.Table(name=t.name), update_mask=field_mask_pb2.FieldMask(paths=fields)).result(timeout=300)
    for c in instance_admin().list_clusters(parent=instance_path(instance)).clusters:
        for b in ta.list_backups(parent=c.name):
            ta.delete_backup(name=b.name)
    try:
        instance_admin().delete_instance(name=instance_path(instance))
    except exceptions.NotFound:
        return False
    return True


def paid_instances() -> list[str]:
    """Every instance in the project except the free trial lab instance."""
    return [i.name.split("/")[-1] for i in instance_admin().list_instances(parent=f"projects/{PROJECT}").instances
            if i.name.split("/")[-1] != "rowkey-lab"]
