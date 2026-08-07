"""Validate cell library + simulator against the ground-truth warm-up netlist."""
import sys
from netlist import parse_verilog_netlist
from sim import Simulator


def bits(v, n):
    return [(v >> i) & 1 for i in range(n)]


def test_adder_exhaustive(nl):
    sim = Simulator(nl, verbose=True)
    bad = 0
    for a in range(256):
        for b in range(256):
            for i in range(8):
                sim.state[f"a_reg[{i}]"] = (a >> i) & 1
                sim.state[f"b_reg[{i}]"] = (b >> i) & 1
            val = sim.eval_comb({"en": 0, "rst_n": 1, "A": 0, "B": 0})
            s = sum(val.get(f"sum[{i}]", 0) << i for i in range(9))
            exp = a + b
            if s != exp:
                if bad < 5:
                    print(f"  MISMATCH a={a} b={b} got sum={s} exp={exp}")
                bad += 1
            expS = 1 if exp == 496 else 0
            if val.get("S", 0) != expS:
                if bad < 5:
                    print(f"  S MISMATCH a={a} b={b} S={val.get('S')} exp={expS}")
                bad += 1
    print(f"adder/comparator exhaustive: {'PASS' if bad == 0 else f'FAIL ({bad})'}")
    return bad == 0


def load_and_check(sim, A, B):
    """Reset, serially shift A and B (MSB first) over 8 enabled clocks, read S."""
    sim.reset()
    # one reset cycle
    sim.step({"A": 0, "B": 0, "en": 0, "rst_n": 0})
    for i in range(7, -1, -1):
        sim.step({"A": (A >> i) & 1, "B": (B >> i) & 1, "en": 1, "rst_n": 1})
    val = sim.eval_comb({"A": 0, "B": 0, "en": 0, "rst_n": 1})
    a_reg = sum(sim.state[f"a_reg[{i}]"] << i for i in range(8))
    b_reg = sum(sim.state[f"b_reg[{i}]"] << i for i in range(8))
    return a_reg, b_reg, val.get("S", 0)


def test_sequential(nl):
    sim = Simulator(nl)
    ok = True
    a_reg, b_reg, S = load_and_check(sim, 255, 241)   # 255+241 == 496
    print(f"  load A=255 B=241 -> a_reg={a_reg} b_reg={b_reg} S={S}")
    ok &= (a_reg == 255 and b_reg == 241 and S == 1)
    a_reg, b_reg, S = load_and_check(sim, 200, 100)   # 300 != 496
    print(f"  load A=200 B=100 -> a_reg={a_reg} b_reg={b_reg} S={S}")
    ok &= (a_reg == 200 and b_reg == 100 and S == 0)
    a_reg, b_reg, S = load_and_check(sim, 248, 248)   # 496
    print(f"  load A=248 B=248 -> a_reg={a_reg} b_reg={b_reg} S={S}")
    ok &= (S == 1)
    print(f"sequential shift+success: {'PASS' if ok else 'FAIL'}")
    return ok


if __name__ == "__main__":
    path = sys.argv[1] if len(sys.argv) > 1 else "warmup/01_netlist.v"
    nl = parse_verilog_netlist(path)
    print(f"loaded {path}: {len(nl.instances)} instances")
    ok = test_adder_exhaustive(nl)
    ok &= test_sequential(nl)
    sys.exit(0 if ok else 1)
