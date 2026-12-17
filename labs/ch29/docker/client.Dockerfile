# The CQL client for chapters 29 and 30: Python 3.11 with the Cassandra driver and the Bigtable client.
# A container, because the Python Cassandra driver does not install on Windows with Python 3.12 (it needs
# asyncore or libev). On Linux or macOS with Python 3.11 you can pip install the same two packages instead.
# Build: docker build -t rowkey-cql-client:lab -f labs/ch29/docker/client.Dockerfile labs/ch29/docker
# (add --secret id=ca,src=<your CA bundle> if a proxy or an antivirus intercepts TLS on your machine)
FROM python:3.11-slim
RUN --mount=type=secret,id=ca \
    if [ -s /run/secrets/ca ]; then export PIP_CERT=/run/secrets/ca; fi; \
    pip install --no-cache-dir cassandra-driver==3.29.2 google-cloud-bigtable==2.52.0
WORKDIR /lab
ENV PYTHONPATH=/lab PYTHONIOENCODING=utf-8 PYTHONUNBUFFERED=1
