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

## How the checker works (verified on the full netlist)

- `success` is a **pure positional bit-check (a subcube)**, not an LFSR/CRC.
  Confirmed on the full netlist: flipping any one of **121 specific input
  positions keeps success; flipping any of the other 121 breaks it**, and
  randomizing all 121 "ignored" bits keeps success (15/15 trials). The accepting
  set is affine (40/40 XOR-closure trials) precisely because it's a subcube.
- Concretely: the **first 121 input bits are ignored**; the **last 121 must
  equal a fixed 121-bit constant**. Hence 2¹²¹ accepting inputs, no unique
  password. The required constant is essentially random (Berlekamp–Massey linear
  complexity 61/121), i.e. a hardwired key, not an LFSR sequence, and it does not
  decode to ASCII.
- This resolves the 121-vs-92-flops paradox: the chip does **not** store 121
  bits. It checks each incoming bit against an expected value as it streams by
  and ANDs the result into one flag — architecture = **cycle counter +
  combinational expected-bit ROM + 1-bit accumulator flag** (matches the small
  4-bit counter groups seen in the flop dependency graph). The output generator
  is separate and updates non-linearly (ASCII decode).

## Output generator = state -> message decoder

After `enable` drops it streams an ASCII message chosen by the final state:
- `(* TWO STARS *)` on success (the answer);
- otherwise a state-keyed message: `TRY AGAIN` (default, ~99% of random inputs),
  `EMPTY SKY` (all-zeros input), `BIG BANG` (all-ones input).
- Cosmic theme throughout (sky / big bang / two stars / ad astra). More hidden
  messages may exist for other special patterns — needs selector reversal to
  enumerate exhaustively.

## Easter eggs found so far

- **Layout, layer 200 (Morse):** a hidden row of 36 narrow/wide marks
  (`INTERNAL_3`/`INTERNAL_7`) below the circuit decodes as
  **`PER ARENAM AD ASTRA`** — pun on *per aspera ad astra*, "through the **sand**
  (silicon) to the stars".
- **Output strings (message table):** `TRY AGAIN` (default fail),
  `(* TWO STARS *)` (success, OCaml comment styling), `EMPTY SKY` (all-zeros
  input), `BIG BANG` (all-ones input). Possibly more.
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
