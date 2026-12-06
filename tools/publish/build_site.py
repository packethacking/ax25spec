#!/usr/bin/env python3
"""Build the browsable draft and its PDF.

Converts doc/ax.25.2.3-draft.md to one HTML page (pandoc, GitHub-flavoured
markdown) with its images, then optionally prints that page to PDF with
headless Chrome. The same page serves both: screen styles for the site,
print styles for the PDF. Each generated SDL figure page (figc*.svg) gets an
A4 landscape page of its own in print, at the size it was drawn for.

Usage (from the repo root):
  python3 tools/publish/build_site.py                 # build/site/index.html
  python3 tools/publish/build_site.py --pdf           # also the PDF
  python3 tools/publish/build_site.py --pdf --chrome /path/to/chrome

Needs pandoc on PATH and, for --pdf, Chrome or Chromium.
"""

from __future__ import annotations

import argparse
import html
import re
import shutil
import subprocess
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
DOC = REPO / "doc" / "ax.25.2.3-draft.md"
MEDIA = "media/ax.25.2.3-draft"
PDF_NAME = "ax.25.2.3-draft.pdf"
BLOB = "https://github.com/packethacking/ax25spec/blob/main/doc/"

CSS = """
:root { --fg: #1a1c1e; --muted: #5c636b; --line: #d6dadf; --accent: #2f5d8a; --bg: #ffffff; --head: #f4f6f8; }
* { box-sizing: border-box; }
html { background: var(--bg); color: var(--fg); }
body { margin: 0; font: 16px/1.55 "Liberation Serif", "Times New Roman", Georgia, serif; }
h1, h2, h3, h4, .bar { font-family: "Liberation Sans", Helvetica, Arial, sans-serif; line-height: 1.25; }
.bar { position: sticky; top: 0; z-index: 2; display: flex; flex-wrap: wrap; gap: 6px 18px; align-items: baseline;
  padding: 10px max(16px, env(safe-area-inset-left)); background: var(--head); border-bottom: 1px solid var(--line); font-size: 14px; }
.bar strong { font-size: 15px; }
.bar a { color: var(--accent); text-decoration: none; }
.bar .draft { color: var(--muted); }
main { max-width: 52rem; margin: 0 auto; padding: 24px max(16px, env(safe-area-inset-left)) 64px; }
main img { max-width: 100%; height: auto; }
a { color: var(--accent); }
table { border-collapse: collapse; font-size: 14px; margin: 1em 0; }
th, td { border: 1px solid var(--line); padding: 4px 8px; vertical-align: top; text-align: left; }
.scroll { overflow-x: auto; }
code { font-size: 0.9em; }
figure.sdl { margin: 1.5em 0; width: min(96vw, 1400px); position: relative; left: 50%; transform: translateX(-50%); }
figure.sdl img { display: block; width: 100%; background: #fff; border: 1px solid var(--line); }
figure.sdl figcaption, figure.plain figcaption { font-family: "Liberation Sans", Helvetica, Arial, sans-serif;
  font-weight: bold; font-size: 14px; margin-top: 6px; }
figure.plain { margin: 1.5em 0; }

@page { size: A4 portrait; margin: 18mm 16mm; }
@page landscape { size: A4 landscape; margin: 0; }
@media print {
  body { font-size: 10pt; }
  .bar { display: none; }
  main { max-width: none; padding: 0; }
  h1 { break-before: page; font-size: 16pt; }
  h1:first-of-type { break-before: auto; }
  h2, h3, h4 { break-after: avoid; }
  table { font-size: 7.5pt; }
  .scroll { overflow: visible; }
  a { color: inherit; text-decoration: none; }
  figure.plain { break-inside: avoid; }
  /* An SDL page is drawn at A4 landscape width with its own 10 mm margins:
     print it on a landscape page of its own at exactly that size, caption
     in its bottom margin. */
  figure.sdl { page: landscape; break-before: page; break-after: page; margin: 0;
    width: 297mm; left: auto; transform: none; }
  figure.sdl img { width: 297mm; border: 0; }
  figure.sdl figcaption { margin: -9mm 0 0 10mm; height: 9mm; font-size: 9pt; }
}
"""


def pandoc(md: Path) -> str:
    try:
        out = subprocess.run(
            ["pandoc", "-f", "gfm", "-t", "html5", "--wrap=none", str(md)],
            check=True, capture_output=True, text=True,
        )
    except FileNotFoundError:
        sys.exit("pandoc not found; install it and retry")
    except subprocess.CalledProcessError as e:
        sys.exit(f"pandoc failed: {e.stderr.strip().splitlines()[-1] if e.stderr else e}")
    return out.stdout


IMG = r'<img\s+src="(?P<src>[^"]+)"(?P<rest>[^>]*?)\s*/?>'
FIGURE = re.compile(
    rf'<p>{IMG}</p>\s*<p><strong>(?P<cap>Figure [^<]*?)</strong></p>', re.S)


