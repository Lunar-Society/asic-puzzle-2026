"""Recover the input that drives `success` high, by unrolling the sequential
netlist over time and handing the result to z3 (bounded model checking).

The netlist is treated as a black box: we do NOT tell the solver "A+B==496".
We give it the gate network, a free input bit per cycle, the shift protocol
(reset, then N enabled clocks), and the single constraint success==1. z3 then
inverts the logic to find satisfying input sequences.

Nets are modelled as 1-bit BitVecs so the same boolean lambdas used by the
concrete simulator work symbolically (1 - x == NOT, & | ^ as usual).
"""
import z3
from celllib import COMB_CELLS, SEQ_CELLS, classify

ONE = z3.BitVecVal(1, 1)
ZERO = z3.BitVecVal(0, 1)


class SymNet:
    """Symbolic combinational evaluator over a netlist (same topo settle)."""
    def __init__(self, netlist):
        self.comb, self.seq = [], []
        for inst in netlist.instances:
            kind, base = classify(inst.cell_type)
            if kind == "comb":
                self.comb.append((inst, base, *COMB_CELLS[base]))
            elif kind == "seq":
                self.seq.append((inst, SEQ_CELLS[base]))

    def eval_comb(self, state, inputs):
        val = {"VPWR": ONE, "VGND": ZERO, "VPB": ONE, "VNB": ZERO}
        val.update(state)
        val.update(inputs)
        for inst, base, ins, out_pin, func in self.comb:
            if base == "conb":
                if "HI" in inst.conns:
                    val[inst.conns["HI"]] = ONE
                if "LO" in inst.conns:
                    val[inst.conns["LO"]] = ZERO

        pending = [c for c in self.comb if c[1] != "conb"]
        progress = True
        while pending and progress:
            progress = False
            still = []
            for inst, base, ins, out_pin, func in pending:
                args, ready = {}, True
                for pin in ins:
                    net = inst.conns.get(pin)
                    if net is None or net not in val:
                        ready = False
                        break
                    args[pin] = val[net]
                if not ready:
                    still.append((inst, base, ins, out_pin, func))
                    continue
                out_net = inst.conns.get(out_pin)
                if out_net is not None:
                    if base == "mux2":                     # ternary -> symbolic
                        s = args["S"]
                        out = (s & args["A1"]) | ((ONE - s) & args["A0"])
                    else:
                        out = func(**args)
                    val[out_net] = out
                progress = True
            pending = still
        return val


def solve(netlist, n_cycles=8, out_net="S", all_solutions=False, max_sol=32):
    sym = SymNet(netlist)
    solver = z3.Solver()

    state = {inst.conns[spec["q"]]: ZERO for inst, spec in sym.seq}
    a_bits, b_bits = [], []
    for t in range(n_cycles):
        At, Bt = z3.BitVec(f"A_{t}", 1), z3.BitVec(f"B_{t}", 1)
        a_bits.append(At)
        b_bits.append(Bt)
        val = sym.eval_comb(state, {"A": At, "B": Bt, "en": ONE, "rst_n": ONE})
        new = {}
        for inst, spec in sym.seq:
            q = inst.conns[spec["q"]]
            d = val.get(inst.conns.get(spec["d"]), ZERO)
            if "reset_b" in spec:
                rb = val.get(inst.conns.get(spec["reset_b"]), ONE)
                d = z3.If(rb == ONE, d, ZERO)
            new[q] = z3.simplify(d)
        state = new

    val = sym.eval_comb(state, {"A": ZERO, "B": ZERO, "en": ZERO, "rst_n": ONE})
    solver.add(val[out_net] == ONE)

    # MSB-first serial load: first bit shifted in becomes the top bit
    def word(bits, model):
        return sum((model.eval(bits[t]).as_long() & 1) << (len(bits) - 1 - t)
                   for t in range(len(bits)))

    solutions = []
    while solver.check() == z3.sat:
        m = solver.model()
        A, B = word(a_bits, m), word(b_bits, m)
        solutions.append((A, B))
        if not all_solutions or len(solutions) >= max_sol:
            break
        # block this exact input assignment
        block = z3.Or([b != m.eval(b) for b in (a_bits + b_bits)])
        solver.add(block)
    return solutions


if __name__ == "__main__":
    import sys
    from netlist import parse_verilog_netlist
    from extract_gds import extract

    src = sys.argv[1] if len(sys.argv) > 1 else "warmup/04_final.gds"
    if src.endswith(".gds"):
        nl = extract(src, verbose=False)
    else:
        nl = parse_verilog_netlist(src)
    print(f"solving on {src}: {len(nl.instances)} instances, ports={list(nl.ports)}")

    sols = solve(nl, n_cycles=8, out_net="S", all_solutions=True)
    print(f"\nfound {len(sols)} satisfying input(s) for success==1:")
    allgood = True
    for A, B in sorted(sols):
        good = (A + B) == 496
        allgood &= good
        print(f"  A={A:3d} B={B:3d}  A+B={A + B}  {'OK' if good else 'BAD'}")
    print("\nSAT recovers exactly the A+B==496 rule:",
          "PASS" if allgood and len(sols) == 15 else f"(got {len(sols)} sols)")
