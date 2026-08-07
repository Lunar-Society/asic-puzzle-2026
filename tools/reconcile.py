"""Resolve the 121-vs-92 puzzle: measure the accepting set's true structure
using the FULL netlist as oracle (z3 cone model may be over-constrained).
"""
import json
import itertools
import random
from analyze_check import make_runner

run, en_idx = make_runner("../puzzle.gds", "../example_inputs.vcd")
N = len(en_idx)

sols = []
for s in range(12):
    try:
        sols.append(json.load(open(f"/tmp/solution_bits_{s}.json"))["seq"])
    except FileNotFoundError:
        break
print(f"loaded {len(sols)} solutions of {N} bits")
for i, s in enumerate(sols):
    ok, _ = run(s)
    if ok != 1:
        print(f"  WARNING solution {i} not accepting in full netlist!")


def xor(*vs):
    r = [0] * N
    for v in vs:
        r = [a ^ b for a, b in zip(r, v)]
    return r


# GF(2) rank of difference vectors -> affine dimension (lower bound from samples)
def gf2_rank(vectors):
    rows = [list(v) for v in vectors]
    rank = 0
    ncol = len(rows[0]) if rows else 0
    r = 0
    for c in range(ncol):
        piv = None
        for i in range(r, len(rows)):
            if rows[i][c]:
                piv = i
                break
        if piv is None:
            continue
        rows[r], rows[piv] = rows[piv], rows[r]
        for i in range(len(rows)):
            if i != r and rows[i][c]:
                rows[i] = [a ^ b for a, b in zip(rows[i], rows[r])]
        r += 1
    return r


diffs = [xor(sols[i], sols[0]) for i in range(1, len(sols))]
d_rank = gf2_rank(diffs)
print(f"\nrank of solution differences (>= affine dimension): {d_rank}")

# affine closure test: random odd XOR-combinations of solutions must accept
random.seed(0)
fails = 0
trials = 40
for _ in range(trials):
    k = random.choice([3, 5, 7])
    picks = [random.choice(sols) for _ in range(k)]
    v = xor(*picks)
    ok, _ = run(v)
    fails += (ok != 1)
print(f"affine-closure trials: {trials - fails}/{trials} accepted "
      f"({'AFFINE' if fails == 0 else 'NOT affine'})")

# true free/forced via single-bit flips on the full netlist (ground truth)
base = sols[0]
free = []
forced = []
for i in range(N):
    v = list(base)
    v[i] ^= 1
    ok, _ = run(v)
    (free if ok == 1 else forced).append(i)
print(f"\nsingle-bit-flip test on solution 0 (FULL netlist):")
print(f"  bits whose flip KEEPS success (free-ish): {len(free)}")
print(f"  bits whose flip BREAKS success (constrained): {len(forced)}")
