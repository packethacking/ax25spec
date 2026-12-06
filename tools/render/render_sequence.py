#!/usr/bin/env python3
"""Draw the v2.3 draft's sequence diagrams (Figures 2.4 and D.3) as SVG.

Each diagram is a small text file in doc/figure-src/*.seq, drawn to
doc/media/ax.25.2.3-draft/<same name>.svg in the plain black-on-white style
of the SDL figures. Python standard library only.

Usage, from the repo root:
  python3 tools/render/render_sequence.py            # every doc/figure-src/*.seq
  python3 tools/render/render_sequence.py a.seq ...  # just these

The format, one statement per line (a line starting with '#' is a comment):

  lifelines: Station A | DLSAP | DLSAP | Station B
  arrow 0 -> 1: DL-CONNECT / .Request     a solid arrow, label above it
  arrow 1 -> 2 dotted: SABM Frame         a dotted arrow
  note 0: DL-CONNECT / .Request           text in the gap right of lifeline 0
  row                                     ends a row (statements before it
                                          share one row)
  separator                               a dashed line across the diagram
  space                                   an empty row

Lifelines are numbered from 0, left to right. ' / ' splits a label into lines.
Notes are left-aligned in their gap; arrow labels are centred over the arrow.
Arrows slope down from sender to receiver, as in the ISO service conventions,
since time runs down the page.
A note's optional 'down N' (note 2 down 1: ...) moves it N lines lower.
"""
from __future__ import annotations

import re
import sys
from html import escape
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
SRC = REPO / "doc" / "figure-src"
OUT = REPO / "doc" / "media" / "ax.25.2.3-draft"

FONT = 13          # px
LINE = 17          # px per text line
CHAR = 0.58 * FONT  # estimated advance of an average Helvetica character
PAD = 14           # space between text and a lifeline
MIN_GAP = 120      # narrowest gap between lifelines
HEAD = 30          # height of the lifeline titles
ROW_GAP = 12       # space below each row
DROP = LINE        # an arrow ends this much lower than it starts: time runs down the page
MARGIN = 20


def text_width(s: str) -> float:
    return len(s) * CHAR


def parse(path: Path):
    lifelines: list[str] = []
    rows: list[dict] = []
    cur: list[dict] = []

    def end_row():
        nonlocal cur
        if cur:
            rows.append({"kind": "items", "items": cur})
            cur = []

    for n, raw in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        where = f"{path.name}:{n}"
        if line.startswith("lifelines:"):
            if lifelines:
                sys.exit(f"{where}: a second 'lifelines:' line")
            lifelines = [p.strip() for p in line.split(":", 1)[1].split("|")]
            if not all(lifelines):
                sys.exit(f"{where}: a lifeline has no name")
            continue
        if line in ("row", "separator", "space"):
            end_row()
            if line != "row":
                rows.append({"kind": line})
            continue
        m = re.fullmatch(r"arrow\s+(\d+)\s*->\s*(\d+)(\s+dotted)?\s*:\s*(.+)", line)
        if m:
            if m[1] == m[2]:
                sys.exit(f"{where}: an arrow needs two different lifelines")
            cur.append({"kind": "arrow", "from": int(m[1]), "to": int(m[2]),
                        "dotted": bool(m[3]), "label": m[4].split(" / ")})
            continue
        m = re.fullmatch(r"note\s+(\d+)(?:\s+down\s+(\d+))?\s*:\s*(.+)", line)
        if m:
            cur.append({"kind": "note", "gap": int(m[1]), "down": int(m[2] or 0),
                        "label": m[3].split(" / ")})
            continue
        sys.exit(f"{where}: cannot read: {raw.strip()}")
    end_row()
    if len(lifelines) < 2:
        sys.exit(f"{path.name}: needs a 'lifelines:' line with at least two names")
    for r in rows:
        for it in r.get("items", []):
            ids = [it["from"], it["to"]] if it["kind"] == "arrow" else [it["gap"], it["gap"] + 1]
            if max(ids) >= len(lifelines):
                sys.exit(f"{path.name}: lifeline {max(ids)} does not exist")
    return lifelines, rows


