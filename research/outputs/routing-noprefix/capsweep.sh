#!/bin/bash
# JSQ at the calibrated rate under per-replica concurrency caps.
cd "$(dirname "$0")"
for n in 64 32 16 8 4; do
  python3 -I experiment.py --max-num-seqs $n run --router jsq=../../configs/routers/jsq.yaml --rate 0.223837 > capsweep-$n.out 2> capsweep-$n.log &
done
wait
for n in 64 32 16 8 4; do echo "seqs $n: $(cat capsweep-$n.out) $(grep -c 'done' capsweep-$n.log) runs; $(grep -i -m1 'error\|Traceback' capsweep-$n.log)"; done
