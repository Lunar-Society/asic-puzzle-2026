"""Emit one Icarus TB that runs many input trials (reset+load+drain each) and
prints O per cycle per trial, so we can enumerate output-generator messages."""
import json
import random
import sys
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


sch = schedule("../example_inputs.vcd")
P = len(sch)
en_idx = [j for j, (r, e, i) in enumerate(sch) if e == 1]
vcd_input = [i for (r, e, i) in sch if e == 1]

random.seed(0)
K = int(sys.argv[1]) if len(sys.argv) > 1 else 40
trials = {"zeros": [0]*len(en_idx), "ones": [1]*len(en_idx),
          "vcd": vcd_input}
for s in range(3):
    try:
        trials[f"sol{s}"] = json.load(open(f"/tmp/solution_bits_{s}.json"))["seq"]
    except FileNotFoundError:
        pass
for r in range(K):
    trials[f"rnd{r}"] = [random.randint(0, 1) for _ in en_idx]

names = list(trials)
# full-length I vectors per trial
def full_I(bits):
    bm = dict(zip(en_idx, bits))
    return [bm.get(j, 0) if sch[j][1] == 1 else 0 for j in range(P)]

rstv = "".join(str(sch[j][0]) for j in range(P))
env = "".join(str(sch[j][1]) for j in range(P))

L = []
L.append("`timescale 1ps/1ps")
L.append("`default_nettype none")
L.append("module tb;")
L.append("  reg clk=0, rst_n=0, enable=0, I=0; wire [7:0] O; wire success;")
L.append("  puzzle dut(.I(I),.O(O),.clk(clk),.enable(enable),"
         ".rst_n(rst_n),.success(success));")
L.append(f"  reg [0:{P-1}] RST; reg [0:{P-1}] EN; reg [0:{P-1}] IT [0:{len(names)-1}];")
L.append("  integer t, k, c;")
L.append("  initial begin")
L.append(f'    RST = {P}\'b{rstv};')
L.append(f'    EN  = {P}\'b{env};')
for idx, nm in enumerate(names):
    bits = "".join(str(b) for b in full_I(trials[nm]))
    L.append(f'    IT[{idx}] = {P}\'b{bits};')
L.append(f"    for (k=0;k<{len(names)};k=k+1) begin")
L.append("      rst_n=0; enable=0; I=0; #10000;")   # settle reset
L.append(f"      for (t=0;t<{P};t=t+1) begin")
L.append("        rst_n=RST[t]; enable=EN[t]; I=IT[k][t];")
L.append("        #5000 clk=1; #1 "
         '$display("K %0d C %0d O %02x S %b E %b", k, t, O, success, EN[t]); '
         "#4999 clk=0;")
L.append("      end")
L.append("      enable=0; I=0;")
L.append(f"      for (c=0;c<80;c=c+1) begin #5000 clk=1; #1 "
         '$display("K %0d C %0d O %02x S %b E 0", k, ' + str(P) + '+c, O, success); '
         "#4999 clk=0; end")
L.append("    end")
L.append("    $finish;")
L.append("  end")
L.append("endmodule")
L.append("`default_nettype wire")
open("/tmp/msg_tb.v", "w").write("\n".join(L) + "\n")
json.dump(names, open("/tmp/msg_names.json", "w"))
print("wrote /tmp/msg_tb.v with", len(names), "trials")
