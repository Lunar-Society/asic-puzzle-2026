"""Recover register-transfer structure from the extracted gate netlist:
  - list flip-flops, and for each, the set of flops / primary inputs feeding its D
  - detect mux2-based shift-register stages (A0=hold Q, A1=shift-in, S=enable)
  - partition flops into the success checker vs the output generator
"""
import sys
from collections import defaultdict
from extract_gds import extract
from celllib import classify, SEQ_CELLS, COMB_CELLS


def build(gds):
    nl = extract(gds, verbose=False)
    drivers = {}
    for inst in nl.instances:
        k, b = classify(inst.cell_type)
        if k == "comb":
            out = COMB_CELLS[b][1]
            if out in inst.conns:
                drivers[inst.conns[out]] = ("comb", inst, b)
        elif k == "seq":
            q = SEQ_CELLS[b].get("q")
            if q in inst.conns:
                drivers[inst.conns[q]] = ("seq", inst, b)
    return nl, drivers


def main():
    gds = sys.argv[1] if len(sys.argv) > 1 else "../puzzle.gds"
    nl, drivers = build(gds)
    inputs = {p for p, d in nl.ports.items() if d == "input"}

    flops = []
    for inst in nl.instances:
        k, b = classify(inst.cell_type)
        if k == "seq":
            flops.append((inst, b))
    qnet_of = {inst.conns[SEQ_CELLS[b]["q"]]: (inst, b) for inst, b in flops}
    fid = {q: i for i, q in enumerate(sorted(qnet_of))}

    # combinational fan-in reduced to flop-Q nets and primary inputs
    memo = {}

    def sources(net, stack=()):
        if net in qnet_of or net in inputs:
            return {net}
        if net in memo:
            return memo[net]
        if net in stack:
            return set()
        d = drivers.get(net)
        if d is None or d[0] == "seq":
            return {net} if net in qnet_of else set()
        _, inst, b = d
        acc = set()
        for pin in COMB_CELLS[b][0]:
            if pin in inst.conns:
                acc |= sources(inst.conns[pin], stack + (net,))
        memo[net] = acc
        return acc

    print(f"flip-flops: {len(flops)}  (by type:)")
    from collections import Counter
    print("  ", dict(Counter(b for _, b in flops)))

    # what drives success
    ds = drivers.get("success")
    print("\n'success' driven by:", ds[2] if ds else "?",
          "type", ds[0] if ds else "?")

    # per-flop D dependencies
    print("\n=== flop next-state dependencies (D <- sources) ===")
    shift_edges = {}     # flop q -> shift-in source q (single-predecessor)
    for q in sorted(qnet_of, key=lambda x: fid[x]):
        inst, b = qnet_of[q]
        dnet = inst.conns.get(SEQ_CELLS[b].get("d", "D"))
        src = sources(dnet) if dnet else set()
        src_f = sorted((fid[s] for s in src if s in qnet_of))
        src_i = sorted(s for s in src if s in inputs)
        # single-flop predecessor (besides self) => shift chain candidate
        others = [s for s in src if s in qnet_of and s != q]
        if len(others) == 1 and (not src_i or src_i == ["I"] or
                                 set(src_i) <= {"I", "enable"}):
            shift_edges[q] = others[0]
        tag = SEQ_CELLS[b]  # noqa
        print(f"  f{fid[q]:>3}({b:<5}) <- flops={src_f} inputs={src_i}")

    # reconstruct shift chains
    print("\n=== shift-register chains (via single-predecessor D) ===")
    preds = shift_edges
    succs = defaultdict(list)
    for a, bq in preds.items():
        succs[bq].append(a)
    heads = [q for q in qnet_of if q not in preds and q in succs]
    # also heads fed directly by input I
    seen = set()
    chains = []
    for q in sorted(qnet_of, key=lambda x: fid[x]):
        if q in preds or q not in succs:
            continue
    # walk from any node with input predecessor
    def walk(start):
        chain = [start]
        cur = start
        while cur in succs and succs[cur]:
            nxt = succs[cur][0]
            if nxt in seen:
                break
            chain.append(nxt)
            seen.add(nxt)
            cur = nxt
        return chain
    for q in sorted(qnet_of, key=lambda x: fid[x]):
        inst, b = qnet_of[q]
        dnet = inst.conns.get(SEQ_CELLS[b].get("d", "D"))
        src = sources(dnet) if dnet else set()
        if "I" in src and q not in seen:
            seen.add(q)
            ch = walk(q)
            chains.append(ch)
    for ch in chains:
        print("  I -> " + " -> ".join(f"f{fid[c]}" for c in ch)
              + f"   (len {len(ch)})")
    print(f"  {len(chains)} chain(s) start from input I")


if __name__ == "__main__":
    main()
