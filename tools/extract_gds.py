"""Recover a gate-level Netlist from a GDS layout by tracing metal connectivity.

Approach (sky130 layer numbers):
  * metal layers  li1=67, met1=68, met2=69, met3=70, met4=71, met5=72
    (drawing datatype 20, pin datatype 16 both count as conductor)
  * via cuts on datatype 44 of layer m connect metal m with metal m+1
    (67/44=mcon li1->met1, 68/44=via met1->met2, 69/44 met2->met3, ...)

Algorithm:
  1. flatten geometry to absolute coords; per metal layer, union all shapes into
     connected regions -> one node per region.
  2. for every via cut, union the region below and the region above at its centre.
  3. every standard-cell instance keeps its known cell type (named sub-cell) and
     its pin label positions; map each pin to the li1 region containing it -> net.
  4. name nets from top-level port / power labels; auto-name the rest.

Instance and net names are NOT in the layout, so they are synthesised; the
recovered netlist is validated behaviourally through its ports.
"""
import math
import gdstk
from netlist import Netlist, Instance
from celllib import classify, POWER_PINS

METALS = [67, 68, 69, 70, 71, 72]
METAL_DT = {20, 16}
CUT_DT = 44
# cut layer m bridges metal m and metal m+1
CUT_BRIDGE = {67: (67, 68), 68: (68, 69), 69: (69, 70), 70: (70, 71), 71: (71, 72)}

PORT_NAMES = {"A", "B", "S", "clk", "en", "rst_n", "I", "O", "success",
              "input", "enable", "clock"}
PIN_LABEL_LAYER = 67   # signal pins are labelled on li1


class UF:
    def __init__(self):
        self.p = {}

    def find(self, x):
        self.p.setdefault(x, x)
        r = x
        while self.p[r] != r:
            r = self.p[r]
        while self.p[x] != r:
            self.p[x], x = r, self.p[x]
        return r

    def union(self, a, b):
        ra, rb = self.find(a), self.find(b)
        if ra != rb:
            self.p[ra] = rb


def _transform(pt, origin, rotation, x_reflection, mag):
    x, y = pt
    if x_reflection:
        y = -y
    x *= mag
    y *= mag
    if rotation:
        c, s = math.cos(rotation), math.sin(rotation)
        x, y = x * c - y * s, x * s + y * c
    return (x + origin[0], y + origin[1])


class LayerIndex:
    """Merged regions on one layer with point-location by bounding box."""
    def __init__(self, layer, polygons):
        merged = gdstk.boolean(polygons, [], "or", layer=layer) if polygons else []
        self.layer = layer
        self.regions = merged
        self.bboxes = [p.bounding_box() for p in merged]

    def region_at(self, x, y, tol=0.02):
        cands = []
        for i, bb in enumerate(self.bboxes):
            if bb is None:
                continue
            (x0, y0), (x1, y1) = bb
            if x0 - tol <= x <= x1 + tol and y0 - tol <= y <= y1 + tol:
                cands.append(i)
        for i in cands:
            if self.regions[i].contain((x, y)):
                return i
        # boundary / grid tolerance fallback: nudge around the point
        for dx in (-0.005, 0.005, 0, 0):
            for dy in (0, 0, -0.005, 0.005):
                for i in cands:
                    if self.regions[i].contain((x + dx, y + dy)):
                        return i
        # last resort: nearest region centre among candidates
        if cands:
            best, bd = None, 1e18
            for i in cands:
                (x0, y0), (x1, y1) = self.bboxes[i]
                cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
                d = (cx - x) ** 2 + (cy - y) ** 2
                if d < bd:
                    bd, best = d, i
            return best
        return None


