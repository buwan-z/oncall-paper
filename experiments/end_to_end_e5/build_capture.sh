#!/usr/bin/env bash
set -euo pipefail
root=$(cd -- "$(dirname -- "$0")" && pwd)
source_dir="${E5_GO_SOURCE:-$root/../delivery_semantics_pilot/build/datastub}"
cache_dir="${E5_GO_CACHE:-$root/../delivery_semantics_pilot/build/gocache}"
mkdir -p "$root/build"
docker run --pull=never --rm --network none --cpus 2 --memory 1g --pids-limit 256 \
  -v "$source_dir:/src:ro" -v /home/buwan/go/pkg/mod:/go/pkg/mod:ro \
  -v "$cache_dir:/root/.cache/go-build" -v "$root:/bench:ro" -v "$root/build:/output" -w /src \
  -e GOPROXY=off -e GOSUMDB=off -e GOTOOLCHAIN=local -e CGO_ENABLED=0 \
  datastub036-go-toolchain:latest sh -ec 'gofmt /bench/capture.go > /output/capture.formatted.go
go build -o /output/capture /bench/capture.go'
