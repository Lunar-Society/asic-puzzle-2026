# ASIC puzzle — working notes

Internal progress/status notes (facts and results), **not** the submission
write-up. The final write-up should be written by hand, not generated.

## Goal

Reverse-engineer the chip in `puzzle.gds`: recover a netlist from the layout,
figure out what it does, find the input that drives `success` high, and read
the answer string the output generator emits.

## Toolchain (all under `tools/`)

```
GDS ──extract_gds──▶ gate-level Netlist ──sim.py / Icarus──▶ waveforms
                          │
                          └────solve_puzzle (z3 BMC)──▶ input ──▶ output string
```

- `extract_gds.py` — netlist from GDS geometry: per-layer shape unioning for
  nets, via cuts to stitch metal layers, standard-cell pin labels to attach
  cells to nets.
- `liberty.py` + `celllib.py` — every cell's boolean function auto-derived from
  the sky130 Liberty (works for int sim and z3 alike). Flip-flops handled
  structurally.
- `netlist.py` — IR, Verilog parser + bus-aware writer, success fan-in cone.
- `sim.py` — cycle-accurate simulator (cross-checked vs Icarus + real models).
- `vcd_replay.py` — replay the example VCD stimulus and self-check outputs.
- `solve_puzzle.py` — unroll the success cone over the VCD clock schedule; z3
  finds an input driving `success` high.
- `gen_solution_tb.py` — replay a candidate input on the full netlist (real
  sky130 models) to confirm `success` and read the O output string.
- `forced_bits.py`, `analyze_check.py`, `recover_arch.py` — analysis.

## Validation

Warm-up (has ground truth at every stage):
- extraction 4294/4294 vias, 285/285 pins, 0 misses; extracted netlist
  behaviourally identical to reference; Icarus + real models 221/221 pass;
  SAT recovers exactly the 15 `A+B==496` inputs.

Full puzzle:
- extraction **33323/33323 vias, 2777/2777 pins, 0 misses**; ports
  `I, O[0..7], clk, enable, rst_n, success`; 1654 instances / 741 nets.
- extracted netlist reproduces the example VCD's `O`/`success` **exactly
  (624/624)** via Icarus + real sky130 models.

## Protocol (from the VCD)

Reset released at posedge 3, then **242 serial bits** clocked in on `I` while
`enable=1`, then `enable` drops and the output generator streams a verdict on
`O[7:0]` (one byte/cycle). 92 flip-flops total, so the 242 bits are processed
by an evolving state machine (not just stored).

## Solve + answer

- z3 finds a satisfying 242-bit input in ~22 s (over the success cone:
  405 gates + 79 flops). Verified in the full netlist: `success` asserts and the
  output generator emits the answer.
- **Answer string (success output): `(* TWO STARS *)`** (fail output is
  `TRY AGAIN`). Stable across 3 independent satisfying inputs.

## Key insight: the checker is linear

- Only **121 of 242** input bits are forced by `success` (the *last* bits shifted
  in); the first 121 are don't-cares. Hence 2¹²¹ accepting inputs — no unique
  password.
- The **accepting input set is an affine subspace over GF(2)** (XOR-combinations
  of solutions still succeed). So `success = (linear signature of input ==
  hidden constant)` — LFSR/CRC-style. The output-generator flops update
  non-linearly (they decode ASCII).
- Open: the success fan-in cone (79 flops) over-approximates the true support
  (~28 behave linearly); need to isolate the real checker registers.

## Easter eggs found so far

- **Layout, layer 200 (Morse):** a hidden row of 36 narrow/wide marks
  (`INTERNAL_3`/`INTERNAL_7`) below the circuit decodes as
  **`PER ARENAM AD ASTRA`** — pun on *per aspera ad astra*, "through the **sand**
  (silicon) to the stars".
- **Output strings:** `TRY AGAIN` (fail), `(* TWO STARS *)` (success, OCaml
  comment styling), `EMPTY SKY` (appears when `enable` drops mid-load).
- **VCD:** timestamp `Sat Dec 31 23:59:60 2016` (the real 2016 leap second);
  `$version` reads "Leave no stone unturned!".
- **To verify:** odd labels inside the `conb_1` cell (`no_jumper_check`,
  `resistive_li1_ok`) — check against a pristine PDK cell.

## Next steps

1. Recover register-transfer architecture (shift register, LFSR checker, output
   generator) — block diagram + feedback polynomial + target constant.
2. Extract the exact GF(2) system `M·input = b` (rank 121) behind `success`.
3. Enumerate every output-generator message and what selects each.
4. Finish egg hunt: diff every cell vs pristine sky130 GDS; scan all annotation
   layers; re-read repo files.
