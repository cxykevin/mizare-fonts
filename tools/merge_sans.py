#!/usr/bin/env python3
"""Mizare Sans - one variable family for mixed Chinese/Latin setting.

Sources (both SIL OFL 1.1, see the name table for the notices):
  Inter[opsz,wght].ttf      Latin/Greek/Cyrillic, opsz pinned at its 14 default
  NotoSansSC[wght].ttf      CJK, sampled at its 300 / 400 / 700 instances

Output: MizareSans[wght].ttf, a single wght axis 300..700, default 400.

The sources disagree on unitsPerEm (Inter 2048, Noto 1000).  A variable font
has one grid, so the Latin side is rescaled onto the CJK grid first - outlines,
sidebearings, advances, vertical metrics and every gvar delta, phantom points
included.  fontTools' scale_upem only moves the static parts and would leave
the Latin weight axis broken.

Why not varLib.merge
--------------------
A merged variable font has one avar table, i.e. one map from nominal weight to
design coordinate shared by every glyph.  The two sources disagree about that
map (Inter has avar kinks at w=200/300/500..800, Noto at w=300/350/500/700).
The Han response is affine in *Noto's* design coordinate, so if the merged font
kept Inter's coordinate, Han would stop being affine and need one gvar region
per kink per glyph - tens of MB.  This build instead chooses the coordinate

    u(w) = (dNoto(w) - dNoto(400)) / (dNoto(700) - dNoto(400))    w >= 400
    u(w) = (dNoto(w) - dNoto(400)) / (dNoto(400) - dNoto(300))    w <  400

so u(300) = -1, u(400) = 0, u(700) = +1: Noto's avar is stretched onto the two
halves of the axis and the avar we ship is the identity at both ends.  That
matters twice.  The glyph data is the u = 0 instance, so u = 0 must render as
w = 400 (Han's base is therefore taken from its w=400 instance, see the glyph
data below); and rasterisers may skip avar at the axis extremes, which
only stays harmless when avar(-1) = -1 and avar(1) = 1.

In u the Han response is still exactly affine on each side of u = 0, so two
regions suffice - (0, 1, 1) and (-1, -1, 0), the two shapes Inter itself uses.
The Latin response is piecewise linear in u with kinks only where Inter's avar
bends, so each Latin glyph gets one region per anchor that the linearity test
keeps - a few hundred kB in total.

Consequence: both halves render exactly as they do in their own source font at
every nominal weight, at roughly 28 MB (Han carries two regions instead of the
one it ships with, which is the price of putting its base at w=400).
"""
import argparse
import sys
from collections import deque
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

SANS_DIR = ROOT / "sans" / "fonts"

LATIN_SRC = str(SANS_DIR / "Inter[opsz,wght].ttf")
HAN_SRC = str(SANS_DIR / "NotoSansSC[wght].ttf")
NOTO_ORIG = HAN_SRC          # same file; read for its avar design coordinate
OUT_DEFAULT = str(ROOT / "MizareSans[wght].ttf")

FAMILY = "Mizare Sans"
PS_FAMILY = "MizareSans"
VERSION = "Version 1.000"
OPSZ_PIN = 14.0             # Inter's default optical size
UPEM = 1000                 # grid shared by both sides (Noto's; Inter is 2048)

# 300..700 in 25-unit steps gives the 17 named instances the spec asks for.
# The weights the CJK side is calibrated against keep their conventional
# names; an in-between step is named after the anchor below it ("Light 375").
ANCHOR_NAMES = [(300, "Light"), (400, "Regular"), (500, "Medium"),
                (600, "SemiBold"), (700, "Bold")]


def _label(w):
    base = max(a for a, _ in ANCHOR_NAMES if a <= w)
    name = dict(ANCHOR_NAMES)[base]
    return name if w == base else "%s %d" % (name, w)


