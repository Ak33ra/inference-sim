#!/usr/bin/env bash
# Recreate research/outputs/deps/llm-d-router-v1.0.0-blis.1-research, the patched llm-d router fork
# that go.mod's replace points at (gitignored): the inference-sim/llm-d-router v1.0.0-blis.1 module
# from the Go module cache plus llm-d-router-research.patch (the softreserve research plugins, their
# registration in cmd/epp/runner, and their entries in pkg/embed's audited list).
# Usage: setup_router_fork.sh [--force]   (needs go on PATH: source .inference-sim-env/activate)
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd)
dest=$(cd "$here/.." && pwd)/deps/llm-d-router-v1.0.0-blis.1-research
if [[ -d $dest && ${1:-} != --force ]]; then
  echo "$dest exists; --force recreates it" >&2; exit 0
fi
tmp=$(mktemp -d); trap 'rm -rf "$tmp"' EXIT
src=$(cd "$tmp" && GOFLAGS= GO111MODULE=on go mod download -json github.com/inference-sim/llm-d-router@v1.0.0-blis.1 |
      python3 -I -c 'import json, sys; print(json.load(sys.stdin)["Dir"])')
rm -rf "$dest"; mkdir -p "$(dirname "$dest")"
cp -r "$src" "$dest"; chmod -R u+w "$dest"
(cd "$dest" && patch -s -p1 < "$here/llm-d-router-research.patch")
(cd "$dest" && go test ./pkg/epp/framework/plugins/scheduling/research/... >/dev/null)
echo "patched router fork in $dest (softreserve tests pass)"
