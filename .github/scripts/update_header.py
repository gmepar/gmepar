#!/usr/bin/env python3
"""Render assets/header-dark.svg and assets/header-light.svg.

Fetches the public repository count and last-year contribution total from the
GitHub API, then rewrites both header cards. Files are only touched when their
content changes, so the workflow can commit conditionally.

Offline rendering is supported with --repos, --contributions and --avatar-file.
"""

from __future__ import annotations

import argparse
import base64
import json
import os
import re
import sys
import urllib.request
from pathlib import Path
from xml.sax.saxutils import escape

ROOT = Path(__file__).resolve().parents[2]
ASSETS = ROOT / "assets"

LOGIN = os.environ.get("PROFILE_LOGIN") or os.environ.get("GITHUB_REPOSITORY_OWNER") or "gmepar"
DISPLAY_NAME = "Gigi"
HANDLE_HOST = "GitHub.com/"

API = "https://api.github.com"
FONT = "ui-monospace, SFMono-Regular, 'SF Mono', Menlo, Consolas, 'Liberation Mono', monospace"

THEMES = {
    "dark": {
        "bg": "#0D1117",
        "border": "#30363D",
        "accent": "#38BDF8",
        "text": "#E6EDF3",
        "muted": "#8B949E",
        "pill": "#161B22",
        "shadow": "#010409",
        "scan": "#FFFFFF",
        "scan_opacity": "0.025",
    },
    "light": {
        "bg": "#F6F8FA",
        "border": "#D0D7DE",
        "accent": "#1D4ED8",
        "text": "#1F2937",
        "muted": "#57606A",
        "pill": "#FFFFFF",
        "shadow": "#D0D7DE",
        "scan": "#1F2937",
        "scan_opacity": "0.03",
    },
}

WIDTH, HEIGHT = 850, 110
PX = 4  # base pixel unit for borders and corner steps

# 8-bit icons, one character per pixel ("#" = filled).
ICON_REPO = [
    ".#######",
    "##.....#",
    "##.###.#",
    "##.....#",
    "##.###.#",
    "##.....#",
    ".#######",
]
# 3x3 contribution grid; digits are opacity levels.
ICON_GRID = [
    "33.11.22",
    "33.11.22",
    "........",
    "11.33.11",
    "11.33.11",
    "........",
    "22.11.33",
    "22.11.33",
]
OPACITY = {"1": "0.35", "2": "0.65", "3": "1"}


# ---------------------------------------------------------------- API helpers

