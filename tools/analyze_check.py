"""Characterise the success check: is the accepting input set an affine subspace
over GF(2) (i.e. is the checker linear / LFSR-CRC-like)?

Test: run the extracted netlist on inputs formed by XOR-combining known
solutions. For an affine ON-set {x : Mx=b}, any x0 ^ (xi^x0) combination stays
accepting; a linear (odd) combination x0^x1^x2 is also accepting.
"""
import json
import sys
import z3  # noqa: F401 (kept for parity)
from extract_gds import extract
from sim import Simulator
from vcd_replay import parse_vcd


def schedule(path):
    ids, events = parse_vcd(path)
    name_of = {s: ids[s][0] for s in ids}
    sig = {"clk": 0, "rst_n": 0, "enable": 0}
    sch, prev = [], 0
    for (t, ch) in events:
        for s, v in ch.items():
            if name_of[s] in sig and v != "x":
                sig[name_of[s]] = v
        if sig["clk"] == 1 and prev == 0:
            sch.append((sig["rst_n"], sig["enable"]))
        prev = sig["clk"]
    return sch


def make_runner(gds, vcd):
    nl = extract(gds, verbose=False)
    sch = schedule(vcd)
    en_idx = [j for j, (r, e) in enumerate(sch) if e == 1]
    sim = Simulator(nl)

    def run(bits):
        """bits: list of 242 ints (in enable-posedge order). Returns (success, state)."""
        sim.reset()
        bitmap = dict(zip(en_idx, bits))
        succ = 0
        for j, (r, e) in enumerate(sch):
            iv = bitmap.get(j, 0) if e == 1 else 0
            val = sim.step({"I": iv, "enable": e, "rst_n": r})
            succ = val.get("success", 0)
        # success as seen after the final edge
        val = sim.eval_comb({"I": 0, "enable": 0, "rst_n": 1})
        return val.get("success", 0), dict(sim.state)

    return run, en_idx


def main():
    gds = sys.argv[1] if len(sys.argv) > 1 else "../puzzle.gds"
    vcd = sys.argv[2] if len(sys.argv) > 2 else "../example_inputs.vcd"
    run, en_idx = make_runner(gds, vcd)

    sols = []
    for s in range(3):
        d = json.load(open(f"/tmp/solution_bits_{s}.json"))
        sols.append(d["seq"])
    # confirm each is accepting
    for i, s in enumerate(sols):
        ok, _ = run(s)
        print(f"solution {i}: success={ok}")

    def xor(a, b):
        return [x ^ y for x, y in zip(a, b)]

    zeros = [0] * len(sols[0])
    ok0, _ = run(zeros)
    print(f"all-zero input: success={ok0}")

    print("\naffine-subspace tests (XOR combinations of solutions):")
    x0, x1, x2 = sols
    tests = {
        "x0^x1^x2": xor(xor(x0, x1), x2),
        "x0^(x1^x0)=x1": xor(x0, xor(x1, x0)),
        "x0^(x1^x0)^(x2^x0)": xor(xor(x0, xor(x1, x0)), xor(x2, x0)),
    }
    all_ok = True
    for name, v in tests.items():
        ok, _ = run(v)
        all_ok &= (ok == 1)
        print(f"  {name}: success={ok}")

    # linearity of final state map: state(a^b) ^ state(0) == state(a)^state(b)?
    import random
    random.seed(0)
    a = [random.randint(0, 1) for _ in en_idx]
    b = [random.randint(0, 1) for _ in en_idx]
    _, s0 = run([0] * len(en_idx))
    _, sa = run(a)
    _, sb = run(b)
    _, sab = run(xor(a, b))
    keys = sorted(s0)
    lin = all((sab[k] ^ s0[k]) == (sa[k] ^ s0[k]) ^ (sb[k] ^ s0[k]) for k in keys)
    nonlin = [k for k in keys
              if (sab[k] ^ s0[k]) != (sa[k] ^ s0[k]) ^ (sb[k] ^ s0[k])]
    print(f"\nfinal-state map affine over GF(2)? {lin}  "
          f"(non-affine flops: {len(nonlin)}/{len(keys)})")
    print("ACCEPTING SET IS AFFINE:", "YES" if all_ok else "NO")


if __name__ == "__main__":
    main()
