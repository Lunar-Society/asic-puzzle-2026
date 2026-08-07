"""Gate-level netlist IR plus a parser for structural (cell-level) Verilog.

The IR is the common currency of the whole toolchain: the Verilog parser and
the GDS extractor both produce a `Netlist`, and the simulator / SAT unroller
both consume one.
"""
import re
from dataclasses import dataclass, field


_SIMPLE_ID = re.compile(r"^[A-Za-z_][A-Za-z0-9_$]*$")


def _esc(name: str) -> str:
    """Return a Verilog identifier, using escaped form for bracketed/slashed ids."""
    if _SIMPLE_ID.match(name):
        return name
    return "\\" + name + " "


@dataclass(eq=False)          # identity-based hash/eq so instances go in sets
class Instance:
    cell_type: str            # e.g. 'sky130_fd_sc_hd__nand2_2'
    name: str
    conns: dict = field(default_factory=dict)   # pin -> net name


@dataclass
class Netlist:
    module: str = ""
    ports: dict = field(default_factory=dict)          # name -> 'input'/'output'
    instances: list = field(default_factory=list)
    nets: set = field(default_factory=set)

    def add_net(self, n):
        self.nets.add(n)

    def summary(self):
        from collections import Counter
        c = Counter(i.cell_type for i in self.instances)
        return dict(sorted(c.items()))

    def write_verilog(self, path=None, module=None):
        """Emit a structural Verilog netlist consumable by Yosys / Icarus.

        Bus ports (e.g. O[0]..O[7]) are emitted as vectors; other bracketed /
        slashed names are escaped so they survive.
        """
        mod = module or self.module or "top"
        bus_re = re.compile(r"^(\w+)\[(\d+)\]$")

        # detect bus ports: base -> (min,max,dir)
        buses = {}
        scalar_ports = []
        for p, d in self.ports.items():
            m = bus_re.match(p)
            if m:
                base, idx = m.group(1), int(m.group(2))
                lo, hi, _ = buses.get(base, (idx, idx, d))
                buses[base] = (min(lo, idx), max(hi, idx), d)
            else:
                scalar_ports.append(p)

        def emit_net(n):
            m = bus_re.match(n)
            if m and m.group(1) in buses:
                return f"{m.group(1)}[{m.group(2)}]"
            return _esc(n)

        ins = [p for p in scalar_ports if self.ports[p] == "input"]
        outs = [p for p in scalar_ports if self.ports[p] == "output"]
        port_names = ([p for p in ins]
                      + [p for p in outs]
                      + list(buses.keys()))

        bus_bits = {f"{b}[{i}]" for b, (lo, hi, d) in buses.items()
                    for i in range(lo, hi + 1)}
        internal = sorted(n for n in self.nets
                          if n not in self.ports and n not in bus_bits)

        lines = [f"module {mod} ({', '.join(_esc(p) for p in port_names)});"]
        for p in ins:
            lines.append(f"  input {_esc(p)};")
        for p in outs:
            lines.append(f"  output {_esc(p)};")
        for b, (lo, hi, d) in buses.items():
            lines.append(f"  {d} [{hi}:{lo}] {b};")
        for n in internal:
            lines.append(f"  wire {_esc(n)};")
        lines.append("")
        for inst in self.instances:
            conns = ", ".join(f".{pin}({emit_net(net)})"
                              for pin, net in inst.conns.items())
            lines.append(f"  {inst.cell_type} {_esc(inst.name)} ({conns});")
        lines.append("endmodule")
        text = "\n".join(lines) + "\n"
        if path:
            with open(path, "w") as f:
                f.write(text)
        return text

    def driver_map(self):
        """net -> Instance that drives it (via its output pin), best-effort."""
        from celllib import COMB_CELLS, SEQ_CELLS, classify
        drivers = {}
        for inst in self.instances:
            kind, base = classify(inst.cell_type)
            if kind == "comb":
                out_pin = COMB_CELLS[base][1]
                if out_pin in inst.conns:
                    drivers[inst.conns[out_pin]] = inst
            elif kind == "seq":
                q = SEQ_CELLS[base].get("q")
                if q and q in inst.conns:
                    drivers[inst.conns[q]] = inst
        return drivers

    def fanin_cone(self, targets, stop_at_seq=False):
        """Return the set of instances in the transitive fan-in of `targets`
        (net names). Flip-flops are included; if stop_at_seq, their D-side fanin
        is NOT traversed (cone is bounded at register outputs)."""
        from celllib import COMB_CELLS, SEQ_CELLS, classify
        drivers = self.driver_map()
        if isinstance(targets, str):
            targets = [targets]
        seen_inst, seen_net = set(), set()
        stack = list(targets)
        while stack:
            net = stack.pop()
            if net in seen_net:
                continue
            seen_net.add(net)
            drv = drivers.get(net)
            if drv is None or id(drv) in seen_inst:
                continue
            seen_inst.add(id(drv))
            kind, base = classify(drv.cell_type)
            if kind == "seq":
                if stop_at_seq:
                    continue
                spec = SEQ_CELLS[base]
                in_pins = [v for k, v in spec.items() if k != "q"]
                for pin in in_pins:
                    if pin in drv.conns:
                        stack.append(drv.conns[pin])
            elif kind == "comb":
                in_pins = COMB_CELLS[base][0]
                for pin in in_pins:
                    if pin in drv.conns:
                        stack.append(drv.conns[pin])
        return {inst for inst in self.instances if id(inst) in seen_inst}

    def cone_netlist(self, targets):
        """Build a new Netlist containing only the fan-in cone of `targets`."""
        cone = self.fanin_cone(targets)
        nl = Netlist(module=self.module + "_cone")
        used_nets = set()
        for inst in self.instances:
            if inst in cone:
                nl.instances.append(inst)
                used_nets.update(inst.conns.values())
        for p, d in self.ports.items():
            if p in used_nets or p in (targets if not isinstance(targets, str)
                                       else [targets]):
                nl.ports[p] = d
        nl.nets = set(used_nets)
        return nl