def _request(url: str, token: str | None, data: dict | None = None) -> bytes:
    headers = {"User-Agent": f"{LOGIN}-profile-header", "Accept": "application/vnd.github+json"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    body = None
    if data is not None:
        body = json.dumps(data).encode()
        headers["Content-Type"] = "application/json"
    req = urllib.request.Request(url, data=body, headers=headers)
    with urllib.request.urlopen(req, timeout=30) as resp:
        return resp.read()


def fetch_stats(token: str | None) -> tuple[int, int, str]:
    user = json.loads(_request(f"{API}/users/{LOGIN}", token))
    query = (
        "query($login: String!) { user(login: $login) { contributionsCollection "
        "{ contributionCalendar { totalContributions } } } }"
    )
    if not token:
        raise SystemExit("GITHUB_TOKEN is required for the GraphQL contributions query.")
    gql = json.loads(_request(f"{API}/graphql", token, {"query": query, "variables": {"login": LOGIN}}))
    if gql.get("errors"):
        raise SystemExit(f"GraphQL error: {gql['errors']}")
    total = gql["data"]["user"]["contributionsCollection"]["contributionCalendar"]["totalContributions"]
    return int(user["public_repos"]), int(total), user["avatar_url"]


def avatar_from_url(url: str) -> str:
    sep = "&" if "?" in url else "?"
    req = urllib.request.Request(f"{url}{sep}s=160", headers={"User-Agent": f"{LOGIN}-profile-header"})
    with urllib.request.urlopen(req, timeout=30) as resp:
        mime = resp.headers.get_content_type() or "image/png"
        return f"data:{mime};base64,{base64.b64encode(resp.read()).decode()}"


def avatar_from_file(path: Path) -> str:
    raw = path.read_bytes()
    if raw[:4] == b"\x89PNG":
        mime = "image/png"
    elif raw[:4] == b"RIFF" and raw[8:12] == b"WEBP":
        mime = "image/webp"
    else:
        mime = "image/jpeg"
    return f"data:{mime};base64,{base64.b64encode(raw).decode()}"


def existing_avatar() -> str | None:
    target = ASSETS / "header-dark.svg"
    if not target.exists():
        return None
    match = re.search(r'href="(data:image/[^"]+)"', target.read_text(encoding="utf-8"))
    return match.group(1) if match else None


# ---------------------------------------------------------------- SVG drawing

def stepped(x: float, y: float, w: float, h: float, s: float, n: int) -> str:
    """Closed path for a rectangle with n-step pixel corners of size s."""
    pts: list[tuple[float, float]] = []
    # top-right corner, walking down
    for i in range(n):
        pts += [(x + w - (n - i) * s, y + i * s), (x + w - (n - i) * s, y + (i + 1) * s)]
    pts.append((x + w, y + n * s))
    # bottom-right corner
    pts.append((x + w, y + h - n * s))
    for i in range(n):
        pts += [(x + w - (i + 1) * s, y + h - (n - i) * s), (x + w - (i + 1) * s, y + h - (n - i - 1) * s)]
    # bottom-left corner
    pts.append((x + n * s, y + h))
    for i in range(n):
        pts += [(x + (n - i) * s, y + h - (i + 1) * s), (x + (n - i - 1) * s, y + h - (i + 1) * s)]
    # top-left corner
    pts.append((x, y + n * s))
    for i in range(n):
        pts += [(x + (i + 1) * s, y + (n - i) * s), (x + (i + 1) * s, y + (n - i - 1) * s)]
    fmt = lambda v: f"{v:g}"
    head, *rest = pts
    return f"M{fmt(head[0])} {fmt(head[1])}" + "".join(f"L{fmt(a)} {fmt(b)}" for a, b in rest) + "Z"


def pixel_icon(rows: list[str], x: float, y: float, size: float, color: str) -> str:
    out = []
    for r, line in enumerate(rows):
        for c, ch in enumerate(line):
            if ch == ".":
                continue
            opacity = OPACITY.get(ch)
            extra = f' fill-opacity="{opacity}"' if opacity and opacity != "1" else ""
            out.append(
                f'<rect x="{x + c * size:g}" y="{y + r * size:g}" width="{size:g}" height="{size:g}"{extra}/>'
            )
    return f'<g fill="{color}">{"".join(out)}</g>'


def pill(x: float, y: float, w: float, h: float, icon: list[str], value: str, t: dict) -> str:
    size = 3
    icon_w, icon_h = len(icon[0]) * size, len(icon) * size
    content_w = icon_w + 12 + len(value) * GLYPH_W
    ix = round(x + (w - content_w) / 2)
    iy = round(y + (h - icon_h) / 2)
    tx = ix + icon_w + 12
    ty = y + h / 2 + 8
    return (
        f'<path d="{stepped(x + 3, y + 3, w, h, PX, 1)}" fill="{t["shadow"]}"/>'
        f'<path d="{stepped(x, y, w, h, PX, 1)}" fill="{t["border"]}"/>'
        f'<path d="{stepped(x + 2, y + 2, w - 4, h - 4, PX, 1)}" fill="{t["pill"]}"/>'
        f'<rect x="{x + 6:g}" y="{y + 2:g}" width="{w - 12:g}" height="2" fill="{t["accent"]}" fill-opacity="0.35"/>'
        + pixel_icon(icon, ix, iy, size, t["accent"])
        + f'<text x="{tx:g}" y="{ty:g}" font-size="22" font-weight="700" letter-spacing="1" fill="{t["text"]}">{escape(value)}</text>'
    )


GLYPH_W = 13.2  # approximate monospace advance at 22px


def pill_width(value: str) -> int:
    # 18 pad + 24 icon + 12 gap + glyphs + 18 pad
    return max(96, int(round(18 + 24 + 12 + len(value) * GLYPH_W + 18)))


def render(theme: str, repos: int, contributions: int, avatar: str) -> str:
    t = THEMES[theme]
    repos_s, contrib_s = f"{repos:,}", f"{contributions:,}"
    pw = max(pill_width(repos_s), pill_width(contrib_s))
    ph, py = 44, (HEIGHT - 44) / 2
    x2 = WIDTH - 36 - pw
    x1 = x2 - 14 - pw

    inner = stepped(PX, PX, WIDTH - 2 * PX, HEIGHT - 2 * PX, PX, 2)
    a = THEMES[theme]["accent"]

    # Corner brackets just inside the border.
    o, L, k = 12, 12, 4
    brackets = "".join(
        f'<rect x="{bx:g}" y="{by:g}" width="{bw:g}" height="{bh:g}"/>'
        for bx, by, bw, bh in [
            (o, o, L, k), (o, o, k, L),
            (WIDTH - o - L, o, L, k), (WIDTH - o - k, o, k, L),
            (o, HEIGHT - o - k, L, k), (o, HEIGHT - o - L, k, L),
            (WIDTH - o - L, HEIGHT - o - k, L, k), (WIDTH - o - k, HEIGHT - o - L, k, L),
        ]
    )

    ax, ay, av = 36, 17, 76  # clean circular slot for the ringed avatar
    acx, acy, ar = ax + av // 2, ay + av // 2, av // 2

    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{WIDTH}" height="{HEIGHT}" '
        f'viewBox="0 0 {WIDTH} {HEIGHT}" shape-rendering="crispEdges" role="img" aria-label="{DISPLAY_NAME}">'
        "<style>"
        "@keyframes blink{0%,49%{opacity:1}50%,100%{opacity:0}}"
        ".cursor{animation:blink 1s steps(1,end) infinite}"
        "</style>"
        "<defs>"
        f'<clipPath id="card"><path d="{inner}"/></clipPath>'
        f'<clipPath id="avatar"><circle cx="{acx}" cy="{acy}" r="{ar}"/></clipPath>'
        f'<pattern id="scan" width="4" height="4" patternUnits="userSpaceOnUse">'
        f'<rect width="4" height="1" fill="{t["scan"]}" fill-opacity="{t["scan_opacity"]}"/></pattern>'
        "</defs>"
        f'<path d="{stepped(0, 0, WIDTH, HEIGHT, PX, 2)}" fill="{t["border"]}"/>'
        f'<path d="{inner}" fill="{t["bg"]}"/>'
        f'<rect width="{WIDTH}" height="{HEIGHT}" fill="url(#scan)" clip-path="url(#card)"/>'
        f'<g fill="{a}" fill-opacity="0.65">{brackets}</g>'
        f'<image x="{ax}" y="{ay}" width="{av}" height="{av}" href="{avatar}" '
        f'clip-path="url(#avatar)" preserveAspectRatio="xMidYMid slice"/>'
        f'<g font-family="{FONT}">'
        f'<text x="{ax + av + 22}" y="52" font-size="30" font-weight="700" letter-spacing="1" fill="{t["text"]}">'
        f'{escape(DISPLAY_NAME)}<tspan class="cursor" fill="{a}">_</tspan></text>'
        f'<text x="{ax + av + 22}" y="80" font-size="15" letter-spacing="0.5">'
        f'<tspan fill="{t["muted"]}">{escape(HANDLE_HOST)}</tspan>'
        f'<tspan fill="{a}">{escape(LOGIN)}</tspan></text>'
        + pill(x1, py, pw, ph, ICON_REPO, repos_s, t)
        + pill(x2, py, pw, ph, ICON_GRID, contrib_s, t)
        + "</g></svg>\n"
    )


