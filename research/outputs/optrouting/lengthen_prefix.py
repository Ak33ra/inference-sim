#!/usr/bin/env python3
"""Lengthen the shared prefixes in weka-dag families, for the prefix-caching router sweep.

Reads WORK/families.jsonl and WORK/buckets.json (as written by optimal_isolated.build_families) and
writes modified copies to OUT/. Family ids, request ids, timings and output lengths are unchanged;
only `in` and `hash_ids` change. Two transformations, both optional:

  --inherit   every request of a child session starts with the root's context at the spawn: the
              spawn request's hashed prompt blocks. The child's own blocks follow, minus any leading
              blocks it already shares with the spawn request (commit0 children repeat the root's
              first block). `in` grows by the same number of tokens (64 per added block), so the
              child's unhashed tail is unchanged.
  --system N  every request in the family (root and children) starts with N extra tokens of a
              shared system prompt (N a multiple of 64), given fresh block ids.

Output tokens are not added to the inherited context: the child sees the spawn request's prompt.

A family with any request whose prompt plus output exceeds --max-model-len (default 131072, the
serving templates' max_model_len) is dropped, since BLIS fails such a request. With --inherit and
--system 16384 this drops three Oolong families (trec_coarse-L4096k-q22000227 s0 and s2, and
trec_coarse-L512k-q19000255 s1) and no commit0 family.

Used as a module by prefix_isolated.py; as a script:
Usage: lengthen_prefix.py SRC_WORK OUT_DIR [--inherit] [--system TOKENS] [--max-model-len N]
"""
import argparse, json, pathlib, statistics

BLOCK = 64


def lcp(a, b):
    n = 0
    while n < len(a) and n < len(b) and a[n] == b[n]:
        n += 1
    return n


def transform(fam, inherit, system_blocks):
    ids = [h for e in fam["requests"] for r in (e["requests"] if e["type"] == "subagent" else [e])
           for h in r.get("hash_ids", [])]
    sys_ids = list(range(max(ids, default=-1) + 1, max(ids, default=-1) + 1 + system_blocks))
    root = {e["req_id"]: e for e in fam["requests"] if e["type"] != "subagent"}
    stats = {"inherited_tokens": []}

    def grow(r, prefix, drop):
        h = r.get("hash_ids", [])
        r["hash_ids"] = sys_ids + prefix + h[drop:]
        r["in"] += BLOCK * (len(sys_ids) + len(prefix) - drop)
        assert len(r["hash_ids"]) <= r["in"] // BLOCK

    for e in fam["requests"]:
        if e["type"] != "subagent":
            continue
        spawn = {p for r in e["requests"] for p in r["parent_ids"] if p in root}
        assert len(spawn) == 1, (fam["id"], e["agent_id"], spawn)
        ctx = list(root[spawn.pop()].get("hash_ids", [])) if inherit else []
        # drop the blocks a request already shares with the spawn prompt. This is per request: a few
        # commit0 children compact their context mid-session and restart with fresh blocks; they keep
        # the inherited context as the head of every request.
        for r in e["requests"]:
            grow(r, ctx, lcp(ctx, r.get("hash_ids", [])))
        stats["inherited_tokens"].append(BLOCK * (len(ctx) - lcp(ctx, e["requests"][0].get("hash_ids", []))))
    for r in root.values():
        grow(r, [], 0)
    return stats


def requests(fam):
    return [r for e in fam["requests"] for r in (e["requests"] if e["type"] == "subagent" else [e])]


def overlong(fam, max_model_len):
    """True if any request's prompt plus output exceeds max_model_len."""
    return any(r["in"] + r["out"] > max_model_len for r in requests(fam))


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("src", type=pathlib.Path)
    ap.add_argument("out", type=pathlib.Path)
    ap.add_argument("--inherit", action="store_true")
    ap.add_argument("--system", type=int, default=0, metavar="TOKENS")
    ap.add_argument("--max-model-len", type=int, default=131072)
    a = ap.parse_args()
    assert a.system % BLOCK == 0, "--system must be a multiple of 64"
    a.out.mkdir(parents=True, exist_ok=True)
    lines, dropped = [], []
    for line in open(a.src / "families.jsonl"):
        if not line.strip():
            continue
        fam = json.loads(line)
        before = sum(r["in"] for r in requests(fam))
        s = transform(fam, a.inherit, a.system // BLOCK)
        after = sum(r["in"] for r in requests(fam))
        if overlong(fam, a.max_model_len):
            dropped.append(fam["id"]); print(f"{fam['id']:55} DROPPED: a request exceeds {a.max_model_len} tokens")
            continue
        inh = s["inherited_tokens"]
        print(f"{fam['id']:55} children {len(inh):3}  inherited tokens median {statistics.median(inh) if inh else 0:7.0f}"
              f" max {max(inh, default=0):6}  prompt tokens {before / 1e6:6.2f}M -> {after / 1e6:6.2f}M")
        lines.append(json.dumps(fam, separators=(",", ":")))
    (a.out / "families.jsonl").write_text("\n".join(lines) + "\n")
    buckets = json.loads((a.src / "buckets.json").read_text())
    (a.out / "buckets.json").write_text(json.dumps({k: v for k, v in buckets.items() if k not in dropped}, indent=1))


if __name__ == "__main__":
    main()