# ---------------------------------------------------------------------------
# Verilog structural netlist parser
# ---------------------------------------------------------------------------
_COMMENT_RE = re.compile(r"//[^\n]*|/\*.*?\*/", re.DOTALL)


def _strip_comments(text: str) -> str:
    return _COMMENT_RE.sub("", text)


def _norm_id(tok: str) -> str:
    """Normalise an identifier token; strip escaped-id backslash and spaces."""
    tok = tok.strip()
    if tok.startswith("\\"):
        tok = tok[1:].strip()
    return tok


# .PIN ( NET )  ; NET may be an escaped id (\a_reg[0] ) or a simple id
_CONN_RE = re.compile(r"\.(\w+)\s*\(\s*(\\[^)]*?|\{[^}]*\}|[^)\s]+)\s*\)")


def parse_verilog_netlist(path: str) -> Netlist:
    with open(path) as f:
        text = _strip_comments(f.read())

    nl = Netlist()

    m = re.search(r"\bmodule\s+(\w+)\s*\(", text)
    if m:
        nl.module = m.group(1)

    # Split into ';'-terminated statements.
    body = text
    # drop everything after endmodule
    body = re.split(r"\bendmodule\b", body)[0]
    statements = [s.strip() for s in body.split(";")]

    for st in statements:
        if not st:
            continue
        first = st.split(None, 1)[0]
        if first in ("input", "output", "inout"):
            direction = "input" if first == "input" else (
                "output" if first == "output" else "inout")
            rest = st[len(first):]
            # handle optional [msb:lsb] range then names
            rng = re.match(r"\s*\[(\d+):(\d+)\]", rest)
            names_part = rest
            bits = None
            if rng:
                msb, lsb = int(rng.group(1)), int(rng.group(2))
                bits = range(min(msb, lsb), max(msb, lsb) + 1)
                names_part = rest[rng.end():]
            for nm in names_part.split(","):
                nm = _norm_id(nm)
                if not nm:
                    continue
                if bits is not None:
                    for b in bits:
                        nl.ports[f"{nm}[{b}]"] = direction
                else:
                    nl.ports[nm] = direction
            continue
        if first == "wire" or first == "reg":
            rest = st[len(first):]
            rng = re.match(r"\s*\[(\d+):(\d+)\]", rest)
            names_part = rest
            bits = None
            if rng:
                msb, lsb = int(rng.group(1)), int(rng.group(2))
                bits = range(min(msb, lsb), max(msb, lsb) + 1)
                names_part = rest[rng.end():]
            for nm in names_part.split(","):
                nm = _norm_id(nm)
                if not nm:
                    continue
                if bits is not None:
                    for b in bits:
                        nl.add_net(f"{nm}[{b}]")
                else:
                    nl.add_net(nm)
            continue
        if first in ("module", "assign", "endmodule", "wire", ""):
            continue

        # Otherwise: an instance  "TYPE NAME ( .P(N), ... )"
        mm = re.match(r"([\w$]+)\s+(\\?\S+?)\s*\((.*)\)\s*$", st, re.DOTALL)
        if not mm:
            continue
        cell_type = mm.group(1)
        inst_name = _norm_id(mm.group(2))
        conn_text = mm.group(3)
        conns = {}
        for pin, net in _CONN_RE.findall(conn_text):
            conns[pin] = _norm_id(net)
            nl.add_net(_norm_id(net))
        nl.instances.append(Instance(cell_type, inst_name, conns))

    for p in nl.ports:
        nl.add_net(p)
    return nl


if __name__ == "__main__":
    import sys
    nl = parse_verilog_netlist(sys.argv[1])
    print("module:", nl.module)
    print("ports:", nl.ports)
    print("#instances:", len(nl.instances), "#nets:", len(nl.nets))
    from collections import Counter
    for k, v in nl.summary().items():
        print(f"  {v:4d}  {k}")
