#!/usr/bin/env python3
"""Mizare Serif - one variable family for mixed Chinese/Latin setting.

Sources (both SIL OFL 1.1, see the name table for the notices):
  SourceSerif4[opsz,wght].ttf    Latin/Greek/Cyrillic, opsz pinned at its 20 default
  NotoSerifSC-Han100[wght].ttf   CJK, already weight-shifted
                                 (wght 500 renders Noto@600, 900 stays Noto@900)

Output: MizareSerif[wght].ttf, a single wght axis 200..900, default 400.

Why not varLib.merge
--------------------
A merged variable font has one avar table, i.e. one map from nominal weight to
design coordinate shared by every glyph.  The two sources disagree about that
map (Source has avar kinks at w=300/600/700, Noto at w=300..700 step 100).  The
Han response is affine in *Noto's* design coordinate, so if the merged font
keeps Source's coordinate, Han stops being affine and needs 7 gvar regions per
glyph - about 70 MB.  This build instead chooses the design coordinate

    u(w) = (dNoto(w) - dNoto(400)) / (dNoto(900) - dNoto(400))    w >= 400
    u(w) = (dNoto(w) - dNoto(400)) / (dNoto(400) - dNoto(200))    w <  400

so u(200) = -1, u(400) = 0, u(900) = +1: Noto's avar is stretched onto the two
halves of the axis and the avar we have to ship is the identity at both ends.
That matters twice.  The glyph data is the u = 0 instance, so u = 0 must render
as w = 400 (Han therefore moves its base from 0.20 to 0.368 of the sweep, see
glyph data below); and rasterisers are free to skip avar at the axis extremes,
which only stays harmless when avar(-1) = -1 and avar(1) = 1.

In u Han is still exactly affine on each side of u = 0, so two regions suffice -
(0, 1, 1) and (-1, -1, 0), the shapes Source itself uses.  Latin's response is
piecewise linear in u with 7 kinks, so each Latin glyph gets up to 6 regions -
1463 glyphs, a few hundred kB.

Consequence: both halves render exactly as they do in their own source font at
every nominal weight, at ~41 MB (Han carries two regions instead of the one it
ships with, which is the price of putting its base at w=400).
"""
import argparse
import sys
from copy import deepcopy

from fontTools.otlLib.builder import buildStatTable
from fontTools.ttLib import TTFont, newTable
from fontTools.ttLib.tables.TupleVariation import TupleVariation
from fontTools.ttLib.tables._c_m_a_p import CmapSubtable
from fontTools.ttLib.tables._f_v_a_r import Axis, NamedInstance
from fontTools.ttLib.tables._g_v_a_r import table__g_v_a_r
from fontTools.varLib.instancer import instantiateVariableFont
from fontTools.varLib.iup import iup_delta, iup_delta_optimize

from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent   # fonts and output live one level up

LATIN_SRC = str(ROOT / "SourceSerif4[opsz,wght].ttf")
HAN_SRC = str(ROOT / "NotoSerifSC-Han100[wght].ttf")
NOTO_ORIG = str(ROOT / "NotoSerifSC[wght].ttf")   # only read for its avar
OUT_DEFAULT = str(ROOT / "MizareSerif[wght].ttf")

FAMILY = "Mizare Serif"
PS_FAMILY = "MizareSerif"
VERSION = "Version 1.000"
OPSZ_PIN = 20.0

WEIGHTS = [(200, "Thin"), (300, "Light"), (400, "Regular"), (500, "Medium"),
           (600, "Semibold"), (700, "Bold"), (900, "Black")]

# vertical origin used by the Noto side (its sTypoAscender); Latin glyphs get
# the same origin so mixed vertical text lines up.
VERT_ORIGIN = 880


# --------------------------------------------------------------------------
# piecewise-linear helpers


