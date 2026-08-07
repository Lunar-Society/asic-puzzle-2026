#!/usr/bin/env python3
"""Extract a DEF-equivalent description (placements + pins + net connectivity)
from a final GDS, and check it against a reference DEF.

Usage:
    python3 gds_extract.py extract <design.gds> [--top TOPCELL] -o out.json
    python3 gds_extract.py compare out.json <reference.def>

The extracted JSON contains:
  - components: [{cell, x, y, orient}]        (x, y in DEF dbu, lower-left corner)
  - pins:       [{name, x, y, layer}]
  - nets:       [[endpoint, ...], ...]         endpoint = "PIN:<name>" or
                                               "<cell>@<x>,<y>:<pin>"

Net names and instance names are not recoverable from the GDS; nets are
identified purely by their endpoint sets, keyed on cell type + placement.
"""

import argparse
import json
import math
import re
import sys
from collections import defaultdict

import gdstk
import numpy as np
from shapely.geometry import Polygon, Point
from shapely.strtree import STRtree

DBU_PER_UM = 1000

# sky130 GDS layer numbers for the routing stack, bottom to top.
ROUTING_LAYERS = [67, 68, 69, 70, 71, 72]  # li1, met1..met5
DRAWING_DT = 20
PIN_DT = 16
LABEL_TT = 5

POWER_NAMES = {"VPWR", "VGND", "VPB", "VNB", "VDD", "GND"}

# Layers whose bbox defines the cell's placement footprint (PR boundary).
BOUNDARY_LAYERS = [(81, 4), (235, 4)]


class UnionFind:
    def __init__(self, n):
        self.parent = list(range(n))

    def find(self, a):
        while self.parent[a] != a:
            self.parent[a] = self.parent[self.parent[a]]
            a = self.parent[a]
        return a

    def union(self, a, b):
        ra, rb = self.find(a), self.find(b)
        if ra != rb:
            self.parent[rb] = ra


def transform_pts(pts, origin, rotation, x_reflection):
    pts = np.asarray(pts, dtype=float)
    if x_reflection:
        pts = pts * [1, -1]
    if rotation:
        c, s = math.cos(rotation), math.sin(rotation)
        pts = pts @ np.array([[c, s], [-s, c]])
    return pts + origin


def cell_shapes(cell, layer_dt_pairs):
    """All polygons (including converted paths) of a cell on given (layer, dt)."""
    out = []
    for p in cell.polygons:
        if (p.layer, p.datatype) in layer_dt_pairs:
            out.append(p.points)
    for p in cell.paths:
        if (p.layers[0], p.datatypes[0]) in layer_dt_pairs:
            for poly in p.to_polygons():
                out.append(poly.points)
    return out


def merge_touching(geoms, uf, ids):
    """Union-find merge of geometries that intersect, per call."""
    if not geoms:
        return
    tree = STRtree(geoms)
    a_idx, b_idx = tree.query(geoms, predicate="intersects")
    for i, j in zip(a_idx, b_idx):
        if i < j:
            uf.union(ids[i], ids[j])


def cell_pin_blobs(cell):
    """Group a stdcell's conductor geometry into electrically connected blobs
    and name them by pin labels. A sky130 pin may consist of several disjoint
    li1 pieces tied together inside the cell through poly, so connectivity is
    traced across poly(66) -licon-> li1(67) -mcon-> met1(68).

    Returns [(pin_name_or_None, [(layer, poly_pts), ...])] where only the
    li1/met1 shapes are kept (the layers top-level routing can contact)."""
    poly = cell_shapes(cell, {(66, DRAWING_DT), (66, PIN_DT)})
    li1 = cell_shapes(cell, {(67, DRAWING_DT), (67, PIN_DT)})
    met1 = cell_shapes(cell, {(68, DRAWING_DT), (68, PIN_DT)})
    licon = cell_shapes(cell, {(66, 44)})
    mcon = cell_shapes(cell, {(67, 44)})

    shapes = [("poly", s) for s in poly] + [("li1", s) for s in li1] + \
             [("met1", s) for s in met1]
    geoms = [Polygon(s) for _, s in shapes]
    idx = {"poly": [], "li1": [], "met1": []}
    for i, (lay, _) in enumerate(shapes):
        idx[lay].append(i)

    uf = UnionFind(len(geoms))
    for lay in idx:
        merge_touching([geoms[i] for i in idx[lay]], uf, idx[lay])

    def merge_via(cut_shapes, lower_ids, upper_ids):
        for cut in cut_shapes:
            g = Polygon(cut)
            lo = [i for i in lower_ids if geoms[i].intersects(g)]
            hi = [i for i in upper_ids if geoms[i].intersects(g)]
            for a in lo:
                for b in hi:
                    uf.union(a, b)

    merge_via(licon, idx["poly"], idx["li1"])
    merge_via(mcon, idx["li1"], idx["met1"])

    blobs = defaultdict(list)
    for i in range(len(shapes)):
        blobs[uf.find(i)].append(i)

    labels = [(l.text, l.layer, Point(l.origin)) for l in cell.labels
              if l.layer in (67, 68) and l.texttype == LABEL_TT]
    layer_num = {"li1": 67, "met1": 68}
    result = []
    for members in blobs.values():
        name = None
        for text, llayer, pt in labels:
            if any(geoms[i].distance(pt) < 1e-6 for i in members
                   if shapes[i][0] != "poly"):
                name = text
                break
        kept = [(layer_num[shapes[i][0]], shapes[i][1]) for i in members
                if shapes[i][0] != "poly"]
        if kept:
            result.append((name, kept))
    return result


