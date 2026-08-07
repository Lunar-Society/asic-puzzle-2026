#!/usr/bin/env python3
"""Bounded model checking on an extracted netlist: unroll the circuit N
cycles, constrain a target output to 1 at the final cycle, and let a SAT
solver find an input sequence that gets there.

Usage:
    python3 sat_solve.py extracted.json --target S --cycles 8 \
        [--tie rst_n=1] [--tie en=1]

Prints the per-cycle values of all free chip inputs in the solution.
"""

import argparse
import itertools
import json
import sys
from collections import defaultdict

from pysat.solvers import Cadical195

# cell type -> (output pin, function over dict of input pin values)
GATES = {
    "sky130_fd_sc_hd__clkbuf_16": ("X", lambda p: p["A"]),
    "sky130_fd_sc_hd__mux2_1": ("X", lambda p: p["A1"] if p["S"] else p["A0"]),
    "sky130_fd_sc_hd__and2_2": ("X", lambda p: p["A"] & p["B"]),
    "sky130_fd_sc_hd__and3_2": ("X", lambda p: p["A"] & p["B"] & p["C"]),
    "sky130_fd_sc_hd__and4bb_2":
        ("X", lambda p: (~p["A_N"] & ~p["B_N"] & p["C"] & p["D"]) & 1),
    "sky130_fd_sc_hd__or2_2": ("X", lambda p: p["A"] | p["B"]),
    "sky130_fd_sc_hd__nand2_2": ("Y", lambda p: ~(p["A"] & p["B"]) & 1),
    "sky130_fd_sc_hd__nor2_2": ("Y", lambda p: ~(p["A"] | p["B"]) & 1),
    "sky130_fd_sc_hd__xor2_2": ("X", lambda p: p["A"] ^ p["B"]),
    "sky130_fd_sc_hd__xnor2_2": ("Y", lambda p: ~(p["A"] ^ p["B"]) & 1),
    "sky130_fd_sc_hd__a21o_2": ("X", lambda p: (p["A1"] & p["A2"]) | p["B1"]),
    "sky130_fd_sc_hd__a21bo_2":
        ("X", lambda p: ((p["A1"] & p["A2"]) | ~p["B1_N"]) & 1),
    "sky130_fd_sc_hd__a21boi_2":
        ("Y", lambda p: ~((p["A1"] & p["A2"]) | ~p["B1_N"]) & 1),
    "sky130_fd_sc_hd__a31o_2":
        ("X", lambda p: (p["A1"] & p["A2"] & p["A3"]) | p["B1"]),
    "sky130_fd_sc_hd__o21bai_2":
        ("Y", lambda p: ~((p["A1"] | p["A2"]) & ~p["B1_N"]) & 1),
}

FLOP = "sky130_fd_sc_hd__dfrtp_2"  # async-reset-low DFF, resets to 0


def load_design(path):
    ext = json.load(open(path))
    net_of = {}      # endpoint -> net id
    pins_on = defaultdict(dict)  # inst -> {pin: net id}
    for i, net in enumerate(ext["nets"]):
        for ep in net:
            net_of[ep] = i
            if not ep.startswith("PIN:"):
                inst, pin = ep.rsplit(":", 1)
                pins_on[inst][pin] = i
    gates, flops = [], []
    for comp in ext["components"]:
        inst = f"{comp['cell']}@{comp['x']},{comp['y']}"
        if comp["cell"] == FLOP:
            flops.append(pins_on[inst])
        elif comp["cell"] in GATES:
            gates.append((comp["cell"], pins_on[inst]))
        elif pins_on[inst]:
            sys.exit(f"no model for {comp['cell']}")
    chip_pins = {p["name"]: net_of[f"PIN:{p['name']}"] for p in ext["pins"]}
    return len(ext["nets"]), gates, flops, chip_pins


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("json")
    ap.add_argument("--target", required=True, help="output pin to force to 1")
    ap.add_argument("--cycles", type=int, required=True)
    ap.add_argument("--tie", action="append", default=[],
                    help="pin=0/1, held constant every cycle")
    args = ap.parse_args()

    n_nets, gates, flops, chip_pins = load_design(args.json)
    T = args.cycles
    solver = Cadical195()

    # SAT variable for net n at time t (frames 0..T).
    def var(n, t):
        return t * n_nets + n + 1

    # Gate constraints in every frame, by truth-table enumeration:
    # forbid every input combination paired with the wrong output.
    for t in range(T + 1):
        for cell, pins in gates:
            out_pin, fn = GATES[cell]
            ins = sorted(p for p in pins if p != out_pin)
            out_v = var(pins[out_pin], t)
            for values in itertools.product([0, 1], repeat=len(ins)):
                expect = fn(dict(zip(ins, values)))
                clause = [-var(pins[p], t) if v else var(pins[p], t)
                          for p, v in zip(ins, values)]
                clause.append(out_v if expect else -out_v)
                solver.add_clause(clause)

    # Flops: Q starts at 0 (post-reset) and follows D each cycle.
    for pins in flops:
        solver.add_clause([-var(pins["Q"], 0)])
        for t in range(T):
            solver.add_clause([-var(pins["D"], t), var(pins["Q"], t + 1)])
            solver.add_clause([var(pins["D"], t), -var(pins["Q"], t + 1)])

    # Tied pins (e.g. rst_n=1 to model "no reset pulses").
    tied = {}
    for spec in args.tie:
        name, val = spec.split("=")
        tied[name] = int(val)
        for t in range(T + 1):
            v = var(chip_pins[name], t)
            solver.add_clause([v if int(val) else -v])

    # The goal: target output high in the final frame.
    solver.add_clause([var(chip_pins[args.target], T)])

    print(f"unrolled {T} cycles: {solver.nof_vars()} vars, "
          f"{solver.nof_clauses()} clauses")
    if not solver.solve():
        print(f"UNSAT: {args.target} cannot be 1 within {T} cycles")
        sys.exit(1)

    model = set(l for l in solver.get_model() if l > 0)
    print(f"SAT. Input sequence (cycle 0..{T - 1}):")
    for name, net in sorted(chip_pins.items()):
        if name == args.target or name in tied:
            continue
        bits = [1 if var(net, t) in model else 0 for t in range(T)]
        print(f"  {name}: {bits}")


if __name__ == "__main__":
    main()
