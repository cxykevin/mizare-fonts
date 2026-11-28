"""Render check with FreeType.

Raw pixel equality is not a useful metric here: the rasteriser rounds outline
coordinates to 26.6 fixed point, so a sub-unit outline difference (or a
variable-vs-static code path difference) moves antialiasing coverage around
without changing the weight.  What must match is the ink mass (sum of
coverage) and the ink bounding box.

Checked:
  * Han new@500 has the same ink mass as original @600  (the +100 shift)
  * Han new@900 is pixel-identical to original @900      (Black untouched)
  * Latin is pixel-identical at every weight
"""
from PIL import Image, ImageDraw, ImageFont, features
from fontTools.ttLib import TTFont

from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent   # fonts and output live one level up

SRC = str(ROOT / "NotoSerifSC[wght].ttf")
DST = str(ROOT / "NotoSerifSC-Han100[wght].ttf")
HAN_RANGES = [(0x2E80, 0x2EFF), (0x3400, 0x4DBF), (0x4E00, 0x9FFF),
              (0xF900, 0xFAFF), (0x20000, 0x2A6DF), (0x2A700, 0x2EBEF),
              (0x30000, 0x3134F)]
SIZE = 96


def is_han(cp):
    return any(a <= cp <= b for a, b in HAN_RANGES)


print("freetype:", features.version("freetype2"))

f = TTFont(SRC, lazy=True)
cmap = f.getBestCmap()
glyf, gvar = f["glyf"], f["gvar"]

iup_glyphs = set()
for cp, g in cmap.items():
    if not is_han(cp):
        continue
    tv = gvar.variations[g][0]
    n = len(glyf[g].coordinates)
    if any(d is None for d in tv.coordinates[:n]):
        iup_glyphs.add(g)

iup_chars = []
common_chars = []
for cp in sorted(cmap):
    if cp > 0xFFFF:
        continue
    if cmap[cp] in iup_glyphs:
        if len(iup_chars) < 40:
            iup_chars.append(chr(cp))
    elif is_han(cp) and len(common_chars) < 40:
        common_chars.append(chr(cp))
print("Han samples: %d ordinary, %d from IUP-implied glyphs"
      % (len(common_chars), len(iup_chars)))


def render(path, text, wght):
    font = ImageFont.truetype(path, SIZE)
    font.set_variation_by_axes([wght])
    img = Image.new("L", (SIZE * 2, SIZE * 2), 255)
    ImageDraw.Draw(img).text((0, 0), text, font=font, fill=0)
    return img


def stats(img):
    px = img.load()
    W, H = img.size
    xs, ys, area = [], [], 0
    for y in range(H):
        for x in range(W):
            v = px[x, y]
            if v < 250:
                xs.append(x)
                ys.append(y)
            area += 255 - v
    bbox = (min(xs), min(ys), max(xs), max(ys)) if xs else None
    return area / 255.0, bbox


def pixels_differ(a, b):
    pa, pb = a.load(), b.load()
    return sum(1 for y in range(a.size[1]) for x in range(a.size[0])
               if pa[x, y] != pb[x, y])


print("\n== Han new@500 vs original @600 (ink mass ratio, target 1.000) ==")
worst = None
ratios = []
for ch in common_chars + iup_chars:
    ia, ba = stats(render(DST, ch, 500))
    ib, bb = stats(render(SRC, ch, 600))
    r = ia / ib if ib else 0.0
    ratios.append(r)
    if worst is None or abs(r - 1) > abs(worst[0] - 1):
        worst = (r, ch)
lo, hi = min(ratios), max(ratios)
avg = sum(ratios) / len(ratios)
print("  n=%d  ratio avg=%.5f  min=%.5f  max=%.5f  worst=%s"
      % (len(ratios), avg, lo, hi, worst[1]))
print("  glyphs with |ratio-1| > 1%%: %d"
      % sum(1 for r in ratios if abs(r - 1) > 0.01))
print("  bbox identical (spot check): %s"
      % all(stats(render(DST, ch, 500))[1] == stats(render(SRC, ch, 600))[1]
            for ch in (common_chars + iup_chars)[:10]))

print("\n== Han @900 vs original @900 (must be pixel identical) ==")
bad = 0
for ch in (common_chars + iup_chars)[:20]:
    n = pixels_differ(render(DST, ch, 900), render(SRC, ch, 900))
    bad += (n != 0)
print("  glyphs differing at all: %d / 20" % bad)

print("\n== Latin (must be pixel identical) ==")
bad_l = 0
for text in ("Hamburg", "0123", "Rg", "Wg@&"):
    for w in (200, 400, 500, 900):
        n = pixels_differ(render(DST, text, w), render(SRC, text, w))
        if n:
            print("  %-8s @%d  differs: %d px" % (text, w, n))
            bad_l += 1
print("  latin comparisons differing: %d / 16" % bad_l)

print("\n== sanity: the Han shift is real (new@400 must NOT match orig@400) ==")
for ch in common_chars[:3]:
    ia, _ = stats(render(DST, ch, 400))
    ib, _ = stats(render(SRC, ch, 400))
    print("  %s  new400/orig400 ink ratio = %.3f" % (ch, ia / ib))
