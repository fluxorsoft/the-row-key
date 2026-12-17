"""Runs on the load generator VM (chapter 21). Waits for commands in the bucket, runs the load test for each one,
and puts the output back in the bucket. Only the standard library and the gcloud CLI that the image carries.

python3 vm_agent.py <bucket>
"""
import json
import os
import subprocess
import sys
import time

BUCKET = sys.argv[1]
HERE = os.path.dirname(os.path.abspath(__file__))
done = set()


def gs(*args):
    return subprocess.run(["gcloud", "storage", *args], capture_output=True, text=True)


open("/tmp/ready", "w").write(f"cores {os.cpu_count()}\n")
gs("cp", "/tmp/ready", f"gs://{BUCKET}/ready")
while True:
    listing = gs("ls", f"gs://{BUCKET}/cmd/").stdout.split()
    for url in sorted(listing):
        name = url.rsplit("/", 1)[-1]
        if name in done or not name.endswith(".json"):
            continue
        done.add(name)
        args = json.loads(gs("cat", url).stdout)
        if args == ["stop"]:
            sys.exit(0)
        gs("cp", f"gs://{BUCKET}/code/loadtest.py", os.path.join(HERE, "loadtest.py"))  # the latest version
        result = subprocess.run([sys.executable, "-W", "ignore", os.path.join(HERE, "loadtest.py"), *args],
                                capture_output=True, text=True)
        out = f"/tmp/{name}.txt"
        open(out, "w").write(result.stdout + (result.stderr[-3000:] if result.returncode else ""))
        gs("cp", out, f"gs://{BUCKET}/out/{name}.txt")
    time.sleep(3)
