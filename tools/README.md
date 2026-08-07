# ASIC puzzle toolchain

A GDS → netlist → simulate → solve pipeline, validated end-to-end on the
warm-up design (two 8-bit serial shift registers + adder + `A+B==496`
comparator).

## Pipeline

```
GDS layout ──extract_gds.py──▶ gate-level Netlist ──sim.py──▶ cycle sim
                                     │
                                     └────────────sat_solve.py──▶ winning input
```

- `celllib.py` — logic functions + pin directions for the sky130 standard
  cells used (nand/and/or/xor, AND-OR compounds, `mux2`, `dfrtp` flip-flop, …).
- `netlist.py` — the `Netlist` IR and a parser for structural Verilog netlists.
- `extract_gds.py` — recovers a netlist from a GDS by tracing metal geometry:
  per-layer shape unioning for nets, via cuts (datatype 44) to stitch layers,
  and standard-cell pin labels (li1, layer 67) to attach cells to nets.
- `sim.py` — cycle-accurate simulator (one `step()` = one clock edge).
- `sat_solve.py` — unrolls the sequential netlist over N cycles and uses z3 to
  find input sequences driving `success` high (bounded model checking).

## Reproduce the warm-up results

```bash
pip install gdstk z3-solver

python3 tools/test_warmup.py warmup/01_netlist.v   # sim vs known A+B==496
python3 tools/validate_extract.py                  # extracted GDS netlist == reference
python3 tools/sat_solve.py warmup/04_final.gds     # SAT recovers all 15 A+B==496 inputs
```

All three report PASS. The extractor stitches 4294/4294 vias and maps
285/285 cell pins with no misses; the SAT step recovers exactly the 15
`A+B==496` pairs without being told the rule.
