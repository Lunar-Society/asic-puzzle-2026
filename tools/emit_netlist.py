#!/usr/bin/env python3
"""Emit a gate-level Verilog netlist from the connectivity JSON produced by
gds_extract.py.

Usage:
    python3 emit_netlist.py extracted.json -o netlist.v [--module NAME]

Chip pin direction is inferred: a pin whose net is driven by a cell output
is a chip output, otherwise it is a chip input. Instance and internal net
names are generated (the originals are not recoverable from GDS).
"""

import argparse
import json
import re

# Output pin names used by the sky130 standard cell library.
OUTPUT_PINS = {"X", "Y", "Q", "Q_N", "HI", "LO", "CO", "SUM", "GCLK"}


def vname(name):
    """Return a valid Verilog identifier, escaping when necessary."""
    if re.fullmatch(r"[A-Za-z_][A-Za-z0-9_$]*", name):
        return name
    return "\\" + name + " "


def emit(extracted, module_name):
    inst_name = {}
    for i, comp in enumerate(extracted["components"]):
        key = f"{comp['cell']}@{comp['x']},{comp['y']}"
        inst_name[key] = f"U{i:04d}"

    net_name = {}
    ports = []  # (name, direction)
    conns = {k: [] for k in inst_name}  # inst_key -> [(pin, net_name)]
    for i, net in enumerate(extracted["nets"]):
        pin_eps = [ep[4:] for ep in net if ep.startswith("PIN:")]
        name = pin_eps[0] if pin_eps else f"net_{i:04d}"
        net_name[i] = name
        driven_by_cell = any(not ep.startswith("PIN:") and
                             ep.rsplit(":", 1)[1] in OUTPUT_PINS
                             for ep in net)
        for p in pin_eps:
            ports.append((p, "output" if driven_by_cell else "input"))
        for ep in net:
            if ep.startswith("PIN:"):
                continue
            inst_key, pin = ep.rsplit(":", 1)
            conns[inst_key].append((pin, name))

    ports.sort()
    lines = [f"module {module_name} ({', '.join(vname(p) for p, _ in ports)});"]
    for p, d in ports:
        lines.append(f" {d} {vname(p)};")
    lines.append("")
    port_set = {p for p, _ in ports}
    for i in sorted(net_name):
        if net_name[i] not in port_set:
            lines.append(f" wire {vname(net_name[i])};")
    lines.append("")
    for comp in extracted["components"]:
        key = f"{comp['cell']}@{comp['x']},{comp['y']}"
        cl = sorted(conns[key])
        args = ", ".join(f".{vname(p)}({vname(n)})" for p, n in cl)
        lines.append(f" {comp['cell']} {inst_name[key]} ({args});")
    lines.append("endmodule")
    return "\n".join(lines) + "\n"


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("json")
    ap.add_argument("-o", "--output", required=True)
    ap.add_argument("--module", default="recovered")
    args = ap.parse_args()
    extracted = json.load(open(args.json))
    open(args.output, "w").write(emit(extracted, args.module))
    n_inst = len(extracted["components"])
    print(f"wrote {args.output}: module {args.module}, {n_inst} instances, "
          f"{len(extracted['nets'])} nets")


if __name__ == "__main__":
    main()
