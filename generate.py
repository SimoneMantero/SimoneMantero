"""Build the profile README cards: every section is an SVG made of squares.

    GH_TOKEN=... python3 generate.py            # fetch live numbers, write assets/
    python3 generate.py --offline               # reuse data/stats.json

Standard library only, so the daily GitHub Action needs no installs.
"""
import datetime as dt
import hashlib
import json
import math
import os
import pathlib
import re
import sys
import urllib.request
from xml.sax.saxutils import escape

ROOT = pathlib.Path(__file__).resolve().parent
ASSETS = ROOT / "assets"
DATA = ROOT / "data"
W = 880          # width of every full-size card
CYCLE = 16       # seconds: build, hold, clear, build again

THEMES = {
    "dark": {
        "card": "#0b0b0e", "border": "#1e1e25", "text": "#ececf1", "muted": "#8a8a96",
        "faint": "#17171d", "reds": ["#4a0c12", "#8c111b", "#d0161f", "#ff3340"],
        "accent": "#ff3340",
    },
    "light": {
        "card": "#fbfaf8", "border": "#e6e1d9", "text": "#1b1b20", "muted": "#6e6e78",
        "faint": "#eeeae3", "reds": ["#f7c6ca", "#ee8890", "#dc2c38", "#a80f1a"],
        "accent": "#d11f2b",
    },
}

# 5x7 dot-matrix font, uppercase only.
FONT = {
    "A": [".###.", "#...#", "#...#", "#####", "#...#", "#...#", "#...#"],
    "B": ["####.", "#...#", "#...#", "####.", "#...#", "#...#", "####."],
    "C": [".###.", "#...#", "#....", "#....", "#....", "#...#", ".###."],
    "D": ["####.", "#...#", "#...#", "#...#", "#...#", "#...#", "####."],
    "E": ["#####", "#....", "#....", "####.", "#....", "#....", "#####"],
    "F": ["#####", "#....", "#....", "####.", "#....", "#....", "#...."],
    "G": [".###.", "#...#", "#....", "#.###", "#...#", "#...#", ".###."],
    "H": ["#...#", "#...#", "#...#", "#####", "#...#", "#...#", "#...#"],
    "I": [".###.", "..#..", "..#..", "..#..", "..#..", "..#..", ".###."],
    "J": ["..###", "...#.", "...#.", "...#.", "#..#.", "#..#.", ".##.."],
    "K": ["#...#", "#..#.", "#.#..", "##...", "#.#..", "#..#.", "#...#"],
    "L": ["#....", "#....", "#....", "#....", "#....", "#....", "#####"],
    "M": ["#...#", "##.##", "#.#.#", "#.#.#", "#...#", "#...#", "#...#"],
    "N": ["#...#", "#...#", "##..#", "#.#.#", "#..##", "#...#", "#...#"],
    "O": [".###.", "#...#", "#...#", "#...#", "#...#", "#...#", ".###."],
    "P": ["####.", "#...#", "#...#", "####.", "#....", "#....", "#...."],
    "Q": [".###.", "#...#", "#...#", "#...#", "#.#.#", "#..#.", ".##.#"],
    "R": ["####.", "#...#", "#...#", "####.", "#.#..", "#..#.", "#...#"],
    "S": [".####", "#....", "#....", ".###.", "....#", "....#", "####."],
    "T": ["#####", "..#..", "..#..", "..#..", "..#..", "..#..", "..#.."],
    "U": ["#...#", "#...#", "#...#", "#...#", "#...#", "#...#", ".###."],
    "V": ["#...#", "#...#", "#...#", "#...#", "#...#", ".#.#.", "..#.."],
    "W": ["#...#", "#...#", "#...#", "#.#.#", "#.#.#", "#.#.#", ".#.#."],
    "X": ["#...#", "#...#", ".#.#.", "..#..", ".#.#.", "#...#", "#...#"],
    "Y": ["#...#", "#...#", ".#.#.", "..#..", "..#..", "..#..", "..#.."],
    "Z": ["#####", "....#", "...#.", "..#..", ".#...", "#....", "#####"],
    " ": [".....", ".....", ".....", ".....", ".....", ".....", "....."],
}


# ---------------------------------------------------------------- data

