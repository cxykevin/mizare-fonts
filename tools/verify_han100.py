"""Verify NotoSerifSC-Han100[wght].ttf against the original Noto Serif SC VF.

Design of the build (see han_shift.py): a single gvar tuple per glyph makes the
rendering affine in the design coordinate d, so the Han response is
    s(d) = o + (1-o)*d
pinned to s(d(500)) = d(600) and s(1) = 1.  That means:
  * Han @500 matches the original @600
  * Han @900 matches the original @900 (Black end, no extrapolation)
  * other nominal weights follow the same straight line in design space
    (so @400 is *not* the original @500; see the equivalent-weight table)
Everything outside Han must be bit-for-bit unchanged.
"""
import gc
import struct

from fontTools.ttLib import TTFont
from fontTools.varLib.instancer import instantiateVariableFont

from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent   # fonts and output live one level up

SRC = str(ROOT / "NotoSerifSC[wght].ttf")
DST = str(ROOT / "NotoSerifSC-Han100[wght].ttf")
HAN_RANGES = [(0x2E80, 0x2EFF), (0x3400, 0x4DBF), (0x4E00, 0x9FFF),
              (0xF900, 0xFAFF), (0x20000, 0x2A6DF), (0x2A700, 0x2EBEF),
              (0x30000, 0x3134F)]


def is_han(cp):
    return any(a <= cp <= b for a, b in HAN_RANGES)


orig = TTFont(SRC, lazy=True)
new = TTFont(DST, lazy=True)
cmap = orig.getBestCmap()
han = {g for cp, g in cmap.items() if is_han(cp)}
allg = set(orig.getGlyphOrder())
latin = sorted(allg - han)

print("== structure ==")
print("glyphs  orig=%d new=%d" % (len(orig.getGlyphOrder()), len(new.getGlyphOrder())))
print("cmap    orig=%d new=%d" % (len(cmap), len(new.getBestCmap())))
print("glyphOrder identical:", orig.getGlyphOrder() == new.getGlyphOrder())
print("cmap identical      :", cmap == new.getBestCmap())
for tag in ("fvar", "avar", "HVAR", "gvar", "hmtx"):
    a = orig.reader.tables[tag].length if tag in orig.reader.tables else None
    b = new.reader.tables[tag].length if tag in new.reader.tables else None
    print("  %-5s %10s -> %10s" % (tag, a, b))
for tag in ("fvar", "avar", "HVAR"):
    same = orig.reader[tag] == new.reader[tag] if tag in orig.reader.tables else None
    print("  %-5s raw bytes identical: %s" % (tag, same))

adv_bad = [g for g in allg if orig["hmtx"][g][0] != new["hmtx"][g][0]]
print("advance changed glyphs:", len(adv_bad))
print("han lsb != xMin in new:",
      sum(1 for g in han if new["hmtx"][g][1] != new["glyf"][g].xMin))

iup = set()
for g in han:
    tv = orig["gvar"].variations[g][0]
    n = len(orig["glyf"][g].coordinates)
    if any(d is None for d in tv.coordinates[:n]):
        iup.add(g)
print("han glyphs with IUP-implied deltas in source:", len(iup))

# non-Han gvar data must be untouched
bit_ident = sum(1 for g in latin
                if repr(orig["gvar"].variations.get(g)) ==
                repr(new["gvar"].variations.get(g)))
print("non-Han gvar tuples identical: %d / %d" % (bit_ident, len(latin)))

# ---- instancing-based outline comparison ----------------------------------


def outline(glyf, g):
    gl = glyf[g]
    if gl.numberOfContours == 0:
        return ()
    if gl.isComposite():
        return tuple((c.glyphName, c.x, c.y, tuple(c.transform))
                     for c in gl.components)
    return tuple(gl.coordinates)


def snapshot(path, w, names):
    f = TTFont(path)
    instantiateVariableFont(f, {"wght": w}, inplace=True, optimize=False)
    glyf = f["glyf"]
    out = {g: outline(glyf, g) for g in names}
    del f
    gc.collect()
    return out


