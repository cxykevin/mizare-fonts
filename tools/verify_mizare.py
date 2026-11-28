"""Verify MizareSerif[wght].ttf against its two sources.

The build (merge_mizare.py) claims an *exact* re-parametrisation, not a fit:

  * Latin/Greek/Cyrillic at nominal weight w  ==  Source Serif 4 @ w, opsz 20
  * CJK at nominal weight w                   ==  Noto Serif SC (Han100) @ w

Outlines are therefore compared by evaluating fvar -> avar -> gvar exactly the
way a renderer does (no instancing: instantiating a 31k-glyph font per weight
does not fit in memory).  Only integer rounding (<= 1 unit) may differ.

A FreeType raster comparison follows as an end-to-end check, plus table
structure, cmap union, vertical metrics, clipping bounds and checksums.
"""
import gc
import struct

from fontTools.ttLib import TTFont

import merge_mizare as M

from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent   # fonts and output live one level up

MERGED = str(ROOT / "MizareSerif[wght].ttf")
LATIN = str(ROOT / "SourceSerif4[opsz,wght].ttf")
HAN = str(ROOT / "NotoSerifSC-Han100[wght].ttf")
NOTO = str(ROOT / "NotoSerifSC[wght].ttf")
WEIGHTS = [200, 300, 400, 500, 600, 700, 800, 900]


# ---------------------------------------------------------------- structure

m = TTFont(MERGED, lazy=True)
l = TTFont(LATIN, lazy=True)
h = TTFont(HAN, lazy=True)

print("== structure ==")
print("tables: %s" % " ".join(sorted(m.keys())))
print("axes           : %s"
      % [(a.axisTag, a.minValue, a.defaultValue, a.maxValue) for a in m["fvar"].axes])
print("instances      : %s"
      % [(i.coordinates["wght"], m["name"].getDebugName(i.subfamilyNameID))
         for i in m["fvar"].instances])
print("glyphs         : %d" % len(m.getGlyphOrder()))
print("name family    : %s / %s" % (m["name"].getDebugName(1), m["name"].getDebugName(2)))
print("postscript name: %s" % m["name"].getDebugName(6))
print("copyright      : %s" % m["name"].getDebugName(0))
for tag in ("opsz", "HVAR", "DSIG", "gvar", "avar", "fvar", "STAT", "vhea", "vmtx"):
    print("  %-5s %s" % (tag, "present" if tag in m else "absent"))
print("vertical metrics complete: %s"
      % all(g in m["vmtx"].metrics for g in m.getGlyphOrder()))

m_cmap, l_cmap, h_cmap = m.getBestCmap(), l.getBestCmap(), h.getBestCmap()
print("cmap entries   : %d (latin %d + %d CJK)"
      % (len(m_cmap), len(l_cmap),
         sum(1 for cp in h_cmap if cp not in l_cmap)))
print("latin cmap preserved bit-for-bit: %s"
      % all(m_cmap.get(cp) == g for cp, g in l_cmap.items()))
print("CJK codepoints added            : %d / %d"
      % (sum(1 for cp in h_cmap if cp not in l_cmap and cp in m_cmap),
         sum(1 for cp in h_cmap if cp not in l_cmap)))
print("codepoints both fonts have      : %d (Latin side wins, as required)"
      % sum(1 for cp in h_cmap if cp in l_cmap))

# ---------------------------------------------------------------- geometry

def design_coord(font, weight):
    """fvar normalisation followed by avar, i.e. what a renderer feeds to gvar."""
    ax = next(a for a in font["fvar"].axes if a.axisTag == "wght")
    lo, dflt, hi = ax.minValue, ax.defaultValue, ax.maxValue
    t = 0.0 if weight == dflt else (
        (weight - dflt) / (hi - dflt) if weight > dflt
        else (weight - dflt) / (dflt - lo))
    seg = font["avar"].segments.get("wght") if "avar" in font else None
    return M.piecewise(sorted(seg.items()))(t) if seg else t


_cache = {}


def _deltas(font, g, weight):
    """Outline + advance as a renderer would compute them at `weight`."""
    d = design_coord(font, weight)
    gl = font["glyf"][g]
    if gl.numberOfContours == 0:
        return (), font["hmtx"][g][0], font["hmtx"][g][1]

    if gl.isComposite():
        names = [c.glyphName for c in gl.components]
        xs = [c.x for c in gl.components]
        ys = [c.y for c in gl.components]
    else:
        names = None
        xs = [p[0] for p in gl.coordinates]
        ys = [p[1] for p in gl.coordinates]
    n = len(xs)

    adv = font["hmtx"][g][0]
    for tv in font["gvar"].variations.get(g, []):
        wgt = M.tuple_weight(tv.axes, d)
        if not wgt:
            continue
        dd = M.expand_tuple(tv, gl, n)
        for i in range(n):
            xs[i] += wgt * dd[i][0]
            ys[i] += wgt * dd[i][1]
        adv += wgt * (dd[n + 1][0] - dd[n][0])

    if names is None:
        return tuple(("p", xs[i], ys[i]) for i in range(n)), adv, 0
    return tuple(("c", names[i], xs[i], ys[i]) for i in range(n)), adv, 0


