"""Generate an Icarus testbench that drives the FULL puzzle with a candidate
input bitstream (from solve_puzzle.py), using the VCD's clock/reset/enable
schedule, and reports when `success` goes high and what the O[7:0] output
generator emits (decoded as ASCII).
"""
import json
import sys
from vcd_replay import parse_vcd


def schedule_from_vcd(path):
    ids, events = parse_vcd(path)
    name_of = {s: ids[s][0] for s in ids}
    sig = {"clk": 0, "rst_n": 0, "enable": 0}
    sched, prev = [], 0
    for (t, ch) in events:
        for s, v in ch.items():
            nm = name_of[s]
            if nm in sig and v != "x":
                sig[nm] = v
        if sig["clk"] == 1 and prev == 0:
            sched.append((sig["rst_n"], sig["enable"]))
        prev = sig["clk"]
    return sched


def main():
    sol = json.load(open(sys.argv[1] if len(sys.argv) > 1
                         else "/tmp/solution_bits.json"))
    ibits = sol["i_bits_by_posedge"]
    sched = schedule_from_vcd("../example_inputs.vcd")

    L = []
    L.append("`timescale 1ps/1ps")
    L.append("`default_nettype none")
    L.append("module tb;")
    L.append("  reg clk=0, rst_n=0, enable=0, I=0;")
    L.append("  wire [7:0] O; wire success;")
    L.append("  integer succ_seen=0;")
    L.append("  puzzle dut(.I(I), .O(O), .clk(clk), .enable(enable),")
    L.append("             .rst_n(rst_n), .success(success));")
    L.append("  initial begin")
    for j, (r, e) in enumerate(sched):
        ib = ibits.get(str(j), 0)
        L.append(f"    rst_n={r}; enable={e}; I={ib};")
        L.append("    #5000 clk=1; #1;")
        L.append(f"    if (success===1'b1 && succ_seen==0) begin "
                 f"succ_seen=1; $display(\"success HIGH at posedge {j}\"); end")
        if e == 0 and j > 3:
            L.append(f'    $display("posedge {j}: O=%02x (%s) success=%b", O, '
                     f'(O>=32 && O<127)?O:8\'h2e, success);')
        L.append("    #4999 clk=0;")
    # drain a few more cycles in case the stream continues past the schedule
    L.append("    begin : drain integer c; for (c=0;c<400;c=c+1) begin")
    L.append("      enable=0; I=0; #5000 clk=1; #1 "
             '$display("drain %0d: O=%02x (%s) success=%b", c, O, '
             "(O>=32 && O<127)?O:8'h2e, success); #4999 clk=0; end end")
    L.append('    $display("final success=%b", success);')
    L.append("    $finish;")
    L.append("  end")
    L.append("endmodule")
    L.append("`default_nettype wire")
    out = "/tmp/sol_tb.v"
    open(out, "w").write("\n".join(L) + "\n")
    print("wrote", out, "with", len(sched), "scheduled posedges")


if __name__ == "__main__":
    main()
