#!/usr/bin/env bash
# Reproduce ROUTING_EXPERIMENT_PREFIX.md end to end: size-weighted routing with prefix caching on.
#
#   reproduce_prefix.sh [--root DIR] [--rate R]
#   reproduce_prefix.sh --check [--root DIR]
#
#   --root DIR  where runs and results go (default research/outputs/routing-prefix, gitignored).
#               Use a fresh DIR to reproduce from scratch; rerunning in the same DIR resumes, since
#               finished runs are kept and reused.
#   --rate R    skip the calibration and use this arrival rate (families/s); the checkpoint used
#               0.21797.
#   --check     a quick check instead (about 15 minutes): rerun the baseline and the best router
#               (1/T^2, pw 2) on seed 43 at 0.21797 and require their result lines to match the
#               committed ones in research/outputs/routing-prefix/results/results.txt exactly.
#
# Steps, each logged to DIR/reproduce.log:
#   1. the family files (lengthened traces of research/outputs/optrouting/data-prefix/traces);
#   2. in parallel: calibration (pc-prefix1-active1 to mean slowdown 2.0, seeds 42-46) and
#      isolated.py --prefix (per-request isolated times for the size weights);
#   3. the per-request size files for seeds 42-46;
#   4. round 1 (psweep group P1, seed 43), then rounds 2 and 3 (P2, P3, seed 43), then the
#      five-seed confirmation (C, seeds 42 and 44-46);
#   5. the pooled table, DIR/pooled.txt.
# Per-run lines land in DIR/results.txt; compare them with research/outputs/routing-prefix/results/.
# Needs: go on PATH (source .inference-sim-env/activate), zstd, and the patched router fork
# (created here with setup_router_fork.sh if missing). About 2 hours on a 224-core machine, with up
# to 28 runs at once; the runs keep about 30 GB in DIR/work.
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd)
repo=$(cd "$here/../../.." && pwd)
root=$here/../routing-prefix rate= check=
while [[ $# -gt 0 ]]; do
  case $1 in
    --root) root=$2; shift 2 ;;
    --rate) rate=$2; shift 2 ;;
    --check) check=1; rate=0.21797; shift ;;
    *) sed -n '2,30p' "$0" >&2; exit 2 ;;
  esac
done
mkdir -p "$root"; root=$(cd "$root" && pwd)
export ROUTING_PREFIX_ROOT=$root
log() { echo "$(date '+%F %T') $*" | tee -a "$root/reproduce.log"; }

deps=$repo/research/outputs/deps
if [[ -z "${BLIS_CATALOG:-}" || -z "${BLIS_REGISTRY:-}" ]]; then
  mkdir -p "$deps"
  [[ -d $deps/blis-catalog ]] || git -c advice.detachedHead=false clone -q --branch 0.3.0 --depth 1 \
    https://github.com/inference-sim/blis-catalog.git "$deps/blis-catalog"
  [[ -d $deps/blis-registry ]] || git -c advice.detachedHead=false clone -q --branch v0.2.0 --depth 1 \
    https://github.com/inference-sim/blis-registry.git "$deps/blis-registry"
  export BLIS_CATALOG=$deps/blis-catalog BLIS_REGISTRY=$deps/blis-registry
fi
[[ -d $deps/llm-d-router-v1.0.0-blis.1-research ]] || "$here/setup_router_fork.sh"
(cd "$repo" && go build ./...)

cd "$here"
xp=(python3 -I experiment.py --prefix --datasets commit0,oolong --work "$root/work")
if [[ -n $check ]]; then
  log "check: pc11 and size-mar-a2-w1-pw2, seed 43, rate $rate"
  python3 -I psweep.py prepare 43 | tee -a "$root/reproduce.log"
  python3 -I psweep.py --rate "$rate" --seeds 43 V >> "$root/reproduce.log" 2>&1
  ref=$here/../routing-prefix/results/results.txt bad=0
  for n in pc11 size-mar-a2-w1-pw2; do
    got=$(grep "^$n seed 43 |" "$root/results.txt" | tail -1 | sed 's/ | kv .*//')  # the checkpoint lines predate the KV field
    if grep -qxF "$got" "$ref"; then log "match: $got"; else log "MISMATCH: $got"; bad=1; fi
  done
  [[ $bad == 0 ]] && log "CHECK PASSED" || { log "CHECK FAILED (reference: $ref)"; exit 1; }
  exit 0
fi
log "1. family files"
python3 -I psweep.py prepare 42 43 44 45 46 | tee -a "$root/reproduce.log"

log "2. isolated.py --prefix${rate:+ (calibration skipped: rate $rate)}"
python3 -I isolated.py --prefix --work "$root/work" > "$root/isolated.out" 2> "$root/isolated.log" & iso=$!
if [[ -z $rate ]]; then
  log "2. calibration (log: $root/calibrate.log)"
  "${xp[@]}" --out "$root/data" calibrate --targets 2.0 --lo 0.14 --hi 0.36 --grid 5 \
    > "$root/calibrate.out" 2> "$root/calibrate.log"
  grep -E "mean slowdown|target" "$root/calibrate.log" | tee -a "$root/reproduce.log"
  rate=$(python3 -I - "$root/data/calibration.json" <<'EOF'
import json, sys
path = sys.argv[1]; sys.path.insert(0, "."); sys.argv = ["x"]
import experiment as e
print(e.rate_tag(json.load(open(path))["targets"]["2.0"]["rate_per_s"]))
EOF
)
fi
wait $iso
tail -2 "$root/isolated.out" | tee -a "$root/reproduce.log"
log "rate $rate families/s"

log "3. per-request size files"
python3 -I psweep.py prepare 42 43 44 45 46 | tee -a "$root/reproduce.log"

log "4. round 1 (seed 43)"
python3 -I psweep.py --rate "$rate" --seeds 43 P1 >> "$root/reproduce.log" 2>&1
log "4. rounds 2 and 3 (seed 43)"
python3 -I psweep.py --rate "$rate" --seeds 43 P2 P3 >> "$root/reproduce.log" 2>&1
log "4. five-seed confirmation (seeds 42, 44-46)"
python3 -I psweep.py --rate "$rate" --seeds 42 44 45 46 C >> "$root/reproduce.log" 2>&1

python3 -I psweep.py --rate "$rate" pool > "$root/pooled.txt"
cat "$root/pooled.txt" | tee -a "$root/reproduce.log"
if grep -q FAILED "$root/results.txt"; then log "DONE WITH FAILURES (grep FAILED $root/results.txt)"; exit 1; fi
log "DONE: $root/results.txt, $root/pooled.txt"
