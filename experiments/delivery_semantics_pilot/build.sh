#!/usr/bin/env bash
set -euo pipefail
PILOT_ROOT=$(cd -- "$(dirname -- "$0")" && pwd)
PILOT_SOURCE_TAR=${1:-/home/buwan/JN-problem/mapper多通道问题/DataStub_v0.3.6辅助资料/source/datastub-0.3.6-source.tar.gz}
mkdir -p "$PILOT_ROOT/build"
tar -xzf "$PILOT_SOURCE_TAR" -C "$PILOT_ROOT/build"
mkdir -p "$PILOT_ROOT/build/datastub/hack/deliverypilot"
cp "$PILOT_ROOT/live.go" "$PILOT_ROOT/build/datastub/hack/deliverypilot/main.go"
docker run --pull=never --rm --network none --cpus 2 --memory 1g --pids-limit 256 \
  -v "$PILOT_ROOT/build/datastub:/src" \
  -v /home/buwan/go/pkg/mod:/go/pkg/mod:ro \
  -v "$PILOT_ROOT/build:/output" -w /src \
  -e GOPROXY=off -e GOSUMDB=off -e GOTOOLCHAIN=local -e CGO_ENABLED=0 \
  -e GOCACHE=/output/gocache datastub036-go-toolchain:latest \
  go build -o /output/deliverypilot ./hack/deliverypilot
