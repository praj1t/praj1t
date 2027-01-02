#!/usr/bin/env python3
"""Render the animated SVG cards for the GitHub profile README.

    python scripts/render_cards.py            # animated cards -> cards/, README block refreshed
    STATIC=1 python scripts/render_cards.py   # final frame only -> preview/ (cards + index.html)

Every card is an SVG that GitHub shows through an <img> tag, so only features that
work in that context are used: an inline <style> block (CSS keyframes), SMIL
<animate>/<animateTransform>, and fonts embedded as base64 WOFF data URIs. No scripts,
no external requests, no foreignObject. Each embedded font is cut down with pyftsubset to
the glyphs that card actually draws.

Animations are staggered with a global timeline so the page plays top to bottom, and all
of them are switched off under `prefers-reduced-motion: reduce`.

Input : data/github.json (refreshed daily by the workflow), assets/portrait.png (cut-out photo)
Output: cards/*.svg and the block between the cards markers in README.md
"""
from __future__ import annotations

import base64
import datetime as dt
import hashlib
import html
import io
import json
import math
import os
import random
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from fontTools.ttLib import TTFont

# ======================================================================================
# CONFIG - everything you are likely to edit lives in this block
# ======================================================================================
USERNAME = os.environ.get("PROFILE_USER", "praj1t")

NAME = "Prajit Balan"  # drawn on two lines: first word, then the rest
NAME_TRACKING = -1.5   # letter-spacing of the name, px
NAME_LINE_HEIGHT = 1.0  # distance between the two lines of the name, in ems
SUBTITLE = "Computer Engineering @ University of Waterloo"  # single italic serif line under the name
LIKE_TO_DO_LABEL = "ABOUT"
LIKE_TO_DO = (
    "Building AI agents and full-stack systems. "
    "Currently learning inference."
)

# Hand-set numbers (GitHub can't know these).
HACKATHONS_ATTENDED = 2
HACKATHONS_WON = 2

LINKEDIN_URL = "https://www.linkedin.com/in/prajitbalan"
X_URL = "https://x.com/prajitbalan"
WEBSITE_TEXT = "prajit.work"
WEBSITE_URL = "https://prajit.work"

# Palette: white, black and gold. Light cards use LIGHT, the project cards use DARK.
GOLD = "#B8902F"  # marks and rules on white
LIGHT = {
    "bg1": "#FFFFFF", "bg2": "#F4F2EC", "border": "#E3DED1",
    "text": "#0D0D0D", "text_2": "#3B3934", "muted": "#6B675F", "dim": "#8F8A7F",
    "line": "#DDD8CB", "deep": "#E9E5DA", "gold": GOLD, "gold_text": "#8A6A14", "chip": "#FFFFFF",
}
DARK = {
    "bg1": "#1B1B1B", "bg2": "#0B0B0B", "border": "#2C2C2C",
    "text": "#FFFFFF", "text_2": "#D6D2C8", "muted": "#A39E92", "dim": "#7D786E",
    "line": "#303030", "deep": "#222222", "gold": "#D8B24A", "gold_text": "#E2C468", "chip": "#141414",
}
# Contribution graph: dark card, gold ramp (empty -> busiest), rolling window in weeks.
DARK_GOLD_RAMP = ["#1F1E1C", "#42351A", "#7A5E1D", "#B8902F", "#E6C15A"]
GRAPH_WEEKS = 26
EXTRA_REPO_DATES: list[str] = []  # optional extra YYYY-MM-DD dates to mark with a new-repo icon

# Fonts: source WOFFs live in fonts/ (SIL OFL). key -> (file, css family, weight, style)
FONTS = {
    "display": ("unbounded-latin-800-normal.woff", "PX Display", 800, "normal"),
    "subi": ("plus-jakarta-sans-latin-500-italic.woff", "PX Sub Italic", 500, "italic"),
    "grotesk": ("space-grotesk-latin-400-normal.woff", "PX Grotesk", 400, "normal"),
    "sans": ("inter-latin-400-normal.woff", "PX Sans", 400, "normal"),
    "sansb": ("inter-latin-600-normal.woff", "PX Sans Semibold", 600, "normal"),
    "mono": ("jetbrains-mono-latin-400-normal.woff", "PX Mono", 400, "normal"),
    "monob": ("jetbrains-mono-latin-700-normal.woff", "PX Mono Bold", 700, "normal"),
}
FALLBACKS = {
    "display": "Unbounded,'Arial Black','Helvetica Neue',Arial,sans-serif",
    "subi": "'Plus Jakarta Sans',Inter,'Helvetica Neue',Arial,sans-serif",
    "grotesk": "'Space Grotesk',Inter,'Helvetica Neue',Arial,sans-serif",
    "sans": "Inter,'Helvetica Neue',Arial,sans-serif",
    "sansb": "Inter,'Helvetica Neue',Arial,sans-serif",
    "mono": "'JetBrains Mono',ui-monospace,Menlo,Consolas,monospace",
    "monob": "'JetBrains Mono',ui-monospace,Menlo,Consolas,monospace",
}

# The projects row: a heading, then one card per project, all drawn the same way.
PROJECTS_HEADING = ("Featured ", "projects")  # the second part is set in gold
# name : title on the card            desc: one or two sentences (falls back to the repo's description)
# url  : where a click on the card goes
# aliases: other spellings of the repo name, used to pick up its language and stars from data/github.json
# footer : optional; overrides the bottom line (by default: language, stars, and where the link goes)
FEATURED = [
    {"name": "NeuroSight", "aliases": ["neurosight", "neuro-sight"], "url": "https://writeontime.ink",
     "desc": "Pulls records, timelines, assessments, and trends into one queryable workspace "
             "so you don't have to do it all by hand."},
    {"name": "NavIQ", "aliases": ["naviq", "nav-iq"], "url": "https://github.com/praj1t/NavIQ",
     "desc": "Find Indian mutual funds using natural language. Built for beginners, with full "
             "AMFI-backed metrics for advanced investors."},
    {"name": "Callender", "aliases": [], "url": "https://github.com/praj1t/Callender",
     "desc": "Inbound AI voice agent that answers phone calls, checks live availability, "
             "and manages Google Calendar bookings."},
]

# Portrait. The cut-out is turned into a braille stipple matrix on the dark cosmic hero.
PORTRAIT_FILE = "portrait.png"
PORTRAIT_DOT_STEP = 2.6      # subpixel dot spacing inside each 2x4 braille cell, px
PORTRAIT_SHARPEN = 135       # unsharp-mask strength, percent
HERO_MIN_H = 400

# Layout. Cards are drawn 840 wide: about the width of a profile README at 100%.
W = 840
TILE_W = 273  # 32.5% of W, so a tile row is drawn at 1:1 when it is shown at 32.5%
PAD = 36
MARGIN_Y = 6  # transparent breathing room above and below every card
RADIUS = 28
TILE_GAP = 8  # px of space between the three tiles
TILE_VALUE_SIZE, TILE_TRACKING = 30, -0.6
HEADING_SIZE = 24  # card titles

# Global timeline (seconds): when each card starts. Cards load together, so a card's
# own animations are offset by this to make the page play top to bottom.
T_HERO = 0.0
T_TILES = [0.55, 0.7, 0.85]
T_REPO0, T_REPO_STEP = 1.15, 0.22

# Looping effects. Every card repeats on the same clock, each a little later than the one
# above it, so the shine travels down the page again every LOOP seconds.
LOOP = 8.0
L_NAME, L_PORTRAIT = 1.6, 2.4
L_TILES = [3.2, 3.4, 3.6]
L_PROJECTS, L_PROJECT_STEP = 4.2, 0.2
L_GRAPH = 5.2
SHINE = "#E9C96B"  # the glint that crosses the name

# ======================================================================================
ROOT = Path(__file__).resolve().parent.parent
FONT_DIR = ROOT / "fonts"
DATA_FILE = ROOT / "data" / "github.json"
STATIC = os.environ.get("STATIC", "").strip().lower() not in ("", "0", "false", "no")
OUT_DIR = ROOT / ("preview" if STATIC else "cards")

README_START = "<!-- cards:start -->"
README_END = "<!-- cards:end -->"


# --------------------------------------------------------------------------- helpers
def esc(s: str) -> str:
    return html.escape(str(s), quote=True)


def hex_rgb(h: str) -> tuple[int, int, int]:
    h = h.lstrip("#")
    return int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)


def mix(a: str, b: str, t: float) -> str:
    ra, rb = hex_rgb(a), hex_rgb(b)
    return "#%02X%02X%02X" % tuple(round(x + (y - x) * t) for x, y in zip(ra, rb))


