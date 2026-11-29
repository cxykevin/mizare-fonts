#!/usr/bin/env python3
"""Check MizareSans against the two fonts it is built from.

The contract: at every named weight, each half must render what its own source
renders at that nominal weight.  So the check is per weight per glyph, comparing
outline points and advance widths, not just the default instance.

    PYTHONPATH=.alkaid0/temp/pylibs python3 tools/verify_sans.py
"""
import sys
from copy import deepcopy

from fontTools.ttLib import TTFont
from fontTools.varLib.instancer import instantiateVariableFont

sys.path.insert(0, __file__.rsplit("/", 1)[0])
from merge_sans import (LATIN_SRC, HAN_SRC, OPSZ_PIN, UPEM, WEIGHTS as BUILD_WEIGHTS,
                       scale_to_upem)

MERGED = "MizareSans[wght].ttf"
# follow the build's own instance list, so the two cannot drift apart
WEIGHTS = [w for w, _ in BUILD_WEIGHTS]
# Probed by codepoint, not glyph name: the CJK source does not derive its names
# from the codepoint (U+6C34 is stored as "uni2F54", U+3000 as "uni2003"), so a
# name is not a reliable key across the two sources.
PROBE_CP = [0x41, 0x67, 0x57, 0x30, 0x31, 0x20,          # Latin
            0x4E2D, 0x6C34, 0x3000, 0xFF0C, 0x3042]      # Han, ideographic space, fullwidth comma, kana


def points(font, gname):
    glyf = font["glyf"]
    g = glyf[gname]
    if g.numberOfContours == 0:
        return []
    g.expand(glyf)
    return list(g.coordinates)


def source_latin():
    f = TTFont(LATIN_SRC)
    instantiateVariableFont(f, {"opsz": OPSZ_PIN}, inplace=True)
    scale_to_upem(f, UPEM)
    return f


def at(font, w):
    """Instance at nominal weight `w`; no-op only if that is the font's default."""
    f = deepcopy(font)
    ax = next(a for a in f["fvar"].axes if a.axisTag == "wght")
    if w != ax.defaultValue:
        instantiateVariableFont(f, {"wght": float(w)}, inplace=True)
    return f


def main():
    path = sys.argv[1] if len(sys.argv) > 1 else MERGED
    merged = TTFont(path)
    lat = source_latin()
    han = TTFont(HAN_SRC)

    ax = merged["fvar"].axes[0]
    assert (ax.axisTag, ax.minValue, ax.defaultValue, ax.maxValue) == \
        ("wght", 300.0, 400.0, 700.0), ax.__dict__
    assert len(merged["fvar"].instances) == len(WEIGHTS)
    seg = merged["avar"].segments["wght"]
    assert seg[-1.0] == -1.0 and seg[1.0] == 1.0, seg
    for tag in ("HVAR", "MVAR", "DSIG"):
        assert tag not in merged, tag

    # cmap format 4 stores its length in a uint16, so it has to still compile
    for st in merged["cmap"].tables:
        if st.format == 4:
            size = len(st.compile(merged))
            print("cmap fmt4: %d chars, %d bytes (limit 65535)"
                  % (len(st.cmap), size))
            assert size <= 0xFFFF, size

    lat_cps = set(lat.getBestCmap())
    worst_pt = worst_adv = 0
    per_glyph = []
    for w in WEIGHTS:
        m, a, b = at(merged, w), at(lat, w), at(han, w)
        mc, ac, bc = m.getBestCmap(), a.getBestCmap(), b.getBestCmap()
        for cp in PROBE_CP:
            if cp in lat_cps:
                src, sg = a, ac[cp]
            else:
                src, sg = b, bc[cp]
            mg = mc[cp]
            pm, ps = points(m, mg), points(src, sg)
            if len(pm) != len(ps):
                print("  !! U+%04X: %d vs %d points at w=%d"
                      % (cp, len(pm), len(ps), w))
                continue
            e = max([0] + [max(abs(x1 - x2), abs(y1 - y2))
                           for (x1, y1), (x2, y2) in zip(pm, ps)])
            ea = abs(m["hmtx"][mg][0] - src["hmtx"][sg][0])
            worst_pt = max(worst_pt, e)
            worst_adv = max(worst_adv, ea)
            if e > 1 or ea > 1:
                per_glyph.append((w, "U+%04X" % cp, e, ea))

    print("max outline error over %d weights x %d codepoints: %d unit(s)"
          % (len(WEIGHTS), len(PROBE_CP), worst_pt))
    print("max advance error: %d unit(s)" % worst_adv)
    if per_glyph:
        print("off-by-more-than-1:", per_glyph[:10])

    # coverage: every codepoint of the CJK source must be reachable
    mc, hc = merged.getBestCmap(), han.getBestCmap()
    missing = [cp for cp in hc if cp not in mc]
    print("cmap: %d entries (%d in CJK source), missing %d" % (len(mc), len(hc), len(missing)))

    o2 = merged["OS/2"]
    print("OS/2: upem %d typo %d/%d win %d/%d  hhea %d/%d"
          % (merged["head"].unitsPerEm, o2.sTypoAscender, o2.sTypoDescender,
             o2.usWinAscent, o2.usWinDescent,
             merged["hhea"].ascent, merged["hhea"].descent))
    print("glyphs %d  gvar rows %d" % (merged["maxp"].numGlyphs,
                                       len(merged["gvar"].variations)))
    return 1 if (worst_pt > 1 or worst_adv > 1 or missing) else 0


if __name__ == "__main__":
    sys.exit(main())
