"""Clip It! brand logos, generated as clean SVG (no fonts needed for the wordmark: the letters are drawn).

Run:  backend\\venv\\Scripts\\python.exe tools\\brand\\make_logos.py
Writes frontend/public/brand/*.svg. PNGs are rendered from them with headless Microsoft Edge.

Design
- Palette: brand pink #EC4899 -> orange #F97316 gradient, ink #0F172A, caption yellow #FDE047 (the colour of the
  highlighted word in Clip It's captions), white.
- Lettering: custom geometric caps with rounded strokes (friendly, bold, readable at 16 px), not a font.
- Icon: a 9:16 phone frame with its corner snipped off (the "clip"), a play button and two caption bars.
"""
import math
import os
from pathlib import Path

OUT = Path(__file__).resolve().parents[2] / "frontend" / "public" / "brand"

PINK, ORANGE, INK, YELLOW, WHITE = "#EC4899", "#F97316", "#0F172A", "#FDE047", "#FFFFFF"
SLATE, SLATE_LIGHT = "#64748B", "#CBD5E1"
TAGLINE = "HINGLISH SHORTS STUDIO"
FONT_STACK = "'Noto Sans', 'Segoe UI', 'Helvetica Neue', Arial, sans-serif"


# ---------------------------------------------------------------- geometric lettering

def _letter(ch: str, x: float, H: float, s: float) -> tuple[list[str], list[str], float]:
    """(stroke paths, filled dots, outer width) for one capital, drawn with stroke width s, cap height H."""
    top, bot, mid = s / 2, H - s / 2, H / 2
    if ch == "C":
        r = (H - s) / 2
        cx = x + s / 2 + r
        a = math.radians(42)
        x1, y1 = cx + r * math.cos(-a), mid + r * math.sin(-a)
        x2, y2 = cx + r * math.cos(a), mid + r * math.sin(a)
        return [f"M{x1:.2f},{y1:.2f} A{r:.2f},{r:.2f} 0 1 0 {x2:.2f},{y2:.2f}"], [], 2 * r + s
    if ch == "L":
        w = H * 0.5
        return [f"M{x + s / 2:.2f},{top:.2f} V{bot:.2f} H{x + s / 2 + w:.2f}"], [], w + s
    if ch == "I":
        return [f"M{x + s / 2:.2f},{top:.2f} V{bot:.2f}"], [], s
    if ch == "P":
        rb = (H * 0.56 - s) / 2          # bowl radius (bowl spans the top ~56 %)
        bw = H * 0.22                    # straight part of the bowl
        sx = x + s / 2
        return [f"M{sx:.2f},{bot:.2f} V{top:.2f} H{sx + bw:.2f} "
                f"A{rb:.2f},{rb:.2f} 0 0 1 {sx + bw:.2f},{top + 2 * rb:.2f} H{sx:.2f}"], [], s + bw + rb
    if ch == "T":
        w = H * 0.62
        sx = x + s / 2
        return [f"M{sx:.2f},{top:.2f} H{sx + w:.2f} M{sx + w / 2:.2f},{top:.2f} V{bot:.2f}"], [], w + s
    if ch == "!":
        sx = x + s / 2
        return [f"M{sx:.2f},{top:.2f} V{H * 0.6:.2f}"], [f'<circle cx="{sx:.2f}" cy="{bot:.2f}" r="{s * 0.58:.2f}"/>'], s
    if ch == " ":
        return [], [], H * 0.42
    raise ValueError(ch)


def word(text: str, H: float, s: float, gap: float) -> tuple[list[tuple[str, list[str], list[str], float, float]], float]:
    """Lay out text; returns per-letter (char, paths, dots, x, width) and the total width."""
    x, out = 0.0, []
    for i, ch in enumerate(text):
        paths, dots, w = _letter(ch, x, H, s)
        out.append((ch, paths, dots, x, w))
        x += w + (gap if i < len(text) - 1 and ch != " " and text[i + 1] != " " else 0)
    return out, x


