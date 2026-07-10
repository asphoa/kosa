#!/usr/bin/env python3
"""Devanagari stroke-order data pipeline for learn/aksara.html.

Derives per-letter median stroke paths (in Noto Sans Devanagari font units,
flipped-Y space: y' = ascent - y, ascent=896, upem=1000) from the Wikimedia
Commons animated stroke-order GIFs, registered onto the site's own Noto
letterforms, then refined onto the glyph centreline via a distance-field
ridge ascent.  The śirorekhā (headline) is synthesised analytically from the
Noto glyph and always appended LAST (body -> stem -> headline; Ruppel p.10,
Goldman & Sutherland Goldman §2.2).

Sub-commands:
  fetch      download the source GIFs into the cache dir
  extract    build medians.json (+ per-letter debug PNGs)
  qa         render QA overlay sheets (ghost glyph + numbered medians + GIF ref)
  build      emit the final stroke-order data file(s) for the site

Manual overrides: put corrected entries in overrides.json (same schema as
medians.json values); `extract` merges them in (override wins per letter).

Usage:
  python3 stroke_pipeline.py fetch   --work DIR
  python3 stroke_pipeline.py extract --work DIR [--only ka,ṅa]
  python3 stroke_pipeline.py qa      --work DIR [--only ka]
  python3 stroke_pipeline.py build   --work DIR --font PATH/NotoSansDevanagari-Regular.ttf \
         --out corpus-site/static/learn/assets/data/stroke-order.js

Requires: Pillow, numpy, scikit-image, scipy, fontTools  (build-time only;
nothing here ships to the site except the generated data file).
"""
import argparse
import json
import math
import os
import re
import sys
import unicodedata
import urllib.parse
import urllib.request

import numpy as np
from PIL import Image, ImageDraw, ImageFont

# ---------------------------------------------------------------- constants
ASCENT = 896
UPEM = 1000
SCALE = 0.56          # px per font unit when rasterising Noto (matches qa proto)
OX, OY = 60, 60       # raster origin -> flipped-font-unit (0,0)
CANVAS = (760, 780)   # raster canvas (wide letters like औ need the width)

COMMONS = "https://commons.wikimedia.org/wiki/Special:FilePath/"

# 44 letters.  gif: (series, commons filename).  Series "op" = Opiaterein
# Deva-X-order.gif (bigger, ghost-glyph, preferred); "jp" = JackPotte.
LETTERS = [
    # -- vowels (11) --
    ("a",   "अ", [("jp", "Devanagari a अ.gif")]),
    ("ā",   "आ", [("jp", "Devanagari aa आ.gif")]),
    ("i",   "इ", [("jp", "Devanagari i इ.gif")]),
    ("ī",   "ई", [("jp", "Devanagari ii ई.gif")]),
    ("u",   "उ", [("jp", "Devanagari u उ.gif")]),
    ("ū",   "ऊ", [("jp", "Devanagari uu ऊ.gif")]),
    ("ṛ",   "ऋ", [("jp", "Devanagari r ऋ.gif")]),
    ("e",   "ए", [("jp", "Devanagari e ए.gif")]),
    ("ai",  "ऐ", [("jp", "Devanagari ɛ ऐ.gif")]),
    ("o",   "ओ", [("jp", "Devanagari o ओ.gif")]),
    ("au",  "औ", [("jp", "Devanagari au औ.gif")]),
    # -- velars --
    ("ka",  "क", [("op", "Deva-क-order.gif"), ("jp", "Devanagari k क.gif")]),
    ("kha", "ख", [("op", "Deva-ख-order.gif"), ("jp", "Devanagari kh ख.gif")]),
    ("ga",  "ग", [("op", "Deva-ग-order.gif"), ("jp", "Devanagari g ग.gif")]),
    ("gha", "घ", [("op", "Deva-घ-order.gif"), ("jp", "Devanagari gh घ.gif")]),
    ("ṅa",  "ङ", [("op", "Deva-ङ-order.gif")]),
    # -- palatals --
    ("ca",  "च", [("op", "Deva-च-order.gif"), ("jp", "Devanagari tch च.gif")]),
    ("cha", "छ", [("op", "Deva-छ-order.gif"), ("jp", "Devanagari tchh छ.gif")]),
    ("ja",  "ज", [("op", "Deva-ज-order.gif"), ("jp", "Devanagari dʒ ज.gif")]),
    ("jha", "झ", [("op", "Deva-झ-order.gif"), ("jp", "Devanagari dʒʰ झ.gif")]),
    ("ña",  "ञ", [("op", "Deva-ञ-order.gif"), ("jp", "Devanagari ɲ ञ.gif")]),
    # -- retroflexes --
    ("ṭa",  "ट", [("op", "Deva-ट-order.gif"), ("jp", "Devanagari t̥ ट.gif")]),
    ("ṭha", "ठ", [("op", "Deva-ठ-order.gif"), ("jp", "Devanagari ʈʰ ठ.gif")]),
    ("ḍa",  "ड", [("op", "Deva-ड-order.gif"), ("jp", "Devanagari ɖ ड.gif")]),
    ("ḍha", "ढ", [("op", "Deva-ढ-order.gif"), ("jp", "Devanagari ɖʱ ढ.gif")]),
    ("ṇa",  "ण", [("op", "Deva-ण-order.gif"), ("jp", "Devanagari ɳ ण.gif")]),
    # -- dentals --
    ("ta",  "त", [("op", "Deva-त-order.gif"), ("jp", "Devanagari t त.gif")]),
    ("tha", "थ", [("op", "Deva-थ-order.gif"), ("jp", "Devanagari tʰ थ.gif")]),
    ("da",  "द", [("op", "Deva-द-order.gif"), ("jp", "Devanagari d द.gif")]),
    ("dha", "ध", [("op", "Deva-ध-order.gif"), ("jp", "Devanagari dʰ ध.gif")]),
    ("na",  "न", [("op", "Deva-न-order.gif"), ("jp", "Devanagari n न.gif")]),
    # -- labials --
    ("pa",  "प", [("op", "Deva-प-order.gif"), ("jp", "Devanagari p प.gif")]),
    ("pha", "फ", [("jp", "Devanagari pʰ फ.gif")]),
    ("ba",  "ब", [("jp", "Devanagari b ब.gif")]),
    ("bha", "भ", [("jp", "Devanagari bʰ भ.gif")]),
    ("ma",  "म", [("jp", "Devanagari m म.gif")]),
    # -- semivowels, sibilants, h --
    ("ya",  "य", [("op", "Deva-य-order.gif"), ("jp", "Devanagari j य.gif")]),
    ("ra",  "र", [("op", "Deva-र-order.gif"), ("jp", "Devanagari r र.gif")]),
    ("la",  "ल", [("op", "Deva-ल-order.gif"), ("jp", "Devanagari l ल.gif")]),
    ("va",  "व", [("jp", "Devanagari v व.gif")]),
    ("śa",  "श", [("op", "Deva-श-order.gif"), ("jp", "Devanagari ç श.gif")]),
    ("ṣa",  "ष", [("op", "Deva-ष-order.gif"), ("jp", "Devanagari ʂ ष.gif")]),
    ("sa",  "स", [("jp", "Devanagari s स.gif")]),
    ("ha",  "ह", [("op", "Deva-ह-order.gif"), ("jp", "Devanagari 42 h, ɦ ह.gif")]),
]

