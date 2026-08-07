"""Solve the puzzle: find the 242-bit serial input on I (while enable=1) that
drives `success` high, by unrolling the success cone over the VCD's clock
schedule and handing it to z3.

Pipeline:
  1. extract netlist from puzzle.gds, reduce to the success fan-in cone
  2. recover the exact per-posedge (rst_n, enable) schedule from the example VCD
  3. concretely simulate the reset prefix to get the initial flop state
  4. symbolically unroll the remaining posedges: I is a free bit whenever
     enable==1, else 0; latch flops each cycle
  5. assert success==1 at the end and solve; reconstruct the input bitstream
"""
import sys
import time
import z3
from extract_gds import extract
from sim import Simulator
from sat_solve import SymNet
from vcd_replay import parse_vcd

ONE = z3.BitVecVal(1, 1)
ZERO = z3.BitVecVal(0, 1)


def schedule_from_vcd(path):
    ids, events = parse_vcd(path)
    name_of = {s: ids[s][0] for s in ids}
    sig = {"clk": 0, "rst_n": 0, "enable": 0, "I": 0}
    sched, prev = [], 0
    for (t, ch) in events:
        for s, v in ch.items():
            nm = name_of[s]
            if nm in sig and v != "x":
                sig[nm] = v
        clk = sig["clk"]
        if clk == 1 and prev == 0:
            sched.append((sig["rst_n"], sig["enable"], sig["I"]))
        prev = clk
    return sched


def latch(sym, val, state):
    new = {}
    for inst, spec in sym.seq:
        q = inst.conns[spec["q"]]
        d = val.get(inst.conns.get(spec["d"]), state.get(q, ZERO))
        if "reset_b" in spec:
            rb = val.get(inst.conns.get(spec["reset_b"]), ONE)
            d = z3.If(rb == ONE, d, ZERO)
        if "set_b" in spec:
            sb = val.get(inst.conns.get(spec["set_b"]), ONE)
            d = z3.If(sb == ONE, ONE, d)
        new[q] = z3.simplify(d)
    return new


def build_problem(gds, vcd, t0):
    print("extracting + building success cone...")
    nl = extract(gds, verbose=False)
    cone = nl.cone_netlist("success")
    print(f"  cone: {len(cone.instances)} instances  t={time.time()-t0:.1f}s")

    sched = schedule_from_vcd(vcd)
    n_en = sum(1 for r, e, i in sched if e == 1)
    print(f"  schedule: {len(sched)} posedges, {n_en} with enable=1")

    sim = Simulator(cone)
    sim.reset()
    k = 0
    while k < len(sched) and sched[k][0] == 0:
        r, e, _ = sched[k]
        sim.step({"I": 0, "enable": e, "rst_n": r})
        k += 1

    sym = SymNet(cone)
    state = {q: z3.BitVecVal(v, 1) for q, v in sim.state.items()}
    i_vars, succ_hist = [], []
    for j in range(k, len(sched)):
        r, e, _ = sched[j]
        if e == 1:
            iv = z3.BitVec(f"I_{j}", 1)
            i_vars.append((j, iv))
            ival = iv
        else:
            ival = ZERO
        inp = {"I": ival, "enable": (ONE if e else ZERO),
               "rst_n": (ONE if r else ZERO)}
        val = sym.eval_comb(state, inp)
        state = latch(sym, val, state)
        val2 = sym.eval_comb(state, {"I": ZERO, "enable": ZERO, "rst_n": ONE})
        succ_hist.append((j, val2.get("success", ZERO)))
    print(f"  unrolled; {len(i_vars)} free input bits; t={time.time()-t0:.1f}s")
    return i_vars, succ_hist


def main():
    t0 = time.time()
    gds = sys.argv[1] if len(sys.argv) > 1 else "../puzzle.gds"
    vcd = sys.argv[2] if len(sys.argv) > 2 else "../example_inputs.vcd"
    n_sol = int(sys.argv[3]) if len(sys.argv) > 3 else 1

    i_vars, succ_hist = build_problem(gds, vcd, t0)
    solver = z3.Solver()
    solver.add(succ_hist[-1][1] == ONE)
    import json
    for s in range(n_sol):
        if solver.check() != z3.sat:
            print(f"  no more solutions after {s}")
            break
        m = solver.model()
        bits = {j: (m.eval(v, model_completion=True).as_long() & 1)
                for j, v in i_vars}
        seq = [bits[j] for j, _ in i_vars]
        with open(f"/tmp/solution_bits_{s}.json", "w") as f:
            json.dump({"i_bits_by_posedge": {str(j): bits[j] for j in bits},
                       "seq": seq}, f)
        ones = sum(seq)
        print(f"  solution {s}: {ones} ones / {len(seq)} bits "
              f"-> /tmp/solution_bits_{s}.json")
        # block this exact assignment to force a different one next time
        solver.add(z3.Or([v != m.eval(v, model_completion=True)
                          for _, v in i_vars]))
    return 0


if __name__ == "__main__":
    sys.exit(main())