def draw(letters, colour: str, s: float, start: int = 0, end: int | None = None) -> str:
    """SVG for letters[start:end] in one colour (a colour or a url(#gradient))."""
    paths = " ".join(p for _, ps, _, _, _ in letters[start:end] for p in ps)
    dots = "".join(d for _, _, ds, _, _ in letters[start:end] for d in ds)
    return (f'<path d="{paths}" fill="none" stroke="{colour}" stroke-width="{s}" stroke-linecap="round" '
            f'stroke-linejoin="round"/>' + (f'<g fill="{colour}">{dots}</g>' if dots else ""))


# ---------------------------------------------------------------- icon

def icon_body(size: float = 128, radius: float = 30) -> str:
    """App icon: gradient tile, snipped 9:16 frame, play button, caption bars. Drawn in a 128 grid, scaled."""
    k = size / 128
    return f"""<g transform="scale({k})">
  <rect width="128" height="128" rx="{radius}" fill="url(#cg)"/>
  <path d="M47,18 H77 L93,34 V98 A12,12 0 0 1 81,110 H47 A12,12 0 0 1 35,98 V30 A12,12 0 0 1 47,18 Z"
        fill="none" stroke="{WHITE}" stroke-width="7" stroke-linejoin="round"/>
  <path d="M85,8 L101,8 L101,24 Z" fill="{WHITE}" opacity="0.85" stroke="{WHITE}" stroke-width="2" stroke-linejoin="round"/>
  <path d="M56,40 L77,52.5 L56,65 Z" fill="{WHITE}" stroke="{WHITE}" stroke-width="5" stroke-linejoin="round"/>
  <rect x="44" y="80" width="16" height="8" rx="4" fill="{WHITE}"/>
  <rect x="64" y="80" width="21" height="8" rx="4" fill="{YELLOW}"/>
  <rect x="49" y="93" width="30" height="6" rx="3" fill="{WHITE}" opacity="0.7"/>
</g>"""


def defs(*grads: tuple[str, float, float, float, float]) -> str:
    """Pink->orange linear gradients: (id, x1, y1, x2, y2) in user space."""
    out = []
    for gid, x1, y1, x2, y2 in grads:
        out.append(f'<linearGradient id="{gid}" gradientUnits="userSpaceOnUse" x1="{x1}" y1="{y1}" x2="{x2}" y2="{y2}">'
                   f'<stop offset="0" stop-color="{PINK}"/><stop offset="1" stop-color="{ORANGE}"/></linearGradient>')
    return "<defs>" + "".join(out) + "</defs>"


def svg(w: float, h: float, body: str, title: str) -> str:
    return (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {w:.0f} {h:.0f}" width="{w:.0f}" height="{h:.0f}" '
            f'role="img" aria-label="{title}"><title>{title}</title>{body}</svg>\n')


# ---------------------------------------------------------------- logo 1: professional lockup

def primary(dark: bool = False, mono: bool = False, panel: bool = True) -> str:
    """Logo 1: icon + CLIP IT! wordmark + tagline. mono = one colour (documents, stamps, watermarks)."""
    H, s, gap = 62, 13, 10
    letters, ww = word("CLIP IT!", H, s, gap)
    icon, pad, wx, wy = 132, 18, 18 + 132 + 30, 30
    W, Hh = wx + ww + 26, 18 + icon + 18
    ink = WHITE if dark else INK
    split = next(i for i, l in enumerate(letters) if l[0] == " ")
    it_x0, it_x1 = letters[split + 1][3], ww
    # "IT!" gradient runs across its own letters (coordinates are inside the wordmark group)
    body = defs(("cg", 0, 0, 128, 128), ("wg", it_x0, 0, it_x1, 0))
    tile = icon_body(icon, 31) if not mono else icon_body(icon, 31).replace("url(#cg)", INK).replace(YELLOW, WHITE)
    body += f'<g transform="translate({pad},{pad})">{tile}</g>'
    body += (f'<g transform="translate({wx},{wy})">{draw(letters, ink, s, 0, split)}'
             f'{draw(letters, ink if mono else "url(#wg)", s, split + 1)}</g>')
    body += (f'<text x="{wx + 2}" y="{wy + H + 38}" font-family="{FONT_STACK}" font-weight="700" font-size="15.5" '
             f'letter-spacing="4.2" fill="{INK if mono else SLATE_LIGHT if dark else SLATE}">{TAGLINE}</text>')
    if dark and panel:
        body = f'<rect width="{W:.0f}" height="{Hh:.0f}" rx="24" fill="{INK}"/>' + body
    return svg(W, Hh, body, "Clip It! - Hinglish Shorts studio")