def fmt(n: float) -> str:
    """Compact SVG number."""
    s = f"{n:.2f}".rstrip("0").rstrip(".")
    return "0" if s in ("-0", "") else s


def fmt_int(n: int) -> str:
    return f"{n:,}"


def fmt_date(iso: str, with_year: bool = True) -> str:
    d = dt.date.fromisoformat(iso[:10])
    return f"{d.strftime('%b')} {d.day}" + (f", {d.year}" if with_year else "")


def norm(s: str) -> str:
    return re.sub(r"[^a-z0-9]", "", s.lower())



# ------------------------------------------------------------------ font measuring + subsetting
class FontBook:
    """Measures text with the real glyph advances and subsets fonts per card."""

    def __init__(self) -> None:
        self.fonts: dict[str, TTFont] = {}
        self.cmaps: dict[str, dict] = {}
        self.cache: dict[str, str] = {}
        self.tmp = Path(tempfile.mkdtemp(prefix="cards-fonts-"))
        self.cli = shutil.which("pyftsubset")

    def _font(self, key: str) -> TTFont:
        if key not in self.fonts:
            f = TTFont(str(FONT_DIR / FONTS[key][0]))
            self.fonts[key] = f
            cmap = dict(f.getBestCmap())
            # Lining figures: some display faces default to old-style numerals that dip below the
            # line. Where the font has an "lnum" feature, measure (and draw) with the lining ones.
            if "GSUB" in f:
                gsub = f["GSUB"].table
                swap = {}
                for rec in gsub.FeatureList.FeatureRecord:
                    if rec.FeatureTag == "lnum":
                        for li in rec.Feature.LookupListIndex:
                            for st in gsub.LookupList.Lookup[li].SubTable:
                                st = getattr(st, "ExtSubTable", st)
                                swap.update(getattr(st, "mapping", {}))
                cmap = {cp: swap.get(g, g) for cp, g in cmap.items()}
            self.cmaps[key] = cmap
        return self.fonts[key]

    def width(self, key: str, s: str, size: float, ls: float = 0.0) -> float:
        f = self._font(key)
        cmap, hmtx, upm = self.cmaps[key], f["hmtx"], f["head"].unitsPerEm
        total = 0.0
        for ch in s:
            g = cmap.get(ord(ch))
            total += (hmtx[g][0] if g else hmtx[".notdef"][0]) * size / upm
        return total + ls * len(s)

    def missing(self, key: str, s: str) -> set[str]:
        self._font(key)
        return {ch for ch in s if ord(ch) not in self.cmaps[key] and not ch.isspace()}

    def wrap(self, key: str, s: str, size: float, maxw: float, maxlines: int, ls: float = 0.0) -> list[str]:
        words, lines, cur = [], [], ""
        for w in s.split():
            while self.width(key, w, size, ls) > maxw and len(w) > 1:  # unbreakable run: hard-split it
                cut = len(w) - 1
                while cut > 1 and self.width(key, w[:cut], size, ls) > maxw:
                    cut -= 1
                words.append(w[:cut])
                w = w[cut:]
            words.append(w)
        for w in words:
            trial = (cur + " " + w).strip()
            if self.width(key, trial, size, ls) <= maxw or not cur:
                cur = trial
            else:
                lines.append(cur)
                cur = w
        if cur:
            lines.append(cur)
        if len(lines) > maxlines:
            lines = lines[:maxlines]
            last = lines[-1]
            while last and self.width(key, last + "…", size, ls) > maxw:
                last = last[:-1].rstrip()
            lines[-1] = last + "…"
        return lines

    def subset_b64(self, key: str, chars: str) -> str:
        chars = "".join(sorted(set(chars) | {" "}))
        ck = key + hashlib.md5(chars.encode()).hexdigest()
        if ck in self.cache:
            return self.cache[ck]
        src = FONT_DIR / FONTS[key][0]
        out = self.tmp / f"{ck}.woff"
        text_file = self.tmp / f"{ck}.txt"
        text_file.write_text(chars, encoding="utf-8")
        cmd = (
            [self.cli] if self.cli else [sys.executable, "-m", "fontTools.subset"]
        ) + [
            str(src),
            f"--text-file={text_file}",
            "--flavor=woff",
            "--layout-features=kern,lnum",
            "--no-hinting",
            "--name-IDs=",
            f"--output-file={out}",
        ]
        subprocess.run(cmd, check=True, capture_output=True)
        b64 = base64.b64encode(out.read_bytes()).decode()
        self.cache[ck] = b64
        return b64


FB = FontBook()



# ------------------------------------------------------------------------------- card model
class Card:
    """One SVG. Collects elements, the glyphs each font must carry, and CSS."""

    def __init__(self, name: str, w: int, h: int, title: str, desc: str, t0: float = 0.0, dark: bool = False,
                 inset_x: float = 0.0, radius: float = RADIUS) -> None:
        self.name, self.w, self.h, self.title, self.desc, self.t0 = name, w, h, title, desc, t0
        self.ix, self.radius = inset_x, radius  # inset_x: transparent margin left and right of the card
        self.P = DARK if dark else LIGHT
        self.defs: list[str] = []
        self.body: list[str] = []
        self.glyphs: dict[str, set[str]] = {}
        self.uses_motion = False

    # --- animation: returns attribute text for the element, or "" in static mode
    def A(self, kind: str, delay: float = 0.0, extra_class: str = "") -> str:
        cls = extra_class
        if STATIC:
            return f' class="{cls}"' if cls else ""
        self.uses_motion = True
        cls = (cls + " " + kind).strip()
        return f' class="{cls}" style="animation-delay:{fmt(self.t0 + delay)}s"'

    def add(self, s: str) -> None:
        self.body.append(s)

    def motion(self, s: str) -> None:
        """Decorative SMIL. Wrapped so prefers-reduced-motion can hide it; dropped in STATIC."""
        if not STATIC:
            self.uses_motion = True
            self.body.append(f'<g class="motion">{s}</g>')

    def use(self, font: str, s: str) -> None:
        self.glyphs.setdefault(font, set()).update(s)

    def text(self, x, y, s, font, size, fill, anchor="start", ls=0.0, anim=None, opacity=None, raw=False) -> None:
        self.use(font, s)
        attrs = f'x="{fmt(x)}" y="{fmt(y)}" font-size="{fmt(size)}" fill="{fill}"'
        if anchor != "start":
            attrs += f' text-anchor="{anchor}"'
        if opacity is not None:
            attrs += f' fill-opacity="{opacity}"'
        style = f"letter-spacing:{fmt(ls)}px" if ls else ""
        a = self.A(*anim, extra_class=f"f-{font}") if anim else f' class="f-{font}"'
        if style:
            if 'style="' in a:
                a = a.replace('style="', f'style="{style};')
            else:
                a += f' style="{style}"'
        self.add(f"<text {attrs}{a}>{s if raw else esc(s)}</text>")

    # --- finishing
    def css(self) -> str:
        faces = []
        for font, chars in sorted(self.glyphs.items()):
            miss = FB.missing(font, "".join(chars))
            if miss:
                print(f"  warning[{self.name}]: font '{font}' lacks {sorted(miss)}", file=sys.stderr)
            fam, weight, style = FONTS[font][1], FONTS[font][2], FONTS[font][3]
            b64 = FB.subset_b64(font, "".join(chars))
            faces.append(
                f'@font-face{{font-family:"{fam}";font-weight:{weight};font-style:{style};'
                f'src:url(data:font/woff;base64,{b64}) format("woff")}}'
            )
        rules = [
            f".f-{k}{{font-family:\"{FONTS[k][1]}\",{FALLBACKS[k]};font-weight:{FONTS[k][2]};font-style:{FONTS[k][3]}}}"
            for k in sorted(self.glyphs)
        ]
        rules.append("text{font-kerning:normal;font-variant-numeric:lining-nums}.pre{white-space:pre;text-rendering:geometricPrecision}")
        if self.uses_motion and not STATIC:
            ease = "cubic-bezier(.2,.7,.2,1)"
            rules += [
                f".rise{{animation:rise .75s {ease} both}}",
                f".fade{{animation:fade .8s ease-out both}}",
                f".pop{{transform-box:fill-box;transform-origin:50% 50%;animation:pop .5s {ease} both}}",
                f".grow{{transform-box:fill-box;transform-origin:50% 100%;animation:grow .85s {ease} both}}",
                f".draw{{stroke-dasharray:1;animation:draw 1.1s ease-in-out both}}",
                f".wave{{transform-box:fill-box;transform-origin:50% 50%;animation:wave .45s {ease} both}}",
                ".blink{animation:blink 1.15s steps(1) infinite}",
                "@keyframes rise{from{opacity:0;transform:translateY(12px)}}",
                "@keyframes fade{from{opacity:0}}",
                "@keyframes pop{from{opacity:0;transform:scale(.82)}}",
                "@keyframes grow{from{transform:scaleY(0)}}",
                "@keyframes draw{from{stroke-dashoffset:1}to{stroke-dashoffset:0}}",
                "@keyframes wave{from{opacity:0;transform:scale(.35)}}",
                "@keyframes blink{50%{opacity:0}}",
                "@media (prefers-reduced-motion:reduce){"
                "*{animation:none!important;transition:none!important}.motion{display:none}}",
            ]
        return "<style>" + "".join(faces) + "".join(rules) + "</style>"

    def svg(self) -> str:
        w, h = self.w, self.h + 2 * MARGIN_Y
        P = self.P
        ix, rad = self.ix, self.radius
        shell = (
            f'<rect x="{fmt(ix + .5)}" y=".5" width="{fmt(self.w - 1 - 2 * ix)}" height="{self.h - 1}" rx="{fmt(rad)}" '
            f'fill="url(#bg)" stroke="{P["border"]}"/>'
        )
        bg = (
            '<linearGradient id="bg" x1="0" y1="0" x2="1" y2="1">'
            f'<stop offset="0" stop-color="{P["bg1"]}"/><stop offset="1" stop-color="{P["bg2"]}"/>'
            "</linearGradient>"
        )
        clip = (f'<clipPath id="card"><rect x="{fmt(ix)}" width="{fmt(self.w - 2 * ix)}" height="{self.h}" '
                f'rx="{fmt(rad)}"/></clipPath>')
        return (
            f'<svg xmlns="http://www.w3.org/2000/svg" width="{w}" height="{h}" viewBox="0 0 {w} {h}" '
            f'role="img" aria-labelledby="t d">'
            f"<title id=\"t\">{esc(self.title)}</title><desc id=\"d\">{esc(self.desc)}</desc>"
            f"{self.css()}<defs>{bg}{clip}{''.join(self.defs)}</defs>"
            f'<g transform="translate(0 {MARGIN_Y})">{shell}<g clip-path="url(#card)">{"".join(self.body)}</g></g>'
            "</svg>\n"
        )



