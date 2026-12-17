FROM golang:1.24-bookworm AS builder
ARG GOPROXY=https://goproxy.cn,direct
WORKDIR /app
COPY . .
RUN go env -w GOPROXY=${GOPROXY}
RUN CGO_ENABLED=0 GOOS=linux go build -o /app/datastub-server/datastub-server -ldflags "-X 'main.Version=$(cat datastub-server/.version)' -X 'main.BuildTime=$(date -u '+%Y-%m-%d %H:%M:%S')'" ./datastub-server

FROM debian:bookworm-slim AS runtime
WORKDIR /app
COPY --from=builder /app/datastub-server/datastub-server .
COPY --from=builder /app/datastub-server/.version .
RUN chmod +x /app/datastub-server
ENTRYPOINT ["/app/datastub-server"]
CMD ["--config", "/app/config.yaml"]