def glyph_at(font, g, weight):
    return _deltas(font, g, weight)


def compare(A, B, label, tol=1.0):
    worst, worst_g, bad, exact = 0.0, None, 0, 0
    for g in A:
        if B.get(g) is None:
            print("  %s: MISSING %s" % (label, g))
            bad += 1
            continue
        (oa, wa, _), (ob, wb, _) = A[g], B[g]
        if len(oa) != len(ob):
            print("  %s: SHAPE %s %d/%d" % (label, g, len(oa), len(ob)))
            bad += 1
            continue
        d = abs(wa - wb)
        for pa, pb in zip(oa, ob):
            if pa[0] != pb[0]:
                d = max(d, 99.0)
                break
            if pa[0] == "c":                       # component: name, dx, dy
                if pa[1] != pb[1]:
                    d = max(d, 99.0)
                    break
                d = max(d, abs(pa[2] - pb[2]), abs(pa[3] - pb[3]))
            else:                                  # point: x, y
                d = max(d, abs(pa[1] - pb[1]), abs(pa[2] - pb[2]))
        if d == 0:
            exact += 1
        elif d > tol:
            bad += 1
        if d > worst:
            worst, worst_g = d, g
    print("  %-30s n=%-4d exact=%-4d max|diff|=%.3f (%s)  >%.1f: %d"
          % (label, len(A), exact, worst, worst_g, tol, bad))
    return bad


# 0x20 first: it has no contours, so its whole weight response is the advance
# (248 -> 206 in Source).  It is the one probe that fails if the build drops
# phantom-only rows, and it also shifts everything after it in a test string.
latin_probe = [l_cmap[cp] for cp in (0x20, 0x41, 0x42, 0x48, 0x52, 0x61, 0x65,
                                     0x67, 0x6F, 0x30, 0x39, 0x26, 0xC5, 0xDF,
                                     0x153)]
# Probe CJK by codepoint: a Han glyph whose name collides with a Latin one is
# renamed in the merged font (bullet -> uni2027, hyphen -> uni2011), so each
# font has to be asked for its own name of the same character.
han_probe = []
for cp in sorted(h_cmap):
    if cp < 0x2000 or cp in l_cmap:
        continue
    han_probe.append(cp)
    if len(han_probe) >= 60:
        break
# U+3000 (ideographic space) sorts after the first 60 CJK codepoints and, like
# the Latin space, exists only as an advance - the same trap as on the Latin
# side, so it is probed explicitly.
if 0x3000 in h_cmap and 0x3000 not in l_cmap and 0x3000 not in han_probe:
    han_probe.append(0x3000)

print("\n== Latin: merged vs Source Serif 4 (opsz 20) ==")
fails = 0
for w in WEIGHTS:
    A = {g: glyph_at(m, g, w) for g in latin_probe}
    B = {g: glyph_at(l, g, w) for g in latin_probe}
    fails += compare(A, B, "latin w=%d" % w)
    del A, B
    gc.collect()

print("\n== Han: merged vs Han100 ==")
for w in WEIGHTS:
    A = {h_cmap[cp]: glyph_at(m, m_cmap[cp], w) for cp in han_probe}
    B = {h_cmap[cp]: glyph_at(h, h_cmap[cp], w) for cp in han_probe}
    fails += compare(A, B, "han w=%d" % w)
    del A, B
    gc.collect()

print("\n== Han: the approved +100 shift, merged vs input (rows must agree) ==")
# The shift is a weight re-map, so Han100@500 sits at 0.488 of the sweep while
# Noto@600 sits at 0.520; those two outlines differ by ~18 units however the
# merge is done.  Han100 is the reference, so print both rows: the merged build
# must not add anything on top of what the input already does.
noto = TTFont(NOTO, lazy=True)
n_cmap = noto.getBestCmap()
B = {h_cmap[cp]: glyph_at(noto, n_cmap[cp], 600) for cp in han_probe}
for label, font, cmap in (("han100@500 vs noto@600", h, h_cmap),
                          ("merged@500 vs noto@600", m, m_cmap)):
    A = {h_cmap[cp]: glyph_at(font, cmap[cp], 500) for cp in han_probe}
    compare(A, B, label, tol=18.0)
    del A
    gc.collect()