# --------------------------------------------------------------------------------- data
def load_data() -> dict:
    if not DATA_FILE.exists():
        sys.exit(f"{DATA_FILE} is missing. Run scripts/fetch_data.py (or add --sample) first.")
    data = json.loads(DATA_FILE.read_text())
    if data.get("sample"):
        print("note: data/github.json is SAMPLE data. Numbers are placeholders until the workflow runs.")
    return data


def contribution_stats(days: list[dict]) -> dict:
    days = sorted(days, key=lambda d: d["date"])
    counts = [d["count"] for d in days]
    # current streak: today may still be empty, so it only breaks the streak once it's over
    i = len(days) - 1
    if i >= 0 and counts[i] == 0:
        i -= 1
    cur = 0
    while i >= 0 and counts[i] > 0:
        cur += 1
        i -= 1
    longest = run = 0
    for c in counts:
        run = run + 1 if c > 0 else 0
        longest = max(longest, run)
    year = days[-365:]  # GitHub's "last year"; the calendar can run a few days longer
    recent = days[-30:]
    busiest = max(year, key=lambda d: (d["count"], d["date"]))
    active = sum(1 for d in year if d["count"] > 0)
    # twelve calendar months ending with the current one
    last = dt.date.fromisoformat(days[-1]["date"])
    keys = []
    y, m = last.year, last.month
    for _ in range(12):
        keys.append((y, m))
        m -= 1
        if m == 0:
            y, m = y - 1, 12
    keys.reverse()
    per = {k: 0 for k in keys}
    for d in days:
        dd = dt.date.fromisoformat(d["date"])
        if (dd.year, dd.month) in per:
            per[(dd.year, dd.month)] += d["count"]
    peak_k = max(keys, key=lambda k: (per[k], k))
    out = {
        "current": cur,
        "longest": longest,
        "active": active,
        "span": len(year),
        "recent_total": sum(d["count"] for d in recent),
        "recent_active": sum(1 for d in recent if d["count"] > 0),
        "recent_span": len(recent),
        "year_total": sum(d["count"] for d in year),
        "months_total": 0,
        "busiest": busiest,
        "peak_month": {"label": dt.date(*peak_k, 1).strftime("%b %Y"), "count": per[peak_k]},
        "months": [(dt.date(y, m, 1).strftime("%b"), v) for (y, m), v in per.items()],
        "total": sum(counts),
    }
    out["months_total"] = sum(v for _, v in out["months"])
    return out


def nice_ceiling(v: int) -> tuple[int, int]:
    """Round the axis top up to a tidy number; returns (top, step) with 2 intervals."""
    if v <= 4:
        return 4, 2
    mag = 10 ** math.floor(math.log10(v))
    for m in (1, 1.5, 2, 2.5, 3, 4, 5, 6, 8, 10):
        top = m * mag
        if top >= v and (top / 2) == int(top / 2):
            return int(top), int(top / 2)
    return int(math.ceil(v / 2) * 2), int(math.ceil(v / 2))



# ---------------------------------------------------------------------------------- motion
def pulse(card: Card, cx: float, cy: float, r0: float, r1: float, color: str, dur: float = 2.4, begin: float = 0) -> None:
    card.motion(
        f'<circle cx="{fmt(cx)}" cy="{fmt(cy)}" r="{fmt(r0)}" fill="none" stroke="{color}" stroke-width="1.5">'
        f'<animate attributeName="r" values="{fmt(r0)};{fmt(r1)}" dur="{dur}s" begin="{begin}s" repeatCount="indefinite"/>'
        f'<animate attributeName="opacity" values=".7;0" dur="{dur}s" begin="{begin}s" repeatCount="indefinite"/>'
        "</circle>"
    )


def sweep(card: Card, x0: float, x1: float, y0: float, y1: float, begin: float,
          color: str = "#FFFFFF", opacity: float = 0.12, band: float = 80, clip: bool = False) -> None:
    """A soft diagonal band of light that crosses the box x0..x1 once per LOOP, then waits off to the side."""
    if STATIC:
        return
    n = len(card.defs)
    card.defs.append(
        f'<linearGradient id="sw{n}"><stop offset="0" stop-color="{color}" stop-opacity="0"/>'
        f'<stop offset=".5" stop-color="{color}" stop-opacity="{opacity}"/>'
        f'<stop offset="1" stop-color="{color}" stop-opacity="0"/></linearGradient>'
    )
    h = y1 - y0
    lean = h * 0.4
    start, end = x0 - band - lean - 4, x1 + 4
    shape = (
        f'<path d="M0 {fmt(y1)}L{fmt(lean)} {fmt(y0)}H{fmt(lean + band)}L{fmt(band)} {fmt(y1)}Z" fill="url(#sw{n})" '
        f'transform="translate({fmt(start)} 0)">'
        f'<animateTransform attributeName="transform" type="translate" values="{fmt(start)} 0;{fmt(end)} 0;{fmt(end)} 0" '
        f'keyTimes="0;.17;1" dur="{fmt(LOOP)}s" begin="{fmt(begin)}s" repeatCount="indefinite"/></path>'
    )
    if clip:
        card.defs.append(f'<clipPath id="sc{n}"><rect x="{fmt(x0)}" y="{fmt(y0)}" width="{fmt(x1 - x0)}" height="{fmt(h)}"/></clipPath>')
        shape = f'<g clip-path="url(#sc{n})">{shape}</g>'
    card.motion(shape)


