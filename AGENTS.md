# AGENTS.md

## Cursor Cloud specific instructions

### What this repo is
This is the Jane Street ASIC reverse-engineering puzzle (see `README.md`). It is a
**data/artifact repository**, not a software application: there is no package
manifest, no build system, and nothing that runs as a long-lived service. "Running
the project" means using EDA (Electronic Design Automation) tools to inspect and
simulate the hardware artifacts:

- `puzzle.gds` / `warmup/04_final.gds` — GDSII chip layouts (binary)
- `warmup/*.v` — Verilog RTL and synthesized netlists
- `example_inputs.vcd` — example simulation waveforms

### Tooling (installed by the update script)
- **Icarus Verilog** (`iverilog`, `vvp`) — compile/simulate Verilog
- **GTKWave** (`gtkwave`) — view `.vcd` waveforms (GUI)
- **KLayout** (`klayout`) — view/inspect `.gds` layouts (GUI, and `-b` batch mode)

There is nothing to `install` from the repo itself; the EDA binaries are the only
dependencies. There are no automated tests, no linter, and no build step in this repo.

### Simulating Verilog (the core workflow)
Compile with the SystemVerilog-2012 flag (the RTL uses `always @(posedge ...)`),
then run the compiled program with `vvp`:

```
iverilog -g2012 -o out.vvp warmup/00_source.v <your_testbench>.v
vvp out.vvp
```

Non-obvious gotchas learned while writing a testbench for `warmup/00_source.v`:
- The design has **serial** inputs `A`/`B` shifted into two 8-bit shift registers over
  8 enabled clocks; feed bits **MSB-first** so the first bit lands at bit 7.
- `success` (`S`) asserts when `a_reg + b_reg == 496` (the internal `sum` is 9-bit).
  If you add `a_reg + b_reg` in a testbench `$display`, the operands are 8-bit and the
  print will wrap to 240 — that is a display artifact, not a design bug; trust `S`.
- Drive stimulus on `negedge` and drop `en` on a `negedge` too. Writing `en`/inputs on
  the same `posedge` the register samples them causes a read/write race and drops a bit.
- The synthesized netlists (`warmup/01_netlist.v`, `02_...`) instantiate standard-cell
  primitives and are **not** self-contained; they need a cell library to simulate, so
  simulate `00_source.v` (or your reverse-engineered RTL) directly.

### Viewing layouts / waveforms
- GUI viewers (`klayout puzzle.gds`, `gtkwave example_inputs.vcd`) need a display. In this
  cloud VM use the Desktop pane; GUI apps do not run in a plain SSH/shell context.
- KLayout also has a headless batch mode (`klayout -b -r <script.py>`) using its bundled
  `pya` Python API — handy for scripted inspection/rendering without a display.
