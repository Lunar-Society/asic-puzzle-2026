"""Logic definitions for the sky130 standard cells used in the puzzle designs.

Each combinational cell is described by its input pin names, its single output
pin name, and a pure Python function computing the output from the inputs.
Sequential cells (flip-flops) and physical-only cells (fill/tap/decap/clkbuf)
are handled separately by the simulator.

Pin directions and boolean functions follow the sky130_fd_sc_hd datasheets.
The adder network in the warm-up is an exhaustive check on these definitions:
if any inverting-input cell (a21bo/a21boi/o21bai/and4bb) were wrong, the
extracted/parsed netlist would not reproduce a+b for all 65536 input pairs.
"""

# name (base, drive-strength suffix stripped) ->
#   (input_pins, output_pin, function(**inputs) -> 0/1)
COMB_CELLS = {
    "nand2":  (["A", "B"],        "Y", lambda A, B: 1 - (A & B)),
    "nand3":  (["A", "B", "C"],   "Y", lambda A, B, C: 1 - (A & B & C)),
    "and2":   (["A", "B"],        "X", lambda A, B: A & B),
    "and3":   (["A", "B", "C"],   "X", lambda A, B, C: A & B & C),
    "and4":   (["A", "B", "C", "D"], "X", lambda A, B, C, D: A & B & C & D),
    # and4bb: two inverted inputs A_N, B_N
    "and4bb": (["A_N", "B_N", "C", "D"], "X",
               lambda A_N, B_N, C, D: (1 - A_N) & (1 - B_N) & C & D),
    "or2":    (["A", "B"],        "X", lambda A, B: A | B),
    "or3":    (["A", "B", "C"],   "X", lambda A, B, C: A | B | C),
    "nor2":   (["A", "B"],        "Y", lambda A, B: 1 - (A | B)),
    "nor3":   (["A", "B", "C"],   "Y", lambda A, B, C: 1 - (A | B | C)),
    "xor2":   (["A", "B"],        "X", lambda A, B: A ^ B),
    "xnor2":  (["A", "B"],        "Y", lambda A, B: 1 - (A ^ B)),
    "inv":    (["A"],             "Y", lambda A: 1 - A),
    "buf":    (["A"],             "X", lambda A: A),
    "clkbuf": (["A"],             "X", lambda A: A),
    "conb":   ([],                "HI", lambda: 1),  # also drives LO=0 (special-cased)
    # AND-OR / OR-AND compound gates
    "a21o":   (["A1", "A2", "B1"],       "X",
               lambda A1, A2, B1: (A1 & A2) | B1),
    "a31o":   (["A1", "A2", "A3", "B1"], "X",
               lambda A1, A2, A3, B1: (A1 & A2 & A3) | B1),
    "a21bo":  (["A1", "A2", "B1_N"],     "X",
               lambda A1, A2, B1_N: (A1 & A2) | (1 - B1_N)),
    "a21boi": (["A1", "A2", "B1_N"],     "Y",
               lambda A1, A2, B1_N: 1 - ((A1 & A2) | (1 - B1_N))),
    "o21bai": (["A1", "A2", "B1_N"],     "Y",
               lambda A1, A2, B1_N: 1 - ((A1 | A2) & (1 - B1_N))),
    "o21ai":  (["A1", "A2", "B1"],       "Y",
               lambda A1, A2, B1: 1 - ((A1 | A2) & B1)),
    "mux2":   (["A0", "A1", "S"],        "X",
               lambda A0, A1, S: A1 if S else A0),
}

# Sequential cells: rising-edge D flip-flops. Value is a spec dict.
# reset_pin active-low async reset (RESET_B), set_pin active-low async set.
SEQ_CELLS = {
    "dfrtp": {"clk": "CLK", "d": "D", "q": "Q", "reset_b": "RESET_B"},
    "dfstp": {"clk": "CLK", "d": "D", "q": "Q", "set_b": "SET_B"},
    "dfxtp": {"clk": "CLK", "d": "D", "q": "Q"},
    "dfrtn": {"clk": "CLK_N", "d": "D", "q": "Q", "reset_b": "RESET_B"},
}

# Cells with no logical behaviour (physical fill / power).  Ignored by the sim.
PHYSICAL_CELLS = {
    "decap", "tapvpwrvgnd", "tap", "fill", "diode", "fakediode", "antenna",
}


def _load_from_liberty():
    """Extend/override COMB_CELLS with every single-output combinational cell
    defined in the sky130 Liberty, so the full puzzle's cell set is covered
    without hand-coding. Silently no-ops if the PDK is unavailable."""
    try:
        import liberty
        path = liberty.default_lib_path()
        cells = liberty.parse_liberty(path)
    except Exception as e:  # noqa: BLE001 - optional dependency on the PDK
        return 0
    added = 0
    for name, spec in cells.items():
        base = base_name(name)
        if base in SEQ_CELLS or base in PHYSICAL_CELLS or base == "conb":
            continue
        if spec["ff"]:
            continue
        outs = spec["outputs"]
        if len(outs) != 1 or not spec["inputs"]:
            continue
        out_pin, expr = next(iter(outs.items()))
        try:
            func = liberty.compile_function(expr, spec["inputs"])
        except Exception:  # noqa: BLE001
            continue
        COMB_CELLS[base] = (list(spec["inputs"]), out_pin, func)
        added += 1
    return added

POWER_PINS = {"VPWR", "VGND", "VPB", "VNB", "VNW", "VPW"}


def base_name(cell_type: str) -> str:
    """Strip the 'sky130_fd_sc_hd__' prefix and the trailing drive strength.

    'sky130_fd_sc_hd__a21bo_2' -> 'a21bo';  'sky130_fd_sc_hd__and4bb_2' -> 'and4bb'
    """
    n = cell_type
    for pref in ("sky130_fd_sc_hd__", "sky130_fd_sc_hs__", "sky130_fd_sc_ms__"):
        if n.startswith(pref):
            n = n[len(pref):]
            break
    # strip a single trailing _<digits> drive strength
    if "_" in n:
        head, tail = n.rsplit("_", 1)
        if tail.isdigit():
            n = head
    return n


def classify(cell_type: str):
    """Return ('comb'|'seq'|'phys'|'unknown', base_name)."""
    b = base_name(cell_type)
    if b in SEQ_CELLS:
        return "seq", b
    if b in PHYSICAL_CELLS:
        return "phys", b
    if b in COMB_CELLS:
        return "comb", b
    return "unknown", b


# Populate COMB_CELLS from the Liberty (needs base_name/classify defined above).
_LIBERTY_CELLS_LOADED = _load_from_liberty()