def shine_text(card: Card, lines: list[tuple[float, float, str]], font: str, size: float, ls: float,
               x0: float, x1: float, begin: float, color: str = SHINE) -> None:
    """A glint that swipes across text already drawn at (x, y, string): a copy of the text
    filled with a moving slanted gradient, so only the letters catch the light."""
    if STATIC:
        return
    n = len(card.defs)
    # the band is slanted (it leans 38 down per 110 across), so its rest position has to clear
    # the lowest line of text as well as the right-hand edge
    start, end = x0 - 150, x1 + 30 + max(y for _, y, _ in lines) * 38 / 110
    card.defs.append(
        f'<linearGradient id="sh{n}" gradientUnits="userSpaceOnUse" x1="0" y1="0" x2="110" y2="38" '
        f'gradientTransform="translate({fmt(start)} 0)">'
        f'<stop offset="0" stop-color="{color}" stop-opacity="0"/><stop offset=".5" stop-color="{color}"/>'
        f'<stop offset="1" stop-color="{color}" stop-opacity="0"/>'
        f'<animateTransform attributeName="gradientTransform" type="translate" values="{fmt(start)} 0;{fmt(end)} 0;{fmt(end)} 0" '
        f'keyTimes="0;.2;1" dur="{fmt(LOOP)}s" begin="{fmt(begin)}s" repeatCount="indefinite"/></linearGradient>'
    )
    style = f' style="letter-spacing:{fmt(ls)}px"' if ls else ""
    card.use(font, "".join(t for _, _, t in lines))
    card.motion("".join(
        f'<text x="{fmt(x)}" y="{fmt(y)}" font-size="{fmt(size)}" fill="url(#sh{n})" class="f-{font}"{style}>{esc(t)}</text>'
        for x, y, t in lines
    ))


# ------------------------------------------------------------------------- braille portrait
def portrait_braille_png(target_h: int = 460, dot_step: float = PORTRAIT_DOT_STEP) -> tuple[int, int, str] | None:
    """Turn assets/portrait.png into a 2x4 braille stipple matrix PNG (base64 data URI).

    Groups ordered-dithered micro-dots into 2x4 braille cells with subtle cell color tinting,
    keeping dark hair lightly stippled and fading smoothly into the horizon grid at the bottom.
    """
    path = ROOT / "assets" / PORTRAIT_FILE
    if not path.exists():
        return None
    try:
        from PIL import Image, ImageDraw, ImageEnhance, ImageFilter
    except ImportError:
        print("  warning: Pillow missing, skipping portrait", file=sys.stderr)
        return None

    im = Image.open(path).convert("RGBA")
    bbox = im.getchannel("A").point(lambda a: 255 if a > 25 else 0).getbbox()
    if bbox:
        im = im.crop(bbox)

    rgb = im.convert("RGB")
    rgb = rgb.filter(ImageFilter.UnsharpMask(radius=2.0, percent=PORTRAIT_SHARPEN, threshold=2))
    rgb = ImageEnhance.Contrast(rgb).enhance(1.15)
    rgb = ImageEnhance.Color(rgb).enhance(1.10)
    im = Image.merge("RGBA", (*rgb.split(), im.getchannel("A")))

    scale = target_h / im.height
    w, h = round(im.width * scale), target_h
    gap_x, gap_y = 1.6, 2.0
    cell_px_w = dot_step * 2 + gap_x
    cell_px_h = dot_step * 4 + gap_y

    cols, rows = max(1, int(w / cell_px_w)), max(1, int(h / cell_px_h))
    sub_w, sub_h = cols * 2, rows * 4
    small = im.resize((sub_w, sub_h), Image.LANCZOS)
    px = small.load()

    bayer = (
        (0.0, 0.5, 0.125, 0.625),
        (0.75, 0.25, 0.875, 0.375),
        (0.1875, 0.6875, 0.0625, 0.5625),
        (0.9375, 0.4375, 0.8125, 0.3125),
    )

    S = 2
    cw, ch = int(cols * cell_px_w), int(rows * cell_px_h)
    canvas = Image.new("RGBA", (cw * S, ch * S), (0, 0, 0, 0))
    draw = ImageDraw.Draw(canvas)

    for ry in range(rows):
        for cx in range(cols):
            rs = gs = bs = as_ = 0
            for dy in range(4):
                sy = ry * 4 + dy
                frac_y = sy / max(1, sub_h - 1)
                fade = 1.0
                if frac_y > 0.76:
                    t = max(0.0, min(1.0, (1.0 - frac_y) / 0.24))
                    fade = t * t * (3.0 - 2.0 * t)
                for dx in range(2):
                    pr, pg, pb, pa = px[cx * 2 + dx, sy]
                    rs += pr
                    gs += pg
                    bs += pb
                    as_ += int(pa * fade)
            if as_ / 8.0 < 35:
                continue
            r_m, g_m, b_m = rs / 8.0, gs / 8.0, bs / 8.0
            lum_m = (0.299 * r_m + 0.587 * g_m + 0.114 * b_m) / 255.0
            if lum_m < 0.22:
                lift = 56 + int(lum_m * 80)
                r_m, g_m, b_m = max(r_m, lift + 5), max(g_m, lift + 2), max(b_m, lift)
            base_x = cx * cell_px_w
            base_y = ry * cell_px_h
            for dy in range(4):
                sy = ry * 4 + dy
                frac_y = sy / max(1, sub_h - 1)
                fade = 1.0
                if frac_y > 0.76:
                    t = max(0.0, min(1.0, (1.0 - frac_y) / 0.24))
                    fade = t * t * (3.0 - 2.0 * t)
                for dx in range(2):
                    sx = cx * 2 + dx
                    pr, pg, pb, pa = px[sx, sy]
                    pa_eff = pa * fade
                    if pa_eff < 40:
                        continue
                    pl = (0.299 * pr + 0.587 * pg + 0.114 * pb) / 255.0
                    prob = (0.18 + 0.85 * pl) * (pa_eff / 255.0)
                    if prob > bayer[sy & 3][sx & 3]:
                        px_c = (base_x + dx * dot_step + 1.0) * S
                        py_c = (base_y + dy * dot_step + 1.0) * S
                        rad = 0.88 * S
                        draw.ellipse(
                            (px_c - rad, py_c - rad, px_c + rad, py_c + rad),
                            fill=(int(r_m), int(g_m), int(b_m), int(min(255, pa_eff))),
                        )

    final = canvas.resize((cw, ch), Image.LANCZOS)
    final = final.quantize(colors=128, method=Image.Quantize.FASTOCTREE, dither=Image.Dither.NONE)
    buf = io.BytesIO()
    final.save(buf, format="PNG", optimize=True)
    return cw, ch, base64.b64encode(buf.getvalue()).decode()


