#!/usr/bin/env bash
# Reproduce the headline of ROUTING_EXPERIMENT_PREFIX.md: critical-path weights + least laxity,
# -14.0% mean and -29.1% p99 family slowdown against pc-prefix1-active1 (seeds 42-46 pooled,
# prefix caching on, lambda = 0.21797 families/s).
#
#   reproduce_family.sh [--root DIR] [--calibrate]
#   reproduce_family.sh --check [--root DIR]
#   reproduce_family.sh --factorial [--root DIR]
#
#   --root DIR    where runs and results go (default research/outputs/routing-prefix-repro,
#                 gitignored). Rerunning in the same DIR resumes: finished runs are kept.
#   --calibrate   recalibrate the rate (pc-prefix1-active1 to mean slowdown 2.0; about an hour)
#                 instead of using the committed 0.21797.
#   --check       a quick check instead (about 25 minutes): only the baseline and the best router
#                 on seed 43.
#   --factorial   run the four size × critical-path cells and the published baseline at the
#                 published rate, three simulations at a time. Verify the per-seed and pooled CSVs.
#                 The default output directory is research/outputs/routing-prefix-factorial-repro.
#
# Steps, each logged to DIR/reproduce.log:
#   1. the family files (the committed lengthened traces, research/outputs/optrouting/data-prefix);
#   2. isolated.py --prefix: each request's isolated start and duration (DIR/work/request_times.json),
#      from which the critical-path slack and remaining time are derived (and, with --calibrate,
#      the calibration in parallel);
#   3. the tagged family files: crit-2-3 (size T on the critical path, 3T off it) and
#      crit-2-3+fam (the same plus the family fields the least-laxity option reads);
#   4. psweep.py group BEST on seeds 42-46 (V2 on seed 43 with --check): pc-prefix1-active1,
#      1/T^2 at pw 2, crit-2-3 at pw 2, and crit-2-3 + least laxity to slowdown 3;
#   5. DIR/pooled.txt, and a comparison of every result line with the committed ones in
#      research/outputs/routing-prefix{-fam,-kv,}/results/results.txt. BLIS is deterministic, so
#      each line must match exactly (without the KV field where the committed line predates it);
#      the script exits 1 otherwise.
# Needs: go on PATH (source .inference-sim-env/activate) and zstd. It clones blis-catalog and
# blis-registry and builds the patched router fork (setup_router_fork.sh) when they are missing.
# About 50 minutes on a 224-core machine with 20 runs at once; the runs keep about 6 GB in DIR/work.
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd)
repo=$(cd "$here/../../.." && pwd)
root= rate=0.21797 calibrate= check= factorial=
while [[ $# -gt 0 ]]; do
  case $1 in
    --root) root=$2; shift 2 ;;
    --calibrate) calibrate=1; shift ;;
    --check) check=1; shift ;;
    --factorial) factorial=1; shift ;;
    *) sed -n '2,33p' "$0" >&2; exit 2 ;;
  esac
done
[[ -n $check && -n $calibrate ]] && { echo "--check uses the committed rate; drop --calibrate" >&2; exit 2; }
if [[ -n $factorial && ( -n $check || -n $calibrate ) ]]; then
  echo "--factorial uses the five published seeds and fixed rate" >&2; exit 2
fi
root=${root:-$here/../routing-prefix${factorial:+-factorial}-repro}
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
seeds=(42 43 44 45 46) group=BEST workers=()
if [[ -n $check ]]; then seeds=(43) group=V2; fi
if [[ -n $factorial ]]; then group=FACTORIAL workers=(--jobs 3); fi
log "1. family files"
python3 -I psweep.py prepare "${seeds[@]}" ${factorial:+FACTORIAL} | tee -a "$root/reproduce.log"

log "2. isolated.py --prefix${calibrate:+ and calibration}"
python3 -I isolated.py --prefix --work "$root/work" > "$root/isolated.out" 2> "$root/isolated.log" & iso=$!
if [[ -n $calibrate ]]; then
  python3 -I experiment.py --prefix --datasets commit0,oolong --work "$root/work" --out "$root/data" \
    calibrate --targets 2.0 --lo 0.14 --hi 0.36 --grid 5 > "$root/calibrate.out" 2> "$root/calibrate.log"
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

log "3. tagged family files"
python3 -I psweep.py prepare "${seeds[@]}" "$group" | tee -a "$root/reproduce.log"

log "4. psweep group $group, seeds ${seeds[*]}"
python3 -I psweep.py --rate "$rate" "${workers[@]}" --seeds "${seeds[@]}" "$group" >> "$root/reproduce.log" 2>&1
if [[ -z $check ]]; then
  python3 -I psweep.py --rate "$rate" pool > "$root/pooled.txt"
  tee -a "$root/reproduce.log" < "$root/pooled.txt"
fi

log "5. comparison with the committed result lines"
if [[ $rate != 0.21797 ]]; then
  log "recalibrated rate $rate: no committed lines to compare with"; exit 0
fi
refs=("$here"/../routing-prefix{-fam,-kv,}/results/results.txt)
bad=0
while IFS= read -r got; do
  if [[ -n $factorial && $got == crit-only-mar-a2-w1-pw2\ seed\ * ]]; then continue; fi
  if grep -qxF -- "$got" "${refs[@]}"; then
    log "match: ${got%% | med*}"
  elif grep -qxF -- "${got% | kv *}" "${refs[@]}"; then
    log "match (the committed line predates the KV field): ${got%% | med*}"
  else
    log "MISMATCH: $got"; bad=1
  fi
done < <(grep -E " seed 4[2-6] \|" "$root/results.txt")
grep -q FAILED "$root/results.txt" && { log "FAILED runs: grep FAILED $root/results.txt"; bad=1; }
if [[ -n $factorial ]]; then
  log "checking the four factorial cells and the published baseline"
  python3 -I factorial_report.py --out "$root/results" | tee -a "$root/reproduce.log"
  for table in pooled per-seed pooled-latency; do
    diff -u "$here/../routing-prefix-factorial/results/$table.csv" "$root/results/$table.csv" || bad=1
  done
fi
if [[ $bad == 0 ]]; then log "DONE: every result line matches the committed ones"; else log "DONE WITH DIFFERENCES"; exit 1; fi
