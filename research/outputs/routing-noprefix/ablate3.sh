#!/usr/bin/env bash
# Three-tier partition sweep (ROUTING_EXPERIMENT_NOPREFIX.md): P1 = shortest F1 of families, P2 =
# up to F2, P3 = the rest; instance_0-1 serve P1 only, instance_2-3 P1 and P2, instance_4-7 all.
# commit0 + Oolong at λ = 0.223837. One job per (F1,F2) pair and seed; each prints one result line
# against JSQ at the same seed with the same classes.
#   ablate3.sh "0.2,0.5 0.3,0.6" "42"
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd)
cd "$here/../../.." && source .inference-sim-env/activate >/dev/null && cd "$here"
R=../../configs/routers RATE=0.223837
job() {
    local t=$1 s=$2 f1=${1%,*} f2=${1#*,} name
    name=tier-$(python3 -I -c "print(f'{round($f1*100)}-{round($f2*100)}')")
    local out=data-commit0-oolong-s$s-t$f1-$f2; local X="python3 -I experiment.py --datasets commit0,oolong --seeds $s --out $out"
    if ! $X run --router $name=$R/jsq-3tier.yaml --rate $RATE --tiers "$t" --tag-classes \
            > logs/$name-s$s.out 2> logs/$name-s$s.log; then
        echo "FAILED tiers $t seed $s: see logs/$name-s$s.log"; return
    fi
    $X run --router jsq=$R/jsq.yaml --rate $RATE --tiers "$t" > /dev/null 2> logs/jsq-$name-s$s.log \
        || { echo "FAILED jsq baseline tiers $t seed $s"; return; }
    python3 -I - "$out/runs/$name-r$RATE/summary.json" "$out/runs/jsq-r$RATE/summary.json" "$t" "$s" <<'EOF'
import json, sys
v, b = (json.load(open(p)) for p in sys.argv[1:3]); t, s = sys.argv[3:5]
st = lambda x: f"{x['median']:.3f}/{x['mean']:.3f}/{x['p99']:.3f}"
pc = lambda a, c: f"{100 * (a / c - 1):+.1f}%"
cls = " ".join(f"{c} {v['by_class'][c]['mean']:.3f} vs {b['by_class'][c]['mean']:.3f} ({pc(v['by_class'][c]['mean'], b['by_class'][c]['mean'])})"
               for c in ("P1", "P2", "P3"))
g = v["activity"][s]["group_mean"]
print(f"tiers {t} seed {s} | n {v['tiers']['P1']}/{v['tiers']['P2']}/{v['tiers']['P3']}"
      f" | all med/mean/p99 {st(v['pooled'])} vs JSQ {st(b['pooled'])} (mean {pc(v['pooled']['mean'], b['pooled']['mean'])})"
      f" | {cls} | active p1/p12/all {g['p1']:.1f}/{g['p12']:.1f}/{g['all']:.1f} | violations {v['violations']}", flush=True)
EOF
}
mkdir -p logs
for t in $1; do for s in $2; do job "$t" "$s" & done; done
wait
echo "ALL DONE"