def render(path: Path) -> str:
    lifelines, rows = parse(path)
    gaps = len(lifelines) - 1

    # Width of each gap: the widest text that has to fit in it.
    need = [MIN_GAP] * gaps
    for r in rows:
        for it in r.get("items", []):
            w = max(text_width(s) for s in it["label"]) + 2 * PAD
            if it["kind"] == "note":
                need[it["gap"]] = max(need[it["gap"]], w)
            else:
                lo, hi = sorted((it["from"], it["to"]))
                share = w / (hi - lo)
                for g in range(lo, hi):
                    need[g] = max(need[g], share)
    title_w = [text_width(t) for t in lifelines]
    left = MARGIN + title_w[0] / 2
    xs = [left]
    for g in range(gaps):
        xs.append(xs[-1] + max(need[g], (title_w[g] + title_w[g + 1]) / 2 + PAD))
    width = xs[-1] + title_w[-1] / 2 + MARGIN

    out: list[str] = []
    y = MARGIN + HEAD
    for r in rows:
        if r["kind"] == "space":
            y += LINE + ROW_GAP
            continue
        if r["kind"] == "separator":
            y += ROW_GAP / 2
            out.append(f'<line x1="{MARGIN / 2:.1f}" y1="{y:.1f}" x2="{width - MARGIN / 2:.1f}" y2="{y:.1f}" '
                       f'stroke="#000000" stroke-width="1" stroke-dasharray="6 5"/>')
            y += ROW_GAP
            continue
        lines = 1
        for it in r["items"]:
            lines = max(lines, len(it["label"]) + (it.get("down", 0) if it["kind"] == "note" else 0))
        arrow_y = None
        for it in r["items"]:
            if it["kind"] == "arrow":
                a, b = xs[it["from"]], xs[it["to"]]
                n = len(it["label"])
                ay = y + n * LINE + 4
                arrow_y = ay if arrow_y is None else max(arrow_y, ay)
                lines = max(lines, n + 2)
                for i, s in enumerate(it["label"]):
                    out.append(f'<text x="{(a + b) / 2:.1f}" y="{y + (i + 1) * LINE - 4:.1f}" '
                               f'text-anchor="middle">{escape(s)}</text>')
                dash = ' stroke-dasharray="2 4"' if it["dotted"] else ""
                end = b - 2 if b > a else b + 2
                out.append(f'<path d="M {a:.1f} {ay:.1f} L {end:.1f} {ay + DROP:.1f}" fill="none" stroke="#000000" '
                           f'stroke-width="1.2"{dash} marker-end="url(#arrow)"/>')
        for it in r["items"]:
            if it["kind"] == "note":
                x = xs[it["gap"]] + PAD
                for i, s in enumerate(it["label"]):
                    ty = y + (it["down"] + i + 1) * LINE - 4
                    out.append(f'<text x="{x:.1f}" y="{ty:.1f}">{escape(s)}</text>')
        y += lines * LINE + ROW_GAP
    bottom = y
    height = bottom + MARGIN

    head = [f'<text x="{x:.1f}" y="{MARGIN + FONT:.1f}" text-anchor="middle" font-weight="bold">{escape(t)}</text>'
            for x, t in zip(xs, lifelines)]
    life = [f'<line x1="{x:.1f}" y1="{MARGIN + HEAD - 6:.1f}" x2="{x:.1f}" y2="{bottom:.1f}" '
            f'stroke="#000000" stroke-width="1"/>' for x in xs]
    svg = [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{width:.0f}" height="{height:.0f}" '
        f'viewBox="0 0 {width:.1f} {height:.1f}" font-family="Helvetica, Arial, sans-serif" font-size="{FONT}">',
        f'<!-- Generated from doc/figure-src/{path.name} by tools/render/render_sequence.py; edit the source, not this file. -->',
        '<defs><marker id="arrow" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="8" markerHeight="8" '
        'orient="auto-start-reverse"><path d="M 0 1 L 9 5 L 0 9 z" fill="#000000"/></marker></defs>',
        f'<rect x="0" y="0" width="{width:.1f}" height="{height:.1f}" fill="#FFFFFF"/>',
        *head, *life, *out, "</svg>", "",
    ]
    return "\n".join(svg)


def main(argv: list[str]) -> None:
    files = [Path(a) for a in argv] or sorted(SRC.glob("*.seq"))
    if not files:
        sys.exit(f"no .seq files in {SRC}")
    for f in files:
        if not f.is_file():
            sys.exit(f"{f}: no such file")
        dst = OUT / (f.stem + ".svg")
        dst.write_text(render(f), encoding="utf-8", newline="\n")
        print(dst.relative_to(REPO))


if __name__ == "__main__":
    main(sys.argv[1:])