def icon_only(size: int = 512) -> str:
    return svg(size, size, defs(("cg", 0, 0, 128, 128)) + icon_body(size, 30), "Clip It!")


def favicon() -> str:
    """Simplified icon for 16-48 px (browser tabs): only the snipped frame and the play button, bolder strokes."""
    body = defs(("cg", 0, 0, 128, 128)) + f"""
  <rect width="128" height="128" rx="30" fill="url(#cg)"/>
  <path d="M45,16 H79 L97,34 V100 A12,12 0 0 1 85,112 H45 A12,12 0 0 1 33,100 V28 A12,12 0 0 1 45,16 Z"
        fill="none" stroke="{WHITE}" stroke-width="11" stroke-linejoin="round"/>
  <path d="M54,46 L80,64 L54,82 Z" fill="{WHITE}" stroke="{WHITE}" stroke-width="7" stroke-linejoin="round"/>"""
    return svg(128, 128, body, "Clip It!")


# ---------------------------------------------------------------- logo 2: website badge with CLIP IT! inside

def hero_wordmark() -> str:
    """Huge CLIP IT! (white CLIP, gradient IT!) for dark hero sections. Transparent background."""
    H, s, gap = 200, 40, 30
    letters, ww = word("CLIP IT!", H, s, gap)
    split = next(i for i, l in enumerate(letters) if l[0] == " ")
    it_x0 = letters[split + 1][3]
    pad = s * 0.65
    body = defs(("wg", it_x0, 0, ww, H))
    body += f'<g transform="translate({pad:.2f},{pad:.2f})">{draw(letters, WHITE, s, 0, split)}{draw(letters, "url(#wg)", s, split + 1)}</g>'
    return svg(ww + 2 * pad, H + 2 * pad, body, "Clip It!")


def badge() -> str:
    """Gradient badge containing CLIP + a yellow caption-highlight box with IT! (how Clip It highlights a word)."""
    H, s, gap = 40, 9.5, 6.5
    clip, cw = word("CLIP", H, s, gap)
    it, iw = word("IT!", H, s, gap)
    padx, pady, hl_pad, between = 26, 20, 12, 16
    hb_w, hb_h = iw + 2 * hl_pad, H + 2 * 10
    W = padx + cw + between + hb_w + 16  # the yellow box sits 16 from the edge (its own padding balances the left)
    Hh = H + 2 * pady
    hb_x, hb_y = padx + cw + between, (Hh - hb_h) / 2
    body = defs(("bg", 0, 0, W, Hh))
    body += f'<rect width="{W:.0f}" height="{Hh:.0f}" rx="22" fill="url(#bg)"/>'
    body += f'<g transform="translate({padx},{pady})">{draw(clip, WHITE, s)}</g>'
    body += (f'<rect x="{hb_x:.2f}" y="{hb_y:.2f}" width="{hb_w:.2f}" height="{hb_h:.2f}" rx="11" fill="{YELLOW}" '
             f'transform="rotate(-3 {hb_x + hb_w / 2:.2f} {Hh / 2:.2f})"/>')
    body += f'<g transform="translate({hb_x + hl_pad:.2f},{pady})">{draw(it, INK, s)}</g>'
    return svg(W, Hh, body, "Clip It!")


