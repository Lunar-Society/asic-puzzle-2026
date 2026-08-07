"""Enumerate the output-generator's message table by feeding many inputs and
decoding the O[7:0] stream after enable drops."""
import json
import random
import sys
from collections import Counter
from extract_gds import extract
from sim import Simulator
from vcd_replay import parse_vcd


def schedule(path):
    ids, events = parse_vcd(path)
    name_of = {s: ids[s][0] for s in ids}
    sig = {"clk": 0, "rst_n": 0, "enable": 0, "I": 0}
    sch, prev = [], 0
    for (t, ch) in events:
        for s, v in ch.items():
            if name_of[s] in sig and v != "x":
                sig[name_of[s]] = v
        if sig["clk"] == 1 and prev == 0:
            sch.append((sig["rst_n"], sig["enable"], sig["I"]))
        prev = sig["clk"]
    return sch


nl = extract("../puzzle.gds", verbose=False)
sch = schedule("../example_inputs.vcd")
en_idx = [j for j, (r, e, i) in enumerate(sch) if e == 1]
vcd_input = [i for (r, e, i) in sch if e == 1]
sim = Simulator(nl)


def message_for(bits, drain=180):
    sim.reset()
    bm = dict(zip(en_idx, bits))
    for j, (r, e, _i) in enumerate(sch):
        sim.step({"I": bm.get(j, 0) if e == 1 else 0, "enable": e, "rst_n": r})
    chars = []
    for _ in range(drain):
        sim.step({"I": 0, "enable": 0, "rst_n": 1})
        val = sim.eval_comb({"I": 0, "enable": 0, "rst_n": 1})
        byte = sum(val.get(f"O[{k}]", 0) << k for k in range(8))
        chars.append(byte)
    # decode, collapse runs of NUL, take the repeating message
    s = "".join(chr(c) if 32 <= c < 127 else "\x00" for c in chars)
    parts = [p for p in s.split("\x00") if p]
    return parts[0] if parts else ""


msgs = Counter()
labelled = {}
# known inputs
for name, bits in [("all-zeros", [0]*len(en_idx)),
                   ("all-ones", [1]*len(en_idx)),
                   ("vcd-example", vcd_input)]:
    m = message_for(bits)
    labelled[name] = m
    msgs[m] += 1
    print(f"{name:14s} -> {m!r}")
for s in range(12):
    try:
        bits = json.load(open(f"/tmp/solution_bits_{s}.json"))["seq"]
    except FileNotFoundError:
        continue
    msgs[message_for(bits)] += 1

random.seed(0)
NR = int(sys.argv[1]) if len(sys.argv) > 1 else 60
for _ in range(NR):
    bits = [random.randint(0, 1) for _ in en_idx]
    msgs[message_for(bits)] += 1

print(f"\n=== distinct messages over {NR} random + known inputs ===")
for m, c in msgs.most_common():
    print(f"  {c:4d}x  {m!r}")
