"""Shift only Han (CJK ideograph) glyphs +100 nominal weight in Noto Serif SC VF.

Verified structure of the source font:
  * every glyph has exactly 1 gvar tuple with peak 1.0 -> rendering(d) = P + d*D
  * avar maps nominal weight -> design coordinate d
  * Han glyphs are simple; tuple delta covers nPoints + 4 phantom points,
    and every phantom delta is zero (advance / lsb never vary)

IUP: 165 Han glyphs store some point deltas implicitly (None).  Those are
expanded with fontTools' iup_delta first, so every point takes part in the
transform; leaving them implied keeps their base position un-shifted while
their implied delta gets rescaled, which distorts the glyph.

Transform per Han glyph:  base' = P + round(o*D),  delta' = D - round(o*D)
so the effective curve is  s(d) = o + (1-o)*d  with
    o + (1-o)*d(500) = d(600)   -> nominal 500 shows the original 600 drawing
    o + (1-o)*1      = 1        -> nominal 900 stays Black (no extrapolation)
"""
from fontTools.ttLib import TTFont
from fontTools.varLib.iup import iup_delta

from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent   # fonts and output live one level up

SRC = str(ROOT / "NotoSerifSC[wght].ttf")
DST = str(ROOT / "NotoSerifSC-Han100[wght].ttf")

HAN_RANGES = [(0x2E80, 0x2EFF), (0x3400, 0x4DBF), (0x4E00, 0x9FFF),
              (0xF900, 0xFAFF), (0x20000, 0x2A6DF), (0x2A700, 0x2EBEF),
              (0x30000, 0x3134F)]


def is_han(cp):
    return any(a <= cp <= b for a, b in HAN_RANGES)


f = TTFont(SRC)
glyf, gvar, hmtx, cmap = f["glyf"], f["gvar"], f["hmtx"], f.getBestCmap()

av = f["avar"].segments["wght"]
axis = f["fvar"].axes[0]
lo, dflt, hi = axis.minValue, axis.defaultValue, axis.maxValue


def design(w):
    """nominal weight -> design coordinate (via avar)."""
    t = (w - dflt) / (hi - dflt)
    ks = sorted(av)
    if t <= ks[0]:
        return av[ks[0]]
    for a, b in zip(ks, ks[1:]):
        if a <= t <= b:
            frac = (t - a) / (b - a) if b > a else 0.0
            return av[a] + frac * (av[b] - av[a])
    return av[ks[-1]]


def expand_deltas(g, tv):
    """Return all tuple deltas explicitly, resolving IUP-implied points."""
    gl = glyf[g]
    n = len(gl.coordinates)
    deltas = list(tv.coordinates)
    if all(d is not None for d in deltas[:n]):
        return deltas
    # iup_delta wants the 4 phantom points appended as their own contours
    ph = [(0, 0) if d is None else d for d in deltas[n:]]
    ph += [(0, 0)] * (4 - len(ph))
    coords = [(x, y) for x, y in gl.coordinates] + [(0, 0)] * 4
    out = iup_delta(deltas[:n] + ph, coords, list(gl.endPtsOfContours))
    return out[:n] + out[n:]


d500, d600 = design(500), design(600)
k = (1.0 - d600) / (1.0 - d500)
o = 1.0 - k
print("d(500)=%.9f d(600)=%.9f -> o=%.9f k=%.9f  s(d500)=%.9f"
      % (d500, d600, o, k, o + k * d500))

han = sorted({g for cp, g in cmap.items() if is_han(cp)})
print("Han glyphs:", len(han))

changed = skipped = expanded = 0
for g in han:
    tvars = gvar.variations.get(g)
    if not tvars:
        skipped += 1
        continue
    assert len(tvars) == 1, (g, len(tvars))
    tv = tvars[0]
    gl = glyf[g]
    n = len(gl.coordinates)
    assert len(tv.coordinates) == n + 4, (g, len(tv.coordinates), n)

    deltas = expand_deltas(g, tv)          # fully explicit, len == n + 4
    if any(d is None for d in tv.coordinates[:n]):
        expanded += 1

    new_pts, new_deltas = [], []
    for (x, y), (dx, dy) in zip(gl.coordinates, deltas[:n]):
        # round the fully-expanded delta at the point, so that d == 1
        # reproduces exactly what instancing the original at 900 gives
        dxi, dyi = int(round(x + dx)) - x, int(round(y + dy)) - y
        ox, oy = int(round(o * dxi)), int(round(o * dyi))
        new_pts.append((x + ox, y + oy))
        new_deltas.append((dxi - ox, dyi - oy))

    gl.coordinates = type(gl.coordinates)(new_pts)
    gl.recalcBounds(glyf)
    adv = hmtx[g][0]
    hmtx[g] = (adv, gl.xMin)               # keep lsb == xMin invariant
    tv.coordinates = new_deltas + [(int(round(a)), int(round(b)))
                                   for a, b in deltas[n:]]
    changed += 1

print("changed: %d  (no tuple: %d, IUP-expanded: %d)" % (changed, skipped, expanded))
f.save(DST)
print("written:", DST)
