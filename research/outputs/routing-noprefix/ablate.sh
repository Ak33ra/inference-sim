#!/usr/bin/env bash
# Split ablation for "reserved servers for short families" (ROUTING_EXPERIMENT_NOPREFIX.md):
# reserve K servers (K = $RESERVE, default 2), S = shortest FRAC of families, on commit0 + Oolong
# at λ = 0.223837. K = 2 keeps the original output names; other K get a -k<K> suffix.
# One job per (FRAC, SEED); each prints one result line, against JSQ at the same seed and split.
#   ablate.sh "0.4 0.6" "42 43 44 45 46"
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd)
cd "$here/../../.." && source .inference-sim-env/activate >/dev/null && cd "$here"
R=../../configs/routers RATE=0.223837 K=${RESERVE:-2}
sfx=$([[ $K == 2 ]] || echo "-k$K")
job() {
    local f=$1 s=$2 pct; pct=$(python3 -I -c "print(round($f*100))")
    local out=data-commit0-oolong-s$s-f$f$sfx; local X="python3 -I experiment.py --datasets commit0,oolong --seeds $s --out $out"
    local name=reserve$K-s$pct
    if ! $X run --router $name=$R/jsq-reserved.yaml --rate $RATE --short-frac "$f" --tag-classes --reserve $K \
            > logs/$name-s$s.out 2> logs/$name-s$s.log; then
        echo "FAILED reserve $K split $f seed $s: see logs/$name-s$s.log"; return
    fi
    $X run --router jsq=$R/jsq.yaml --rate $RATE --short-frac "$f" > /dev/null 2> logs/jsq-s$pct-s$s$sfx.log \
        || { echo "FAILED jsq baseline reserve $K split $f seed $s"; return; }
    python3 -I - "$out/runs/$name-r$RATE/summary.json" "$out/runs/jsq-r$RATE/summary.json" "$f" "$s" "$K" <<'EOF'
import json, sys
v, b = (json.load(open(p)) for p in sys.argv[1:3]); f, s, k = sys.argv[3:6]
st = lambda x: f"{x['median']:.3f}/{x['mean']:.3f}/{x['p99']:.3f}"
pc = lambda a, c: f"{100 * (a / c - 1):+.1f}%"
a, ab = v["activity"][s], b["activity"][s]
print(f"reserve {k} split {f} seed {s} | all med/mean/p99 {st(v['pooled'])} vs JSQ {st(b['pooled'])} (mean {pc(v['pooled']['mean'], b['pooled']['mean'])})"
      f" | S mean {v['by_class']['S']['mean']:.3f} vs {b['by_class']['S']['mean']:.3f} ({pc(v['by_class']['S']['mean'], b['by_class']['S']['mean'])})"
      f" | L mean {v['by_class']['L']['mean']:.3f} vs {b['by_class']['L']['mean']:.3f} ({pc(v['by_class']['L']['mean'], b['by_class']['L']['mean'])})"
      f" | active reserved/unreserved {a['reserved_mean']:.1f}/{a['unreserved_mean']:.1f} (JSQ all {sum(ab['mean_active'].values())/8:.1f})"
      f" peak {max(a['peak_active'].values())} | L on reserved {v['L_requests_on_reserved']}", flush=True)
EOF
}
mkdir -p logs
for f in $1; do for s in $2; do job "$f" "$s" & done; done
wait
echo "ALL DONE"