def piecewise(points):
    """Sorted [(x, y)] -> clamped linear interpolation."""
    pts = sorted(points)
    xs = [p[0] for p in pts]
    ys = [p[1] for p in pts]
    if len(pts) == 1:
        return lambda x: ys[0]

    def f(x):
        if x <= xs[0]:
            return ys[0]
        if x >= xs[-1]:
            return ys[-1]
        for a, b, ya, yb in zip(xs, xs[1:], ys, ys[1:]):
            if a <= x <= b:
                return ya + (x - a) * (yb - ya) / (b - a)
        return ys[-1]

    return f


def axis_map(path, tag="wght"):
    """Read a font's fvar+avar and return (nominal weight -> design coord, kinks)."""
    font = TTFont(path, lazy=True)
    axis = next(a for a in font["fvar"].axes if a.axisTag == tag)
    lo, dflt, hi = axis.minValue, axis.defaultValue, axis.maxValue
    avar = dict(font["avar"].segments.get(tag, {})) if "avar" in font else {}
    font.close()

    def norm(w):
        if w == dflt:
            return 0.0
        return (w - dflt) / (hi - dflt) if w > dflt else (w - dflt) / (dflt - lo)

    if not avar:
        avar = {-1.0: -1.0, 0.0: 0.0, 1.0: 1.0}
    design = piecewise(sorted(avar.items()))

    def f(w):
        return design(norm(w))

    kinks = {lo, dflt, hi}
    for t in avar:
        w = dflt + (hi - dflt) * t if t >= 0 else dflt + (dflt - lo) * t
        if lo <= w <= hi:
            kinks.add(round(w, 6))
    return f, sorted(kinks)


def support_weight(coord, start, peak, end):
    """gvar region scalar for one axis (fontTools' supportScalar, no extrapolation)."""
    if start == peak == end == 0.0:
        return 1.0
    if coord == peak:
        return 1.0
    if coord < start or coord > end:
        return 0.0
    if coord < peak:
        return (coord - start) / (peak - start) if peak != start else 1.0
    return (end - coord) / (end - peak) if end != peak else 0.0


def tuple_weight(axes, ds):
    wgt = 1.0
    for tag, (s, p, e) in axes.items():
        wgt *= support_weight(ds if tag == "wght" else 0.0, s, p, e)
    return wgt


# --------------------------------------------------------------------------
# glyph order / cmap


def han_closure(glyf, seeds):
    """Han glyphs to copy: the seeds plus every component they reference."""
    out, seen, stack = [], set(), list(seeds)
    while stack:
        g = stack.pop()
        if g in seen:
            continue
        seen.add(g)
        out.append(g)
        gl = glyf[g]
        if gl.isComposite():
            stack.extend(c.glyphName for c in gl.components
                         if c.glyphName not in seen)
    return out


def build_cmap(u2g):
    cmap = newTable("cmap")
    cmap.tableVersion = 0
    cmap.tables = []
    subtables = ((4, 1, {cp: g for cp, g in u2g.items() if cp <= 0xFFFF}),
                 (12, 10, dict(u2g)))
    for fmt, encoding, mapping in subtables:
        st = CmapSubtable.newSubtable(fmt)
        st.platformID, st.platEncID, st.language = 3, encoding, 0
        st.cmap = mapping
        cmap.tables.append(st)
    return cmap


# --------------------------------------------------------------------------
# gvar


def expand_tuple(tv, glyph, n):
    """Explicit per-point deltas for one tuple (IUP-implied points resolved)."""
    deltas = list(tv.coordinates)
    if len(deltas) < n + 4:
        deltas += [None] * (n + 4 - len(deltas))
    deltas = deltas[:n + 4]
    if all(d is not None for d in deltas):
        return deltas
    coords = getattr(glyph, "coordinates", None)   # absent on composites
    if coords is None:                       # no IUP on component offsets
        return [d if d is not None else (0, 0) for d in deltas]
    # iup wants the 4 phantom points appended as their own "contour"
    phantoms = [(0, 0) if d is None else d for d in deltas[n:]]
    phantoms += [(0, 0)] * (4 - len(phantoms))
    full = [(x, y) for x, y in coords] + [(0, 0)] * 4
    return iup_delta(deltas[:n] + phantoms, full, list(glyph.endPtsOfContours))