_SLUG = {  # unique ASCII filename stems (naive diacritic-stripping collides:
    # ṭa/ta -> "ta", śa/ṣa/sa -> "sa" ... which silently swaps letters!)
    "a": "a", "ā": "aa", "i": "i", "ī": "ii", "u": "u", "ū": "uu", "ṛ": "rr",
    "e": "e", "ai": "ai", "o": "o", "au": "au",
    "ka": "ka", "kha": "kha", "ga": "ga", "gha": "gha", "ṅa": "nga",
    "ca": "ca", "cha": "cha", "ja": "ja", "jha": "jha", "ña": "nya",
    "ṭa": "tta", "ṭha": "ttha", "ḍa": "dda", "ḍha": "ddha", "ṇa": "nna",
    "ta": "ta", "tha": "tha", "da": "da", "dha": "dha", "na": "na",
    "pa": "pa", "pha": "pha", "ba": "ba", "bha": "bha", "ma": "ma",
    "ya": "ya", "ra": "ra", "la": "la", "va": "va",
    "śa": "sha", "ṣa": "ssa", "sa": "sa", "ha": "ha",
}
def slug(key):
    """ASCII-safe, collision-free filename stem for a letter key."""
    return _SLUG[key]

# ---------------------------------------------------------------- fetch
def _valid_gif(path):
    try:
        im = Image.open(path)
        im.seek(im.n_frames - 1)
        return im.n_frames >= 2
    except Exception:
        return False

def _commons_urls(fnames):
    """Batch-resolve File: titles -> direct upload.wikimedia.org URLs (one API
    call per 50 titles; Special:FilePath gets 429-rate-limited per file)."""
    import subprocess
    urls = {}
    for i in range(0, len(fnames), 50):
        chunk = fnames[i:i + 50]
        titles = "|".join("File:" + f for f in chunk)
        api = ("https://commons.wikimedia.org/w/api.php?action=query&format=json"
               "&prop=imageinfo&iiprop=url&titles=" + urllib.parse.quote(titles))
        r = subprocess.run(["curl", "-sSL", "--fail", "--max-time", "60",
                            "-A", "paatha-stroke-pipeline/1.0", api],
                           capture_output=True, timeout=90)
        data = json.loads(r.stdout)
        norm = {}  # normalised title -> original
        for n in data["query"].get("normalized", []):
            norm[n["to"]] = n["from"]
        for page in data["query"]["pages"].values():
            t = page.get("title", "")
            orig = norm.get(t, t)
            ii = page.get("imageinfo")
            if ii:
                urls[orig.replace("File:", "")] = ii[0]["url"]
    return urls

def cmd_fetch(args):
    import subprocess
    import time
    gdir = os.path.join(args.work, "gifs")
    os.makedirs(gdir, exist_ok=True)
    wanted = []
    for key, ch, sources in LETTERS:
        for series, fname in sources:
            dest = os.path.join(gdir, f"{slug(key)}-{series}.gif")
            if os.path.exists(dest) and _valid_gif(dest):
                break  # this letter already has its preferred source
            wanted.append((key, series, fname, dest))
            break  # only fetch the first (preferred) source per letter;
                   # secondary sources can be fetched by hand if needed
    if not wanted:
        print("fetch done; nothing to do")
        return
    urls = _commons_urls([w[2] for w in wanted])
    bad = []
    for key, series, fname, dest in wanted:
        url = urls.get(fname)
        if not url:
            print(f"fetch FAIL {key} {series} (no API url) {fname}", flush=True)
            bad.append((key, series))
            continue
        ok = False
        for attempt in range(6):
            try:
                r = subprocess.run(
                    ["curl", "-sSL", "--fail", "--max-time", "90",
                     "-A", "paatha-stroke-pipeline/1.0 (kosa.asphodelus.me teaching site)",
                     "-o", dest + ".part", url],
                    capture_output=True, timeout=120)
                if r.returncode == 0 and _valid_gif(dest + ".part"):
                    os.replace(dest + ".part", dest)
                    ok = True
                    break
                if b"429" in r.stderr:
                    time.sleep(30)
            except Exception:
                pass
            time.sleep(2 + 2 * attempt)
        print(("fetch ok " if ok else "fetch FAIL ") + f"{key} {series} {fname}", flush=True)
        if not ok:
            bad.append((key, series))
        time.sleep(1.2)  # pace politely
    print("fetch done; failures:", bad)

