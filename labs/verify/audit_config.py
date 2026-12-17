"""Add or remove the chapter 16 Data Access setting (DATA_WRITE for bigtableadmin.googleapis.com) in a saved
project IAM policy file. Only the auditConfigs section changes; the etag in the file guards against overwriting a
policy that changed in between.   python audit_config.py add|remove IN.json OUT.json"""
import json
import sys

action, src, dst = sys.argv[1:4]
SERVICE = sys.argv[4] if len(sys.argv) > 4 else "bigtableadmin.googleapis.com"
p = json.load(open(src, encoding="utf-8"))
entry = {"service": SERVICE, "auditLogConfigs": [{"logType": "DATA_WRITE"}]}
configs = [c for c in p.get("auditConfigs", []) if c.get("service") != entry["service"]]
if action == "add":
    configs.append(entry)
# Keep the field even when it is empty: gcloud leaves the old setting in place if auditConfigs is missing
p["auditConfigs"] = configs
json.dump(p, open(dst, "w", encoding="utf-8"), indent=1)
print(f"{action}: auditConfigs now {json.dumps(p.get('auditConfigs', []))}")