# ---------------------------------------------------------------- entry point

def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repos", type=int, help="public repository count (skips API)")
    parser.add_argument("--contributions", type=int, help="last-year contributions (skips API)")
    parser.add_argument("--avatar-file", type=Path, help="local avatar image to embed")
    parser.add_argument("--refresh-avatar", action="store_true", help="re-download the avatar")
    args = parser.parse_args()

    token = os.environ.get("GITHUB_TOKEN") or os.environ.get("GH_TOKEN")
    avatar_url = None
    if args.repos is not None and args.contributions is not None:
        repos, contributions = args.repos, args.contributions
    else:
        repos, contributions, avatar_url = fetch_stats(token)

    if args.avatar_file:
        avatar = avatar_from_file(args.avatar_file)
    else:
        avatar = None if args.refresh_avatar else existing_avatar()
        if avatar is None:
            if avatar_url is None:
                avatar_url = json.loads(_request(f"{API}/users/{LOGIN}", token))["avatar_url"]
            avatar = avatar_from_url(avatar_url)

    ASSETS.mkdir(parents=True, exist_ok=True)
    changed = []
    for theme in THEMES:
        path = ASSETS / f"header-{theme}.svg"
        svg = render(theme, repos, contributions, avatar)
        if not path.exists() or path.read_text(encoding="utf-8") != svg:
            path.write_text(svg, encoding="utf-8", newline="\n")
            changed.append(path.name)

    print(f"repos={repos} contributions={contributions} changed={','.join(changed) or 'none'}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