# ------------------------------------------------------------------------- particle portrait
def portrait_particle_png(target_h: int = 500, step: float = PORTRAIT_DOT_STEP, seed: int = 19) -> tuple[int, int, str] | None:
    """Turn assets/portrait.png into a 3D dot-matrix particle-cloud PNG (base64 data URI).

    Preserves the real photo's warm skin & hair tones on a dark cosmic card, lifts deep hair/shirt
    dots so curls stay textured, adds subtle rim-light particles along the hair contour, and
    scatters/dissolves dots cleanly at the bottom edge.
    """
    path = ROOT / "assets" / PORTRAIT_FILE
    if not path.exists():
        return None
    try:
        from PIL import Image, ImageDraw, ImageEnhance, ImageFilter
    except ImportError:
        print("  warning: Pillow missing, skipping portrait", file=sys.stderr)
        return None

    rng = random.Random(seed)
    im = Image.open(path).convert("RGBA")
    bbox = im.getchannel("A").point(lambda a: 255 if a > 25 else 0).getbbox()
    if bbox:
        im = im.crop(bbox)

    rgb = im.convert("RGB")
    rgb = rgb.filter(ImageFilter.UnsharpMask(radius=2.0, percent=PORTRAIT_SHARPEN, threshold=2))
    rgb = ImageEnhance.Contrast(rgb).enhance(1.12)
    rgb = ImageEnhance.Color(rgb).enhance(1.08)
    im = Image.merge("RGBA", (*rgb.split(), im.getchannel("A")))

    scale = target_h / im.height
    w, h = int(im.width * scale), target_h
    pad_x, pad_top, pad_bot = 16, 16, 24
    cw, ch = w + 2 * pad_x, h + pad_top + pad_bot

    im_s = im.resize((w, h), Image.LANCZOS)
    px = im_s.load()
    ab_px = im_s.getchannel("A").filter(ImageFilter.GaussianBlur(radius=3.5)).load()

    # 2x supersampled dot drawing for smooth anti-aliased circles
    S = 2
    canvas = Image.new("RGBA", (cw * S, ch * S), (0, 0, 0, 0))
    draw = ImageDraw.Draw(canvas)
    cols, rows = int(w / step), int(h / step)

    for row in range(rows):
        fy = (row + 0.5) * step
        iy = min(h - 1, int(fy))
        bot_frac = (fy - h * 0.78) / (h * 0.22) if fy > h * 0.78 else 0.0
        for col in range(cols):
            fx = (col + 0.5) * step
            ix = min(w - 1, int(fx))
            r, g, b, a = px[ix, iy]
            if a < 55:
                continue
            if bot_frac > 0 and rng.random() > max(0.0, (1.0 - bot_frac) ** 1.35):
                continue

            lum = (0.299 * r + 0.587 * g + 0.114 * b) / 255.0
            if lum < 0.22:
                lift = 36 + int(lum * 85)
                r, g, b = max(r, lift + 4), max(g, lift + 1), max(b, lift - 2)

            if fy < h * 0.65 and ab_px[ix, iy] < 195 and a > 120 and rng.random() < 0.42:
                boost = rng.uniform(1.55, 2.2)
                r = min(245, int(r * boost + 45))
                g = min(232, int(g * boost + 38))
                b = min(215, int(b * boost + 28))

            jx = rng.uniform(-0.22, 0.22) * step
            jy = rng.uniform(-0.22, 0.22) * step
            if bot_frac > 0:
                jy += rng.uniform(0.0, bot_frac * 18.0)
                jx += rng.uniform(-bot_frac * 5.0, bot_frac * 5.0)

            cx, cy = (pad_x + fx + jx) * S, (pad_top + fy + jy) * S
            base_r = step * (0.31 + 0.13 * min(1.0, lum * 1.15))
            if bot_frac > 0:
                base_r *= rng.uniform(0.65, 1.05)
            rad = max(1.1, base_r) * S
            dot_a = int(min(255, a * (0.78 + 0.22 * lum)))
            draw.ellipse((cx - rad, cy - rad, cx + rad, cy + rad), fill=(r, g, b, dot_a))

    for _ in range(28):
        ax = rng.uniform(pad_x * 0.5, cw - pad_x * 0.5) * S
        ay = rng.uniform(pad_top * 0.5, ch - pad_bot * 0.5) * S
        ar = rng.uniform(0.8, 1.5) * S
        draw.ellipse((ax - ar, ay - ar, ax + ar, ay + ar), fill=(235, 224, 198, rng.randint(55, 145)))

    final = canvas.resize((cw, ch), Image.LANCZOS)
    # Quantize to 128 RGBA colors to keep hero.svg lightweight (~100 KB) while staying crisp
    final = final.quantize(colors=128, method=Image.Quantize.FASTOCTREE, dither=Image.Dither.NONE)
    buf = io.BytesIO()
    final.save(buf, format="PNG", optimize=True)
    return cw, ch, base64.b64encode(buf.getvalue()).decode()


def cosmic_floor_grid(x0: float, y1: float, x1: float, horizon_y: float, vp_x: float) -> str:
    """Subtle receding 3D perspective grid across the bottom of the dark cosmic hero."""
    parts = []
    for k in range(1, 8):
        t = (k / 7.0) ** 1.85
        y = horizon_y + (y1 - horizon_y) * t
        parts.append(
            f'<line x1="{fmt(x0)}" y1="{fmt(y)}" x2="{fmt(x1)}" y2="{fmt(y)}" '
            f'stroke="#FFFFFF" stroke-width="0.7" stroke-opacity="{0.03 + 0.09 * t:.3f}"/>'
        )
    for i in range(-10, 11):
        bx = vp_x + i * 74
        parts.append(
            f'<line x1="{fmt(vp_x)}" y1="{fmt(horizon_y)}" x2="{fmt(bx)}" y2="{fmt(y1)}" '
            f'stroke="#FFFFFF" stroke-width="0.7" stroke-opacity="0.07"/>'
        )
    return "".join(parts)


def add_cosmic_stars(c: Card, x0: float, y0: float, x1: float, y1: float, count: int = 42, seed: int = 7) -> None:
    """Sparse cosmic starfield; a subset softly twinkles in live mode."""
    rng = random.Random(seed)
    static_stars, motion_stars = [], []
    for idx in range(count):
        sx = rng.uniform(x0 + 10, x1 - 10)
        sy = rng.uniform(y0 + 10, y1 - 10)
        sr = rng.choice([0.7, 0.9, 1.1, 1.35])
        op = rng.uniform(0.18, 0.7)
        col = rng.choice(["#FFFFFF", "#FFFFFF", "#F3D98B", "#C8D4FF"])
        if not STATIC and idx % 3 == 0:
            lo = max(0.08, op * 0.25)
            hi = min(0.95, op * 1.35)
            dur = rng.uniform(3.2, 6.4)
            beg = rng.uniform(0.0, dur)
            motion_stars.append(
                f'<circle cx="{fmt(sx)}" cy="{fmt(sy)}" r="{fmt(sr)}" fill="{col}" opacity="{op:.2f}">'
                f'<animate attributeName="opacity" values="{lo:.2f};{hi:.2f};{lo:.2f}" '
                f'dur="{dur:.2f}s" begin="{beg:.2f}s" repeatCount="indefinite"/></circle>'
            )
        else:
            static_stars.append(f'<circle cx="{fmt(sx)}" cy="{fmt(sy)}" r="{fmt(sr)}" fill="{col}" fill-opacity="{op:.2f}"/>')
    if static_stars:
        c.add(f'<g{c.A("fade", 0.25)}>{"".join(static_stars)}</g>')
    if motion_stars:
        c.motion("".join(motion_stars))


# ================================================================================ CARDS
def fit(font: str, s: str, size: float, maxw: float, ls: float = 0.0, floor: float = 18) -> float:
    """Largest size <= `size` at which `s` fits in `maxw`."""
    while FB.width(font, s, size, ls) > maxw and size > floor:
        size -= 1
    return size


def card_hero(t0: float) -> Card:
    parts = NAME.split()
    lines = [parts[0], " ".join(parts[1:])] if len(parts) > 1 else [NAME]
    left_w = 400
    size = min(fit("display", ln, 108, left_w, NAME_TRACKING, floor=56) for ln in lines)
    line_h = size * NAME_LINE_HEIGHT
    sub_size = fit("subi", SUBTITLE, 17.5, left_w, 0.0, floor=13.5) if SUBTITLE else 0
    tag_size, tag_lh = 16, 23
    tag_lines = FB.wrap("grotesk", LIKE_TO_DO, tag_size, left_w, 3)
    # stack: name lines, gap, label, italic subtitle, tagline; optically centred in the card
    name_h = size * 0.74 + line_h * (len(lines) - 1)
    label_gap = 60
    sub_gap = 30 if SUBTITLE else 0
    tag_gap = 35 if SUBTITLE else 30
    block = name_h + label_gap + sub_gap + tag_gap + tag_lh * (len(tag_lines) - 1)
    h = round(max(HERO_MIN_H, block + 104))
    top = (h - block) / 2 + 8
    base1 = top + size * 0.74
    label_y = base1 + line_h * (len(lines) - 1) + label_gap
    sub_y = label_y + sub_gap
    tag_y0 = (sub_y if SUBTITLE else label_y) + tag_gap
    hero_desc = ". ".join(x.rstrip(".") for x in (NAME, SUBTITLE, LIKE_TO_DO) if x) + "."
    c = Card("hero", W, h, NAME, hero_desc, t0, dark=True)
    P = c.P

    # Dark cosmic backdrop, subtle 3D perspective floor grid, and twinkling starfield
    c.defs.append(
        '<radialGradient id="cosm" cx="74%" cy="46%" r="65%">'
        '<stop offset="0" stop-color="#17161B"/>'
        '<stop offset="0.6" stop-color="#0D0D10"/>'
        '<stop offset="1" stop-color="#070709"/>'
        "</radialGradient>"
        '<linearGradient id="floorfade" x1="0" y1="0" x2="0" y2="1">'
        '<stop offset="0" stop-color="#0B0B0D" stop-opacity="1"/>'
        '<stop offset="0.45" stop-color="#0B0B0D" stop-opacity="0"/>'
        "</linearGradient>"
    )
    c.add(f'<rect x="0" y="0" width="{W}" height="{h}" fill="url(#cosm)"/>')
    horizon_y = h * 0.62
    c.add(f'<g{c.A("fade", 0.2)}>{cosmic_floor_grid(0, h, W, horizon_y, W * 0.72)}</g>')
    c.add(f'<rect x="0" y="{fmt(horizon_y - 2)}" width="{W}" height="{fmt((h - horizon_y) * 0.5)}" fill="url(#floorfade)"/>')
    add_cosmic_stars(c, 0, 0, W, horizon_y + 20, count=42, seed=7)

    # Particle-cloud portrait on the right, flush near the bottom edge
    art = portrait_particle_png()
    if art:
        pw, ph, b64 = art
        rx0, ry0 = 436, 12
        rw, rh = W - 14 - rx0, h - ry0
        scale = min(rw / pw, rh / ph)
        dw, dh = pw * scale, ph * scale
        dx = rx0 + (rw - dw) / 2
        dy = h - dh + 4
        c.add(
            f'<image href="data:image/png;base64,{b64}" x="{fmt(dx)}" y="{fmt(dy)}" '
            f'width="{fmt(dw)}" height="{fmt(dh)}"{c.A("fade", 0.35)}/>'
        )
        sweep(c, dx, dx + dw, dy, dy + dh, L_PORTRAIT, color="#FFFFFF", opacity=0.07, band=90, clip=True)

    for k, ln in enumerate(lines):
        c.text(PAD - 4, base1 + line_h * k, ln, "display", size, P["text"], ls=NAME_TRACKING, anim=("rise", 0.15 + 0.12 * k))
    shine_text(c, [(PAD - 4, base1 + line_h * k, ln) for k, ln in enumerate(lines)], "display", size, NAME_TRACKING,
               PAD, PAD + left_w + 20, L_NAME)

    c.add(
        f'<path d="M{PAD} {fmt(label_y - 4)}h20" stroke="{P["gold"]}" stroke-width="2.5" stroke-linecap="round" '
        f'fill="none" pathLength="1"{c.A("draw", 0.55)}/>'
    )
    c.text(PAD + 30, label_y, LIKE_TO_DO_LABEL, "mono", 11.5, P["gold_text"], ls=2, anim=("rise", 0.55))
    if SUBTITLE:
        c.text(PAD, sub_y, SUBTITLE, "subi", sub_size, P["text"], anim=("rise", 0.68))
    for i, line in enumerate(tag_lines):
        c.text(PAD, tag_y0 + tag_lh * i, line, "grotesk", tag_size, P["text_2"], anim=("rise", 0.8 + 0.08 * i))
    return c


