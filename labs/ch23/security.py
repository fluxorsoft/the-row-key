"""Chapter 23: who may do what on the card store. Where permissions are set; the app team and the fraud team tried
side by side; the TLS endpoint.

Steps: where, matrix, tls. The matrix step needs APP_TOKEN and FRAUD_TOKEN in the environment (short-lived tokens
for the two service accounts, made by run.sh and never printed).
"""
import os
import re
import socket
import ssl
import sys

step = sys.argv[1]


BOOK = re.compile(r"rowkey-(app|fraud|deployer)@")


if step == "where":
    from rowkey.admin import instance_admin, instance_path, table_admin
    from rowkey.config import INSTANCE
    ia, ta = instance_admin(), table_admin()
    base = instance_path(INSTANCE)
    resources = [("instance", ia, base), ("table payments", ta, f"{base}/tables/payments"),
                 ("table card_profile", ta, f"{base}/tables/card_profile"),
                 ("authorized view fraud_view", ta, f"{base}/tables/card_profile/authorizedViews/fraud_view"),
                 ("logical view card_risk", ia, f"{base}/logicalViews/card_risk"),
                 ("materialized view merchant_daily", ia, f"{base}/materializedViews/merchant_daily")]
    for label, client, name in resources:
        policy = client.get_iam_policy(resource=name)
        # the book's identities only (other work in the same project may hold roles here too)
        lines = [f"{b.role.split('/')[-1]}: {', '.join(m.split('@')[0] for m in b.members if BOOK.search(m))}"
                 for b in policy.bindings if any(BOOK.search(m) for m in b.members)]
        print(f"  {label:<34} " + ("; ".join(lines) if lines else "(no bindings of its own)"))
    print("  (the project's own policy is not printed here: it grants roles on every instance and table in it)")

elif step == "matrix":
    from google.api_core import exceptions
    import google.oauth2.credentials
    from google.cloud.bigtable.data import BigtableDataClient, SetCell
    from google.cloud.bigtable_admin_v2 import BigtableTableAdminClient, types

    from rowkey import keys
    import rowkey.clients  # noqa: F401  (quietens the client-side metrics exporter, as in every lab)
    from rowkey.admin import instance_path
    from rowkey.config import INSTANCE, PROJECT
    base = instance_path(INSTANCE)
    people = {"app": os.environ["APP_TOKEN"], "fraud": os.environ["FRAUD_TOKEN"]}
    results = {}
    for who, token in people.items():
        cred = google.oauth2.credentials.Credentials(token=token)
        with BigtableDataClient(project=PROJECT, credentials=cred) as c:
            ta = BigtableTableAdminClient(credentials=cred)
            card = keys.profile_key("1042")
            tests = {
                "read a payment (table payments)": lambda: c.get_table(INSTANCE, "payments").read_row(keys.card_prefix("1042")) or "ok",
                "read a profile, whole row (table)": lambda: c.get_table(INSTANCE, "card_profile").read_row(card),
                "read a profile through fraud_view": lambda: c.get_authorized_view(INSTANCE, "card_profile", "fraud_view").read_row(card),
                "write a risk score through fraud_view": lambda: c.get_authorized_view(INSTANCE, "card_profile", "fraud_view").mutate_row(
                    keys.profile_key("0000"), SetCell("risk", "score", "0.50")),
                "write a payment (table payments)": lambda: c.get_table(INSTANCE, "payments").mutate_row(
                    keys.payment_key("0000", 1), SetCell("tx", "status", "test")),
                "SQL on the table card_profile": lambda: list(c.execute_query("SELECT _key FROM card_profile LIMIT 1", INSTANCE)),
                "SQL on the logical view card_risk": lambda: list(c.execute_query("SELECT * FROM card_risk LIMIT 1", INSTANCE)),
                "create a table": lambda: ta.create_table(parent=base, table_id="ch23_should_not_exist", table=types.Table()),
            }
            for label, fn in tests.items():
                try:
                    out = fn()
                    if label.startswith("read") and out is not None and not isinstance(out, str):
                        out = "ok: families " + ", ".join(sorted({cell.family for cell in out.cells}))
                    results.setdefault(label, {})[who] = out if isinstance(out, str) else "ok"
                except exceptions.GoogleAPICallError as e:
                    m = re.search(r"Missing IAM permission: ([a-zA-Z.]*[a-zA-Z])|outside the Authorized View", e.message)
                    results.setdefault(label, {})[who] = f"REFUSED ({m.group(1) or 'cells outside the view'})" if m else f"REFUSED ({type(e).__name__})"
    print(f"  {'':<40} {'app team (rowkey-app)':<44} fraud team (rowkey-fraud)")
    for label, r in results.items():
        print(f"  {label:<40} {r['app']:<44} {r['fraud']}")

elif step == "tls":
    host = "bigtable.googleapis.com"
    ctx = ssl.create_default_context()
    with ctx.wrap_socket(socket.create_connection((host, 443), timeout=10), server_hostname=host) as s:
        cert = s.getpeercert()
        subject = dict(x[0] for x in cert["subject"])
        issuer = dict(x[0] for x in cert["issuer"])
        names = [v for k, v in cert.get("subjectAltName", ()) if k == "DNS"]
        print(f"  {host}:443  protocol {s.version()}, cipher {s.cipher()[0]}")
        print(f"  certificate for {subject.get('commonName')} ({len(names)} names, {host} matched), issued by "
              f"{issuer.get('organizationName')} {issuer.get('commonName')}, valid until {cert['notAfter']}")
        print(f"  verified against this machine's trusted roots: yes (the handshake would have failed otherwise)")