def figure_id(caption: str) -> str:
    m = re.match(r"Figure ([A-Z]?\d[\w.]*)", caption)
    return "figure-" + re.sub(r"[^0-9a-z]+", "-", m.group(1).lower()).strip("-") if m else ""


def image_size(src: str) -> tuple[int, int] | None:
    """Pixel size for an <img>, so the page does not jump as images load:
    an SVG's viewBox, or a PNG's header."""
    f = (DOC.parent / src).resolve()
    try:
        if f.suffix == ".svg":
            m = re.search(r'viewBox="[-\d.]+ [-\d.]+ ([\d.]+) ([\d.]+)"', f.read_text(encoding="utf-8")[:2000])
            return (round(float(m.group(1))), round(float(m.group(2)))) if m else None
        if f.suffix == ".png":
            head = f.read_bytes()[:24]
            return int.from_bytes(head[16:20], "big"), int.from_bytes(head[20:24], "big")
    except (OSError, ValueError):
        return None
    return None


def shape(body: str) -> str:
    """Wrap figures, make wide tables scroll, point .md links at GitHub."""
    def fig(m):
        src, cap = m.group("src"), m.group("cap").strip()
        sdl = re.search(r"/figc\d+[a-z]?\.[0-9a-z.]+\.svg$", src) is not None
        cls = "sdl" if sdl else "plain"
        fid = figure_id(cap)
        size = image_size(src)
        dims = f' width="{size[0]}" height="{size[1]}"' if size else ""
        img = f'<img src="{src}"{m.group("rest")}{dims} loading="lazy" />'
        if sdl:
            img = f'<a href="{src}" title="Open the figure on its own">{img}</a>'
        return (f'<figure class="{cls}"{f" id={chr(34)}{fid}{chr(34)}" if fid else ""}>'
                f'{img}<figcaption>{cap}</figcaption></figure>')

    body = FIGURE.sub(fig, body)
    body = re.sub(r"<table>", '<div class="scroll"><table>', body)
    body = re.sub(r"</table>", "</table></div>", body)
    body = re.sub(r'href="([^":#]+\.md)(#[^"]*)?"',
                  lambda m: f'href="{BLOB}{m.group(1)}{m.group(2) or ""}"', body)
    return body


def page(body: str, title: str) -> str:
    return f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover">
<title>{html.escape(title)}</title>
<style>{CSS}</style>
</head>
<body>
<div class="bar"><strong>{html.escape(title)}</strong><span class="draft">Working draft</span>
<a href="{PDF_NAME}">PDF</a>
<a href="https://github.com/packethacking/ax25spec">Source on GitHub</a></div>
<main>
{body}
</main>
</body>
</html>
"""


def find_chrome(given: str | None) -> str:
    for c in ([given] if given else []) + ["google-chrome", "google-chrome-stable", "chromium", "chromium-browser"]:
        if c and shutil.which(c):
            return shutil.which(c)
    sys.exit("Chrome or Chromium not found; pass --chrome")


def print_pdf(chrome: str, index: Path, pdf: Path) -> None:
    try:
        subprocess.run(
            [chrome, "--headless", "--no-sandbox", "--disable-gpu", "--no-pdf-header-footer",
             "--allow-file-access-from-files", "--virtual-time-budget=20000",
             f"--print-to-pdf={pdf}", index.as_uri()],
            check=True, capture_output=True, text=True, timeout=600,
        )
    except subprocess.CalledProcessError as e:
        sys.exit(f"Chrome failed to print: {(e.stderr or '').strip().splitlines()[-1:] or e}")
    if not pdf.exists() or pdf.stat().st_size == 0:
        sys.exit("Chrome produced no PDF")


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--out", type=Path, default=REPO / "build" / "site")
    ap.add_argument("--pdf", action="store_true", help="also print the page to PDF")
    ap.add_argument("--chrome", help="Chrome or Chromium binary")
    args = ap.parse_args()

    out = args.out.resolve()
    out.mkdir(parents=True, exist_ok=True)
    body = shape(pandoc(DOC))
    title = "AX.25 Link Access Protocol v2.3 (draft)"
    index = out / "index.html"
    index.write_text(page(body, title), encoding="utf-8")

    # The images the page uses, at the same relative paths.
    for src in sorted(set(re.findall(r'<img\s+src="([^":]+)"', body))):
        s = (DOC.parent / src).resolve()
        if not s.is_file():
            sys.exit(f"{src}: image not found")
        d = out / src
        d.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(s, d)

    print(f"{index.relative_to(out.parent)}")
    if args.pdf:
        pdf = out / PDF_NAME
        print_pdf(find_chrome(args.chrome), index, pdf)
        print(f"{pdf.relative_to(out.parent)} ({pdf.stat().st_size // 1024} KB)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