def card_tile(name: str, spec: dict, size: float, t0: float, loop_at: float) -> Card:
    """A black social tile: the name set large, the handle under it. Inset so the three don't touch."""
    h, ix = 132, TILE_GAP / 2
    c = Card(name, TILE_W, h, spec["value"], spec["alt"], t0, dark=True, inset_x=ix, radius=22)
    P = c.P
    x = ix + 24
    c.add(
        f'<path d="M{fmt(x)} 34h22" stroke="{P["gold"]}" stroke-width="2.5" stroke-linecap="round" fill="none" '
        f'pathLength="1"{c.A("draw", 0.15)}/>'
    )
    c.text(x - 1, 82, spec["value"], "display", size, P["text"], ls=TILE_TRACKING, anim=("rise", 0.2))
    c.text(x, 108, spec["caption"], "mono", 12, P["muted"], anim=("rise", 0.32))
    sweep(c, ix, TILE_W - ix, 0, h, loop_at, opacity=0.13, band=70)
    return c


def card_heading(plain: str, gold: str, t0: float) -> Card:
    """The title of the projects row: white on black, last word in gold."""
    c = Card("projects-heading", W, 80, plain + gold, plain + gold, t0, dark=True)
    P = c.P
    size = fit("display", plain + gold, 27, W - 2 * PAD, -0.8, floor=18)
    c.text(PAD - 1, 50, plain, "display", size, P["text"], ls=-0.8, anim=("rise", 0.0))
    c.text(PAD - 1 + FB.width("display", plain, size, -0.8), 50, gold, "display", size, P["gold"], ls=-0.8, anim=("rise", 0.08))
    return c


PROJECT_TEXT = ("sans", 13.5, 21)  # font, size, line height of the description
PROJECT_TEXT_W = TILE_W - TILE_GAP - 48


def project_footer(spec: dict, repo: dict | None) -> str:
    """Bottom line of a project card: language, stars if there are any, and where the click goes."""
    if spec.get("footer"):
        return spec["footer"]
    host = re.sub(r"^https?://(www\.)?", "", spec.get("url") or "").split("/")[0]
    parts = []
    if repo and repo.get("language"):
        parts.append(repo["language"])
    if repo and repo.get("stars"):
        parts.append(f"★ {fmt_int(repo['stars'])}")
    if host == "github.com":
        parts.append("GitHub")
    elif host:
        parts += [host, "live"]
    return " · ".join(parts)


def card_project(i: int, spec: dict, repo: dict | None, rows: int, t0: float, loop_at: float) -> Card:
    """One project: dot and name, description, footer. `rows` is the tallest description in the row,
    so the three cards come out the same height."""
    font, fs, lh = PROJECT_TEXT
    ix = TILE_GAP / 2
    name = spec["name"]
    desc = spec.get("desc") or (repo or {}).get("description") or ""
    if not desc:
        print(f"  warning: no description for {name!r}; add one to FEATURED in render_cards.py", file=sys.stderr)
    lines = FB.wrap(font, desc, fs, PROJECT_TEXT_W, 7) if desc else []
    y_name, y_desc = 50, 84
    h = round(y_desc + lh * (max(rows, 1) - 1) + 58)
    slug = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")
    c = Card(f"project-{slug}", TILE_W, h, name, f"{name}: {desc}" if desc else name, t0, inset_x=ix, radius=22)
    P = c.P
    x = ix + 24
    c.add(f'<rect x="{fmt(x)}" y="{y_name - 12}" width="11" height="11" rx="3" fill="{P["gold"]}"{c.A("pop", 0.1)}/>')
    size = fit("display", name, 16.5, PROJECT_TEXT_W - 22, -0.4, floor=11)
    c.text(x + 21, y_name, name, "display", size, P["text"], ls=-0.4, anim=("rise", 0.12))
    for k, line in enumerate(lines):
        c.text(x, y_desc + lh * k, line, font, fs, P["text_2"], anim=("rise", 0.22 + 0.05 * k))
    footer = project_footer(spec, repo)
    if footer:
        c.text(x, h - 26, footer, "mono", 11.5, P["muted"], anim=("fade", 0.6))
    sweep(c, ix, TILE_W - ix, 0, h, loop_at, color=P["gold"], opacity=0.16, band=70)
    return c


REPO_ICONS = ("spark", "bolt", "diamond", "star")


def repo_marker_svg(kind: str, cx: float, cy: float, r: float) -> str:
    """Crisp inline vector icon for a new-repo milestone day on the dark activity graph."""
    s = r * 0.94
    gold, hi = "#F2D272", "#0D0D0D"
    if kind == "bolt":
        pts = (
            f"{fmt(cx + s * 0.12)},{fmt(cy - s * 0.95)} {fmt(cx - s * 0.62)},{fmt(cy + s * 0.08)} "
            f"{fmt(cx - s * 0.04)},{fmt(cy + s * 0.08)} {fmt(cx - s * 0.18)},{fmt(cy + s * 0.95)} "
            f"{fmt(cx + s * 0.62)},{fmt(cy - s * 0.12)} {fmt(cx + s * 0.04)},{fmt(cy - s * 0.12)}"
        )
        return f'<polygon points="{pts}" fill="{gold}"/>'
    if kind == "diamond":
        pts = (
            f"{fmt(cx)},{fmt(cy - s * 0.88)} {fmt(cx + s * 0.82)},{fmt(cy)} "
            f"{fmt(cx)},{fmt(cy + s * 0.88)} {fmt(cx - s * 0.82)},{fmt(cy)}"
        )
        return f'<polygon points="{pts}" fill="{gold}"/><circle cx="{fmt(cx)}" cy="{fmt(cy)}" r="{fmt(s * 0.24)}" fill="{hi}"/>'
    if kind == "star":
        pts = (
            f"{fmt(cx)},{fmt(cy - s * 0.92)} {fmt(cx + s * 0.24)},{fmt(cy - s * 0.24)} "
            f"{fmt(cx + s * 0.92)},{fmt(cy)} {fmt(cx + s * 0.24)},{fmt(cy + s * 0.24)} "
            f"{fmt(cx)},{fmt(cy + s * 0.92)} {fmt(cx - s * 0.24)},{fmt(cy + s * 0.24)} "
            f"{fmt(cx - s * 0.92)},{fmt(cy)} {fmt(cx - s * 0.24)},{fmt(cy - s * 0.24)}"
        )
        return f'<circle cx="{fmt(cx)}" cy="{fmt(cy)}" r="{fmt(s * 0.92)}" fill="{gold}" fill-opacity="0.2"/><polygon points="{pts}" fill="{gold}"/>'
    # spark: 8-point burst
    pts = []
    for i in range(8):
        ang = i * math.pi / 4
        rr = s if i % 2 == 0 else s * 0.36
        pts.append(f"{fmt(cx + rr * math.cos(ang))},{fmt(cy + rr * math.sin(ang))}")
    return f'<polygon points="{" ".join(pts)}" fill="{gold}"/>'