def compare(A, B, label, tol):
    worst, worst_g, nbad, exact = 0.0, None, 0, 0
    for g in A:
        a, b = A[g], B[g]
        if len(a) != len(b):
            print("  %s: SHAPE DIFF %s %d/%d" % (label, g, len(a), len(b)))
            nbad += 1
            continue
        d = 0.0
        for pa, pb in zip(a, b):
            if isinstance(pa, tuple) and len(pa) == 4:          # component
                if pa[0] != pb[0]:
                    print("  %s: COMPONENT DIFF %s" % (label, g))
                    nbad += 1
                    break
                d = max(d, abs(pa[1] - pb[1]), abs(pa[2] - pb[2]))
            else:
                d = max(d, abs(pa[0] - pb[0]), abs(pa[1] - pb[1]))
        if d == 0:
            exact += 1
        if d > worst:
            worst, worst_g = d, g
        if d > tol:
            nbad += 1
    print("  %-28s n=%-6d exact=%-6d max|diff|=%.4f (%s)  worse than %.1f: %d"
          % (label, len(A), exact, worst, worst_g, tol, nbad))
    return nbad


print("\n== Han: pinned weights (must match) ==")
bad = 0
for wn, wo in ((500, 600), (900, 900)):
    A = snapshot(DST, wn, sorted(han))
    B = snapshot(SRC, wo, sorted(han))
    bad += compare(A, B, "han new@%d vs orig@%d" % (wn, wo), 1.0)
    del A, B
    gc.collect()

print("\n== Han: informative - other weights follow the affine map ==")
A = snapshot(DST, 400, sorted(han))
B = snapshot(SRC, 500, sorted(han))
compare(A, B, "han new@400 vs orig@500", 1.0)
del A, B
gc.collect()

print("\n== non-Han: must be untouched ==")
for w in (400, 500, 900):
    A = snapshot(DST, w, latin)
    B = snapshot(SRC, w, latin)
    bad += compare(A, B, "latin new@%d vs orig@%d" % (w, w), 0.0)
    del A, B
    gc.collect()

# ---- equivalent original weight -------------------------------------------

av = orig["avar"].segments["wght"]
axis = orig["fvar"].axes[0]
dflt, hi = axis.defaultValue, axis.maxValue


def design(w):
    t = (w - dflt) / (hi - dflt)
    ks = sorted(av)
    if t <= ks[0]:
        return av[ks[0]]
    for a, b in zip(ks, ks[1:]):
        if a <= t <= b:
            return av[a] + (t - a) / (b - a) * (av[b] - av[a]) if b > a else av[a]
    return av[ks[-1]]


def nominal(v):
    ks = sorted(av)
    if v <= av[ks[0]]:
        return dflt + (hi - dflt) * ks[0]
    for k1, k2 in zip(ks, ks[1:]):
        v1, v2 = av[k1], av[k2]
        if v1 <= v <= v2:
            return dflt + (hi - dflt) * (k1 + (v - v1) / (v2 - v1) * (k2 - k1)
                                         if v2 > v1 else k1)
    return hi


d500, d600 = design(500), design(600)
k = (1.0 - d600) / (1.0 - d500)
o = 1.0 - k
print("\n== what a Han glyph shows, expressed as an original weight ==")
print("   (s(d) = %.6f + %.6f*d)" % (o, k))
for w in range(200, 901, 100):
    s = o + k * design(w)
    print("   nominal %3d  ->  looks like original %6.1f   (+%+.0f)"
          % (w, nominal(s), nominal(s) - w))

# ---- file checks -----------------------------------------------------------


def s32(b):
    b = b + b"\0" * ((4 - len(b) % 4) % 4)
    return sum(struct.unpack(">%dI" % (len(b) // 4), b)) & 0xFFFFFFFF


data = open(DST, "rb").read()
num = struct.unpack(">H", data[4:6])[0]
badcs = []
for i in range(num):
    off = 12 + i * 16
    tag = data[off:off + 4]
    cs, o2, ln = struct.unpack(">III", data[off + 4:off + 16])
    tb = data[o2:o2 + ln]
    if tag == b"head":        # head is checksummed with checkSumAdjustment zeroed
        tb = tb[:8] + b"\0\0\0\0" + tb[12:]
    if s32(tb) != cs:
        badcs.append(tag.decode())
print("\n== file ==")
print("%s  %d bytes  tables=%d  bad per-table checksums=%s"
      % (DST, len(data), num, badcs or "none"))
print("whole-file checksum = 0x%08X (want 0xB1B0AFBA)" % s32(data))
print("\noutline checks failing tolerance:", bad)