def gql(token, query):
    req = urllib.request.Request(
        "https://api.github.com/graphql",
        data=json.dumps({"query": query}).encode(),
        headers={"Authorization": f"bearer {token}", "User-Agent": "profile-readme"})
    with urllib.request.urlopen(req, timeout=30) as r:
        out = json.load(r)
    if out.get("errors"):
        raise RuntimeError(out["errors"])
    return out["data"]


def fetch(login, token):
    base = gql(token, """{
      user(login: "%s") {
        createdAt
        contributionsCollection {
          contributionCalendar { totalContributions
            weeks { contributionDays { date contributionCount contributionLevel } } }
        }
        repositories(first: 100, ownerAffiliations: OWNER, privacy: PUBLIC, isFork: false) {
          nodes { name description url stargazerCount
            primaryLanguage { name color }
            languages(first: 10, orderBy: {field: SIZE, direction: DESC}) {
              edges { size node { name color } } } }
        }
      }
    }""" % login)["user"]

    # All-time totals: one contributionsCollection per year since the account was made.
    first = int(base["createdAt"][:4])
    now = dt.datetime.now(dt.timezone.utc)
    parts = []
    for y in range(first, now.year + 1):
        parts.append('y%d: contributionsCollection(from: "%d-01-01T00:00:00Z", to: "%d-12-31T23:59:59Z")'
                     ' { totalCommitContributions restrictedContributionsCount'
                     ' contributionCalendar { totalContributions } }' % (y, y, y))
    years = gql(token, '{ user(login: "%s") { %s } }' % (login, " ".join(parts)))["user"]
    commits = sum(v["totalCommitContributions"] for v in years.values())
    contribs = sum(v["contributionCalendar"]["totalContributions"] for v in years.values())

    days = [d for w in base["contributionsCollection"]["contributionCalendar"]["weeks"]
            for d in w["contributionDays"]]
    repos = base["repositories"]["nodes"]
    return {
        "updated": now.strftime("%Y-%m-%d"),
        "commits": commits,
        "contributions": contribs,
        "year_contributions": base["contributionsCollection"]["contributionCalendar"]["totalContributions"],
        "days": days,
        "repos": repos,
    }


def streaks(days):
    today = dt.date.today()
    best = run = 0
    best_span = cur_span = None
    start = None
    for d in days:
        if d["contributionCount"] > 0:
            run += 1
            start = start or d["date"]
            if run > best:
                best, best_span = run, (start, d["date"])
        else:
            run, start = 0, None
    # current streak may end today or yesterday (today is not over yet)
    cur = 0
    for d in reversed(days):
        if dt.date.fromisoformat(d["date"]) > today:
            continue
        if d["contributionCount"] > 0:
            cur += 1
            cur_span = (d["date"], cur_span[1] if cur_span else d["date"])
        elif dt.date.fromisoformat(d["date"]) == today and cur == 0:
            continue
        else:
            break
    return cur, cur_span, best, best_span


def languages(repos):
    """Average share per repo, so one huge notebook does not swallow everything."""
    share = {}
    n = 0
    for r in repos:
        edges = r["languages"]["edges"]
        total = sum(e["size"] for e in edges)
        if not total:
            continue
        n += 1
        for e in edges:
            name = "Jupyter" if e["node"]["name"] == "Jupyter Notebook" else e["node"]["name"]
            share[name] = share.get(name, 0) + e["size"] / total
    ranked = sorted(((v / n, k) for k, v in share.items()), reverse=True)
    top = ranked[:5]
    rest = sum(v for v, _ in ranked[5:])
    if rest > 0.005:
        top.append((rest, "Other"))
    return [(k, v) for v, k in top]


# ---------------------------------------------------------------- svg helpers

def fmt_day(iso):
    return dt.date.fromisoformat(iso).strftime("%b %-d")


