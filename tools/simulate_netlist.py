"""Gate-level simulator for warmup/01_netlist.v (sky130 standard cells).

Parses the synthesized Verilog netlist, models each cell's boolean function,
and simulates clock cycles. Used to verify -- without looking at the RTL
source -- that the circuit raises S when A + B == 496 (A, B shifted in
serially, MSB first, over 8 cycles with en=1).
"""
import os
import random
import sys

NETLIST = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                       "..", "warmup", "01_netlist.v")

# ---------------------------------------------------------------- parsing
text = open(NETLIST).read()

def tokenize(s):
    """Verilog tokens; escaped identifiers (\\foo ) end at whitespace."""
    toks = []
    i = 0
    while i < len(s):
        c = s[i]
        if c.isspace():
            i += 1
        elif c == "\\":
            j = i + 1
            while j < len(s) and not s[j].isspace():
                j += 1
            toks.append(s[i + 1 : j])  # store without backslash
            i = j
        elif c in "();.,":
            toks.append(c)
            i += 1
        else:
            j = i
            while j < len(s) and not s[j].isspace() and s[j] not in "();.,":
                j += 1
            toks.append(s[i:j])
            i = j
    return toks

toks = tokenize(text)

instances = []  # (celltype, instname, {pin: net})
k = 0
while k < len(toks):
    t = toks[k]
    if t.startswith("sky130_fd_sc_hd__"):
        cell = t
        inst = toks[k + 1]
        assert toks[k + 2] == "("
        pins = {}
        j = k + 3
        while toks[j] != ")":
            if toks[j] == ".":
                pin = toks[j + 1]
                assert toks[j + 2] == "("
                net = toks[j + 3]
                assert toks[j + 4] == ")"
                pins[pin] = net
                j += 5
            else:  # comma
                j += 1
        instances.append((cell, inst, pins))
        k = j
    k += 1

# ------------------------------------------------------------ cell models
def base(cell):
    return cell.replace("sky130_fd_sc_hd__", "").rsplit("_", 1)[0]

COMB = {
    "nor2":   (["A", "B"], "Y", lambda a, b: not (a or b)),
    "nand2":  (["A", "B"], "Y", lambda a, b: not (a and b)),
    "and2":   (["A", "B"], "X", lambda a, b: a and b),
    "or2":    (["A", "B"], "X", lambda a, b: a or b),
    "xor2":   (["A", "B"], "X", lambda a, b: a != b),
    "xnor2":  (["A", "B"], "Y", lambda a, b: a == b),
    "and3":   (["A", "B", "C"], "X", lambda a, b, c: a and b and c),
    "a21o":   (["A1", "A2", "B1"], "X", lambda a1, a2, b1: (a1 and a2) or b1),
    "a31o":   (["A1", "A2", "A3", "B1"], "X",
               lambda a1, a2, a3, b1: (a1 and a2 and a3) or b1),
    "a21bo":  (["A1", "A2", "B1_N"], "X",
               lambda a1, a2, b1n: (a1 and a2) or (not b1n)),
    "a21boi": (["A1", "A2", "B1_N"], "Y",
               lambda a1, a2, b1n: not ((a1 and a2) or (not b1n))),
    "o21bai": (["A1", "A2", "B1_N"], "Y",
               lambda a1, a2, b1n: not ((a1 or a2) and (not b1n))),
    "and4bb": (["A_N", "B_N", "C", "D"], "X",
               lambda an, bn, c, d: (not an) and (not bn) and c and d),
    "mux2":   (["A0", "A1", "S"], "X", lambda a0, a1, s: a1 if s else a0),
    "clkbuf": (["A"], "X", lambda a: a),
}

gates = []  # (inputs nets, output net, fn)
flops = []  # (D net, RESET_B net, Q net)
for cell, inst, pins in instances:
    b = base(cell)
    if b in ("decap", "tapvpwrvgnd"):
        continue
    if b == "dfrtp":
        flops.append((pins["D"], pins["RESET_B"], pins["Q"]))
    elif b in COMB:
        ins, out, fn = COMB[b]
        gates.append(([pins[p] for p in ins], pins[out], fn))
    else:
        sys.exit(f"unmodelled cell {cell}")

print(f"parsed {len(instances)} instances: {len(gates)} gates, {len(flops)} flops")

# ------------------------------------------------------------- simulation
class Sim:
    def __init__(self):
        self.v = {}          # net -> bool
        for _, _, q in flops:
            self.v[q] = False

    def settle(self, inputs):
        self.v.update(inputs)
        for _ in range(100):
            changed = False
            for ins, out, fn in gates:
                val = fn(*(self.v.get(n, False) for n in ins))
                if self.v.get(out) is not val:
                    self.v[out] = val
                    changed = True
            if not changed:
                return
        sys.exit("combinational loop?")

    def posedge(self, inputs):
        """Settle, then update flops as on a rising clock edge."""
        self.settle(inputs)
        nxt = {}
        for d, rb, q in flops:
            nxt[q] = self.v.get(d, False) if self.v.get(rb, False) else False
        self.v.update(nxt)

def run(a, b):
    """Reset, shift in a and b MSB-first over 8 cycles, return S."""
    sim = Sim()
    sim.settle({"rst_n": False, "en": False, "A": False, "B": False})
    for _, rb, q in flops:
        if not sim.v.get(rb, False):
            sim.v[q] = False
    for i in range(7, -1, -1):
        sim.posedge({"rst_n": True, "en": True,
                     "A": bool((a >> i) & 1), "B": bool((b >> i) & 1)})
    sim.settle({"en": False})
    return sim.v["S"]

# --------------------------------------------------------------- checks
tests = [(250, 246), (255, 241), (0, 0), (100, 100), (248, 248), (255, 255),
         (0, 255), (1, 240)]
tests += [(random.randrange(256), random.randrange(256)) for _ in range(500)]

fails = 0
for a, b in tests:
    got, want = run(a, b), (a + b == 496)
    if got is not want:
        fails += 1
        print(f"MISMATCH a={a} b={b}: S={got}, expected {want}")

for a, b in [(250, 246), (255, 241), (248, 248), (100, 100), (0, 0)]:
    print(f"A={a:3d}  B={b:3d}  sum={a+b:3d}  ->  S={int(run(a,b))}")

print("PASS: netlist behaves as S = (A + B == 496)" if fails == 0
      else f"FAIL: {fails} mismatches")
