"""Replay the example VCD's input stimulus through the extracted puzzle netlist
and self-check that the recorded O[7:0] / success outputs are reproduced.

Emits an Icarus testbench that drives clk/rst_n/enable/I exactly as recorded and
compares outputs at every timestamp where the VCD has a known value.
"""
import re
import sys


def parse_vcd(path):
    ids = {}       # symbol -> (name, width)
    with open(path) as f:
        lines = f.readlines()
    # header
    i = 0
    scope_name = None
    for i, ln in enumerate(lines):
        m = re.match(r"\$var\s+\w+\s+(\d+)\s+(\S+)\s+(.+?)\s+\$end", ln.strip())
        if m:
            width = int(m.group(1))
            sym = m.group(2)
            name = m.group(3).strip()
            ids[sym] = (name, width)
        if ln.strip() == "$enddefinitions $end":
            break
    # body
    events = []   # (time, {sym: intval or 'x'})
    t = 0
    cur = {}
    def flush():
        if cur:
            events.append((t, dict(cur)))
            cur.clear()
    for ln in lines[i + 1:]:
        s = ln.strip()
        if not s or s.startswith("$"):
            continue
        if s[0] == "#":
            flush()
            t = int(s[1:])
            continue
        if s[0] in "01xzXZ" and len(s) >= 2 and s[1] not in " ":
            val = s[0]
            sym = s[1:]
            cur[sym] = ("x" if val in "xzXZ" else int(val))
        elif s[0] in "bB":
            parts = s[1:].split()
            bits = parts[0]
            sym = parts[1]
            if any(c in "xzXZ" for c in bits):
                cur[sym] = "x"
            else:
                cur[sym] = int(bits, 2)
    flush()
    return ids, events


def emit_tb(ids, events, out="/tmp/puzzle_tb.v"):
    sym = {name: s for s, (name, w) in ids.items()}
    # forward-fill signal values across events; record expected outputs
    lines = []
    lines.append("`timescale 1ps/1ps")
    lines.append("`default_nettype none")
    lines.append("module tb;")
    lines.append("  reg clk=0, rst_n=0, enable=0, I=0;")
    lines.append("  wire [7:0] O; wire success;")
    lines.append("  integer errors=0, checks=0;")
    lines.append("  puzzle dut(.I(I), .O(O), .clk(clk), .enable(enable),")
    lines.append("             .rst_n(rst_n), .success(success));")
    lines.append("  initial begin")
    prev_t = 0
    state = {"clk": 0, "rst_n": 0, "enable": 0, "I": 0}
    exp = {"O": "x", "success": "x"}
    for (t, ch) in events:
        dt = t - prev_t
        prev_t = t
        if dt > 0:
            lines.append(f"    #{dt};")
        # apply input changes
        for name in ("clk", "rst_n", "enable", "I"):
            s = sym.get(name)
            if s in ch:
                v = ch[s]
                if v != "x":
                    lines.append(f"    {name} = 1'b{v};")
        # update expected outputs
        so = sym.get("O")
        ss = sym.get("success")
        if so in ch:
            exp["O"] = ch[so]
        if ss in ch:
            exp["success"] = ch[ss]
        # check outputs a hair later (let comb settle) against expected
        chk = []
        if exp["O"] != "x":
            chk.append(("O", exp["O"], 8))
        if exp["success"] != "x":
            chk.append(("success", exp["success"], 1))
        if chk:
            lines.append("    #1;")
            prev_t += 1
            for name, val, w in chk:
                lit = f"{w}'d{val}"
                lines.append(f"    checks=checks+1; if ({name} !== {lit}) begin "
                             f"errors=errors+1; if(errors<=20) $display(\"  MISMATCH "
                             f"t=%0t {name}=%b exp={val}\", $time, {name}); end")
    lines.append('    $display("VCD replay: %0d checks, %0d errors -> %s", '
                 'checks, errors, (errors==0)?"PASS":"FAIL");')
    lines.append("    $finish;")
    lines.append("  end")
    lines.append("endmodule")
    lines.append("`default_nettype wire")
    with open(out, "w") as f:
        f.write("\n".join(lines) + "\n")
    return out


if __name__ == "__main__":
    vcd = sys.argv[1] if len(sys.argv) > 1 else "../example_inputs.vcd"
    ids, events = parse_vcd(vcd)
    print("signals:", {ids[s][0]: ids[s][1] for s in ids})
    print("events:", len(events), "last time:", events[-1][0])
    out = emit_tb(ids, events)
    print("wrote", out)
