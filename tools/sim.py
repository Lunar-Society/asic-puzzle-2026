"""Cycle-accurate simulator over a gate-level Netlist.

Model: one `step()` == one rising clock edge.
  1. primary inputs + current flip-flop outputs (Q) + constants seed the nets
  2. all combinational cells are evaluated to a fixpoint (topological settle)
  3. each flip-flop's next Q is latched from its D (async active-low reset wins)

This is enough for the puzzle designs, whose only sequential elements are
rising-edge D flip-flops sharing one clock.
"""
from celllib import (COMB_CELLS, SEQ_CELLS, classify, base_name, POWER_PINS)


class Simulator:
    def __init__(self, netlist, verbose=False):
        self.nl = netlist
        self.comb = []      # (instance, base, inputs, out_pin, func)
        self.seq = []       # (instance, spec)
        self.unknown = []
        for inst in netlist.instances:
            kind, base = classify(inst.cell_type)
            if kind == "comb":
                inputs, out_pin, func = COMB_CELLS[base]
                self.comb.append((inst, base, inputs, out_pin, func))
            elif kind == "seq":
                self.seq.append((inst, SEQ_CELLS[base]))
            elif kind == "phys":
                pass
            else:
                self.unknown.append(inst)
        if self.unknown and verbose:
            print("WARNING unknown cells:",
                  sorted({i.cell_type for i in self.unknown}))
        # state: net driven by each flip-flop Q -> value
        self.state = {}
        for inst, spec in self.seq:
            qnet = inst.conns[spec["q"]]
            self.state[qnet] = 0
        self._const = self._find_constants()

    def _find_constants(self):
        c = {}
        for n in self.nl.nets:
            if n in ("VPWR", "VGND", "VPB", "VNB"):
                c[n] = 1 if n in ("VPWR", "VPB") else 0
            if n in ("1'b0", "1'b1"):
                c[n] = 1 if n.endswith("1") else 0
        return c

    def reset(self):
        for k in self.state:
            self.state[k] = 0

    def eval_comb(self, inputs):
        """Return dict net->value given primary `inputs` and current state."""
        val = dict(self._const)
        val.update(self.state)
        for name, v in inputs.items():
            val[name] = v
        # conb constant generators
        for inst, base, ins, out_pin, func in self.comb:
            if base == "conb":
                if "HI" in inst.conns:
                    val[inst.conns["HI"]] = 1
                if "LO" in inst.conns:
                    val[inst.conns["LO"]] = 0

        pending = [c for c in self.comb if c[1] != "conb"]
        progress = True
        while pending and progress:
            progress = False
            still = []
            for inst, base, ins, out_pin, func in pending:
                args = {}
                ready = True
                for pin in ins:
                    net = inst.conns.get(pin)
                    if net is None or net not in val:
                        ready = False
                        break
                    args[pin] = val[net]
                if not ready:
                    still.append((inst, base, ins, out_pin, func))
                    continue
                out_net = inst.conns.get(out_pin)
                if out_net is not None:
                    val[out_net] = func(**args)
                progress = True
            pending = still
        if pending:
            # combinational loop or dangling input; leave unresolved as 0
            for inst, base, ins, out_pin, func in pending:
                out_net = inst.conns.get(out_pin)
                if out_net is not None and out_net not in val:
                    val[out_net] = 0
        return val

    def step(self, inputs):
        """Advance one clock edge; return the settled net values (pre-latch)."""
        val = self.eval_comb(inputs)
        next_state = {}
        for inst, spec in self.seq:
            qnet = inst.conns[spec["q"]]
            dnet = inst.conns.get(spec["d"])
            d = val.get(dnet, 0)
            if "reset_b" in spec:
                rb = val.get(inst.conns.get(spec["reset_b"]), 1)
                if rb == 0:
                    next_state[qnet] = 0
                    continue
            if "set_b" in spec:
                sb = val.get(inst.conns.get(spec["set_b"]), 1)
                if sb == 0:
                    next_state[qnet] = 1
                    continue
            next_state[qnet] = d
        self.state.update(next_state)
        return val
