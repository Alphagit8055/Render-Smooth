"""Give each SF Pro weight its own Tk-visible family name.

Tk only understands normal/bold, so Apple's medium/semibold/heavy faces would
otherwise be unreachable. We rewrite the name table (local copies only) so each
face registers as a distinct family, e.g. "SF Pro Display Semibold".
"""
from pathlib import Path
from fontTools.ttLib import TTFont

FONTS = Path(__file__).parent / "fonts"

MAP = {
    "SF-Pro-Display-Regular.otf": "SF Pro Display",
    "SF-Pro-Display-Medium.otf": "SF Pro Display Medium",
    "SF-Pro-Display-Semibold.otf": "SF Pro Display Semibold",
    "SF-Pro-Display-Bold.otf": "SF Pro Display Bold",
    "SF-Pro-Display-Heavy.otf": "SF Pro Display Heavy",
    "SF-Pro-Text-Regular.otf": "SF Pro Text",
    "SF-Pro-Text-Medium.otf": "SF Pro Text Medium",
    "SF-Pro-Text-Semibold.otf": "SF Pro Text Semibold",
    "SF-Pro-Text-Bold.otf": "SF Pro Text Bold",
}

for fn, fam in MAP.items():
    p = FONTS / fn
    if not p.exists():
        print("missing", fn)
        continue
    f = TTFont(str(p))
    ps = fam.replace(" ", "")
    for rec in f["name"].names:
        if rec.nameID == 1:
            rec.string = fam
        elif rec.nameID == 2:
            rec.string = "Regular"
        elif rec.nameID == 4:
            rec.string = fam
        elif rec.nameID == 6:
            rec.string = ps + "-Regular"
        elif rec.nameID == 16:
            rec.string = fam
        elif rec.nameID == 17:
            rec.string = "Regular"
        elif rec.nameID == 21:
            rec.string = fam
        elif rec.nameID == 22:
            rec.string = "Regular"
    f.save(str(p))
    print("renamed", fn, "->", fam)
