"""Gate-level netlist IR plus a parser for structural (cell-level) Verilog.

The IR is the common currency of the whole toolchain: the Verilog parser and
the GDS extractor both produce a `Netlist`, and the simulator / SAT unroller
both consume one.
"""
import re
from dataclasses import dataclass, field


@dataclass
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
