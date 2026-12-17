#!/usr/bin/env bash
set -euo pipefail

root=$(cd -- "$(dirname -- "$0")" && pwd)
e5="$root/../end_to_end_e5"
prior="$root/../delivery_semantics_pilot"
capture_dir=${1:-"$root/captures"}
mkdir -p "$capture_dir"
capture_dir=$(cd -- "$capture_dir" && pwd)

if [[ ! -x "$e5/build/capture" ]]; then
  bash "$e5/build_capture.sh"
fi
python3 "$root/extend_capture.py"
docker run --pull=never --rm --network none --cpus 2 --memory 1g --pids-limit 256 \
  -v "$prior/build/datastub:/src:ro" -v "${SUBSCRIPTION_GO_MODULES:-$HOME/go/pkg/mod}:/go/pkg/mod:ro" \
  -v "$prior/build/gocache:/root/.cache/go-build" -v "$root/build:/output" -w /src \
  -e GOPROXY=off -e GOSUMDB=off -e GOTOOLCHAIN=local -e CGO_ENABLED=0 \
  datastub036-go-toolchain:latest go build -o /output/capture_extended /output/capture_extended.go

for family in F01 F02 F03 F05 F09 F11 F12 F13 F16; do
  if [[ -f "$capture_dir/$family.json" ]]; then
    continue
  fi
  binary="$e5/build/capture"
  case "$family" in
    F11|F12|F16) binary="$root/build/capture_extended" ;;
  esac
  "$binary" -family "$family" -layout 1 -output "$capture_dir/$family.json"
done
