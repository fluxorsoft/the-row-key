"""The generated admin clients (instances, clusters, app profiles, backups) and a readable summary of an instance.

The labs of Part 5 use these, because they carry every field the service has (edition, autoscaling, encryption,
priorities, Data Boost) under the names the API uses.
"""
from google.cloud.bigtable_admin_v2 import BigtableInstanceAdminClient, BaseBigtableTableAdminClient, types

from rowkey.config import PROJECT


def instance_admin() -> BigtableInstanceAdminClient:
    return BigtableInstanceAdminClient()


def table_admin() -> BaseBigtableTableAdminClient:
    return BaseBigtableTableAdminClient()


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
