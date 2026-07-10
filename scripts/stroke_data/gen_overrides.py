#!/usr/bin/env python3
"""Generate overrides.json: hand-authored median patches on top of the
auto-extracted medians.json.  Coordinates in flipped Noto font units
(y down, headline centre ~310), measured with scanline runs.

Patches:
  a  : stroke 1 (the S-double-curl body) + stroke 2 (connector) authored.
  u  : stroke 2 (bowl incl. left horn) authored.
  ū  : stroke 2 (bowl) + stroke 3 (tail) authored.
  o,au: stroke 1+2 replaced with अ's authored body (same base letterform).
  ī  : widths bumped (coverage), geometry kept from extraction.
Run AFTER a full extract; then run extract again (merges overrides last).
"""
import json
import sys

import os
WORK = sys.argv[1] if len(sys.argv) > 1 else "stroke_work"
med = json.load(open(os.path.join(WORK, "medians.json")))

A_BODY = {"d": ("M 165 300 Q 290 258 380 310 Q 420 350 415 440 "
                "Q 405 530 300 542 L 160 540 Q 85 550 85 615 "
                "Q 88 680 175 715 Q 270 752 350 738 Q 420 720 425 640 L 425 585"),
          "w": 92}
A_CONN = {"d": "M 428 570 Q 520 585 618 556", "w": 80}
U_BOWL = {"d": ("M 420 560 Q 472 645 452 745 Q 430 838 305 862 "
                "Q 188 845 133 752 Q 96 665 83 583"), "w": 96}
UU_TAIL = {"d": ("M 470 620 Q 600 588 680 640 Q 732 700 716 770 "
                 "Q 700 845 632 862 L 598 860"), "w": 90}

ov = {}

def strokes_of(key):
    return [dict(s) for s in med[key]["strokes"]]

# -- a: replace body + connector, keep stem + headline --------------------
if "a" in med and len(med["a"]["strokes"]) == 4:
    ss = strokes_of("a")
    ss[0] = dict(A_BODY)
    ss[1] = dict(A_CONN)
    ov["a"] = {"char": "अ", "strokes": ss}

# -- u: replace bowl ------------------------------------------------------
if "u" in med and len(med["u"]["strokes"]) == 3:
    ss = strokes_of("u")
    ss[1] = dict(U_BOWL)
    ov["u"] = {"char": "उ", "strokes": ss}

# -- ū: replace bowl + tail ----------------------------------------------
if "ū" in med and len(med["ū"]["strokes"]) == 4:
    ss = strokes_of("ū")
    ss[1] = dict(U_BOWL)
    ss[2] = dict(UU_TAIL)
    ov["ū"] = {"char": "ऊ", "strokes": ss}

# -- o, au: replace the अ-body strokes (1: curl, 2: connector) ------------
for k, ch in [("o", "ओ"), ("au", "औ")]:
    if k in med and len(med[k]["strokes"]) >= 4:
        ss = strokes_of(k)
        ss[0] = dict(A_BODY)
        ss[1] = dict(A_CONN)
        ov[k] = {"char": ch, "strokes": ss}

# -- ī: width bump for coverage ------------------------------------------
if "ī" in med:
    ss = strokes_of("ī")
    for s in ss[:-1]:  # not the headline
        s["w"] = min(140, int(s["w"] * 1.25))
    ov["ī"] = {"char": "ई", "strokes": ss}

# -- ma: extraction lost the left descender (skeleton branch cut) ---------
# structure: left vertical from headline into the bottom-left loop, loop,
# bar right to the stem; then stem; headline.
if "ma" in med and len(med["ma"]["strokes"]) == 3:
    ss = strokes_of("ma")
    ss[0] = {"d": ("M 166 318 L 168 540 Q 172 595 120 588 Q 56 592 52 660 "
                   "Q 56 726 128 730 Q 192 734 196 662 Q 199 630 204 614 "
                   "Q 300 613 460 612"), "w": 100}
    ov["ma"] = {"char": "म", "strokes": ss}

# -- da: double-tracked medians from odd GIF segmentation; author the body
# as one continuous stroke: neck, roof leftward, bowl, rise, foot descender.
if "da" in med:
    ss = strokes_of("da")
    body = {"d": ("M 393 328 L 388 425 Q 375 455 290 455 Q 150 462 100 560 "
                  "Q 65 650 95 710 Q 130 775 230 798 Q 320 812 380 768 "
                  "Q 405 742 406 672 Q 428 640 443 690 Q 452 740 446 800 "
                  "L 428 950"), "w": 95}
    headline = ss[-1]
    ov["da"] = {"char": "द", "strokes": [body, headline]}

# -- ba: the GIF draws the danda in two segments (above/below the bowl
# junction); merge them into one clean vertical stroke.
import re
def coords_of(d):
    nums = [float(x) for x in re.findall(r"-?\d+(?:\.\d+)?", d)]
    return list(zip(nums[0::2], nums[1::2]))
if "ba" in med and len(med["ba"]["strokes"]) == 5:
    ss = strokes_of("ba")
    pts = coords_of(ss[1]["d"]) + coords_of(ss[2]["d"])
    xs = sorted(p[0] for p in pts)
    mx = int(xs[len(xs) // 2])
    ys = [p[1] for p in pts]
    stem = {"d": f"M {mx} {int(min(ys))} L {mx} {int(max(ys))}",
            "w": max(ss[1]["w"], ss[2]["w"])}
    ov["ba"] = {"char": "ब", "strokes": [ss[0], stem, ss[3], ss[4]]}

# keep any existing manual overrides (e.g. ka) unless regenerated here
try:
    old = json.load(open(os.path.join(WORK, "overrides.json")))
except FileNotFoundError:
    old = {}
for k, v in old.items():
    if k not in ov:
        ov[k] = v

json.dump(ov, open(os.path.join(WORK, "overrides.json"), "w"), ensure_ascii=False, indent=1)
print("overrides written for:", ", ".join(sorted(ov)))
