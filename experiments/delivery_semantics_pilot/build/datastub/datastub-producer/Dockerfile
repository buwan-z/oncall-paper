FROM golang:1.24-bookworm AS builder
ARG GOPROXY=https://goproxy.cn,direct
WORKDIR /app
COPY . .
RUN go env -w GOPROXY=${GOPROXY}
RUN sed -i s,http://deb.debian.org,https://deb.debian.org,g /etc/apt/sources.list.d/debian.sources \
    && apt-get update && apt-get -y install --no-install-recommends ca-certificates libczmq-dev \
    && rm -rf /var/lib/apt/lists/*
RUN GOOS=linux go build -o /app/datastub-producer/datastub-producer -ldflags "-X 'main.Version=$(cat datastub-producer/.version)' -X 'main.BuildTime=$(date -u '+%Y-%m-%d %H:%M:%S')'" ./datastub-producer

FROM debian:bookworm-slim AS runtime
COPY --from=builder /etc/ssl/certs/ca-certificates.crt /etc/ssl/certs/ca-certificates.crt
WORKDIR /app
COPY --from=builder /app/datastub-producer/datastub-producer .
COPY --from=builder /app/datastub-producer/config.yaml .
COPY --from=builder /app/datastub-producer/.version .
RUN sed -i s,http://deb.debian.org,https://deb.debian.org,g /etc/apt/sources.list.d/debian.sources \
    && apt-get update && apt-get -y install --no-install-recommends ca-certificates libzmq5 \
    && rm -rf /var/lib/apt/lists/*
RUN chmod +x /app/datastub-producer
ENTRYPOINT ["/app/datastub-producer"]
