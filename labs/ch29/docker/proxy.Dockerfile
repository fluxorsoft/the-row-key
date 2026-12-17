# The Cassandra to Bigtable proxy adapter, built from its source (there is no published image).
# The project's own Dockerfile pins golang:1.24.0 while its go.mod asks for go 1.25, so that build fails;
# this one uses golang:1.25. Run labs/ch29/docker/build_proxy.sh rather than building this by hand.
FROM golang:1.25 AS builder
ENV CGO_ENABLED=0 GOOS=linux GOARCH=amd64
WORKDIR /src
COPY go.mod go.sum ./
# the optional secret is a CA bundle, for machines where a proxy or an antivirus intercepts TLS
RUN --mount=type=secret,id=ca \
    if [ -s /run/secrets/ca ]; then export SSL_CERT_FILE=/run/secrets/ca; fi; go mod download
COPY . ./
RUN go build -o /out/cassandra-to-bigtable-proxy .

FROM alpine:3.20
RUN apk add --no-cache ca-certificates
COPY --from=builder /out/cassandra-to-bigtable-proxy /cassandra-to-bigtable-proxy
EXPOSE 9042
ENTRYPOINT ["/cassandra-to-bigtable-proxy"]