def card_graph(stats: dict, days: list[dict], repo_dates: list[str], t0: float) -> tuple[Card, int]:
    days = sorted(days, key=lambda d: d["date"])
    end = dt.date.fromisoformat(days[-1]["date"])
    end_sunday = end - dt.timedelta(days=(end.weekday() + 1) % 7)
    start_date = end_sunday - dt.timedelta(weeks=GRAPH_WEEKS - 1)
    days = [d for d in days if dt.date.fromisoformat(d["date"]) >= start_date]
    recent_total = sum(d["count"] for d in days)

    first = dt.date.fromisoformat(days[0]["date"])
    lead = (first.weekday() + 1) % 7  # Sunday = row 0, like GitHub
    cells = [((n + lead) // 7, (n + lead) % 7, d["count"], d["date"]) for n, d in enumerate(days)]
    ncols = cells[-1][0] + 1
    nz = sorted(c_[2] for c_ in cells if c_[2] > 0)

    def level(v: int) -> int:
        if v <= 0 or not nz:
            return 0
        q = lambda p: nz[min(len(nz) - 1, int(p * len(nz)))]
        return 1 + (v > q(0.25)) + (v > q(0.5)) + (v > q(0.75))

    window_dates = {iso for _, _, _, iso in cells}
    marked_list = sorted((set(repo_dates) | set(EXTRA_REPO_DATES)) & window_dates)
    repo_icon_map = {iso: REPO_ICONS[i % len(REPO_ICONS)] for i, iso in enumerate(marked_list)}

    active, span = stats["active"], stats["span"]
    r_tot, r_act, r_span = stats["recent_total"], stats["recent_active"], stats["recent_span"]
    pct_won = round(100 * HACKATHONS_WON / HACKATHONS_ATTENDED) if HACKATHONS_ATTENDED else 0
    plural = lambda n, w: f"{n} {w}" + ("" if n == 1 else "s")

    pitch = (W - 2 * PAD) / ncols
    r = min(pitch * 0.39, 10.6)
    gx0 = PAD
    ly = 112
    sep_y = 220
    gy0 = 266
    legend_y = gy0 + 7 * pitch + 28
    h = round(legend_y + 34)
    desc = (
        f"Recent activity: {fmt_int(recent_total)} contributions in the last 6 months. "
        f"Last {r_span} days: {fmt_int(r_tot)} across {r_act} active days. "
        f"Active on {active} of {span} days. Won {HACKATHONS_WON} of {HACKATHONS_ATTENDED} hackathons."
    )
    c = Card("graph", W, h, "Recent activity", desc, t0, dark=True)
    P = c.P

    c.text(PAD - 1, 56, "Recent activity", "display", HEADING_SIZE, P["text"], ls=-0.8, anim=("rise", 0.0))
    c.text(W - PAD, 56, "REFRESHED DAILY", "mono", 11.5, P["muted"], anchor="end", ls=2, anim=("rise", 0.1))

    # ---- three centered figures, same weight; gold marks the one that isn't from GitHub
    figures = [
        ("LAST 30 DAYS", fmt_int(r_tot), "", f"{r_act} of {r_span} days", P["text"]),
        ("ACTIVE DAYS", fmt_int(active), f"of {span}", f"{plural(stats['year_total'], 'contribution')}", P["text"]),
        ("HACKATHONS WON", f"{HACKATHONS_WON}/{HACKATHONS_ATTENDED}", "", f"{pct_won}% win rate", P["gold_text"]),
    ]
    colw = (W - 2 * PAD) / len(figures)
    unit_ws = [FB.width("sansb", f[2], 14.5) + 7 if f[2] else 0 for f in figures]
    size = min(fit("display", f[1], 42, colw - 30 - uw, -1.5, floor=24) for f, uw in zip(figures, unit_ws))
    for k, (label, value, unit, caption, ink) in enumerate(figures):
        col_x = PAD + colw * k
        cx = col_x + colw / 2
        if k:
            c.add(f'<path d="M{fmt(col_x)} {ly - 12}V{ly + 82}" stroke="{P["line"]}" stroke-width="1"{c.A("fade", 0.2)}/>')
        d = 0.12 + 0.07 * k
        c.text(cx, ly, label, "mono", 11, P["muted"], anchor="middle", ls=1.8, anim=("rise", d))
        vw = FB.width("display", value, size, -1.5)
        uw = FB.width("sansb", unit, 14.5) + 6 if unit else 0
        vx = cx - (vw + uw) / 2
        c.text(vx, ly + 52, value, "display", size, ink, ls=-1.5, anim=("rise", d + 0.1))
        if unit:
            c.text(vx + vw + 6, ly + 51, unit, "sansb", 14.5, P["text_2"], anim=("rise", d + 0.15))
        if ink != P["text"]:
            shine_text(c, [(vx, ly + 52, value)], "display", size, -1.5, col_x, col_x + colw, L_GRAPH, color="#FFF2C2")
        c.text(cx, ly + 79, caption, "mono", 12, P["dim"], anchor="middle", anim=("rise", d + 0.2))

    c.add(f'<path d="M{PAD} {sep_y}H{W - PAD}" stroke="{P["line"]}" stroke-width="1" stroke-opacity="0.7"{c.A("fade", 0.35)}/>')

    # Month labels: label first Sunday of each month (skip col 0 if the next month starts on col 1)
    month_cols: list[tuple[int, str]] = []
    seen = None
    for col, row, _, iso in cells:
        d = dt.date.fromisoformat(iso)
        if row == 0 and (d.year, d.month) != seen:
            seen = (d.year, d.month)
            month_cols.append((col, d.strftime("%b")))
    if len(month_cols) >= 2 and month_cols[0][0] == 0 and month_cols[1][0] <= 1:
        month_cols.pop(0)
    last_x = -99.0
    for col, mlabel in month_cols:
        x = gx0 + col * pitch + pitch / 2
        if x - last_x >= 34 and col < ncols - 1:
            c.text(x, gy0 - 14, mlabel, "mono", 11.5, P["muted"], anchor="middle", anim=("fade", 0.4))
            last_x = x

    fs_1 = max(7.2, min(10.5, r * 1.02))
    fs_2 = max(6.2, min(9.0, r * 0.85))
    for col, row, v, iso in cells:
        cx = gx0 + col * pitch + pitch / 2
        cy = gy0 + row * pitch + pitch / 2
        delay = 0.45 + col * 0.02 + row * 0.022
        if iso in repo_icon_map:
            c.add(f'<g{c.A("wave", delay)}>{repo_marker_svg(repo_icon_map[iso], cx, cy, r)}</g>')
            continue
        lv = level(v)
        fill = DARK_GOLD_RAMP[lv]
        stroke = ' stroke="#2A2825" stroke-width="0.7"' if lv == 0 else ""
        if v > 0:
            s = str(v)
            fs = fs_2 if len(s) >= 2 else fs_1
            ink = "#0D0D0D" if lv >= 3 else "#F4EFE2"
            c.use("monob", s)
            c.add(
                f'<g{c.A("wave", delay)}>'
                f'<circle cx="{fmt(cx)}" cy="{fmt(cy)}" r="{fmt(r)}" fill="{fill}"/>'
                f'<text x="{fmt(cx)}" y="{fmt(cy + fs * 0.35)}" font-size="{fmt(fs)}" fill="{ink}" '
                f'text-anchor="middle" class="f-monob">{esc(s)}</text></g>'
            )
        else:
            c.add(
                f'<circle cx="{fmt(cx)}" cy="{fmt(cy)}" r="{fmt(r)}" fill="{fill}"{stroke}{c.A("wave", delay)}/>'
            )

    sweep(c, gx0 - 2, W - PAD + 2, gy0 - 2, gy0 + 7 * pitch, L_GRAPH + 0.5, color="#FFFFFF", opacity=0.07, band=120, clip=True)
    tc = cells[-1]
    pulse(c, gx0 + tc[0] * pitch + pitch / 2, gy0 + tc[1] * pitch + pitch / 2, r, r * 1.9, DARK_GOLD_RAMP[4], dur=2.2, begin=1.9)

    # Centered legend: Less o o o o o More   * New repo (show repo key whenever any repo is marked)
    lr, gap = 5.5, 4.5
    dots_w = 5 * (2 * lr) + 4 * gap
    less_w = FB.width("mono", "Less", 11.5)
    more_w = FB.width("mono", "More", 11.5)
    show_repo_key = bool(repo_icon_map)
    repo_w = FB.width("mono", "New repo", 11.5) if show_repo_key else 0
    sep_gap = 28 if show_repo_key else 0
    total_lw = less_w + 10 + dots_w + 10 + more_w + (sep_gap + 2 * lr + 8 + repo_w if show_repo_key else 0)
    lx = (W - total_lw) / 2

    c.text(lx, legend_y + 4, "Less", "mono", 11.5, P["dim"], anim=("fade", 1.1))
    lx += less_w + 10
    for k in range(5):
        cx = lx + lr
        stroke = ' stroke="#2A2825" stroke-width="0.7"' if k == 0 else ""
        c.add(f'<circle cx="{fmt(cx)}" cy="{fmt(legend_y)}" r="{fmt(lr)}" fill="{DARK_GOLD_RAMP[k]}"{stroke}{c.A("fade", 1.1)}/>')
        lx += 2 * lr + gap
    lx = lx - gap + 10
    c.text(lx, legend_y + 4, "More", "mono", 11.5, P["dim"], anim=("fade", 1.1))
    if show_repo_key:
        lx += more_w + sep_gap
        c.add(f'<g{c.A("fade", 1.1)}>{repo_marker_svg("spark", lx + lr, legend_y, lr * 1.15)}</g>')
        lx += 2 * lr + 8
        c.text(lx, legend_y + 4, "New repo", "mono", 11.5, P["dim"], anim=("fade", 1.1))
    return c, recent_total



# ================================================================================ OUTPUT
def write_readme(entries: list[tuple[str, str, str | None, str, float]]) -> None:
    """entries: (file, alt, href, width, ...) -> block between the markers in README.md."""
    rows: list[list[tuple]] = []
    for e in entries:
        if e[3] == "32.5%" and rows and rows[-1][0][3] == "32.5%" and len(rows[-1]) < 3:
            rows[-1].append(e)
        else:
            rows.append([e])
    lines = ['<div align="center">', ""]
    for row in rows:
        parts = []
        for file, alt, href, width, _ in row:
            img = f'<img src="cards/{file}" width="{width}" alt="{esc(alt)}">'
            parts.append(f'<a href="{esc(href)}">{img}</a>' if href else img)
        lines.append("\n".join(parts))
        lines.append("<br>")
    lines[-1] = ""
    lines.append("</div>")
    block = f"{README_START}\n" + "\n".join(lines) + f"\n{README_END}"
    readme = ROOT / "README.md"
    if readme.exists() and README_START in readme.read_text():
        txt = readme.read_text()
        new = re.sub(re.escape(README_START) + r".*?" + re.escape(README_END), lambda _: block, txt, flags=re.S)
    else:
        new = block + "\n"
    if not readme.exists() or readme.read_text() != new:
        readme.write_text(new)


def write_preview(entries: list) -> None:
    body = []
    row: list[str] = []
    for file, alt, href, width, _ in entries:
        tag = f'<img src="cards/{file}" width="{width}" alt="{esc(alt)}">'
        if width == "32.5%":
            row.append(tag)
            if len(row) == 3:
                body.append("<div>" + " ".join(row) + "</div>")
                row = []
        else:
            body.append(f"<div>{tag}</div>")
    page = (
        '<!doctype html><meta charset="utf-8"><title>Profile preview (STATIC)</title>'
        "<style>body{margin:0;background:#0d1117;display:flex;justify-content:center}"
        "main{width:min(840px,100vw);padding:24px 0;text-align:center;font-size:0}"
        "img{vertical-align:middle;max-width:100%}</style>"
        "<main>" + "".join(body) + "</main>"
    )
    (OUT_DIR / "index.html").write_text(page)



def resolve_featured(data: dict) -> list[tuple[dict, dict | None]]:
    index = {norm(r["name"]): r for r in data["repos"]}
    resolved = []
    for spec in FEATURED:
        keys = [norm(spec["name"])] + [norm(a) for a in spec.get("aliases", [])]
        resolved.append((spec, next((index[k] for k in keys if k in index), None)))
    return resolved


def main() -> None:
    data = load_data()
    days = data["contributions"]["days"]
    stats = contribution_stats(days)

    tiles = [
        {"value": "LinkedIn", "caption": "in/prajitbalan", "href": LINKEDIN_URL, "alt": f"{NAME} on LinkedIn"},
        {"value": "X", "caption": "@prajitbalan", "href": X_URL, "alt": f"{NAME} on X"},
        {"value": "Website", "caption": WEBSITE_TEXT, "href": WEBSITE_URL,
         "alt": f"{NAME}'s website" + ("" if WEBSITE_URL else " (coming soon)")},
    ]

    cards: list[tuple[Card, str | None, str, str]] = []  # card, href, width, alt
    hero_alt = ". ".join(x.rstrip(".") for x in (NAME, SUBTITLE, LIKE_TO_DO) if x) + "."
    cards.append((card_hero(T_HERO), None, "100%", hero_alt))
    tile_size = min(fit("display", t["value"], TILE_VALUE_SIZE, TILE_W - TILE_GAP - 48, TILE_TRACKING, floor=18) for t in tiles)
    for i, spec in enumerate(tiles):
        cards.append((card_tile(f"tile-{i + 1}", spec, tile_size, T_TILES[i], L_TILES[i]), spec["href"], "32.5%", spec["alt"]))

    # Projects: a heading, then one card each, all the same height, each linking to its url.
    featured = resolve_featured(data)
    font, fs, _ = PROJECT_TEXT
    texts = [spec.get("desc") or (repo or {}).get("description") or "" for spec, repo in featured]
    rows = max([len(FB.wrap(font, t, fs, PROJECT_TEXT_W, 7)) for t in texts if t] or [1])
    t = T_REPO0
    cards.append((card_heading(*PROJECTS_HEADING, t), None, "100%", "".join(PROJECTS_HEADING)))
    t += 0.15
    for i, ((spec, repo), text) in enumerate(zip(featured, texts)):
        href = spec.get("url") or (repo or {}).get("url")
        card = card_project(i, spec, repo, rows, t, L_PROJECTS + L_PROJECT_STEP * i)
        cards.append((card, href, "32.5%", f"{spec['name']}: {text}".strip(": ")))
        t += T_REPO_STEP
    repo_dates = list(data["contributions"].get("repo_dates") or [])
    for r in data.get("repos") or []:
        if r.get("created_at"):
            repo_dates.append(r["created_at"][:10])
    graph_card, recent_total = card_graph(stats, days, repo_dates, t + 0.1)
    cards.append((graph_card, None, "100%",
                  f"Recent activity: {recent_total} contributions in the last 6 months, "
                  f"{stats['recent_total']} in the last 30 days, active on {stats['active']} days. "
                  f"Won {HACKATHONS_WON} of {HACKATHONS_ATTENDED} hackathons."))

    OUT_DIR.mkdir(parents=True, exist_ok=True)
    if not STATIC:
        for old in OUT_DIR.glob("*.svg"):
            old.unlink()
    elif (OUT_DIR / "cards").exists():
        shutil.rmtree(OUT_DIR / "cards")
    card_dir = OUT_DIR / "cards" if STATIC else OUT_DIR
    card_dir.mkdir(parents=True, exist_ok=True)

    entries = []
    for card, href, width, alt in cards:
        svg = card.svg()
        # The file name carries a hash of the card. GitHub's image CDN keeps serving the old picture for
        # a URL for several minutes, so a changed card gets a new name and shows up at once.
        fname = f"{card.name}.svg" if STATIC else f"{card.name}-{hashlib.md5(svg.encode()).hexdigest()[:8]}.svg"
        (card_dir / fname).write_text(svg, encoding="utf-8")
        entries.append((fname, alt, href, width, card.t0))
        print(f"  {fname:<28} {len(svg) / 1024:6.1f} KB")

    if STATIC:
        write_preview(entries)
        print(f"STATIC=1: final frames written to {OUT_DIR.relative_to(ROOT)}/ (open {OUT_DIR.name}/index.html)")
    else:
        write_readme(entries)
        print(f"wrote {len(entries)} cards to {OUT_DIR.relative_to(ROOT)}/ and refreshed README.md")
    shutil.rmtree(FB.tmp, ignore_errors=True)


if __name__ == "__main__":
    main()