def cell_footprint(cell):
    for ld in BOUNDARY_LAYERS:
        pts = cell_shapes(cell, {ld})
        if pts:
            allp = np.vstack(pts)
            return allp.min(axis=0), allp.max(axis=0)
    bb = cell.bounding_box()
    return np.array(bb[0]), np.array(bb[1])


def orient_name(rotation, x_reflection):
    deg = round(math.degrees(rotation)) % 360
    table = {(False, 0): "N", (False, 90): "W", (False, 180): "S",
             (False, 270): "E", (True, 0): "FS", (True, 90): "FE",
             (True, 180): "FN", (True, 270): "FW"}
    return table[(x_reflection, deg)]


def extract(gds_path, top_name=None):
    lib = gdstk.read_gds(gds_path)
    tops = lib.top_level()
    if top_name:
        top = next(c for c in lib.cells if c.name == top_name)
    else:
        top = tops[0]

    pin_blob_cache = {}
    footprint_cache = {}

    geoms = []          # shapely geoms in the connectivity soup
    layer_of = []       # routing layer per geom
    tag_of = []         # None | ("pin", inst_key, pin_name)
    components = []

    def add_geom(pts, layer, tag=None):
        geoms.append(Polygon(pts))
        layer_of.append(layer)
        tag_of.append(tag)
        return len(geoms) - 1

    # Top-level routing geometry (drawing + pin shapes on all routing layers).
    for layer in ROUTING_LAYERS:
        for pts in cell_shapes(top, {(layer, DRAWING_DT), (layer, PIN_DT)}):
            add_geom(pts, layer)

    uf_pending = []  # pairs of geom ids to union unconditionally

    for ref in top.references:
        cname = ref.cell.name
        if cname.startswith("VIA_"):
            # A via cell electrically joins everything it contains.
            ids = []
            for layer in ROUTING_LAYERS:
                for pts in cell_shapes(ref.cell, {(layer, DRAWING_DT)}):
                    tp = transform_pts(pts, ref.origin, ref.rotation,
                                       ref.x_reflection)
                    ids.append(add_geom(tp, layer))
            for a, b in zip(ids, ids[1:]):
                uf_pending.append((a, b))
            continue

        # Standard cell: record placement, add its li1 pin blobs.
        if cname not in pin_blob_cache:
            pin_blob_cache[cname] = cell_pin_blobs(ref.cell)
            footprint_cache[cname] = cell_footprint(ref.cell)

        lo, hi = footprint_cache[cname]
        corners = transform_pts([lo, hi, [lo[0], hi[1]], [hi[0], lo[1]]],
                                ref.origin, ref.rotation, ref.x_reflection)
        ll = corners.min(axis=0)
        x, y = int(round(ll[0] * DBU_PER_UM)), int(round(ll[1] * DBU_PER_UM))
        inst_key = f"{cname}@{x},{y}"
        components.append({"cell": cname, "x": x, "y": y,
                           "orient": orient_name(ref.rotation,
                                                 ref.x_reflection)})

        for pin_name, shapes in pin_blob_cache[cname]:
            if pin_name in POWER_NAMES:
                continue
            tag = ("pin", inst_key, pin_name) if pin_name else None
            ids = []
            for layer, pts in shapes:
                tp = transform_pts(pts, ref.origin, ref.rotation,
                                   ref.x_reflection)
                ids.append(add_geom(tp, layer, tag))
            for a, b in zip(ids, ids[1:]):
                uf_pending.append((a, b))

    # Connectivity: same-layer touching shapes plus explicit via/pin merges.
    uf = UnionFind(len(geoms))
    for a, b in uf_pending:
        uf.union(a, b)
    by_layer = defaultdict(list)
    for i, layer in enumerate(layer_of):
        by_layer[layer].append(i)
    for layer, ids in by_layer.items():
        merge_touching([geoms[i] for i in ids], uf, ids)

    # Top-level pin labels name their nets and become PIN endpoints.
    pins = []
    net_endpoints = defaultdict(set)
    for i, tag in enumerate(tag_of):
        if tag is not None:
            net_endpoints[uf.find(i)].add(f"{tag[1]}:{tag[2]}")

    label_index = defaultdict(list)
    for i, layer in enumerate(layer_of):
        label_index[layer].append(i)
    for label in top.labels:
        if label.layer not in ROUTING_LAYERS or label.text in POWER_NAMES:
            continue
        pt = Point(label.origin)
        for i in label_index[label.layer]:
            if geoms[i].distance(pt) < 1e-6:
                net_endpoints[uf.find(i)].add(f"PIN:{label.text}")
                pins.append({"name": label.text,
                             "x": int(round(label.origin[0] * DBU_PER_UM)),
                             "y": int(round(label.origin[1] * DBU_PER_UM)),
                             "layer": label.layer})
                break

    nets = [sorted(eps) for eps in net_endpoints.values() if len(eps) >= 2]
    return {"components": components, "pins": pins, "nets": nets}