class Svg:
    def __init__(self, w, h, theme, base_delay=0.0):
        self.w, self.h, self.t = w, h, THEMES[theme]
        self.base = base_delay
        self.body = []
        self.delays = set()

    def cls(self, delay):
        # 50 ms buckets; nothing starts before 0.3 s so every image is decoded first
        d = round((0.3 + self.base + delay) * 20) / 20
        key = f"d{int(round(d * 20))}"
        self.delays.add((key, d))
        return key

    def sq(self, x, y, s, fill, delay=None, rx=None):
        rx = s * 0.22 if rx is None else rx
        c = f' class="a {self.cls(delay)}"' if delay is not None else ""
        self.body.append(f'<rect x="{x:.1f}" y="{y:.1f}" width="{s:.1f}" height="{s:.1f}" rx="{rx:.1f}" fill="{fill}"{c}/>')

    def text(self, x, y, s, size=13, fill=None, weight=400, anchor="start", delay=None, extra=""):
        fill = fill or self.t["text"]
        c = f' class="f {self.cls(delay)}"' if delay is not None else ""
        self.body.append(
            f'<text x="{x:.1f}" y="{y:.1f}" font-size="{size}" font-weight="{weight}" fill="{fill}" '
            f'text-anchor="{anchor}"{c}{extra}>{s}</text>')

    def raw(self, s):
        self.body.append(s)

    def frame(self):
        self.body.insert(0, f'<rect x=".5" y=".5" width="{self.w - 1}" height="{self.h - 1}" rx="12" '
                            f'fill="{self.t["card"]}" stroke="{self.t["border"]}"/>')

    def header(self, x, y, label, cmd="", delay=0.0):
        self.sq(x, y - 10, 10, self.t["accent"], delay, rx=2)
        self.text(x + 18, y, escape(label), 15, weight=700, delay=delay)
        if cmd:
            self.text(x + 18 + len(label) * 9.4 + 12, y, cmd, 13, self.t["muted"], delay=delay + 0.1)

    def render(self):
        delay_css = "".join(f".{k}{{animation-delay:{d:.2f}s}}" for k, d in sorted(self.delays))
        style = (
            "text{font-family:ui-monospace,SFMono-Regular,'SF Mono',Menlo,Consolas,'Liberation Mono',monospace}"
            f".a{{animation:pop {CYCLE}s cubic-bezier(.2,.9,.3,1.2) infinite both;transform-box:fill-box;transform-origin:center}}"
            f".f{{animation:fade {CYCLE}s ease infinite both}}"
            "@keyframes pop{0%{opacity:0;transform:scale(.2)}3%{opacity:1;transform:scale(1)}"
            "78%{opacity:1;transform:scale(1)}83%{opacity:0;transform:scale(.2)}100%{opacity:0;transform:scale(.2)}}"
            "@keyframes fade{0%{opacity:0}4%{opacity:1}79%{opacity:1}84%{opacity:0}100%{opacity:0}}"
            "@media (prefers-reduced-motion:reduce){.a,.f{animation:none}}"
            + delay_css)
        return (f'<svg xmlns="http://www.w3.org/2000/svg" width="{self.w}" height="{self.h}" '
                f'viewBox="0 0 {self.w} {self.h}" role="img"><style>{style}</style>'
                + "".join(self.body) + "</svg>")


def pixel_text(svg, word, x, y, cell, colors, delay0=0.0, step=0.012, gap=0.18):
    """Dot-matrix word; returns its width. Squares appear column by column."""
    col = 0
    for ch in word:
        glyph = FONT.get(ch.upper(), FONT[" "])
        for gy, line in enumerate(glyph):
            for gx, on in enumerate(line):
                if on == "#":
                    shade = colors[(gx + gy + col) % len(colors)] if isinstance(colors, list) else colors
                    svg.sq(x + (col + gx) * cell, y + gy * cell, cell * (1 - gap), shade,
                           delay0 + (col + gx) * step * 4 + gy * step)
        col += 6
    return (col - 1) * cell


def wrap(s, width):
    words, lines, cur = s.split(), [], ""
    for w in words:
        if len(cur) + len(w) + (1 if cur else 0) > width:
            lines.append(cur)
            cur = w
        else:
            cur = f"{cur} {w}" if cur else w
    if cur:
        lines.append(cur)
    return lines


# ---------------------------------------------------------------- cards

def hero(p, portrait, theme):
    t = THEMES[theme]
    svg = Svg(W, 320, theme)
    svg.frame()
    n, cell = portrait["size"], 6.2
    ox, oy = 28, 24
    svg.raw(f'<rect x="{ox - 8}" y="{oy - 8}" width="{n * cell + 16}" height="{n * cell + 16}" rx="10" fill="{t["faint"]}" opacity=".55"/>')
    for y, row in enumerate(portrait["grid"]):
        for x, v in enumerate(row):
            if v:
                # level 4 is the brightest skin: on dark it is the hottest red,
                # on light it is the palest, so the face never looks like a negative
                if v < 0:
                    shade = t["reds"][0]
                else:
                    shade = t["reds"][v - 1] if theme == "dark" else t["reds"][4 - v]
                # sweep in from the top-left corner like a diagonal wipe
                svg.sq(ox + x * cell, oy + y * cell, cell * 0.84, shade, (x + y) * 0.028)
    nx = ox + n * cell + 46
    pixel_text(svg, p["first_name"], nx, 44, 13, [t["reds"][3], t["reds"][2]], delay0=0.6)
    pixel_text(svg, p["last_name"], nx + 2, 152, 6, t["reds"][1], delay0=1.3, step=0.008)
    svg.text(nx, 236, escape(p["tagline"]), 15, weight=700, delay=2.0)
    svg.sq(nx, 254, 9, t["accent"], 2.1, rx=2)
    svg.text(nx + 16, 263, escape(p["location"]), 13, t["muted"], delay=2.15)
    return svg.render()