def extract(gds_path, top_name=None, verbose=True):
    lib = gdstk.read_gds(gds_path)
    top = None
    if top_name:
        top = {c.name: c for c in lib.cells}[top_name]
    else:
        tops = lib.top_level()
        top = tops[0]
    if verbose:
        print(f"top cell: {top.name}")

    # --- 1. per-layer merged regions ---------------------------------------
    layer_polys = {L: [] for L in METALS}
    all_polys = top.get_polygons(depth=None, include_paths=True)
    cut_polys = {m: [] for m in CUT_BRIDGE}
    for p in all_polys:
        if p.layer in layer_polys and p.datatype in METAL_DT:
            layer_polys[p.layer].append(p)
        elif p.datatype == CUT_DT and p.layer in cut_polys:
            cut_polys[p.layer].append(p)

    idx = {L: LayerIndex(L, layer_polys[L]) for L in METALS}
    if verbose:
        for L in METALS:
            print(f"  layer {L}: {len(idx[L].regions)} regions, "
                  f"{len(layer_polys[L])} raw shapes")

    uf = UF()
    for L in METALS:
        for i in range(len(idx[L].regions)):
            uf.find((L, i))

    # --- 2. stitch layers through via cuts ---------------------------------
    stitched = 0
    for m, cuts in cut_polys.items():
        lo, hi = CUT_BRIDGE[m]
        for cut in cuts:
            (x0, y0), (x1, y1) = cut.bounding_box()
            cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
            rlo = idx[lo].region_at(cx, cy)
            rhi = idx[hi].region_at(cx, cy)
            if rlo is not None and rhi is not None:
                uf.union((lo, rlo), (hi, rhi))
                stitched += 1
    if verbose:
        total_cuts = sum(len(v) for v in cut_polys.values())
        print(f"  vias stitched: {stitched}/{total_cuts}")

    # --- 3. name nets from labels ------------------------------------------
    net_name = {}   # root -> name

    def name_region_on_layer(text, x, y, layer):
        r = idx[layer].region_at(x, y)
        if r is None:
            return False
        net_name[uf.find((layer, r))] = text
        return True

    named = 0
    for lab in top.labels:
        t = lab.text
        x, y = lab.origin
        if t in POWER_PINS:
            for L in (72, 71, 68, 67, 69, 70):
                if name_region_on_layer(t, x, y, L):
                    named += 1
                    break
        elif t in PORT_NAMES:
            # try the label's own layer first, then others
            order = [lab.layer] + [L for L in (70, 69, 68, 67, 71, 72)
                                   if L != lab.layer]
            for L in order:
                if L in idx and name_region_on_layer(t, x, y, L):
                    named += 1
                    break
    if verbose:
        print(f"  named nets from labels: {named} "
              f"({[l.text for l in top.labels]})")

    # --- 4. per-instance pins ----------------------------------------------
    nl = Netlist(module=top.name)
    inst_counter = {}
    pin_hit = pin_miss = 0
    for ref in top.references:
        ctype = ref.cell.name
        kind, base = classify(ctype)
        if kind == "unknown" and (base.startswith("via") or
                                  ctype.startswith("VIA")):
            continue
        if ctype.startswith("VIA"):
            continue
        n = inst_counter.get(base, 0)
        inst_counter[base] = n + 1
        inst_name = f"u_{base}_{n}"
        conns = {}
        # gather pin labels of this cell (skip power/well pins)
        seen_pins = {}
        for lab in ref.cell.labels:
            pin = lab.text
            if pin in POWER_PINS or lab.layer != PIN_LABEL_LAYER:
                continue
            # a pin may have several label dots; take the first that maps
            if pin in conns:
                continue
            ax, ay = _transform(lab.origin, ref.origin, ref.rotation,
                                ref.x_reflection, ref.magnification or 1.0)
            r = idx[PIN_LABEL_LAYER].region_at(ax, ay)
            if r is None:
                pin_miss += 1
                continue
            root = uf.find((PIN_LABEL_LAYER, r))
            conns[pin] = root
            pin_hit += 1
        nl.instances.append(Instance(ctype, inst_name, conns))

    if verbose:
        print(f"  pins mapped: {pin_hit} hit, {pin_miss} missed")

    # --- 5. finalise net names ---------------------------------------------
    root_final = {}
    auto = 0
    for inst in nl.instances:
        for pin, root in list(inst.conns.items()):
            if root not in root_final:
                if root in net_name:
                    root_final[root] = net_name[root]
                else:
                    root_final[root] = f"n{auto}"
                    auto += 1
            inst.conns[pin] = root_final[root]
            nl.add_net(root_final[root])
    # ports
    for nm in set(net_name.values()):
        pass
    for root, nm in net_name.items():
        if nm in ("A", "B", "I", "input", "serial_in"):
            nl.ports[nm] = "input"
        elif nm in ("clk", "clock", "en", "enable", "rst_n"):
            nl.ports[nm] = "input"
        elif nm in ("S", "success"):
            nl.ports[nm] = "output"
        elif nm.startswith("O") or nm == "O":
            nl.ports[nm] = "output"
    for nm in net_name.values():
        nl.add_net(nm)
    return nl


if __name__ == "__main__":
    import sys
    from collections import Counter
    path = sys.argv[1] if len(sys.argv) > 1 else "warmup/04_final.gds"
    nl = extract(path)
    print("module:", nl.module)
    print("ports:", nl.ports)
    print("#instances:", len(nl.instances), "#nets:", len(nl.nets))
    for k, v in nl.summary().items():
        print(f"  {v:4d}  {k}")