del B
gc.collect()

print("\noutline mismatches:", fails)

# ---------------------------------------------------------------- clipping

print("\n== clipping bounds (heaviest instance) ==")
worst_y = worst_dy = 0
for g in m.getGlyphOrder():
    try:
        items, _, _ = glyph_at(m, g, 900)
    except Exception:
        continue
    for it in items:
        if it[0] == "p":
            worst_y = max(worst_y, it[2])
            worst_dy = min(worst_dy, it[2])
o2 = m["OS/2"]
print("  max yMax=%d  min yMin=%d   winAscent=%d winDescent=%d   OK: %s"
      % (worst_y, worst_dy, o2.usWinAscent, o2.usWinDescent,
         worst_y <= o2.usWinAscent and -worst_dy <= o2.usWinDescent))

# ---------------------------------------------------------------- rendering

try:
    from PIL import Image, ImageDraw, ImageFont
except ImportError:
    print("\nPIL not available - skipping raster check")
else:
    SIZE = 72

    def render(path, text, wght):
        font = ImageFont.truetype(path, SIZE)
        font.set_variation_by_axes([wght])
        img = Image.new("L", (SIZE * (len(text) + 2), int(SIZE * 2.2)), 255)
        # Anchor at the baseline.  The merged font deliberately harmonises the
        # vertical metrics (its hhea.ascent is Source's, not Noto's), so
        # measuring from the top edge would shift whole strings and say nothing
        # about the outlines.
        ImageDraw.Draw(img).text((6, int(SIZE * 1.5)), text, font=font, fill=0,
                                 anchor="ls")
        return img

    def ink(img):
        return sum(255 - v for v in img.getdata()) / 255.0

    def diff(a, b):
        # Count only visible differences: a half-unit outline change shifts
        # every antialiased edge pixel by a level or two, which says nothing
        # about the shapes.  Real movement is tens of levels.
        return sum(1 for x, y in zip(a.getdata(), b.getdata())
                   if abs(x - y) > 24)

    def raster_cmp(other, text, weight):
        """Differing pixels plus the ink delta.  Stored deltas are rounded to
        integers, so an outline may sit up to half a unit off its source; that
        flips antialiased edges without moving any contour, which is why the
        ink figure and the pixel count have to be read together."""
        a, b = render(MERGED, text, weight), render(other, text, weight)
        return "w%d:%dpx %+.2f%%" % (weight, diff(a, b),
                                     100.0 * (ink(a) - ink(b)) / ink(b))

    print("\n== raster: Latin vs Source ==")
    for text in ("Hamburg", "Rg 0123", "Wg&?"):
        print("  %-8s %s" % (text, " ".join(
            raster_cmp(LATIN, text, w) for w in (200, 400, 700, 900))))

    print("\n== raster: Han vs Han100 ==")
    for text in ("永国", "漢字", "行書体"):
        print("  %-8s %s" % (text, " ".join(
            raster_cmp(HAN, text, w) for w in (200, 400, 700, 900))))

    print("\n== raster: mixed setting, ink must grow with weight ==")
    sample = "Mizare 字体 Aa 永"
    prev = 0
    for w in WEIGHTS:
        img = render(MERGED, sample, w)
        cur = ink(img)
        print("  w=%3d  ink=%9.1f  bbox=%s  grows=%s"
              % (w, cur, img.point(lambda v: 255 if v < 250 else 0).getbbox(),
                 cur > prev))
        prev = cur

# ---------------------------------------------------------------- file

def s32(b):
    b = b + b"\0" * ((4 - len(b) % 4) % 4)
    return sum(struct.unpack(">%dI" % (len(b) // 4), b)) & 0xFFFFFFFF


data = open(MERGED, "rb").read()
num = struct.unpack(">H", data[4:6])[0]
badcs = []
for i in range(num):
    off = 12 + i * 16
    tag = data[off:off + 4]
    cs, o2off, ln = struct.unpack(">III", data[off + 4:off + 16])
    tb = data[o2off:o2off + ln]
    if tag == b"head":
        tb = tb[:8] + b"\0\0\0\0" + tb[12:]
    if s32(tb) != cs:
        badcs.append(tag.decode("latin-1"))
print("\n== file ==")
print("%s  %d bytes  tables=%d  bad checksums=%s"
      % (MERGED, len(data), num, badcs or "none"))
print("whole-file checksum = 0x%08X (want 0xB1B0AFBA)" % s32(data))