def about(p, theme):
    t = THEMES[theme]
    rows = p["log"]
    svg = Svg(W, 70 + len(rows) * 38, theme)
    svg.frame()
    svg.header(28, 40, "about", "git log --graph")
    x0, y0 = 46, 78
    svg.raw(f'<rect x="{x0 - 2}" y="{y0}" width="4" height="{(len(rows) - 1) * 38}" fill="{t["reds"][2]}" class="f {svg.cls(0.2)}"/>')
    for i, r in enumerate(rows):
        y = y0 + i * 38
        d = 0.3 + i * 0.22
        if i == 0:
            svg.raw(f'<rect x="{x0 - 7}" y="{y - 7}" width="14" height="14" rx="3" fill="{t["card"]}" '
                    f'stroke="{t["accent"]}" stroke-width="3" class="a {svg.cls(d)}"/>')
        else:
            svg.sq(x0 - 8, y - 8, 16, t["reds"][2], d, rx=3)
        h = hashlib.sha1(r["msg"].encode()).hexdigest()[:7]
        head = (f'<tspan fill="{t["muted"]}">{h}</tspan> '
                + (f'<tspan fill="{t["accent"]}" font-weight="700">(HEAD -&gt; main)</tspan> ' if i == 0 else "")
                + f'<tspan font-weight="{700 if i == 0 else 500}">{escape(r["msg"])}</tspan>')
        room = 78 - (17 if i == 0 else 0)          # characters left before the date column
        msg = r["msg"] if len(r["msg"]) <= room else r["msg"][:room - 1] + "…"
        head = head.replace(escape(r["msg"]), escape(msg))
        svg.text(x0 + 26, y + 5, head, 13, delay=d + 0.05)
        svg.text(W - 28, y + 5, escape(r["when"]), 11, t["muted"], anchor="end", delay=d + 0.1)
    return svg.render()


def icon_markup(name):
    """Inner markup of icons/<name>.svg (24x24 grid), without its <svg> and <title>."""
    if not name:
        return ""
    f = ROOT / "icons" / f"{name}.svg"
    if not f.exists():
        return ""
    body = f.read_text()
    body = re.sub(r"^.*?<svg[^>]*>", "", body, flags=re.S)
    body = re.sub(r"</svg>\s*$", "", body)
    return re.sub(r"<title>.*?</title>", "", body, flags=re.S).strip()


