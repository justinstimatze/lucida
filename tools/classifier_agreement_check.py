"""Classifier model-agreement check on historical lucida snippets.

Runs two models over a stratified sample of recorded trigger_snippets
(both on the CURRENT prompt) and reports cell_type/discourse agreement,
confidence distributions, and gate-band crossings (<0.6 suppress /
0.6-0.8 draft). Re-run before any classifier-model swap. Cost ~$0.50 /
~2 min at n=72.

    python tools/classifier_agreement_check.py [REF_MODEL] [CANDIDATE_MODEL]

Agreement measures change, not correctness: Sonnet 5.5 agreed with 4.6 on
32-38% of cell types yet followed the prompt's rules far more closely
(see the classifier.py DEFAULT_MODEL comment). Read the disagreements
against the rules before deciding.
"""

import json
import random
import sys
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

sys.path.insert(0, str(__import__("pathlib").Path(__file__).parent.parent))
import classifier

N_PER_TYPE = 6
SEED = 1138

cells = json.loads((Path(__file__).parent.parent / "cells.json").read_text())["cells"]
by_type = defaultdict(list)
for c in cells:
    snip = c.get("trigger_snippet") or ""
    if len(snip) > 80 and c.get("cell_type"):
        by_type[c["cell_type"]].append(c)

rng = random.Random(SEED)
sample = []
for _t, group in sorted(by_type.items()):
    sample.extend(rng.sample(group, min(N_PER_TYPE, len(group))))
print(f"sample: {len(sample)} cells across {len(by_type)} recorded types", flush=True)


def run(args):
    cell, model = args
    try:
        r = classifier.classify(cell["trigger_snippet"], "", model)
        return (cell["id"], model, r.cell_type, r.discourse_move, r.confidence, None)
    except Exception as e:
        return (cell["id"], model, None, None, None, str(e)[:80])


REF = sys.argv[1] if len(sys.argv) > 1 else "claude-sonnet-4-6"
CAND = sys.argv[2] if len(sys.argv) > 2 else classifier.DEFAULT_MODEL
jobs = [(c, m) for c in sample for m in (REF, CAND)]
with ThreadPoolExecutor(max_workers=8) as ex:
    results = list(ex.map(run, jobs))

rows = defaultdict(dict)
for cid, model, ctype, move, conf, err in results:
    fam = "cand" if model == CAND else "ref"
    rows[cid][fam] = (ctype, move, conf, err)

ok = {
    cid: r
    for cid, r in rows.items()
    if r.get("ref", (None,) * 4)[0] and r.get("cand", (None,) * 4)[0]
}
errs = [(cid, r) for cid, r in rows.items() if cid not in ok]
print(f"paired results: {len(ok)}  errors: {len(errs)}", flush=True)
for cid, r in errs[:5]:
    print("  err:", cid, r)

type_agree = sum(1 for r in ok.values() if r["ref"][0] == r["cand"][0])
move_agree = sum(1 for r in ok.values() if r["ref"][1] == r["cand"][1])
n = len(ok)
print(f"\ncell_type agreement: {type_agree}/{n} = {type_agree / n:.0%}")
print(f"discourse agreement: {move_agree}/{n} = {move_agree / n:.0%}")


def band(c):
    return "suppress(<0.6)" if c < 0.6 else "draft(0.6-0.8)" if c <= 0.8 else "normal(>0.8)"


sc = [r["ref"][2] for r in ok.values()]
hc = [r["cand"][2] for r in ok.values()]
print("\nconfidence  mean      p25/p50/p75")


def _quantile(xs: list[float], p: float) -> float:
    xs = sorted(xs)
    return xs[int(p * (len(xs) - 1))]


for name, xs in (("ref", sc), ("cand", hc)):
    q25, q50, q75 = (_quantile(xs, p) for p in (0.25, 0.5, 0.75))
    print(f"  {name:<8} {sum(xs) / len(xs):.3f}   {q25:.2f}/{q50:.2f}/{q75:.2f}")

print(f"\ngate bands     ref={REF}  cand={CAND}")
sb, hb = Counter(band(c) for c in sc), Counter(band(c) for c in hc)
for b in ("suppress(<0.6)", "draft(0.6-0.8)", "normal(>0.8)"):
    print(f"  {b:<15} {sb[b]:>5}  {hb[b]:>5}")

crossings = [(cid, r) for cid, r in ok.items() if band(r["ref"][2]) != band(r["cand"][2])]
print(f"\ngate-band crossings: {len(crossings)}/{n}")
for cid, r in crossings:
    s, h = r["ref"], r["cand"]
    print(f"  {cid}: ref {s[0]}@{s[2]:.2f} -> cand {h[0]}@{h[2]:.2f}")

print("\ndisagreements (cell_type):")
for cid, r in ok.items():
    if r["ref"][0] != r["cand"][0]:
        print(
            f"  {cid}: ref={r['ref'][0]}@{r['ref'][2]:.2f}  cand={r['cand'][0]}@{r['cand'][2]:.2f}"
        )