def phantom_coords(glyph):
    """glyph points padded with the 4 phantom points iup_delta_optimize expects."""
    return [(x, y) for x, y in glyph.coordinates] + [(0, 0)] * 4


def latin_hats(anchors):
    """(start, peak, end) for a hat at every anchor, bounded by its neighbours."""
    hats = []
    for i, p in enumerate(anchors):
        if abs(p) < 1e-12:                   # the default anchor is the base
            continue
        start = anchors[i - 1] if i > 0 else p
        end = anchors[i + 1] if i + 1 < len(anchors) else p
        hats.append((start, p, end))
    return hats


def glyph_points(glyph):
    """(point count that gvar indexes, coords or None, contour ends)."""
    if glyph.isComposite():
        return len(glyph.components), None, []
    return len(glyph.coordinates), glyph.coordinates, glyph.endPtsOfContours


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("-o", "--output", default=OUT_DEFAULT)
    args = ap.parse_args()

    # ---- coordinate maps --------------------------------------------------
    dN, kinks_n = axis_map(NOTO_ORIG)
    dS, kinks_s = axis_map(LATIN_SRC)
    D0 = dN(400.0)
    E_POS = dN(900.0) - D0                  # sweep above the default weight
    E_NEG = D0 - dN(200.0)                  # sweep below it

    def uprime(w):
        """Merged design coordinate: -1 at w=200, 0 at w=400, +1 at w=900."""
        e = dN(w) - D0
        return e / E_POS if e >= 0 else e / E_NEG

    print("Noto  design coord: d(200)=%.5f d(400)=%.5f d(500)=%.5f d(900)=%.5f"
          % (dN(200), D0, dN(500), dN(900)))
    print("Source design coord: d(200)=%.5f d(400)=%.5f d(500)=%.5f d(900)=%.5f"
          % (dS(200), dS(400), dS(500), dS(900)))
    print("merged coordinate u(200)=%.5f u(400)=%.5f u(500)=%.5f u(900)=%.5f"
          % (uprime(200), uprime(400), uprime(500), uprime(900)))

    # ---- fonts ------------------------------------------------------------
    lat = TTFont(LATIN_SRC)
    instantiateVariableFont(lat, {"opsz": OPSZ_PIN}, inplace=True)
    han = TTFont(HAN_SRC)

    lat_order = list(lat.getGlyphOrder())
    lat_cmap = lat.getBestCmap()
    han_cmap = han.getBestCmap()
    han_glyf = han["glyf"]

    # ---- glyph order ------------------------------------------------------
    seeds = [g for cp, g in sorted(han_cmap.items()) if cp not in lat_cmap]
    han_names = han_closure(han_glyf, seeds)

    order = list(lat_order)
    taken = set(order)
    rename = {}
    for g in han_names:
        if g in taken:
            i = 1
            while "%s.h%d" % (g, i) in taken:
                i += 1
            new = "%s.h%d" % (g, i)
        else:
            new = g
        taken.add(new)
        rename[g] = new
        order.append(new)

    print("\nglyphs: latin %d + han %d (from %d cmap entries) = %d"
          % (len(lat_order), len(han_names), len(seeds), len(order)))

    # ---- glyph data -------------------------------------------------------
    # Han100 carries the weight sweep as base = P + round(0.20*D) plus one
    # delta (0, 1, 1) = D - base, i.e. its base sits at w=200.  The merged axis
    # has u = 0 at w=400, so the outline must be the w=400 instance: move
    # round((dNoto(400)-dNoto(200))*delta) into the glyph and keep the rest as
    # the delta (the two regions in the gvar section below then add up exactly).
    HAN_400 = D0 - dN(200.0)

    glyf = lat["glyf"]
    hmtx = lat["hmtx"]
    han_hmtx = han["hmtx"]
    han_deltas = {}
    for old in han_names:
        new = rename[old]
        gl = han_glyf[old]
        if hasattr(gl, "glyphName"):
            gl.glyphName = new
        composite = gl.isComposite()
        if composite:
            for c in gl.components:
                c.glyphName = rename.get(c.glyphName, c.glyphName)
        if composite:
            n = len(gl.components)
        else:
            n = len(gl.coordinates) if gl.numberOfContours else 0
        tvs = han["gvar"].variations.get(old) or []
        deltas = expand_tuple(tvs[0], gl, n) if tvs else [(0, 0)] * (n + 4)
        fold = [(int(round(HAN_400 * dx)), int(round(HAN_400 * dy)))
                for dx, dy in deltas]
        if composite:
            # Only offset records carry arithmetic x/y; a point-matched record
            # holds point numbers, so folding into it would corrupt them (the
            # deltas on those records are zero in Han100, so nothing is lost).
            adj = [(dx if c.flags & 0x0002 else 0, dy if c.flags & 0x0002 else 0)
                   for c, (dx, dy) in zip(gl.components, fold)]
            fold = adj + fold[len(adj):]
            for c, (dx, dy) in zip(gl.components, fold):
                c.x, c.y = c.x + dx, c.y + dy
        else:
            for i, (dx, dy) in enumerate(fold[:n]):
                x, y = gl.coordinates[i]
                gl.coordinates[i] = (x + dx, y + dy)
        han_deltas[old] = (deltas, fold)
        glyf[new] = gl
        # The advance width lives in the phantom points, so folding them without
        # folding hmtx would leave u = 0 a constant 0.21*delta off the source:
        # a rasteriser takes the advance from pp2.x - pp1.x.
        adv, lsb = han_hmtx[old]
        hmtx[new] = (adv + fold[n + 1][0] - fold[n][0], lsb)

    for old in reversed(han_names):           # components before composites
        if han_glyf[old].numberOfContours:
            han_glyf[old].recalcBounds(han_glyf)

    lat.setGlyphOrder(order)
    lat["maxp"].numGlyphs = len(order)

    # ---- gvar -------------------------------------------------------------
    # anchors: every nominal weight at which either map bends
    # the two avars store their breakpoints with slightly different rounding
    # (e.g. w=600 vs w=600.0122), so snap the anchor set to whole weights
    cand = {200.0, 400.0, 900.0}
    cand |= {float(round(w)) for w in kinks_n}
    cand |= {float(round(w)) for w in kinks_s}
    cand = sorted(w for w in cand if 200.0 <= w <= 900.0)
    # kinks coming from the two maps can land on the same coordinate
    pairs = []
    for w in cand:
        u = uprime(w)
        if pairs and abs(u - pairs[-1][0]) < 1e-7:
            continue
        pairs.append((u, w))
    w_of_up = piecewise(pairs)

    def ds_at_up(u):
        return dS(w_of_up(u))

    # drop anchors the Latin response is already linear across
    raw = [u for u, _ in pairs]
    anchors = [raw[0]]
    for i in range(1, len(raw) - 1):
        a, b, c = anchors[-1], raw[i], raw[i + 1]
        lin = ds_at_up(a) + (ds_at_up(c) - ds_at_up(a)) * (b - a) / (c - a)
        if abs(ds_at_up(b) - lin) > 1e-9:
            anchors.append(b)
    anchors.append(raw[-1])
    anchors = sorted(set(anchors))
    hats = latin_hats(anchors)
    print("latin regions: %d  anchors=%s" % (len(hats),
                                             " ".join("%+.3f" % a for a in anchors)))

    gvar = table__g_v_a_r()
    gvar.version, gvar.reserved, gvar.axisCount = 1, 0, 1
    gvar.sharedTupleCount, gvar.sharedTuples = 0, []
    gvar.glyphCount, gvar.flags, gvar.glyphVariations = len(order), 0, []
    gvar.variations = {}

    new_vars = {}
    extremes = {}            # glyph -> {+1.0/-1.0: deltas at that axis end}
    for name, tvs in lat["gvar"].variations.items():
        if not tvs:
            continue
        glyph = glyf[name]
        # A glyph without contours still carries its advance in the phantom
        # points, and those move: Source's space is 248 wide at w=200 and 206
        # at w=900.  Dropping their rows would freeze every word space at the
        # default width, so they keep a phantom-only row here.
        if glyph.numberOfContours == 0:
            n, coords, ends = 0, None, []
        else:
            n = len(glyph.components) if glyph.isComposite() else len(glyph.coordinates)
            coords = None if glyph.isComposite() else glyph.coordinates
            ends = [] if glyph.isComposite() else glyph.endPtsOfContours
        expanded = [expand_tuple(tv, glyph, n) for tv in tvs]

        out_tvs = []
        for start, peak, end in hats:
            ds = ds_at_up(peak)
            acc = [[0.0, 0.0] for _ in range(n + 4)]
            for tv, deltas in zip(tvs, expanded):
                wgt = tuple_weight(tv.axes, ds)
                if not wgt:
                    continue
                for k in range(n + 4):
                    d = deltas[k]
                    acc[k][0] += wgt * d[0]
                    acc[k][1] += wgt * d[1]
            ints = [(int(round(x)), int(round(y))) for x, y in acc]
            if not any(x or y for x, y in ints):
                continue
            if peak in (1.0, -1.0):          # the outlines at the axis ends
                extremes.setdefault(name, {})[peak] = ints
            if coords is None:
                opt = ints
            else:
                opt = iup_delta_optimize(ints, phantom_coords(glyph), list(ends),
                                         tolerance=0.0)
            out_tvs.append(TupleVariation({"wght": (start, peak, end)}, opt))
        if out_tvs:
            new_vars[name] = out_tvs

    # Han: the sweep is affine in u on each side of u = 0, so the two regions
    # (0, 1, 1) and (-1, -1, 0) reproduce it exactly.  The folded part already
    # sits in the outline, so the positive delta is what remains and the
    # negative one simply undoes the fold.
    for old in han_names:
        new = rename[old]
        gl = glyf[new]
        deltas, fold = han_deltas.get(old, ([], []))
        if not fold:
            continue
        # The ideographic space has no contours either - its row carries the
        # advance only, the same way the Latin spaces do.
        empty = gl.numberOfContours == 0
        coords = None if (gl.isComposite() or empty) else gl.coordinates
        ends = [] if coords is None else gl.endPtsOfContours
        # expand_tuple resolves IUP-implied points arithmetically, so the
        # values can come back as floats; gvar can only store integers.
        pos = [(int(round(dx - fx)), int(round(dy - fy)))
               for (dx, dy), (fx, fy) in zip(deltas, fold)]
        neg = [(-fx, -fy) for fx, fy in fold]
        out_tvs = []
        for region, ints in (((0.0, 1.0, 1.0), pos), ((-1.0, -1.0, 0.0), neg)):
            if not any(x or y for x, y in ints):
                continue
            opt = ints if coords is None else iup_delta_optimize(
                ints, phantom_coords(gl), list(ends), tolerance=0.0)
            out_tvs.append(TupleVariation({"wght": region}, opt))
        if out_tvs:
            new_vars[new] = out_tvs
        extremes.setdefault(new, {})
        if any(x or y for x, y in pos):
            extremes[new][1.0] = pos
        if any(x or y for x, y in neg):
            extremes[new][-1.0] = neg

    gvar.variations = new_vars
    lat["gvar"] = gvar
    print("gvar glyphs with variations: %d (latin %d, han %d)"
          % (len(new_vars), len(new_vars) - sum(1 for g in han_names if rename[g] in new_vars),
             sum(1 for g in han_names if rename[g] in new_vars)))

    # ---- metrics ----------------------------------------------------------
    lat["vhea"] = deepcopy(han["vhea"])
    lat["vhea"].numberOfVMetrics = 1

    vmtx = deepcopy(han["vmtx"])
    vmtx.metrics = {rename[old]: han["vmtx"].metrics[old] for old in han_names}
    for g in lat_order:
        gl = glyf[g]
        ymax = gl.yMax if gl.numberOfContours else 0
        vmtx.metrics[g] = (1000, int(round(VERT_ORIGIN - ymax)))
    lat["vmtx"] = vmtx

    # ---- cmap -------------------------------------------------------------
    u2g = dict(lat_cmap)
    for cp, g in han_cmap.items():
        if cp not in u2g:
            u2g[cp] = rename[g]
    lat["cmap"] = build_cmap(u2g)
    print("cmap entries: %d (latin %d + %d new from han)"
          % (len(u2g), len(lat_cmap), len(u2g) - len(lat_cmap)))

    # ---- fvar / avar / STAT / name ---------------------------------------
    name_ids = {}
    names = []

    def add_name(text):
        nid = 256 + len(names)
        names.append((nid, text))
        return nid

    axis_name = add_name("Weight")
    inst_names = {}
    for w, label in WEIGHTS:
        inst_names[w] = add_name(label)
        add_name("%s %s" % (PS_FAMILY, label))
    ps_ids = {w: 256 + i * 2 + 2 for i, (w, _) in enumerate(WEIGHTS)}

    fvar = newTable("fvar")
    axis = Axis()
    axis.axisTag = "wght"
    axis.minValue, axis.defaultValue, axis.maxValue = 200.0, 400.0, 900.0
    axis.flags = 0
    axis.axisNameID = axis_name
    fvar.axes = [axis]
    fvar.instances = []
    for w, label in WEIGHTS:
        inst = NamedInstance()
        inst.coordinates = {"wght": float(w)}
        inst.subfamilyNameID = inst_names[w]
        inst.postscriptNameID = ps_ids[w]
        inst.flags = 0
        fvar.instances.append(inst)
    lat["fvar"] = fvar

    avar = newTable("avar")
    avar.majorVersion, avar.minorVersion, avar.reserved = 1, 0, 0
    seg = {}
    for w in sorted({200.0, 400.0, 900.0} | {float(k) for k in kinks_n}):
        if not 200.0 <= w <= 900.0:
            continue
        t = (w - 400.0) / 500.0 if w >= 400.0 else (w - 400.0) / 200.0
        seg[round(t, 6)] = round(uprime(w), 6)
    seg[0.0] = 0.0
    seg[-1.0] = round(uprime(200.0), 6)
    seg[1.0] = round(uprime(900.0), 6)
    avar.segments = {"wght": seg}
    lat["avar"] = avar

    # ---- name table -------------------------------------------------------
    ofl = ("This Font Software is licensed under the SIL Open Font License, "
           "Version 1.1. The Latin, Greek and Cyrillic glyphs are derived from "
           "Source Serif 4 (Copyright 2014-2021 Adobe, Reserved Font Name "
           "'Source'); the CJK glyphs are derived from Noto Serif SC "
           "(Copyright 2017-2024 Adobe / Google). Both are licensed under the "
           "OFL 1.1 and this combined font carries the same licence.")
    base = [
        (0, "Copyright 2014-2021 Adobe (Source Serif 4); "
            "Copyright 2017-2024 Adobe/Google (Noto Serif SC). "
            "Combined as Mizare Serif and released under the SIL Open Font "
            "License 1.1."),
        (1, FAMILY),
        (2, "Regular"),
        (3, "%s;1.000" % PS_FAMILY),
        (4, "%s Regular" % FAMILY),
        (5, VERSION),
        (6, "%s-Regular" % PS_FAMILY),
        (7, "Source is a trademark of Adobe Systems Incorporated; "
            "Noto is a trademark of Google Inc."),
        (8, "Adobe Systems Incorporated / Google Inc."),
        (9, "Frank Griesshammer; Ryoko Nishizuka; Wenlong Zhang"),
        (11, "http://www.adobe.com/type"),
        (13, ofl),
        (14, "http://scripts.sil.org/OFL"),
        (16, FAMILY),
        (17, "Regular"),
    ]
    name = newTable("name")
    name.names = []
    for nid, text in base + names:
        name.setName(text, nid, 3, 1, 0x409)
    lat["name"] = name

    buildStatTable(lat, [{
        "tag": "wght",
        "name": "Weight",
        "ordering": 0,
        "values": [{"value": w, "name": label,
                    "flags": 2 if w == 400 else 0}          # 2 = elidable
                   for w, label in WEIGHTS],
    }])

    # ---- OS/2, head, hhea -------------------------------------------------
    o2, src2 = lat["OS/2"], han["OS/2"]
    o2.usWeightClass = 400
    o2.achVendID = "MZRE"
    for i in range(1, 5):
        attr = "ulUnicodeRange%d" % i
        setattr(o2, attr, getattr(o2, attr) | getattr(src2, attr))
    for i in range(1, 3):
        attr = "ulCodePageRange%d" % i
        setattr(o2, attr, getattr(o2, attr) | getattr(src2, attr))

    # The response is linear in u on each side of the default, so the vertical
    # extremes are reached at u = -1 or u = +1: measure those two instances,
    # not just the glyph data, or Black hangs below the declared win metrics.
    def outline_y(gname, side, memo):
        """Lowest/highest ink of one glyph at the axis end `side` (+1 / -1)."""
        key = (gname, side)
        if key in memo:
            return memo[key]
        gl = glyf[gname]
        ints = extremes.get(gname, {}).get(side) or ()
        if gl.numberOfContours == 0:
            res = (0, 0)
        elif gl.isComposite():
            # Every component record in these sources is point-matched, i.e.
            # its x/y are point numbers rather than offsets, so the measured
            # box cannot be rebuilt from them; keep it and allow for the
            # recorded deltas instead (they are zero here in practice).
            pad = max([0] + [abs(dy) for _, dy in ints])
            res = (gl.yMin - pad, gl.yMax + pad)
        elif not ints:
            res = (gl.yMin, gl.yMax)
        else:
            ys = [y + dy for (_, y), (_, dy) in zip(gl.coordinates, ints)]
            res = (min(ys), max(ys))
        memo[key] = res
        return res

    memo = {}
    ymax = ymin = 0
    max_adv = 0
    for g in order:
        gl = glyf[g]
        if gl.numberOfContours:
            if gl.isComposite():
                gl.recalcBounds(glyf)
            ymax = max(ymax, gl.yMax)
            ymin = min(ymin, gl.yMin)
            for side in (-1.0, 1.0):
                lo, hi = outline_y(g, side, memo)
                ymax = max(ymax, hi)
                ymin = min(ymin, lo)
        max_adv = max(max_adv, hmtx[g][0])
    o2.usWinAscent = max(o2.usWinAscent, ymax)
    o2.usWinDescent = max(o2.usWinDescent, -ymin)
    lat["hhea"].ascent = max(lat["hhea"].ascent, o2.sTypoAscender)
    lat["hhea"].advanceWidthMax = max_adv
    lat["head"].fontRevision = 1.0
    lat["head"].macStyle = 0
    lat["head"].lowestRecPPEM = 6

    # ---- drop what no longer applies -------------------------------------
    for tag in ("DSIG", "HVAR"):
        if tag in lat:
            del lat[tag]

    missing = [g for g in order if g not in hmtx.metrics]
    print("\nmissing hmtx: %d %s" % (len(missing), missing[:5]))
    missing = [g for g in order if g not in glyf.glyphs]
    print("missing glyf: %d %s" % (len(missing), missing[:5]))
    missing = [g for g in order if g not in lat["vmtx"].metrics]
    print("missing vmtx: %d %s" % (len(missing), missing[:5]))

    lat["maxp"].recalc(lat)
    lat.save(args.output)
    print("\nwrote %s" % args.output)


if __name__ == "__main__":
    sys.exit(main())
