FROM golang:1.24-bookworm AS builder
ARG GOPROXY=https://goproxy.cn,direct
WORKDIR /app
COPY . .
RUN go env -w GOPROXY=${GOPROXY}
RUN sed -i s,http://deb.debian.org,https://deb.debian.org,g /etc/apt/sources.list.d/debian.sources \
    && apt-get update && apt-get -y install --no-install-recommends ca-certificates libczmq-dev \
    && rm -rf /var/lib/apt/lists/*
RUN GOOS=linux go build -o /app/datastub-consumer/datastub-consumer -ldflags "-X 'main.Version=$(cat datastub-consumer/.version)' -X 'main.BuildTime=$(date -u '+%Y-%m-%d %H:%M:%S')'" ./datastub-consumer

FROM debian:bookworm-slim AS runtime
COPY --from=builder /etc/ssl/certs/ca-certificates.crt /etc/ssl/certs/ca-certificates.crt
WORKDIR /app
COPY --from=builder /app/datastub-consumer/datastub-consumer .
COPY --from=builder /app/datastub-consumer/config.yaml .
COPY --from=builder /app/datastub-consumer/.version .
RUN sed -i s,http://deb.debian.org,https://deb.debian.org,g /etc/apt/sources.list.d/debian.sources \
    && apt-get update && apt-get -y install --no-install-recommends ca-certificates libzmq5 \
    && rm -rf /var/lib/apt/lists/*
RUN chmod +x /app/datastub-consumer
ENTRYPOINT ["/app/datastub-consumer"]