# ---------------------------------------------------------------- gif -> ink masks
def gif_frames(path):
    """Coalesced RGB frames of the GIF."""
    im = Image.open(path)
    frames = []
    canvas = Image.new("RGBA", im.size, (255, 255, 255, 255))
    for i in range(im.n_frames):
        im.seek(i)
        fr = im.convert("RGBA")
        canvas = Image.alpha_composite(canvas, fr)
        frames.append(np.array(canvas.convert("L")))
    return frames

def ink_masks(path, thresh=100):
    """Monotone cumulative ink masks per frame (True = ink).

    Robust to (a) a leading title frame that already shows the whole letter
    (Opiaterein GIFs) and (b) a loop restart at the end: we take the longest
    run of frames with non-collapsing ink and accumulate within it."""
    frames = gif_frames(path)
    raw = [f < thresh for f in frames]
    runs, cur = [], [0]
    for i in range(1, len(raw)):
        if raw[i - 1].sum() > 200 and raw[i].sum() < 0.5 * raw[i - 1].sum():
            runs.append(cur)
            cur = [i]
        else:
            cur.append(i)
    runs.append(cur)
    best = max(runs, key=len)
    masks = [raw[i] for i in best]
    for i in range(1, len(masks)):
        masks[i] = masks[i] | masks[i - 1]
    return masks

def clean_blob(mask, min_px=4):
    from skimage.measure import label
    lab = label(mask, connectivity=2)
    out = np.zeros_like(mask)
    for i in range(1, lab.max() + 1):
        blob = lab == i
        if blob.sum() >= min_px:
            out |= blob
    return out

# ---------------------------------------------------------------- stroke split
def split_strokes(masks, join_px, gsize):
    """Group per-frame new ink into strokes.  A stroke continues only when the
    new ink touches the previous frame's fresh ink (the pen front), there was
    no idle-frame gap, and the pen didn't jump across the glyph."""
    from skimage.morphology import binary_dilation, disk
    H, W = masks[0].shape
    strokes = []
    prev_new = None
    gap = 0
    tstamp = np.full((H, W), -1, dtype=int)
    for i, m in enumerate(masks):
        new = m if i == 0 else (m & ~masks[i - 1])
        new = clean_blob(new, 3)
        if new.sum() == 0:
            gap += 1
            continue
        tstamp[new & (tstamp < 0)] = i
        joined = False
        if prev_new is not None and strokes and gap == 0:
            grown = binary_dilation(prev_new, disk(join_px))
            ov = (new & grown).sum()
            cy, cx = np.argwhere(new).mean(axis=0)
            py, px = np.argwhere(prev_new).mean(axis=0)
            jump = math.hypot(cx - px, cy - py)
            if ov > 0.12 * min(new.sum(), prev_new.sum()) and jump < 0.5 * gsize:
                strokes[-1]["mask"] |= new
                joined = True
        if not joined:
            strokes.append({"mask": new.copy()})
        prev_new = new
        gap = 0
    for s in strokes:
        s["tstamp"] = np.where(s["mask"], tstamp, 10 ** 6)
    return strokes

