"""Minimal Liberty (.lib) reader: per-cell input pins and output boolean
functions, compiled into Python callables that work for BOTH concrete int
simulation and symbolic z3 BitVec(1) evaluation (operators &, |, and NOT via
`x ^ 1` behave identically for python ints and 1-bit z3 bitvectors).

Only the combinational `function` attributes are extracted here; sequential
cells (flip-flops) are handled structurally by the simulator via SEQ_CELLS.
"""
import os
import re

POWER = {"VPWR", "VGND", "VPB", "VNB", "VNW", "VPW"}


def _match_brace(text, open_idx):
    """Given index of a '{', return (inner_text, index_after_close)."""
    depth = 0
    i = open_idx
    n = len(text)
    while i < n:
        c = text[i]
        if c == "{":
            depth += 1
        elif c == "}":
            depth -= 1
            if depth == 0:
                return text[open_idx + 1:i], i + 1
        i += 1
    raise ValueError("unbalanced braces")


# ----- boolean expression -> python expression string -----------------------
_TOK = re.compile(r"\s*([A-Za-z_]\w*|[01]|[()&|+*!])")


def _tokenize(expr):
    toks, i = [], 0
    while i < len(expr):
        m = _TOK.match(expr, i)
        if not m:
            i += 1
            continue
        toks.append(m.group(1))
        i = m.end()
    return toks


class _Parser:
    """Recursive descent: NOT('!') > AND('&','*',juxtaposition) > OR('|','+')."""
    def __init__(self, toks):
        self.t = toks
        self.i = 0

    def peek(self):
        return self.t[self.i] if self.i < len(self.t) else None

    def next(self):
        tok = self.t[self.i]
        self.i += 1
        return tok

    def parse(self):
        e = self.parse_or()
        return e

    def parse_or(self):
        e = self.parse_and()
        while self.peek() in ("|", "+"):
            self.next()
            e = f"({e} | {self.parse_and()})"
        return e

    def _starts_factor(self, tok):
        return tok is not None and (tok == "(" or tok == "!" or tok == "1"
                                    or tok == "0" or re.match(r"^[A-Za-z_]", tok))

    def parse_and(self):
        e = self.parse_not()
        while True:
            tok = self.peek()
            if tok in ("&", "*"):
                self.next()
                e = f"({e} & {self.parse_not()})"
            elif self._starts_factor(tok):        # juxtaposition == AND
                e = f"({e} & {self.parse_not()})"
            else:
                break
        return e

    def parse_not(self):
        if self.peek() == "!":
            self.next()
            return f"({self.parse_not()} ^ 1)"
        return self.parse_primary()

    def parse_primary(self):
        tok = self.next()
        if tok == "(":
            e = self.parse_or()
            assert self.next() == ")"
            return e
        if tok in ("0", "1"):
            return tok
        return tok  # identifier (pin name)


def compile_function(expr, input_pins):
    """Return a callable f(**pins)->value implementing `expr`."""
    py = _Parser(_tokenize(expr)).parse()
    params = ", ".join(input_pins)
    src = f"lambda {params}: ({py})"
    return eval(src)  # noqa: S307 - trusted, derived from vendor liberty


def parse_liberty(path):
    """Return {cell_name: {'inputs':[...], 'outputs':{pin:expr}, 'ff':bool}}."""
    with open(path) as f:
        txt = f.read()
    cells = {}
    for m in re.finditer(r'cell\s*\(\s*"([^"]+)"\s*\)\s*', txt):
        brace = txt.find("{", m.end())
        body, _ = _match_brace(txt, brace)
        cells[m.group(1)] = _parse_cell(body)
    return cells


def _parse_cell(body):
    inputs, outputs = [], {}
    is_ff = "ff (" in body or "ff(" in body or "latch" in body
    for pm in re.finditer(r'(?<![\w])pin\s*\(\s*"([^"]+)"\s*\)\s*', body):
        pname = pm.group(1)
        if pname in POWER:
            continue
        brace = body.find("{", pm.end())
        pbody, _ = _match_brace(body, brace)
        dirn = re.search(r'\bdirection\s*:\s*"?(\w+)"?', pbody)
        func = re.search(r'\bfunction\s*:\s*"([^"]*)"', pbody)
        d = dirn.group(1) if dirn else None
        if d == "input":
            inputs.append(pname)
        elif d == "output" and func:
            outputs[pname] = func.group(1)
    return {"inputs": inputs, "outputs": outputs, "ff": is_ff}


def default_lib_path():
    root = os.environ.get("PDK_ROOT", os.path.expanduser("~/pdk"))
    return os.path.join(
        root, "sky130A/libs.ref/sky130_fd_sc_hd/lib/"
        "sky130_fd_sc_hd__tt_025C_1v80.lib")


if __name__ == "__main__":
    import sys
    lib = parse_liberty(sys.argv[1] if len(sys.argv) > 1 else default_lib_path())
    print("cells parsed:", len(lib))
    for name in ["sky130_fd_sc_hd__mux2_1", "sky130_fd_sc_hd__a2111oi_2",
                 "sky130_fd_sc_hd__o2bb2a_2"]:
        c = lib[name]
        print(name, "inputs=", c["inputs"], "outputs=", c["outputs"])
        for pin, expr in c["outputs"].items():
            f = compile_function(expr, c["inputs"])
            print("   ", pin, "=", expr)