def badge_square(size: int = 512) -> str:
    """Square version (profile pictures, social, app icon): CLIP on top, highlighted IT! below."""
    H, s, gap = 110, 25, 17
    clip, cw = word("CLIP", H, s, gap)
    it, iw = word("IT!", H, s, gap)
    hl_pad = 30
    hb_w, hb_h = iw + 2 * hl_pad, H + 2 * 26
    top = (size - (H + 34 + hb_h)) / 2
    hb_x, hb_y = (size - hb_w) / 2, top + H + 34
    body = defs(("bg", 0, 0, size, size))
    body += f'<rect width="{size}" height="{size}" rx="112" fill="url(#bg)"/>'
    body += f'<g transform="translate({(size - cw) / 2:.2f},{top:.2f})">{draw(clip, WHITE, s)}</g>'
    body += (f'<rect x="{hb_x:.2f}" y="{hb_y:.2f}" width="{hb_w:.2f}" height="{hb_h:.2f}" rx="28" fill="{YELLOW}" '
             f'transform="rotate(-3 {size / 2:.2f} {hb_y + hb_h / 2:.2f})"/>')
    body += f'<g transform="translate({hb_x + hl_pad:.2f},{hb_y + 26:.2f})">{draw(it, INK, s)}</g>'
    return svg(size, size, body, "Clip It!")


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    files = {
        "clipit-logo.svg": primary(False),            # logo 1: professional (light backgrounds)
        "clipit-logo-dark.svg": primary(True),        # logo 1 on dark
        "clipit-logo-ondark.svg": primary(True, panel=False),  # logo 1 for dark pages (transparent)
        "clipit-wordmark.svg": hero_wordmark(),       # giant CLIP IT! for the landing page hero
        "clipit-logo-mono.svg": primary(mono=True),   # logo 1 in one colour
        "clipit-icon.svg": icon_only(512),            # logo 1 icon: app icon, 64 px and up
        "clipit-favicon.svg": favicon(),              # simplified icon for browser tabs (16-48 px)
        "clipit-badge.svg": badge(),                  # logo 2: website header, CLIP IT! inside
        "clipit-badge-square.svg": badge_square(512), # logo 2 square: profile pictures / social
    }
    for name, text in files.items():
        (OUT / name).write_text(text, encoding="utf-8")
        print("wrote", OUT / name)
    render_pngs()


# PNG exports: (svg, png, scale). Rendered by headless Microsoft Edge with a transparent background.
PNGS = [
    ("clipit-logo.svg", "clipit-logo.png", 3),
    ("clipit-logo-dark.svg", "clipit-logo-dark.png", 3),
    ("clipit-badge.svg", "clipit-badge.png", 4),
    ("clipit-badge-square.svg", "clipit-badge-square.png", 2),
    ("clipit-icon.svg", "clipit-icon-512.png", 1),
    ("clipit-favicon.svg", "apple-touch-icon.png", 180 / 128),
]
EDGE = [Path(r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe"),
        Path(r"C:\Program Files\Microsoft\Edge\Application\msedge.exe")]


def render_pngs() -> None:
    import re
    import subprocess
    import tempfile
    edge = next((p for p in EDGE if p.exists()), None)
    if edge is None:
        print("Microsoft Edge not found: skipped PNG export (the SVGs are the masters)")
        return
    with tempfile.TemporaryDirectory(dir=os.environ.get("TMP_DIR") or None) as tmp:
        for src, dst, scale in PNGS:
            text = (OUT / src).read_text(encoding="utf-8")
            w, h = (float(v) for v in re.search(r'viewBox="0 0 ([\d.]+) ([\d.]+)"', text).groups())
            W, H = round(w * scale), round(h * scale)
            page = Path(tmp) / f"{src}.html"
            page.write_text(f'<html><body style="margin:0;background:transparent">'
                            f'<img src="{(OUT / src).as_uri()}" width="{W}" height="{H}" style="display:block"></body></html>',
                            encoding="utf-8")
            subprocess.run([str(edge), "--headless=new", "--disable-gpu", "--hide-scrollbars",
                            "--default-background-color=00000000", f"--user-data-dir={Path(tmp) / 'profile'}",
                            f"--window-size={W},{H}", f"--screenshot={OUT / dst}", page.as_uri()],
                           check=True, capture_output=True, timeout=60)
            print("wrote", OUT / dst, f"({W}x{H})")


if __name__ == "__main__":
    main()