# ---------------------------------------------------------------- median trace
def trace_median(stroke):
    """Ordered centreline points of one stroke.

    Skeletonise the stroke mask, take the graph-diameter path of the skeleton
    (prunes spurs/forks), and orient it so that drawing time increases along
    the path (per-pixel ink timestamps from the GIF frames)."""
    from skimage.morphology import skeletonize
    mask = stroke["mask"]
    skel = skeletonize(mask)
    ys, xs = np.nonzero(skel)
    if len(xs) < 4:  # tiny stroke: fall back to mask extremes ordered by time
        ys, xs = np.nonzero(mask)
        if len(xs) == 0:
            return []
        t = stroke["tstamp"][ys, xs]
        i0, i1 = int(np.argmin(t)), int(np.argmax(t))
        return [(float(xs[i0]), float(ys[i0])), (float(xs[i1]), float(ys[i1]))]
    pix = set(zip(xs.tolist(), ys.tolist()))

    def neighbors(p):
        x, y = p
        for dx in (-1, 0, 1):
            for dy in (-1, 0, 1):
                if dx or dy:
                    q = (x + dx, y + dy)
                    if q in pix:
                        yield q

    def bfs_far(start):
        from collections import deque
        prev = {start: None}
        dq = deque([start])
        last = start
        while dq:
            cur = dq.popleft()
            last = cur
            for q in neighbors(cur):
                if q not in prev:
                    prev[q] = cur
                    dq.append(q)
        return last, prev

    a, _ = bfs_far(next(iter(pix)))
    b, prev = bfs_far(a)
    path = []
    cur = b
    while cur is not None:
        path.append(cur)
        cur = prev[cur]

    # the diameter path cuts closed loops (e.g. the bowl of ऋ's right loop):
    # splice the largest uncovered skeleton cluster back in as a detour
    def splice_uncovered(path):
        P = np.array(path, dtype=float)
        S = np.array(sorted(pix), dtype=float)
        d = np.sqrt(((S[:, None, :] - P[None, :, :]) ** 2).sum(-1)).min(1)
        unc = {tuple(int(v) for v in s) for s, dd in zip(S, d) if dd > 3.0}
        if len(unc) < max(10, 0.15 * len(pix)):
            return path
        # largest connected cluster of uncovered pixels
        clusters, seen = [], set()
        for p in unc:
            if p in seen:
                continue
            comp, stack = [], [p]
            seen.add(p)
            while stack:
                q = stack.pop()
                comp.append(q)
                for r in neighbors(q):
                    if r in unc and r not in seen:
                        seen.add(r)
                        stack.append(r)
            clusters.append(comp)
        comp = max(clusters, key=len)
        if len(comp) < 8:
            return path
        # order the cluster along its own diameter
        sub = set(comp)
        def nb2(p):
            for q in neighbors(p):
                if q in sub:
                    yield q
        def far2(start):
            from collections import deque
            prev = {start: None}
            dq = deque([start])
            last = start
            while dq:
                cur = dq.popleft()
                last = cur
                for q in nb2(cur):
                    if q not in prev:
                        prev[q] = cur
                        dq.append(q)
            return last, prev
        a2, _ = far2(comp[0])
        b2, pr2 = far2(a2)
        det = []
        cur = b2
        while cur is not None:
            det.append(cur)
            cur = pr2[cur]
        # attach at the path point nearest the detour's closest end
        D = np.array(det, dtype=float)
        dists = np.sqrt(((P[:, None, :] - D[None, [0, -1], :]) ** 2).sum(-1))
        i = int(np.unravel_index(np.argmin(dists), dists.shape)[0])
        if math.dist(path[i], det[-1]) < math.dist(path[i], det[0]):
            det.reverse()
        return path[: i + 1] + det + path[i:]

    try:
        path = splice_uncovered(path)
    except Exception:
        pass

    # orient by ink time (start = earlier-drawn end)
    ts = stroke["tstamp"]
    k = max(2, len(path) // 4)
    t_head = np.mean([ts[p[1], p[0]] for p in path[:k]])
    t_tail = np.mean([ts[p[1], p[0]] for p in path[-k:]])
    if t_head > t_tail:
        path.reverse()
    return [(float(x), float(y)) for x, y in path]

def resample(path, n):
    if len(path) < 2:
        return path
    d = [0.0]
    for i in range(1, len(path)):
        d.append(d[-1] + math.dist(path[i], path[i - 1]))
    total = d[-1]
    if total == 0:
        return [path[0]]
    out = []
    ti, targ = 0, [total * i / (n - 1) for i in range(n)]
    for t in targ:
        while ti < len(d) - 2 and d[ti + 1] < t:
            ti += 1
        seg = d[ti + 1] - d[ti]
        f = 0 if seg == 0 else (t - d[ti]) / seg
        out.append((path[ti][0] + f * (path[ti + 1][0] - path[ti][0]),
                    path[ti][1] + f * (path[ti + 1][1] - path[ti][1])))
    return out

def smooth(path, passes=2):
    for _ in range(passes):
        if len(path) < 3:
            return path
        out = [path[0]]
        for i in range(1, len(path) - 1):
            out.append(((path[i - 1][0] + path[i][0] + path[i + 1][0]) / 3,
                        (path[i - 1][1] + path[i][1] + path[i + 1][1]) / 3))
        out.append(path[-1])
        path = out
    return path

def rdp(path, eps):
    if len(path) < 3:
        return path
    def perp(p, a, b):
        ax, ay = b[0] - a[0], b[1] - a[1]
        L = math.hypot(ax, ay)
        if L == 0:
            return math.dist(p, a)
        return abs(ax * (a[1] - p[1]) - ay * (a[0] - p[0])) / L
    dmax, idx = 0, 0
    for i in range(1, len(path) - 1):
        d = perp(path[i], path[0], path[-1])
        if d > dmax:
            dmax, idx = d, i
    if dmax > eps:
        left = rdp(path[: idx + 1], eps)
        right = rdp(path[idx:], eps)
        return left[:-1] + right
    return [path[0], path[-1]]

# ---------------------------------------------------------------- Noto raster
_font_cache = {}
def noto_render(char, font_path):
    """Binary mask of the Noto glyph on the standard canvas."""
    if "img" not in _font_cache:
        _font_cache["font"] = ImageFont.truetype(font_path, int(UPEM * SCALE))
    img = Image.new("L", CANVAS, 255)
    d = ImageDraw.Draw(img)
    d.text((OX, OY), char, font=_font_cache["font"], fill=0)
    return np.array(img) < 128

def bbox_of(mask):
    ys, xs = np.nonzero(mask)
    return xs.min(), ys.min(), xs.max(), ys.max()

def signed_field(mask):
    from scipy.ndimage import distance_transform_edt, gaussian_filter
    inside = distance_transform_edt(mask)
    outside = distance_transform_edt(~mask)
    return gaussian_filter(inside - outside, 1.2)

def ridge_ascend(pt, field, steps=14, step=1.6, max_travel=26):
    """Nudge a point uphill on the signed distance field -> glyph centreline.
    Points that start outside the glyph get a longer leash so they are pulled
    back inside (the reference GIF letterform overshoots Noto's here & there)."""
    H, W = field.shape
    x, y = pt
    sx, sy = x, y
    xi, yi = int(round(min(max(x, 1), W - 2))), int(round(min(max(y, 1), H - 2)))
    if field[yi, xi] < 0:
        max_travel = max(max_travel, 62)
        steps = 30
    for _ in range(steps):
        xi, yi = int(round(x)), int(round(y))
        if not (1 <= xi < W - 1 and 1 <= yi < H - 1):
            break
        gx = (field[yi, xi + 1] - field[yi, xi - 1]) / 2
        gy = (field[yi + 1, xi] - field[yi - 1, xi]) / 2
        g = math.hypot(gx, gy)
        if g < 0.05:
            break
        x += step * gx / g
        y += step * gy / g
        if math.dist((x, y), (sx, sy)) > max_travel:
            break
    return (x, y)

# ---------------------------------------------------------------- headline
def headline_of(mask):
    """(y, x0, x1, band_h) of the śirorekhā in raster px, or None.

    A bar row either has one near-full-width run, or (letters with a broken
    bar in print: a aa o au tha dha bha sha) a total ink coverage of at least
    half the glyph width.  We take the TOPMOST contiguous band of bar rows of
    plausible thickness -- a wide horizontal feature at mid-height (e.g. the
    crossbar of क's loop) must not win.  x-extent spans ALL runs in the band:
    the shipped stroke is clipped by the glyph outline, so print-style gaps
    render correctly while the pen still travels the whole bar."""
    x0, y0, x1, y1 = bbox_of(mask)
    gw = x1 - x0 + 1
    rows = []
    for y in range(y0, y0 + int((y1 - y0) * 0.45)):
        xs = np.nonzero(mask[y])[0]
        if len(xs) == 0:
            rows.append(None)
            continue
        runs, s = [], xs[0]
        for a, b in zip(xs, xs[1:]):
            if b - a > 1:
                runs.append((s, a)); s = b
        runs.append((s, xs[-1]))
        maxrun = max(r[1] - r[0] for r in runs)
        total = sum(r[1] - r[0] + 1 for r in runs)
        if maxrun >= 0.72 * gw or total >= 0.5 * gw:
            rows.append((y, xs[0], xs[-1]))
        else:
            rows.append(None)
    # contiguous bands of bar rows, thickness plausible for the sirorekh
    bands, cur = [], []
    for r in rows:
        if r is not None:
            cur.append(r)
        else:
            if cur:
                bands.append(cur)
            cur = []
    if cur:
        bands.append(cur)
    for band in bands:  # topmost plausible band wins
        if 18 <= len(band) <= 66:
            ys = [r[0] for r in band]
            return (float(np.mean(ys)), min(r[1] for r in band),
                    max(r[2] for r in band), len(band))
    return None

# ---------------------------------------------------------------- extract one
def extract_letter(key, char, sources, work, font_path, dbg=True):
    from skimage.morphology import binary_dilation, disk
    gdir = os.path.join(work, "gifs")
    src = None
    for series, fname in sources:
        p = os.path.join(gdir, f"{slug(key)}-{series}.gif")
        if os.path.exists(p):
            src = (series, p)
            break
    if not src:
        raise FileNotFoundError(f"no gif for {key}")
    series, path = src
    thresh = 100 if series == "op" else 128
    masks = ink_masks(path, thresh)
    if not masks or masks[-1].sum() < 40:
        raise RuntimeError(f"{key}: empty ink")
    final = clean_blob(masks[-1], 6)
    gh = bbox_of(final)
    gsize = max(gh[2] - gh[0], gh[3] - gh[1])
    join = max(2, int(gsize * 0.04))
    strokes = split_strokes(masks, join, gsize)
    strokes = [s for s in strokes if s["mask"].sum() >= max(6, 0.015 * final.sum())]

    # Noto target
    nmask = noto_render(char, font_path)
    nb = bbox_of(nmask)
    field = signed_field(nmask)
    hl = headline_of(nmask)

    gx0, gy0, gx1, gy1 = bbox_of(final)
    def to_noto(p):
        fx = (p[0] - gx0) / max(1, gx1 - gx0)
        fy = (p[1] - gy0) / max(1, gy1 - gy0)
        return (nb[0] + fx * (nb[2] - nb[0]), nb[1] + fy * (nb[3] - nb[1]))

    out_strokes = []
    for s in strokes:
        raw = trace_median(s)
        if len(raw) < 2:
            continue
        pts = smooth(resample(raw, 52), 2)
        pts = [to_noto(p) for p in pts]
        # skip the GIF's headline stroke: flat, wide-ish, near glyph top --
        # also catches any stroke lying entirely within the headline band
        xs = [p[0] for p in pts]; ys_ = [p[1] for p in pts]
        w_ = max(xs) - min(xs); h_ = max(ys_) - min(ys_)
        gh_n = nb[3] - nb[1]
        if hl:
            band_tol = 0.06 * gh_n
            all_in_band = all(abs(p[1] - hl[0]) < band_tol for p in pts)
            wide_flat = (w_ > 0.6 * (nb[2] - nb[0]) and h_ < 0.14 * gh_n
                         and abs(np.mean(ys_) - hl[0]) < 0.18 * gh_n)
            if all_in_band or wide_flat:
                continue
        pts = [ridge_ascend(p, field) for p in pts]
        pts = smooth(pts, 3)
        # some GIFs draw the headline in the same pen-stroke as the body;
        # trim a head/tail run that rides along the headline band (it is
        # re-added as its own final stroke below)
        if hl:
            tol = 0.055 * (nb[3] - nb[1])
            minspan = 0.33 * (nb[2] - nb[0])
            def hl_run(seq):
                run = 0
                for p in seq:
                    if abs(p[1] - hl[0]) < tol:
                        run += 1
                    else:
                        break
                return run
            r = hl_run(reversed(pts))
            if r >= 3 and len(pts) - r >= 3:
                seg = pts[len(pts) - r:]
                if max(q[0] for q in seg) - min(q[0] for q in seg) > minspan:
                    pts = pts[: len(pts) - r]
            r = hl_run(pts)
            if r >= 3 and len(pts) - r >= 3:
                seg = pts[:r]
                if max(q[0] for q in seg) - min(q[0] for q in seg) > minspan:
                    pts = pts[r:]
        # trim endpoints that stayed outside the Noto letterform
        def inside(p):
            xi = int(round(min(max(p[0], 1), field.shape[1] - 2)))
            yi = int(round(min(max(p[1], 1), field.shape[0] - 2)))
            return field[yi, xi] > -2.5
        while len(pts) > 2 and not inside(pts[0]):
            pts.pop(0)
        while len(pts) > 2 and not inside(pts[-1]):
            pts.pop()
        # straighten near-vertical stems (danda): tall, narrow -> a clean
        # vertical line at the median x, top extended to the headline band
        xs = [p[0] for p in pts]; ys_ = [p[1] for p in pts]
        if (max(ys_) - min(ys_)) > 0.42 * (nb[3] - nb[1]) and (max(xs) - min(xs)) < 34:
            mx = float(np.median(xs))
            ytop = min(ys_)
            if hl and ytop - (hl[0] + hl[3] / 2) < 30:
                ytop = hl[0]  # start the stroke inside the headline band
            pts = [(mx, ytop), (mx, max(ys_))]
        pts = rdp(pts, 1.8)
        if len(pts) < 2:
            continue
        # local half-width -> stroke width in font units.  Generous: the
        # stroke is clipped by the glyph outline, so overshooting width just
        # hugs the letterform, while undershooting leaves gaps.
        from scipy.ndimage import map_coordinates
        arr = np.array(pts)
        vals = map_coordinates(field, [arr[:, 1], arr[:, 0]], order=1)
        halfw = float(np.clip(np.median(vals), 6, 34))
        wunits = int(np.clip(2 * halfw / SCALE * 1.35 + 10, 66, 140))
        # extend the endpoints along the local tangent so the round cap
        # floods square glyph terminals (overshoot is clipped away)
        wpx = wunits * SCALE
        def extended(p_end, p_in, dist):
            dx, dy = p_end[0] - p_in[0], p_end[1] - p_in[1]
            L = math.hypot(dx, dy)
            if L < 0.5:
                return p_end
            return (p_end[0] + dx / L * dist, p_end[1] + dy / L * dist)
        pts[0] = extended(pts[0], pts[1], wpx * 0.55)
        pts[-1] = extended(pts[-1], pts[-2], wpx * 0.55)
        out_strokes.append({"pts": pts, "w": wunits})

    # analytic headline, appended last (band centre + band thickness -> width;
    # ends overshoot slightly so the round cap floods the bar's square corners)
    if hl:
        yc, rx0, rx1, band_h = hl
        wunits = int(np.clip(band_h / SCALE * 1.25 + 10, 60, 110))
        ov = wunits * SCALE * 0.3
        out_strokes.append({"pts": [(rx0 - ov, yc), (rx1 + ov, yc)], "w": wunits})

    # px -> flipped font units
    def fu(p):
        return (round((p[0] - OX) / SCALE), round((p[1] - OY) / SCALE))
    strokes_json = []
    for s in out_strokes:
        pts = [fu(p) for p in s["pts"]]
        d = "M " + " L ".join(f"{x} {y}" for x, y in pts)
        strokes_json.append({"d": d, "w": s["w"]})

    # ink coverage: what fraction of the Noto glyph do the clipped strokes
    # actually paint?  <0.97 will show as a visible gap in the final frame.
    ink = Image.new("L", CANVAS, 0)
    dr = ImageDraw.Draw(ink)
    for s in out_strokes:
        pp = [(p[0], p[1]) for p in s["pts"]]
        wpx = max(2, int(s["w"] * SCALE))
        dr.line(pp, fill=255, width=wpx, joint="curve")
        for p in (pp[0], pp[-1]):
            r = wpx / 2
            dr.ellipse([p[0] - r, p[1] - r, p[0] + r, p[1] + r], fill=255)
    inked = (np.array(ink) > 0) & nmask
    cov = inked.sum() / max(1, nmask.sum())
    # deep gaps: uncovered regions that survive erosion (not just edge slivers)
    from scipy.ndimage import binary_erosion
    deep = binary_erosion(nmask & ~inked, np.ones((7, 7)))
    gap = deep.sum() / max(1, nmask.sum())
    if dbg:
        dbgdir = os.path.join(work, "debug")
        os.makedirs(dbgdir, exist_ok=True)
        H, W = nmask.shape
        rgb = np.full((H, W, 3), 255, dtype=np.uint8)
        rgb[nmask] = (205, 205, 205)
        rgb[inked] = (120, 170, 120)
        rgb[nmask & ~inked] = (250, 190, 190)
        rgb[deep] = (220, 40, 40)
        Image.fromarray(rgb).save(os.path.join(dbgdir, f"{slug(key)}-cov.png"))

    if dbg:
        dbgdir = os.path.join(work, "debug")
        os.makedirs(dbgdir, exist_ok=True)
        # colour-composite of the GIF stroke segmentation (ground truth check)
        H, W = final.shape
        rgb = np.full((H, W, 3), 255, dtype=np.uint8)
        rgb[final] = (200, 200, 200)
        for i, s in enumerate(strokes):
            rgb[s["mask"]] = QA_COLORS[i % len(QA_COLORS)]
        Image.fromarray(rgb).save(os.path.join(dbgdir, f"{slug(key)}-gif-final.png"))
    return {"char": char, "strokes": strokes_json, "src": f"{series}",
            "cov": round(float(cov), 3), "gap": round(float(gap), 4)}

def derive_aa(data, font_path):
    """आ = अ body + right daṇḍa + आ's own headline.  The tiny JackPotte आ GIF
    (67x63 px, with a bulk final frame) extracts badly; deriving from the
    good अ extraction is both cleaner and textbook-correct (body, then the
    extra vertical, headline last)."""
    if "a" not in data or not data["a"]["strokes"]:
        return None
    nmask = noto_render("आ", font_path)
    hl = headline_of(nmask)
    if hl is None:
        return None
    yc, rx0, rx1, band_h = hl
    x0, y0, x1, y1 = bbox_of(nmask)
    gh = y1 - y0
    # rightmost vertical bar: columns whose dark run below the headline is tall
    cols = []
    for x in range(x1, x0, -1):
        col = np.nonzero(nmask[int(yc + band_h) : y1 + 1, x])[0]
        if len(col) > 0.55 * gh:
            cols.append(x)
        elif cols:
            break
    if not cols:
        return None
    cx = (max(cols) + min(cols)) / 2
    barw = max(cols) - min(cols) + 1
    ybot = y0 + np.nonzero(nmask[:, int(cx)])[0].max() - 0  # abs row
    ybot = np.nonzero(nmask[:, int(cx)])[0].max()
    fu = lambda px, py: (round((px - OX) / SCALE), round((py - OY) / SCALE))
    sx, sy0 = fu(cx, yc)
    _, sy1 = fu(cx, ybot)
    wstem = int(np.clip(barw / SCALE * 1.25 + 10, 66, 120))
    whl = int(np.clip(band_h / SCALE * 1.25 + 10, 60, 110))
    ov = whl * 0.3
    hx0, hy = fu(rx0 - ov, yc)
    hx1, _ = fu(rx1 + ov, yc)
    strokes = [s for s in data["a"]["strokes"][:-1]]  # अ body (its own headline dropped)
    strokes = json.loads(json.dumps(strokes))
    strokes.append({"d": f"M {sx} {sy0} L {sx} {sy1}", "w": wstem})
    strokes.append({"d": f"M {hx0} {hy} L {hx1} {hy}", "w": whl})
    return {"char": "आ", "strokes": strokes, "src": "derived(a)"}


def cmd_extract(args):
    only = set(args.only.split(",")) if args.only else None
    med_path = os.path.join(args.work, "medians.json")
    data = {}
    if os.path.exists(med_path) and only:
        data = json.load(open(med_path))
    fails = []
    for key, ch, sources in LETTERS:
        if only and key not in only:
            continue
        try:
            data[key] = extract_letter(key, ch, sources, args.work, args.font)
            cov = data[key].get("cov", 0)
            gap = data[key].get("gap", 0)
            flag = "" if gap <= 0.006 else "  <-- VISIBLE GAP, review/override"
            print(f"ok  {key} ({ch}) strokes={len(data[key]['strokes'])} "
                  f"src={data[key]['src']} cov={cov} gap={gap}{flag}")
        except Exception as e:
            fails.append(key)
            print(f"FAIL {key} ({ch}): {e}")
    # आ: derive from अ (see derive_aa docstring)
    if (not only or "ā" in only) and "a" in data:
        der = derive_aa(data, args.font)
        if der:
            data["ā"] = der
            print("ok  ā (आ) derived from अ:", len(der["strokes"]), "strokes")
    # merge manual overrides (override wins)
    ov_path = os.path.join(args.work, "overrides.json")
    if os.path.exists(ov_path):
        ov = json.load(open(ov_path))
        for k, v in ov.items():
            if only and k not in only:
                continue
            v.setdefault("src", "manual")
            data[k] = v
            print(f"override {k}")
    json.dump(data, open(med_path, "w"), ensure_ascii=False, indent=1)
    print("wrote", med_path, "fails:", fails)

# ---------------------------------------------------------------- qa sheets
def sample_d(d):
    toks = re.findall(r"([MLQC])\s*((?:-?[\d.]+[,\s]*)+)", d)
    pts, cur = [], None
    for cmd, nums in toks:
        v = [float(x) for x in re.split(r"[,\s]+", nums.strip())]
        if cmd == "M":
            cur = (v[0], v[1]); pts.append(cur)
        elif cmd == "L":
            for i in range(0, len(v), 2):
                cur = (v[i], v[i + 1]); pts.append(cur)
        elif cmd == "Q":
            for i in range(0, len(v), 4):
                p0, p1, p2 = cur, (v[i], v[i + 1]), (v[i + 2], v[i + 3])
                for t in [j / 24 for j in range(1, 25)]:
                    pts.append(((1 - t) ** 2 * p0[0] + 2 * (1 - t) * t * p1[0] + t * t * p2[0],
                                (1 - t) ** 2 * p0[1] + 2 * (1 - t) * t * p1[1] + t * t * p2[1]))
                cur = p2
        elif cmd == "C":
            for i in range(0, len(v), 6):
                p0, p1, p2, p3 = cur, (v[i], v[i + 1]), (v[i + 2], v[i + 3]), (v[i + 4], v[i + 5])
                for t in [j / 24 for j in range(1, 25)]:
                    a = (1 - t) ** 3; b = 3 * (1 - t) ** 2 * t; c = 3 * (1 - t) * t * t; e = t ** 3
                    pts.append((a * p0[0] + b * p1[0] + c * p2[0] + e * p3[0],
                                a * p0[1] + b * p1[1] + c * p2[1] + e * p3[1]))
                cur = p3
    return pts

QA_COLORS = [(214, 40, 40), (30, 110, 220), (26, 150, 65), (216, 130, 0),
             (150, 40, 190), (0, 150, 160), (170, 90, 40)]

def qa_letter(key, entry, work, font_path):
    font = ImageFont.truetype(font_path, int(UPEM * SCALE))
    img = Image.new("RGB", (CANVAS[0] + 240, CANVAS[1]), "white")
    d = ImageDraw.Draw(img)
    d.text((OX, OY), entry["char"], font=font, fill=(212, 212, 212))
    for i, s in enumerate(entry["strokes"]):
        pts = [(OX + x * SCALE, OY + y * SCALE) for x, y in sample_d(s["d"])]
        col = QA_COLORS[i % len(QA_COLORS)]
        if len(pts) > 1:
            d.line(pts, fill=col, width=6, joint="curve")
        p0 = pts[0]
        d.ellipse([p0[0] - 10, p0[1] - 10, p0[0] + 10, p0[1] + 10], fill=col)
        d.text((p0[0] - 3, p0[1] - 7), str(i + 1), fill="white")
        pe = pts[-1]
        d.ellipse([pe[0] - 7, pe[1] - 7, pe[0] + 7, pe[1] + 7], outline=col, width=3)
    # reference: final composite of the source gif
    ref = os.path.join(work, "debug", f"{slug(key)}-gif-final.png")
    if os.path.exists(ref):
        r = Image.open(ref).convert("RGB")
        r.thumbnail((220, 220))
        img.paste(r, (CANVAS[0] + 8, 60))
    d.text((CANVAS[0] + 8, 20), f"{key}  src={entry.get('src','?')}", fill=(0, 0, 0))
    out = os.path.join(work, "qa", f"qa-{slug(key)}.png")
    os.makedirs(os.path.dirname(out), exist_ok=True)
    img.save(out)
    return out

def cmd_qa(args):
    data = json.load(open(os.path.join(args.work, "medians.json")))
    only = set(args.only.split(",")) if args.only else None
    outs = []
    for key, entry in data.items():
        if only and key not in only:
            continue
        outs.append(qa_letter(key, entry, args.work, args.font))
    # contact sheets of 6
    keys = [k for k, _, _ in LETTERS if k in data and (not only or k in only)]
    for si in range(0, len(keys), 6):
        chunk = keys[si:si + 6]
        tiles = [Image.open(os.path.join(args.work, "qa", f"qa-{slug(k)}.png")) for k in chunk]
        tw, th = 500, 390
        sheet = Image.new("RGB", (tw * 3, th * 2), "white")
        for i, t in enumerate(tiles):
            t.thumbnail((tw, th))
            sheet.paste(t, ((i % 3) * tw, (i // 3) * th))
        sp = os.path.join(args.work, "qa", f"sheet-{si//6:02d}.png")
        sheet.save(sp)
        print("sheet", sp, chunk)

# ---------------------------------------------------------------- build final
def glyph_outline(char, font_path):
    from fontTools.ttLib import TTFont
    from fontTools.pens.svgPathPen import SVGPathPen
    from fontTools.pens.transformPen import TransformPen
    if "tt" not in _font_cache:
        _font_cache["tt"] = TTFont(font_path)
    tt = _font_cache["tt"]
    cmap = tt.getBestCmap()
    gname = cmap[ord(char)]
    gs = tt.getGlyphSet()
    pen = SVGPathPen(gs)
    tpen = TransformPen(pen, (1, 0, 0, -1, 0, ASCENT))
    gs[gname].draw(tpen)
    d = pen.getCommands()
    # round coordinates to ints to shrink payload
    d = re.sub(r"-?\d+\.\d+", lambda m: str(int(round(float(m.group(0))))), d)
    return d

def cmd_build(args):
    data = json.load(open(os.path.join(args.work, "medians.json")))
    order = [k for k, _, _ in LETTERS]
    missing = [k for k in order if k not in data]
    if missing:
        print("WARNING missing letters:", missing)
    # uniform vertical range across letters, per-letter x range
    entries = {}
    ymin, ymax = 10 ** 9, -10 ** 9
    boxes = {}
    for key, ch, _ in LETTERS:
        if key not in data:
            continue
        m = noto_render(ch, args.font)
        x0, y0, x1, y1 = bbox_of(m)
        fx0, fy0 = (x0 - OX) / SCALE, (y0 - OY) / SCALE
        fx1, fy1 = (x1 - OX) / SCALE, (y1 - OY) / SCALE
        boxes[key] = (fx0, fy0, fx1, fy1)
        ymin, ymax = min(ymin, fy0), max(ymax, fy1)
    ymin -= 36; ymax += 36
    for key, ch, _ in LETTERS:
        if key not in data:
            continue
        fx0, _, fx1, _ = boxes[key]
        vb = (int(fx0 - 42), int(ymin), int(fx1 - fx0 + 84), int(ymax - ymin))
        entries[data[key]["char"]] = {
            "iast": key,
            "viewBox": f"{vb[0]} {vb[1]} {vb[2]} {vb[3]}",
            "outline": glyph_outline(ch, args.font),
            "strokes": data[key]["strokes"],
        }
    payload = json.dumps(entries, ensure_ascii=False, separators=(",", ":"))
    js = ("/* Devanagari stroke-order data - generated by scripts/stroke_pipeline.py.\n"
          "   Medians derived from Wikimedia Commons 'Devanagari stroke order' GIFs\n"
          "   (JackPotte, CC BY-SA 3.0; Opiaterein/Bhadani, CC BY 3.0), re-registered\n"
          "   onto Noto Sans Devanagari (OFL) letterforms. Headline drawn last per\n"
          "   Ruppel (2017) p.10 & Goldman & Sutherland Goldman, Devavanipravesika 2.2. */\n"
          "window.__STROKES=" + payload + ";\n"
          "if(window.__strokesReady)window.__strokesReady();\n")
    for out in args.out:
        os.makedirs(os.path.dirname(out), exist_ok=True)
        with open(out, "w") as f:
            f.write(js)
        print("wrote", out, f"{len(js)/1024:.0f} KB")

# ---------------------------------------------------------------- main
def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=["fetch", "extract", "qa", "build"])
    ap.add_argument("--work", required=True)
    ap.add_argument("--font", default=None, help="NotoSansDevanagari-Regular.ttf")
    ap.add_argument("--only", default=None)
    ap.add_argument("--out", nargs="*", default=[])
    args = ap.parse_args()
    if args.cmd != "fetch" and not args.font:
        ap.error("--font required")
    {"fetch": cmd_fetch, "extract": cmd_extract, "qa": cmd_qa, "build": cmd_build}[args.cmd](args)

if __name__ == "__main__":
    main()
