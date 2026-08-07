"""Behavioural equivalence: extracted-from-GDS netlist vs reference netlist.

Drives only recovered ports (A, B, en, rst_n) and reads S, so it works even
though internal net/instance names are synthesised during extraction.
"""
import random
import sys
from netlist import parse_verilog_netlist
from sim import Simulator
from extract_gds import extract


def port_load_check(sim, A, B, s_net="S"):
    sim.reset()
    sim.step({"A": 0, "B": 0, "en": 0, "rst_n": 0})           # reset pulse
    for i in range(7, -1, -1):                                 # MSB-first serial load
        sim.step({"A": (A >> i) & 1, "B": (B >> i) & 1, "en": 1, "rst_n": 1})
    val = sim.eval_comb({"A": 0, "B": 0, "en": 0, "rst_n": 1})
    return val.get(s_net, 0)


def main():
    ref = parse_verilog_netlist("warmup/01_netlist.v")
    ext = extract("warmup/04_final.gds", verbose=True)
    sref = Simulator(ref)
    sext = Simulator(ext)

    success_pairs = [(a, 496 - a) for a in range(241, 256)]  # all A+B==496 in range
    print(f"\nchecking {len(success_pairs)} success pairs (A+B==496)...")
    ok = True
    for a, b in success_pairs:
        se, sr = port_load_check(sext, a, b), port_load_check(sref, a, b)
        exp = 1
        if not (se == sr == exp):
            ok = False
            print(f"  FAIL A={a} B={b} extracted={se} reference={sr} exp={exp}")
    print("  success pairs:", "PASS" if ok else "FAIL")

    random.seed(1)
    N = 3000
    print(f"\ncross-checking {N} random pairs (extracted vs reference vs truth)...")
    mism = 0
    for _ in range(N):
        a, b = random.randint(0, 255), random.randint(0, 255)
        se, sr = port_load_check(sext, a, b), port_load_check(sref, a, b)
        exp = 1 if (a + b) == 496 else 0
        if not (se == sr == exp):
            mism += 1
            if mism <= 5:
                print(f"  MISMATCH A={a} B={b} ext={se} ref={sr} exp={exp}")
    print(f"  random pairs: {'PASS' if mism == 0 else f'FAIL ({mism})'}")
    ok &= (mism == 0)

    print("\nEXTRACTION VALIDATION:", "PASS" if ok else "FAIL")
    sys.exit(0 if ok else 1)


if __name__ == "__main__":
    main()
