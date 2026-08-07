"""Extract the exact success condition: which input positions are checked and
what value each requires. Verifies it's a subcube (position-wise bit check).
"""
import json
import random
from analyze_check import make_runner

run, en_idx = make_runner("../puzzle.gds", "../example_inputs.vcd")
N = len(en_idx)
base = json.load(open("/tmp/solution_bits_0.json"))["seq"]
assert run(base)[0] == 1

# classify each position by single-bit flip
forced, free = [], []
for i in range(N):
    v = list(base); v[i] ^= 1
    (free if run(v)[0] == 1 else forced).append(i)
print(f"checked (forced) positions: {len(forced)} | ignored (free): {len(free)}")

# verify subcube: randomizing ALL free bits (keeping forced=base) stays accepting
random.seed(0)
ok_all = True
for _ in range(15):
    v = list(base)
    for i in free:
        v[i] = random.randint(0, 1)
    if run(v)[0] != 1:
        ok_all = False
        break
print("randomizing all ignored bits keeps success:", ok_all,
      "=> pure positional bit-check (subcube)" if ok_all else "=> NOT a simple subcube")

# the required pattern at checked positions (in enable-cycle order)
req = {en_idx[i]: base[i] for i in forced}
mask_order = [1 if i in set(forced) else 0 for i in range(N)]  # 1=checked
print("\nmask over the 242 input bits (1=checked, .=ignored):")
print("".join("1" if m else "." for m in mask_order))
print("\nrequired values at checked positions (in order):")
print("".join(str(base[i]) for i in forced))

# decode: the full required stream is only defined at checked positions;
# try ASCII on (a) checked-only bits, (b) full 242 with ignored=0, msb-first
def to_ascii(bits, label):
    pad = (-len(bits)) % 8
    bb = bits + [0]*pad
    bys = [int("".join(map(str, bb[i:i+8])), 2) for i in range(0, len(bb), 8)]
    txt = "".join(chr(c) if 32 <= c < 127 else "." for c in bys)
    print(f"  {label}: {txt!r}")

checked_bits = [base[i] for i in forced]
to_ascii(checked_bits, "checked-only msb-first")
full0 = list(base)
for i in free:
    full0[i] = 0
to_ascii(full0, "full(ignored=0) msb-first")

json.dump({"forced_pos": forced, "free_pos": free,
           "required": {str(en_idx[i]): base[i] for i in forced},
           "en_idx": en_idx, "base": base},
          open("/tmp/pattern.json", "w"))
print("\nwrote /tmp/pattern.json")
