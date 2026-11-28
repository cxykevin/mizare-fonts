"""Inspect the two source fonts before merging."""
from fontTools.ttLib import TTFont

from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent   # fonts and output live one level up

for path in (str(ROOT / "SourceSerif4[opsz,wght].ttf"),
             str(ROOT / "SourceSerif4-Italic[opsz,wght].ttf"),
             str(ROOT / "NotoSerifSC[wght].ttf"),
             str(ROOT / "NotoSerifSC-Han100[wght].ttf")):
    f = TTFont(path, lazy=True)
    print("=" * 70)
    print(path)
    print("  tables:", " ".join(sorted(f.reader.tables)))
    print("  glyphs: %d   upem: %d" % (f["maxp"].numGlyphs, f["head"].unitsPerEm))
    for a in f["fvar"].axes:
        print("  axis %-6s min=%-7g default=%-7g max=%g"
              % (a.axisTag, a.minValue, a.defaultValue, a.maxValue))
    print("  instances:", len(f["fvar"].instances) if f["fvar"].instances else 0)
    print("  avar:", f["avar"].segments if "avar" in f.reader.tables else None)
    gv = f["gvar"].variations
    ntuples = [len(v) for v in list(gv.values())[:5]]
    print("  gvar glyphs=%d sample tuple counts=%s" % (len(gv), ntuples))
    if gv:
        first = list(gv.values())
        for v in first:
            if v:
                tv = v[0]
                print("  sample tuple peak=%s start=%s end=%s"
                      % (tv.peak, tv.start, tv.end))
                break
    nm = f["name"]
    for nid in (0, 1, 2, 3, 4, 5, 6, 7, 8, 9, 11, 13, 14, 16, 17):
        r = nm.getDebugName(nid)
        if r:
            print("  name[%2d] %s" % (nid, r.replace("\n", " | ")[:150]))
    if "OS/2" in f.reader.tables:
        o = f["OS/2"]
        print("  OS/2 weightClass=%d fsSelection=0x%04X firstChar=%d"
              % (o.usWeightClass, o.fsSelection, o.usFirstCharIndex))
