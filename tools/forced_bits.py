"""Determine which of the 242 input bits are actually forced by success==1
(vs. don't-cares), via per-bit z3 queries, and decode the forced pattern."""
import sys
import time
import z3
from solve_puzzle import build_problem, ONE, ZERO

t0 = time.time()
i_vars, succ_hist = build_problem("../puzzle.gds", "../example_inputs.vcd", t0)
solver = z3.Solver()
solver.add(succ_hist[-1][1] == ONE)
assert solver.check() == z3.sat

forced = {}   # posedge_index -> 0/1/None
for (j, v) in i_vars:
    can0 = solver.check(v == ZERO) == z3.sat
    can1 = solver.check(v == ONE) == z3.sat
    if can0 and not can1:
        forced[j] = 0
    elif can1 and not can0:
        forced[j] = 1
    else:
        forced[j] = None
print(f"per-bit analysis done t={time.time()-t0:.1f}s")

order = [j for j, _ in i_vars]
n_forced = sum(1 for j in order if forced[j] is not None)
print(f"forced bits: {n_forced} / {len(order)}")
patt = "".join("01"[forced[j]] if forced[j] is not None else "." for j in order)
print("pattern (.=free):")
print(patt)

# decode forced bits as ASCII, msb-first, in 8-bit groups aligned to the END
forced_seq = [forced[j] for j in order]
# take the contiguous forced suffix
suffix = []
for b in reversed(forced_seq):
    if b is None:
        break
    suffix.append(b)
suffix.reverse()
print(f"\ncontiguous forced suffix length: {len(suffix)} bits")
def decode(bits, label):
    # pad on the left to a multiple of 8
    pad = (-len(bits)) % 8
    bb = [0]*pad + bits
    byts = [int("".join(str(x) for x in bb[i:i+8]), 2) for i in range(0, len(bb), 8)]
    txt = "".join(chr(c) if 32 <= c < 127 else "." for c in byts)
    print(f"  {label}: bytes={byts}")
    print(f"  {label}: ascii={txt!r}")
decode(suffix, "suffix msb-first")
decode(list(reversed(suffix)), "suffix bit-reversed")