def stack(p, theme):
    t = THEMES[theme]
    items = p["stack"]
    per_row, tile, gap = 8, 92, 9
    rows = math.ceil(len(items) / per_row)
    svg = Svg(W, 72 + rows * (tile + gap) + 14, theme)
    svg.frame()
    svg.header(28, 40, "stack", f'ls ~/stack | wc -l <tspan fill="{t["accent"]}">{len(items)}</tspan>')
    def row_x0(i):
        # the last row may be shorter: centre it
        n = min(per_row, len(items) - (i // per_row) * per_row)
        return (W - (n * tile + (n - 1) * gap)) / 2

    for i, it in enumerate(items):
        cx = row_x0(i) + (i % per_row) * (tile + gap)
        cy = 62 + (i // per_row) * (tile + gap)
        d = 0.25 + i * 0.09
        svg.raw(f'<rect x="{cx}" y="{cy}" width="{tile}" height="{tile}" rx="10" fill="{t["faint"]}" '
                f'class="a {svg.cls(d)}"/>')
        icon = icon_markup(it.get("icon"))
        if icon:
            size = 36
            # outer <g> carries the pop animation, inner one the placement:
            # a CSS transform would otherwise replace the transform attribute
            svg.raw(f'<g class="a {svg.cls(d + 0.12)}"><g transform="translate({cx + (tile - size) / 2:.1f} {cy + 15}) '
                    f'scale({size / 24:.3f})" fill="{it["color"]}" color="{it["color"]}">{icon}</g></g>')
        else:
            mono = it["mono"]
            cell = 3.2 if len(mono) == 3 else 4
            mw = (len(mono) * 6 - 1) * cell
            pixel_text(svg, mono, cx + (tile - mw) / 2, cy + 16, cell, it["color"], delay0=d + 0.1, step=0.004, gap=0.12)
        svg.text(cx + tile / 2, cy + tile - 14, escape(it["name"]), 11, weight=600, anchor="middle", delay=d + 0.2)
    return svg.render()


def stats(s, theme):
    t = THEMES[theme]
    svg = Svg(W, 300, theme)
    svg.frame()
    svg.header(28, 40, "stats")
    repos = s["repos"]
    langs = languages(repos)
    metrics = [
        ("commits", s["commits"]),
        ("contribs", s["contributions"]),
        ("active days", sum(1 for d in s["days"] if d["contributionCount"])),
        ("repos", len(repos)),
        ("stars", sum(r["stargazerCount"] for r in repos)),
    ]
    top = max(v for _, v in metrics) or 1
    sq, g, max_rows, base_y = 11, 3, 13, 250
    for i, (label, v) in enumerate(metrics):
        x = 40 + i * 92
        n_rows = 0 if v == 0 else max(1, round(max_rows * math.log1p(v) / math.log1p(top)))
        for r in range(n_rows):
            shade = t["reds"][min(3, 1 + r * 3 // max_rows)]
            for c in range(3):
                svg.sq(x + c * (sq + g), base_y - (r + 1) * (sq + g), sq, shade, 0.2 + i * 0.12 + r * 0.06, rx=2)
        if n_rows == 0:
            for c in range(3):
                svg.sq(x + c * (sq + g), base_y - (sq + g), sq, t["faint"], 0.2 + i * 0.12, rx=2)
        top_y = base_y - max(1, n_rows) * (sq + g) - 10
        svg.text(x + 20, top_y, f"{v:,}", 14, weight=700, anchor="middle", delay=0.4 + i * 0.12 + n_rows * 0.06)
        svg.text(x + 20, base_y + 22, label, 11, t["muted"], anchor="middle", delay=0.3 + i * 0.12)

    # languages waffle: 10 x 10 squares, one per percent
    lx, ly = 505, 22
    svg.header(lx, 40, "languages")
    cells = []
    for k, (name, v) in enumerate(langs):
        cells += [k] * round(v * 100)
    cells = (cells + [len(langs) - 1] * 100)[:100]
    palette = [t["reds"][3], t["reds"][2], t["reds"][1], t["reds"][0], t["muted"], t["faint"]]
    ws = 15
    for idx, k in enumerate(cells):
        cx, cy = lx + (idx % 10) * (ws + 3), 62 + (idx // 10) * (ws + 3)
        svg.sq(cx, cy, ws, palette[min(k, 5)], 0.3 + (idx % 10 + idx // 10) * 0.05, rx=2)
    for k, (name, v) in enumerate(langs):
        y = 76 + k * 26
        svg.sq(lx + 196, y - 10, 10, palette[min(k, 5)], 0.6 + k * 0.1, rx=2)
        svg.text(lx + 214, y, escape(name), 12, weight=600, delay=0.6 + k * 0.1)
        svg.text(W - 28, y, f"{v * 100:.1f}%", 11, t["muted"], anchor="end", delay=0.65 + k * 0.1)
    return svg.render()


def streak(s, theme):
    t = THEMES[theme]
    svg = Svg(W, 230, theme)
    svg.frame()
    svg.header(28, 40, "streak")
    days = s["days"]
    lvl = {"NONE": 0, "FIRST_QUARTILE": 1, "SECOND_QUARTILE": 2, "THIRD_QUARTILE": 3, "FOURTH_QUARTILE": 4}
    x0, y0, c, g = 60, 82, 8.6, 2.3
    first = dt.date.fromisoformat(days[0]["date"])
    offset = (first.weekday() + 1) % 7      # GitHub weeks start on Sunday
    last_month = None
    for i, d in enumerate(days):
        k = i + offset
        wk, wd = divmod(k, 7)
        x, y = x0 + wk * (c + g), y0 + wd * (c + g)
        v = lvl.get(d["contributionLevel"], 0)
        if v:
            svg.sq(x, y, c, t["reds"][v - 1], 0.2 + wk * 0.035 + wd * 0.01, rx=1.8)
        else:
            svg.sq(x, y, c, t["faint"], rx=1.8)
        m = d["date"][5:7]
        if wd == 0 and m != last_month:
            last_month = m
            if wk < 51:
                svg.text(x, y0 - 10, dt.date.fromisoformat(d["date"]).strftime("%b"), 10, t["muted"])
    for wd, name in ((1, "Mon"), (3, "Wed"), (5, "Fri")):
        svg.text(x0 - 10, y0 + wd * (c + g) + 8, name, 10, t["muted"], anchor="end")
    cur, cur_span, best, best_span = streaks(days)

    def span(sp):
        if not sp:
            return ""
        return fmt_day(sp[0]) if sp[0] == sp[1] else f"{fmt_day(sp[0])} - {fmt_day(sp[1])}"

    sx = x0 + 53 * (c + g) + 26
    svg.text(sx, 84, f"{s['year_contributions']:,}", 20, t["accent"], 800, delay=2.0)
    svg.text(sx, 100, "contributions this year", 10, t["muted"], delay=2.0)
    for k, (n, label, sp) in enumerate(((cur, "current streak", cur_span), (best, "longest streak", best_span))):
        y = 136 + k * 48
        svg.text(sx, y, f"{n} day{'s' if n != 1 else ''}", 17, weight=800, delay=2.15 + k * 0.15)
        svg.text(sx, y + 15, label, 10, t["muted"], delay=2.15 + k * 0.15)
        if sp:
            svg.text(sx, y + 28, span(sp), 10, t["muted"], delay=2.2 + k * 0.15)
    return svg.render()


def small_header(label, cmd, theme):
    svg = Svg(W, 52, theme)
    svg.frame()
    svg.header(28, 32, label, cmd)
    return svg.render()


def project(proj, repo, theme, i):
    t = THEMES[theme]
    w, h = 434, 168
    svg = Svg(w, h, theme, base_delay=i * 0.15)
    svg.frame()
    svg.raw(f'<g class="f {svg.cls(0.1)}" fill="none" stroke="{t["muted"]}" stroke-width="1.4">'
            f'<rect x="22" y="22" width="12" height="15" rx="2"/><path d="M25 37v3l2-1.4 2 1.4v-3"/></g>')
    name = proj["repo"]
    size = 15 if len(name) <= 26 else 13
    svg.text(44, 35, escape(name), size, t["accent"], 700, delay=0.15)
    pub_x = 44 + len(name) * size * 0.6 + 10
    svg.raw(f'<rect x="{pub_x}" y="22" width="48" height="18" rx="9" fill="none" stroke="{t["border"]}" class="f {svg.cls(0.2)}"/>')
    svg.text(pub_x + 24, 35, "Public", 10, t["muted"], anchor="middle", delay=0.2)
    for k in range(3):
        svg.sq(w - 54 + k * 10, 26, 8, t["reds"][1 + k], 0.25 + k * 0.08, rx=1.5)
    for j, line in enumerate(wrap(proj["desc"], 52)[:4]):
        svg.text(22, 66 + j * 19, escape(line), 12.5, delay=0.3 + j * 0.06)
    lang = (repo.get("primaryLanguage") or {}).get("name", "")
    lang = "Jupyter" if lang == "Jupyter Notebook" else lang
    x = 22
    if lang:
        svg.raw(f'<circle cx="{x + 5}" cy="{h - 22}" r="5" fill="{t["accent"]}" class="f {svg.cls(0.5)}"/>')
        svg.text(x + 16, h - 18, escape(lang), 12, weight=700, delay=0.5)
        x += 16 + len(lang) * 7.5 + 16
    for tag in proj.get("tags", []):
        svg.text(x, h - 18, escape(tag), 11, t["muted"], 600, delay=0.55)
        x += len(tag) * 6.8 + 14
    stars = repo.get("stargazerCount", 0)
    if stars:
        svg.text(w - 22, h - 18, f"★ {stars}", 11, t["muted"], anchor="end", delay=0.6)
    return svg.render()


def link(l, theme, i):
    t = THEMES[theme]
    w, h = 286, 58
    svg = Svg(w, h, theme, base_delay=i * 0.12)
    svg.frame()
    tw = len(l["label"]) * 9.6
    x = (w - tw - 26) / 2
    svg.sq(x, 21, 16, l["color"], 0.1, rx=4)
    svg.text(x + 26, 35, escape(l["label"]), 16, weight=700, delay=0.15)
    for k in range(int(tw // 8)):
        svg.sq(x + 26 + k * 8, 42, 5, t["reds"][2], 0.25 + k * 0.03, rx=1)
    return svg.render()


def push(s, theme):
    t = THEMES[theme]
    svg = Svg(W, 128, theme)
    svg.frame()
    n = s["contributions"]
    svg.text(28, 40, f'<tspan fill="{t["accent"]}">$</tspan> git push origin main', 15, weight=700, delay=0.1)
    svg.text(28, 64, f"Writing objects: 100% ({n:,}/{n:,}), done.", 12.5, t["muted"], delay=0.3)
    blocks, bw = 56, 11.5
    for k in range(blocks):
        svg.sq(28 + k * (bw + 2.6), 80, bw, t["reds"][2 if k % 7 else 3], 0.4 + k * 0.035, rx=2)
    svg.text(W - 28, 64, "Everything up-to-date", 12, t["accent"], 700, anchor="end", delay=0.4 + blocks * 0.035)
    svg.text(W - 28, 114, f"updated {s['updated']}", 10, t["muted"], anchor="end", delay=0.5)
    return svg.render()


# ---------------------------------------------------------------- readme

def picture(name, alt, width=None):
    w = f' width="{width}"' if width else ' width="100%"'
    return (f'<picture><source media="(prefers-color-scheme: dark)" srcset="./assets/{name}-dark.svg">'
            f'<img alt="{escape(alt)}" src="./assets/{name}-light.svg"{w}></picture>')


def readme(p, projects, links):
    out = [
        f'<!-- generated by generate.py: edit data/profile.json, not this file -->',
        '<div align="center">', "",
        picture("hero", f'{p["first_name"].title()} {p["last_name"].title()}: {p["tagline"]}'), "",
        picture("about", "about: git log"), "",
        picture("stack", "stack"), "",
        picture("stats", "GitHub stats and languages"), "",
        picture("streak", "contribution streak"), "",
        picture("projects", "projects"), "",
    ]
    for k in range(0, len(projects), 2):
        row = []
        for j, proj in enumerate(projects[k:k + 2]):
            row.append(f'<a href="https://github.com/{p["login"]}/{proj["repo"]}">'
                       + picture(f"project-{k + j}", proj["repo"], "49%") + "</a>")
        out += ["".join(row), ""]
    out.append("".join(f'<a href="{l["url"]}">' + picture(f"link-{i}", l["label"], "32%") + "</a>"
                       for i, l in enumerate(links)))
    out += ["", picture("push", "git push origin main"), "", "</div>", ""]
    return "\n".join(out)


def main():
    p = json.loads((DATA / "profile.json").read_text())
    portrait = json.loads((DATA / "portrait.json").read_text())
    cache = DATA / "stats.json"
    if "--offline" in sys.argv:
        s = json.loads(cache.read_text())
    else:
        token = os.environ.get("GH_TOKEN") or os.environ.get("GITHUB_TOKEN")
        if not token:
            sys.exit("set GH_TOKEN (or run with --offline)")
        s = fetch(p["login"], token)
        cache.write_text(json.dumps(s, indent=1))

    by_name = {r["name"]: r for r in s["repos"]}
    projects = [x for x in p["projects"] if x["repo"] in by_name]

    ASSETS.mkdir(exist_ok=True)
    for theme in THEMES:
        files = {
            "hero": hero(p, portrait, theme),
            "about": about(p, theme),
            "stack": stack(p, theme),
            "stats": stats(s, theme),
            "streak": streak(s, theme),
            "projects": small_header("projects", "gh repo list --pinned", theme),
            "push": push(s, theme),
        }
        for i, proj in enumerate(projects):
            files[f"project-{i}"] = project(proj, by_name[proj["repo"]], theme, i)
        for i, l in enumerate(p["links"]):
            files[f"link-{i}"] = link(l, theme, i)
        for name, body in files.items():
            (ASSETS / f"{name}-{theme}.svg").write_text(body)
    (ROOT / "README.md").write_text(readme(p, projects, p["links"]))
    print(f"wrote {len(list(ASSETS.glob('*.svg')))} svgs, {len(projects)} projects, updated {s['updated']}")


if __name__ == "__main__":
    main()