WEIGHTS = [(w, _label(w)) for w in range(300, 701, 25)]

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
    """Han glyphs to copy: the seeds plus every component they reference.

    The order matters: seeds arrive sorted by codepoint, and assigning glyph
    ids in that same order lets cmap format 4 merge whole runs into one segment
    (2447 segments instead of 31463, which would overflow the 64 kB subtable).
    Components are appended after their parents, which only costs contiguity
    for composite scripts - Noto Sans SC has none.
    """
    out, seen, queue = [], set(), deque(seeds)
    while queue:
        g = queue.popleft()
        if g in seen:
            continue
        seen.add(g)
        out.append(g)
        gl = glyf[g]
        if gl.isComposite():
            queue.extend(c.glyphName for c in gl.components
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


def scale_to_upem(font, new_upem):
    """Rescale a glyf/gvar font onto a different design grid, deltas included.

    fontTools' scale_upem only moves the static parts: outlines, sidebearings
    and metrics.  The gvar deltas keep their old magnitude, so a variable font
    comes out of it with a broken weight axis.  Here every coordinate, advance,
    metric field and tuple delta - phantom points included - is multiplied by
    the same factor, so the instances stay within one unit of the target grid.
    """
    old = font["head"].unitsPerEm
    if old == new_upem:
        return
    k = new_upem / old
    glyf = font["glyf"]
    for name in font.getGlyphOrder():
        gl = glyf[name]
        if gl.numberOfContours == 0:
            continue
        if gl.isComposite():
            for c in gl.components:
                # Offset records are identified by having .x/.y at all; the
                # ARGS_ARE_XY_VALUES bit is not reliable here (fontTools clears
                # it in .flags and re-adds it on compile from hasattr(.x)).
                if hasattr(c, "x"):
                    c.x, c.y = int(round(c.x * k)), int(round(c.y * k))
        else:
            gl.expand(glyf)
            gl.coordinates = type(gl.coordinates)(
                [(int(round(x * k)), int(round(y * k))) for x, y in gl.coordinates])
    # Bounds in a second pass: a composite may reference a component that comes
    # later in the glyph order, so recomputing its box inline would measure the
    # component before it was scaled and leave the box in the old grid.
    for name in font.getGlyphOrder():
        gl = glyf[name]
        if gl.numberOfContours:
            gl.recalcBounds(glyf)
    for name, (adv, lsb) in list(font["hmtx"].metrics.items()):
        font["hmtx"].metrics[name] = (int(round(adv * k)), int(round(lsb * k)))
    for tvs in font["gvar"].variations.values():
        for tv in tvs:
            if tv.coordinates:
                tv.coordinates = [
                    None if d is None
                    else (int(round(d[0] * k)), int(round(d[1] * k)))
                    for d in tv.coordinates]
    for a in ("ascent", "descent", "lineGap"):
        setattr(font["hhea"], a, int(round(getattr(font["hhea"], a) * k)))
    font["hhea"].advanceWidthMax = int(round(font["hhea"].advanceWidthMax * k))
    o = font["OS/2"]
    for a in ("sTypoAscender", "sTypoDescender", "sTypoLineGap", "usWinAscent",
              "usWinDescent", "sxHeight", "sCapHeight", "ySubscriptXSize",
              "ySubscriptYSize", "ySubscriptXOffset", "ySubscriptYOffset",
              "ySuperscriptXSize", "ySuperscriptYSize", "ySuperscriptXOffset",
              "ySuperscriptYOffset", "yStrikeoutSize", "yStrikeoutPosition"):
        if hasattr(o, a):
            setattr(o, a, int(round(getattr(o, a) * k)))
    font["head"].unitsPerEm = new_upem
    # the head bounding box is stored, not recomputed on compile
    boxes = [(glyf[n].xMin, glyf[n].yMin, glyf[n].xMax, glyf[n].yMax)
             for n in font.getGlyphOrder() if glyf[n].numberOfContours]
    if boxes:
        font["head"].xMin = min(b[0] for b in boxes)
        font["head"].yMin = min(b[1] for b in boxes)
        font["head"].xMax = max(b[2] for b in boxes)
        font["head"].yMax = max(b[3] for b in boxes)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("-o", "--output", default=OUT_DEFAULT)
    args = ap.parse_args()

    # ---- coordinate maps --------------------------------------------------
    dN, kinks_n = axis_map(NOTO_ORIG)
    dS, kinks_s = axis_map(LATIN_SRC)
    D0 = dN(400.0)
    E_POS = dN(700.0) - D0                  # sweep above the default weight
    E_NEG = D0 - dN(300.0)                  # sweep below it

    def uprime(w):
        """Merged design coordinate: -1 at w=300, 0 at w=400, +1 at w=700."""
        e = dN(w) - D0
        return e / E_POS if e >= 0 else e / E_NEG

    print("Noto design coord:  d(300)=%.5f d(400)=%.5f d(500)=%.5f d(700)=%.5f"
          % (dN(300), D0, dN(500), dN(700)))
    print("Latin design coord: d(300)=%.5f d(400)=%.5f d(500)=%.5f d(700)=%.5f"
          % (dS(300), dS(400), dS(500), dS(700)))
    print("merged coordinate u(300)=%.5f u(400)=%.5f u(500)=%.5f u(700)=%.5f"
          % (uprime(300), uprime(400), uprime(500), uprime(700)))

    # ---- fonts ------------------------------------------------------------
    lat = TTFont(LATIN_SRC)
    instantiateVariableFont(lat, {"opsz": OPSZ_PIN}, inplace=True)
    # Inter is drawn on a 2048 grid, Noto Sans SC on 1000.  The merged font can
    # only have one grid, so the Latin side (outlines, metrics and every gvar
    # delta) is rescaled down before the two are stitched together.
    scale_to_upem(lat, UPEM)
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
    # Noto stores one outline per glyph plus a single (0,1,1) delta, and its
    # gvar phantom row also carries the left-side-bearing move.  Re-deriving the
    # w=400 drawing from that tuple is easy to get subtly wrong: the phantom row
    # lands in the outline sum and shifts every glyph sideways (measured as a
    # per-glyph constant of 6-17 units, i.e. 1-2 px at 96 ppem).  The three
    # anchor drawings are taken from real instances instead, so the stored
    # outline *is* the w=400 drawing and the two gvar regions are the plain
    # differences to 700 and 300.
    inst = {w: instantiateVariableFont(TTFont(HAN_SRC), {"wght": w},
                                       inplace=False, optimize=False)
            for w in (300, 400, 700)}
    inst_glyf = {w: inst[w]["glyf"] for w in inst}
    inst_hmtx = {w: inst[w]["hmtx"] for w in inst}

    glyf = lat["glyf"]
    hmtx = lat["hmtx"]
    han_deltas = {}
    for old in han_names:
        new = rename[old]
        gl = deepcopy(inst_glyf[400][old])
        if hasattr(gl, "glyphName"):
            gl.glyphName = new
        # instancer output is fractional; the grid, the metrics and the gvar
        # rows are all 16-bit integers, so every anchor is rounded once here and
        # the region rows are taken as differences to those rounded values.
        composite = gl.isComposite()
        if composite:
            for c in gl.components:
                c.glyphName = rename.get(c.glyphName, c.glyphName)
                if hasattr(c, "x"):
                    c.x, c.y = int(round(c.x)), int(round(c.y))
            pos, neg = [], []
            for w in (700, 300):
                row = []
                for c, r in zip(gl.components, inst_glyf[w][old].components):
                    # point-matched records carry indices, not offsets
                    if hasattr(c, "x") and hasattr(r, "x"):
                        row.append((int(round(r.x)) - c.x,
                                    int(round(r.y)) - c.y))
                    else:
                        row.append((0, 0))
                (pos if w == 700 else neg).extend(row)
        else:
            coords = getattr(gl, "coordinates", None)
            if coords is not None:
                gl.coordinates = type(coords)(
                    [(int(round(x)), int(round(y))) for x, y in coords])
            # contourless glyphs (U+3000 and friends) have no coordinates at all
            base = getattr(gl, "coordinates", None) or []
            pos = [(int(round(rx)) - bx, int(round(ry)) - by)
                   for (bx, by), (rx, ry) in
                   zip(base, getattr(inst_glyf[700][old], "coordinates", None) or [])]
            neg = [(int(round(rx)) - bx, int(round(ry)) - by)
                   for (bx, by), (rx, ry) in
                   zip(base, getattr(inst_glyf[300][old], "coordinates", None) or [])]
        # Noto Sans SC keeps its CJK advances at 1000, so the phantom row does
        # not move and the advance is simply the w=400 one.
        pos.extend([(0, 0)] * 4)
        neg.extend([(0, 0)] * 4)
        han_deltas[old] = (pos, neg)
        glyf[new] = gl
        adv, lsb = inst_hmtx[400][old]
        hmtx[new] = (int(round(adv)), int(round(lsb)))

    for old in reversed(han_names):           # components before composites
        gl = glyf[rename[old]]
        if gl.numberOfContours:
            gl.recalcBounds(glyf)

    lat.setGlyphOrder(order)
    lat["maxp"].numGlyphs = len(order)

    # ---- gvar -------------------------------------------------------------
    # anchors: every nominal weight at which either map bends
    # the two avars store their breakpoints with slightly different rounding
    # (e.g. w=600 vs w=600.0122), so snap the anchor set to whole weights
    cand = {300.0, 400.0, 700.0}
    cand |= {float(round(w)) for w in kinks_n}
    cand |= {float(round(w)) for w in kinks_s}
    cand = sorted(w for w in cand if 300.0 <= w <= 700.0)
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
        # points, and those move with the axis (Inter's space narrows as the
        # weight goes up).  Dropping their rows would freeze every word space
        # at the default width, so they keep a phantom-only row here.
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
    # (0, 1, 1) and (-1, -1, 0) reproduce it exactly.  Each row is the plain
    # difference from the stored w=400 drawing, so u = +1 lands on Noto's 700
    # outline and u = -1 on its 300 one.
    for old in han_names:
        new = rename[old]
        gl = glyf[new]
        pos, neg = han_deltas.get(old, ([], []))
        if not pos and not neg:
            continue
        # The ideographic space has no contours either - its row carries the
        # advance only, the same way the Latin spaces do.
        empty = gl.numberOfContours == 0
        coords = None if (gl.isComposite() or empty) else gl.coordinates
        ends = [] if coords is None else gl.endPtsOfContours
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
    axis.minValue, axis.defaultValue, axis.maxValue = 300.0, 400.0, 700.0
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
    for w in sorted({300.0, 400.0, 700.0} | {float(k) for k in kinks_n}):
        if not 300.0 <= w <= 700.0:
            continue
        t = (w - 400.0) / 300.0 if w >= 400.0 else (w - 400.0) / 100.0
        seg[round(t, 6)] = round(uprime(w), 6)
    seg[0.0] = 0.0
    seg[-1.0] = round(uprime(300.0), 6)
    seg[1.0] = round(uprime(700.0), 6)
    avar.segments = {"wght": seg}
    lat["avar"] = avar

    # ---- name table -------------------------------------------------------
    ofl = ("This Font Software is licensed under the SIL Open Font License, "
           "Version 1.1. The Latin, Greek and Cyrillic glyphs are derived from "
           "Inter (Copyright 2016 The Inter Project Authors); the CJK glyphs "
           "are derived from Noto Sans SC (Copyright 2014-2021 Adobe, "
           "Reserved Font Name 'Source'), itself under the OFL 1.1. This "
           "combined font keeps that licence and uses neither reserved name.")
    base = [
        (0, "Copyright 2016 The Inter Project Authors; "
            "Copyright 2014-2021 Adobe (Noto Sans SC). "
            "Combined as Mizare Sans and released under the SIL Open Font "
            "License 1.1."),
        (1, FAMILY),
        (2, "Regular"),
        (3, "%s;1.000" % PS_FAMILY),
        (4, "%s Regular" % FAMILY),
        (5, VERSION),
        (6, "%s-Regular" % PS_FAMILY),
        (7, "Noto is a trademark of Google Inc."),
        (8, "The Inter Project Authors / Adobe"),
        (9, "Rasmus Andersson; Adobe / Google Noto Project"),
        (11, "https://rsms.me/inter/"),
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
    o2.achVendID = "MZSN"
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
            # A composite stores no outline of its own, and its component x/y
            # are not resolvable to a box here, so the stored box is kept and
            # padded by the recorded deltas.  Only the Latin side can reach
            # this branch: Noto Sans SC has no composite glyph at all.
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
    for tag in ("DSIG", "HVAR", "MVAR"):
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