# --------------------------------------------------------------------------
# Reference DEF parsing and comparison
# --------------------------------------------------------------------------

def parse_def(def_path):
    text = open(def_path).read()
    comp_sec = re.search(r"^COMPONENTS \d+ ;(.*?)^END COMPONENTS", text,
                         re.S | re.M).group(1)
    components = {}
    for m in re.finditer(r"-\s+(\S+)\s+(\S+)\s+\+\s+(?:SOURCE \S+ \+ )?"
                         r"(?:PLACED|FIXED)\s+\(\s*(-?\d+)\s+(-?\d+)\s*\)\s+(\S+)",
                         comp_sec):
        name, cell, x, y, orient = m.groups()
        components[name] = {"cell": cell, "x": int(x), "y": int(y),
                            "orient": orient}

    nets_sec = re.search(r"^NETS \d+ ;(.*?)^END NETS", text,
                         re.S | re.M).group(1)
    nets = []
    for entry in re.split(r"\s;\s", nets_sec):
        m = re.search(r"-\s+(\S+)((?:\s*\(\s*\S+\s+\S+\s*\))+)", entry)
        if not m:
            continue
        name, conns = m.group(1), m.group(2)
        eps = set()
        for cm in re.finditer(r"\(\s*(\S+)\s+(\S+)\s*\)", conns):
            inst, pin = cm.groups()
            if inst == "PIN":
                eps.add(f"PIN:{pin}")
            else:
                c = components[inst]
                eps.add(f"{c['cell']}@{c['x']},{c['y']}:{pin}")
        nets.append((name, sorted(eps)))
    return components, nets


def compare(extracted_json, def_path):
    ext = json.load(open(extracted_json))
    ref_components, ref_nets = parse_def(def_path)

    ok = True
    mine = sorted((c["cell"], c["x"], c["y"], c["orient"])
                  for c in ext["components"])
    theirs = sorted((c["cell"], c["x"], c["y"], c["orient"])
                    for c in ref_components.values())
    if mine == theirs:
        print(f"COMPONENTS: MATCH ({len(mine)} placements)")
    else:
        ok = False
        ms, ts = set(mine), set(theirs)
        print(f"COMPONENTS: MISMATCH ({len(mine)} vs {len(theirs)})")
        for x in sorted(ts - ms)[:10]:
            print(f"  missing from extraction: {x}")
        for x in sorted(ms - ts)[:10]:
            print(f"  extra in extraction:     {x}")

    mine_nets = {frozenset(n) for n in ext["nets"]}
    ref_net_sets = {frozenset(eps): name for name, eps in ref_nets}
    missing = set(ref_net_sets) - mine_nets
    extra = mine_nets - set(ref_net_sets)
    if not missing and not extra:
        print(f"NETS: MATCH ({len(mine_nets)} nets, "
              f"{sum(len(n) for n in mine_nets)} endpoints)")
    else:
        ok = False
        print(f"NETS: MISMATCH ({len(mine_nets)} extracted vs "
              f"{len(ref_net_sets)} reference)")
        for n in sorted(missing, key=lambda s: ref_net_sets[s])[:10]:
            print(f"  reference net {ref_net_sets[n]!r} not matched: "
                  f"{sorted(n)}")
        for n in list(extra)[:10]:
            print(f"  extracted net with no reference match: {sorted(n)}")
    return ok


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    sub = ap.add_subparsers(dest="cmd", required=True)
    e = sub.add_parser("extract")
    e.add_argument("gds")
    e.add_argument("--top")
    e.add_argument("-o", "--output", required=True)
    c = sub.add_parser("compare")
    c.add_argument("json")
    c.add_argument("def_file")
    args = ap.parse_args()

    if args.cmd == "extract":
        result = extract(args.gds, args.top)
        json.dump(result, open(args.output, "w"), indent=1)
        print(f"{len(result['components'])} components, "
              f"{len(result['pins'])} pins, {len(result['nets'])} nets "
              f"-> {args.output}")
    else:
        sys.exit(0 if compare(args.json, args.def_file) else 1)


if __name__ == "__main__":
    main()
