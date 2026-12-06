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
import os
import re
import shutil
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
DOC = REPO / "doc" / "ax.25.2.3-draft.md"
MEDIA = "media/ax.25.2.3-draft"
PDF_NAME = "ax.25.2.3-draft.pdf"
BLOB = "https://github.com/packethacking/ax25spec/blob/main/doc/"
COMMIT = "https://github.com/packethacking/ax25spec/commit/"

CSS = """
/* Tokens: light, then dark (prefers-color-scheme). Figures stay on white. */
:root { --fg: #1b2129; --muted: #5a6573; --line: #dfe3e8; --rule: #c9d0d8; --accent: #1c5d99;
  --bg: #fcfcfd; --head: #f2f4f7; --code: #f4f6f9; --paper: #ffffff;
  --sans: "IBM Plex Sans", "Liberation Sans", "Helvetica Neue", Arial, sans-serif;
  --mono: "IBM Plex Mono", "Liberation Mono", Menlo, Consolas, monospace; color-scheme: light; }
@media (prefers-color-scheme: dark) {
  :root { --fg: #dde3ea; --muted: #97a2b0; --line: #2a323c; --rule: #3a4450; --accent: #7fb3e6;
    --bg: #11161c; --head: #171d24; --code: #1a2129; color-scheme: dark; }
}
* { box-sizing: border-box; }
html { background: var(--bg); color: var(--fg); }
body { margin: 0; font: 400 16.5px/1.62 var(--sans); font-feature-settings: "kern", "liga"; -webkit-text-size-adjust: 100%; }
h1, h2, h3, h4 { font-weight: 600; line-height: 1.22; letter-spacing: -0.012em; text-wrap: balance; }
main h1 { font-size: 1.85rem; margin: 3.2rem 0 1rem; padding-top: 1.2rem; border-top: 1px solid var(--rule); }
main h1:first-of-type { border-top: 0; padding-top: 0; margin-top: 1.5rem; font-size: 2.2rem; }
main h2 { font-size: 1.32rem; margin: 2.4rem 0 0.7rem; }
main h3 { font-size: 1.08rem; margin: 1.8rem 0 0.5rem; }
main h4 { font-size: 1rem; margin: 1.4rem 0 0.4rem; color: var(--muted); }
p, li { max-width: 68ch; }
li + li { margin-top: 0.2em; }
.bar { position: sticky; top: 0; z-index: 2; display: flex; flex-wrap: wrap; gap: 4px 18px; align-items: baseline;
  padding: 10px max(16px, env(safe-area-inset-left)); background: color-mix(in srgb, var(--bg) 88%, transparent);
  backdrop-filter: saturate(1.4) blur(8px); -webkit-backdrop-filter: saturate(1.4) blur(8px);
  border-bottom: 1px solid var(--line); font: 500 14px/1.4 var(--sans); }
.bar strong { font-weight: 600; font-size: 14.5px; margin-right: auto; }
.bar a { color: var(--accent); text-decoration: none; }
.bar a:hover { text-decoration: underline; }
.bar .draft { color: var(--muted); font-weight: 400; }
.stamp { margin: 0; font: 400 13px/1.4 var(--sans); color: var(--muted); }
.stamp a { color: inherit; }
main { max-width: 50rem; margin: 0 auto; padding: 28px max(18px, env(safe-area-inset-left)) 80px; }
main img { max-width: 100%; height: auto; }
a { color: var(--accent); text-decoration-thickness: 1px; text-underline-offset: 2px; }
table { border-collapse: collapse; font-size: 14px; line-height: 1.45; margin: 1.2em 0; font-variant-numeric: tabular-nums; }
th, td { border-bottom: 1px solid var(--line); padding: 7px 12px 7px 0; vertical-align: top; text-align: left; }
th { font-weight: 600; border-bottom: 1.5px solid var(--rule); white-space: nowrap; }
tr:last-child td { border-bottom: 0; }
th[colspan], th[align="center"], td[align="center"] { text-align: center; padding-left: 6px; padding-right: 6px; }
.scroll { overflow-x: auto; }
code { font-family: var(--mono); font-size: 0.88em; background: var(--code); padding: 0.08em 0.3em; border-radius: 3px; }
/* Text-drawn figures scroll inside their own box rather than widening the page. */
main pre { overflow-x: auto; max-width: 100%; padding: 12px 14px; background: var(--code); border: 1px solid var(--line);
  border-radius: 4px; font: 13px/1.35 var(--mono); }
main pre code { background: none; padding: 0; font-size: inherit; }
figure.sdl { margin: 1.5em 0; width: min(96vw, 1400px); position: relative; left: 50%; transform: translateX(-50%); }
figure.sdl img { display: block; width: 100%; background: var(--paper); border: 1px solid var(--line); border-radius: 4px; }
figure.plain img { background: var(--paper); border-radius: 4px; }
figure.sdl figcaption, figure.plain figcaption { font: 600 13.5px/1.4 var(--sans); color: var(--muted); margin-top: 8px; }
figure.plain { margin: 1.5em 0; }

section.sdl-set { margin: 1.5em 0; width: min(96vw, 1400px); position: relative; left: 50%; transform: translateX(-50%); }
section.sdl-set figure.sdl { width: 100%; left: auto; transform: none; }
.sdl-bar { display: flex; flex-wrap: wrap; gap: 6px 14px; align-items: center; margin-bottom: 8px; font: 500 13px var(--sans); }
.sdl-bar button, .sdl-bar select { font: inherit; padding: 4px 10px; border: 1px solid var(--rule); background: var(--bg);
  color: var(--fg); border-radius: 4px; cursor: pointer; }
.sdl-bar button:hover, .sdl-bar select:hover { border-color: var(--accent); }
.sdl-bar button[aria-pressed="true"] { background: var(--accent); border-color: var(--accent); color: #fff; }
.sdl-mode, .sdl-zoom { display: inline-flex; gap: 4px; }
.sdl-hint { color: var(--muted); }
.sdl-whole { height: min(72vh, 820px); min-height: 320px; border: 1px solid var(--line); border-radius: 4px; background: var(--paper);
  overflow: hidden; touch-action: none; cursor: grab; }
.sdl-whole.dragging { cursor: grabbing; }
.sdl-whole:focus-visible { outline: 2px solid var(--accent); }
.sdl-whole svg { display: block; width: 100%; height: 100%; }
.sdl-whole a:hover rect, .sdl-whole a:hover path, .sdl-whole a:hover polygon { stroke: var(--accent); }
.sdl-cap { font: 600 13.5px/1.4 var(--sans); color: var(--muted); margin: 8px 0 0; }
section.sdl-set[data-mode="whole"] .sdl-pages, section.sdl-set[data-mode="pages"] .sdl-whole,
section.sdl-set[data-mode="pages"] .sdl-cap, section.sdl-set[data-mode="pages"] .sdl-zoom,
section.sdl-set[data-mode="pages"] .sdl-hint { display: none; }

@page { size: A4 portrait; margin: 18mm 16mm; }
@page landscape { size: A4 landscape; margin: 0; }
@media print {
  :root { --fg: #111; --muted: #444; --line: #ccc; --rule: #999; --bg: #fff; --code: #fff; color-scheme: light; }
  body { font-size: 9.5pt; line-height: 1.45; }
  main h1 { border-top: 0; padding-top: 0; margin-top: 0; }
  code { background: none; padding: 0; }
  .bar { display: none; }
  main { max-width: none; padding: 0; }
  h1 { break-before: page; font-size: 16pt; }
  h1:first-of-type { break-before: auto; }
  .stamp { font-size: 8pt; }
  h2, h3, h4 { break-after: avoid; }
  table { font-size: 7.5pt; }
  tr { break-inside: avoid; }  /* a state-table row stays on one page */
  main pre { overflow: visible; font-size: 7pt; background: none; border: 0; padding: 0; }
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
  /* Print always uses the printed pages. */
  section.sdl-set { width: auto; left: auto; transform: none; margin: 0; }
  .sdl-bar, .sdl-whole, .sdl-cap { display: none !important; }
  section.sdl-set .sdl-pages { display: block !important; }
}
"""


JS = r"""
(function () {
  "use strict";
  var KEY = "sdl-mode";
  function savedMode() { try { return localStorage.getItem(KEY) || "whole"; } catch (e) { return "whole"; } }
  function saveMode(m) { try { localStorage.setItem(KEY, m); } catch (e) {} }

  function Viewer(sec) {
    this.sec = sec; this.box = sec.querySelector(".sdl-whole"); this.svg = null;
    this.full = null; this.vb = null; this.anchors = {}; this.loading = null;
  }
  Viewer.prototype.load = function () {
    var v = this;
    if (this.loading) return this.loading;
    this.loading = fetch(this.sec.dataset.src).then(function (r) {
      if (!r.ok) throw new Error(r.status); return r.text();
    }).then(function (text) {
      v.box.innerHTML = text;
      v.svg = v.box.querySelector("svg");
      v.svg.removeAttribute("width"); v.svg.removeAttribute("height");
      v.svg.setAttribute("preserveAspectRatio", "xMidYMid meet");
      var b = v.svg.viewBox.baseVal; v.full = [b.x, b.y, b.width, b.height]; v.set(v.full.slice());
      v.wire();
      return fetch(v.sec.dataset.index).then(function (r) { return r.ok ? r.json() : null; }).catch(function () { return null; });
    }).then(function (idx) {
      var sel = v.sec.querySelector("select");
      (idx && idx.anchors || []).forEach(function (a) {
        v.anchors[a.id] = a;
        var o = document.createElement("option"); o.value = a.id; o.textContent = a.label; sel.appendChild(o);
      });
    }).catch(function () {
      // No whole-state figure: fall back to the printed pages.
      v.sec.querySelector(".sdl-mode").style.display = "none";
      setMode(v.sec, "pages", false);
    });
    return this.loading;
  };
  Viewer.prototype.set = function (vb) {
    // Zoom limits relative to the fitted view, so tall figures can fit too.
    var f = this.full, bw = this.box.clientWidth || 1, bh = this.box.clientHeight || 1;
    var fitW = Math.max(f[2], f[3] * bw / bh), minW = fitW / 40, maxW = fitW * 1.5;
    var r = vb[3] / vb[2], w = Math.min(Math.max(vb[2], minW), maxW), h = w * r;
    var cx = vb[0] + vb[2] / 2, cy = vb[1] + vb[3] / 2;
    this.vb = [cx - w / 2, cy - h / 2, w, h];
    this.svg.setAttribute("viewBox", this.vb.join(" "));
  };
  Viewer.prototype.fitBox = function (x, y, w, h) {
    var bw = this.box.clientWidth || 1, bh = this.box.clientHeight || 1, a = bh / bw;
    if (h / w > a) { var nw = h / a; x -= (nw - w) / 2; w = nw; } else { var nh = w * a; y -= (nh - h) / 2; h = nh; }
    this.set([x, y, w, h]);
  };
  Viewer.prototype.fit = function () { var f = this.full; this.fitBox(f[0], f[1], f[2], f[3]); };
  // Open at a readable scale at the start of the figure (the state symbol
  // and the first columns), or fit it whole when that is readable already.
  Viewer.prototype.home = function () {
    var f = this.full, bw = this.box.clientWidth || 1, bh = this.box.clientHeight || 1;
    var readable = 1.3; // layout units per pixel: 12-unit text at about 9 px
    if (Math.max(f[2] / bw, f[3] / bh) <= readable) { this.fit(); return; }
    this.set([f[0], f[1], bw * readable, bh * readable]);
  };
  // Keep the centre and scale when the viewer changes size.
  Viewer.prototype.resized = function () {
    var vb = this.vb, bw = this.box.clientWidth || 1, bh = this.box.clientHeight || 1;
    var s = this.scale(), w = bw * s, h = bh * s;
    this.set([vb[0] + vb[2] / 2 - w / 2, vb[1] + vb[3] / 2 - h / 2, w, h]);
  };
  Viewer.prototype.scale = function () {
    return Math.max(this.vb[2] / (this.box.clientWidth || 1), this.vb[3] / (this.box.clientHeight || 1));
  };
  Viewer.prototype.zoom = function (k, cx, cy) {
    var vb = this.vb, s = this.scale(), r = this.box.getBoundingClientRect();
    // Zoom about a point given in client coordinates (default: the centre).
    var px = cx === undefined ? vb[0] + vb[2] / 2 : vb[0] + vb[2] / 2 + (cx - r.left - r.width / 2) * s;
    var py = cy === undefined ? vb[1] + vb[3] / 2 : vb[1] + vb[3] / 2 + (cy - r.top - r.height / 2) * s;
    var w = vb[2] / k, h = vb[3] / k;
    this.set([px - (px - vb[0]) / k, py - (py - vb[1]) / k, w, h]);
  };
  Viewer.prototype.goto = function (id) {
    var a = this.anchors[id]; if (!a) { this.home(); return; }
    // The event's head at the readable scale, centred near the top.
    var bw = this.box.clientWidth || 1, bh = this.box.clientHeight || 1, s = 1.3;
    this.set([a.x + a.w / 2 - bw * s / 2, a.y - 140, bw * s, bh * s]);
  };
  Viewer.prototype.wire = function () {
    var v = this, box = this.box, pts = {}, moved = 0, last = null;
    function dist() { var k = Object.keys(pts); if (k.length < 2) return 0;
      var a = pts[k[0]], b = pts[k[1]]; return Math.hypot(a.x - b.x, a.y - b.y); }
    function mid() { var k = Object.keys(pts), x = 0, y = 0; k.forEach(function (i) { x += pts[i].x; y += pts[i].y; });
      return { x: x / k.length, y: y / k.length }; }
    box.addEventListener("pointerdown", function (e) {
      pts[e.pointerId] = { x: e.clientX, y: e.clientY }; moved = 0; last = { m: mid(), d: dist() };
    });
    box.addEventListener("pointermove", function (e) {
      if (!pts[e.pointerId]) return;
      pts[e.pointerId] = { x: e.clientX, y: e.clientY };
      var m = mid(), d = dist(), s = v.scale(), vb = v.vb;
      moved += Math.abs(m.x - last.m.x) + Math.abs(m.y - last.m.y);
      // Capture only once this is a drag: capturing at pointerdown would
      // send the click to the viewer instead of a link under the pointer.
      if (moved > 4 && !box.hasPointerCapture(e.pointerId)) {
        box.setPointerCapture(e.pointerId); box.classList.add("dragging");
      }
      v.set([vb[0] - (m.x - last.m.x) * s, vb[1] - (m.y - last.m.y) * s, vb[2], vb[3]]);
      if (d && last.d) v.zoom(d / last.d, m.x, m.y);
      last = { m: m, d: d };
    });
    function up(e) { delete pts[e.pointerId]; last = { m: mid(), d: dist() };
      if (!Object.keys(pts).length) box.classList.remove("dragging"); }
    box.addEventListener("pointerup", up); box.addEventListener("pointercancel", up);
    // A drag that ends on a link is a drag, not a click.
    box.addEventListener("click", function (e) { if (moved > 6) { e.preventDefault(); e.stopPropagation(); } }, true);
    // Links inside the figure: go there even when the address already matches.
    box.addEventListener("click", function (e) {
      var a = e.target.closest && e.target.closest("a"), h = a && a.getAttribute("href");
      if (!h || h.charAt(0) !== "#") return;
      e.preventDefault();
      if (location.hash === h) route(); else location.hash = h;
    });
    box.addEventListener("wheel", function (e) {
      if (!e.ctrlKey && !e.metaKey) return;
      e.preventDefault(); v.zoom(Math.exp(-e.deltaY * 0.0025), e.clientX, e.clientY);
    }, { passive: false });
    box.addEventListener("dblclick", function (e) { v.zoom(2, e.clientX, e.clientY); });
    // iOS browsers ignore touch-action for pinches and zoom the whole page:
    // keep touch moves and pinch gestures that start in the figure for the
    // figure. Taps are untouched, so links still work.
    box.addEventListener("touchmove", function (e) { e.preventDefault(); }, { passive: false });
    ["gesturestart", "gesturechange", "gestureend"].forEach(function (t) {
      box.addEventListener(t, function (e) { e.preventDefault(); }, { passive: false });
    });
    box.addEventListener("keydown", function (e) {
      var s = v.scale() * 60, vb = v.vb;
      if (e.key === "+" || e.key === "=") v.zoom(1.4);
      else if (e.key === "-") v.zoom(1 / 1.4);
      else if (e.key === "0") v.fit();
      else if (e.key === "ArrowLeft") v.set([vb[0] - s, vb[1], vb[2], vb[3]]);
      else if (e.key === "ArrowRight") v.set([vb[0] + s, vb[1], vb[2], vb[3]]);
      else if (e.key === "ArrowUp") v.set([vb[0], vb[1] - s, vb[2], vb[3]]);
      else if (e.key === "ArrowDown") v.set([vb[0], vb[1] + s, vb[2], vb[3]]);
      else return;
      e.preventDefault();
    });
    v.home();
  };

  var viewers = {};
  function viewer(sec) { return viewers[sec.id] || (viewers[sec.id] = new Viewer(sec)); }
  function setMode(sec, mode, remember) {
    sec.dataset.mode = mode;
    sec.querySelectorAll(".sdl-mode button").forEach(function (b) {
      b.setAttribute("aria-pressed", String(b.dataset.mode === mode)); });
    if (remember) saveMode(mode);
    if (mode !== "whole") return;
    // Load a figure only once it is near the screen.
    if (io && !viewer(sec).loading) io.observe(sec.querySelector(".sdl-whole"));
    else viewer(sec).load();
  }
  var io = "IntersectionObserver" in window ? new IntersectionObserver(function (es) {
    es.forEach(function (en) {
      if (!en.isIntersecting) return;
      io.unobserve(en.target);
      viewer(en.target.parentNode).load();
    });
  }, { rootMargin: "600px 0px" }) : null;

  var sets = document.querySelectorAll("section.sdl-set");
  var mode = savedMode();
  sets.forEach(function (sec) {
    sec.dataset.mode = mode;
    setMode(sec, mode, false);
    sec.querySelectorAll(".sdl-mode button").forEach(function (b) {
      b.addEventListener("click", function () {
        sets.forEach(function (s) { setMode(s, b.dataset.mode, true); }); });
    });
    sec.querySelector(".sdl-zoom").addEventListener("click", function (e) {
      var z = e.target.dataset && e.target.dataset.zoom, v = viewer(sec); if (!z || !v.svg) return;
      if (z === "in") v.zoom(1.5); else if (z === "out") v.zoom(1 / 1.5); else v.fit();
    });
    sec.querySelector("select").addEventListener("change", function (e) {
      if (e.target.value) viewer(sec).goto(e.target.value); else viewer(sec).home();
    });
  });
  if ("ResizeObserver" in window) {
    var ro = new ResizeObserver(function (es) { es.forEach(function (en) {
      var v = viewers[en.target.parentNode.id]; if (v && v.svg && v.vb) v.resized(); }); });
    sets.forEach(function (sec) { ro.observe(sec.querySelector(".sdl-whole")); });
  }

  // #sdl-<fig>[-ev-<event>|-sub-<name>]: links inside the figures and from elsewhere.
  function route() {
    var m = /^#sdl-(figc[^-]+)(?:-((?:ev|sub)-.+))?$/.exec(decodeURIComponent(location.hash));
    if (!m) return;
    var sec = document.getElementById("sdl-" + m[1]); if (!sec) return;
    setMode(sec, "whole", false);
    viewer(sec).load().then(function () {
      var v = viewer(sec); if (!v.svg) return;
      sec.scrollIntoView({ block: "start" });
      if (m[2]) v.goto(m[1] + "-" + m[2]); else v.home();
    });
  }
  window.addEventListener("hashchange", route);
  route();
})();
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
    m = re.match(r"Figure ([A-Z]?\.?\d[\w.]*)", caption)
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


WHOLE = "media/ax.25.2.3-draft/whole"
SDL_PAGE = re.compile(r'<figure class="sdl"[^>]*>.*?</figure>', re.S)
PAGE_SRC = re.compile(r'src="[^"]*/(figc\d+[a-z]?\.(?:\d+|s))[a-z]*\.svg"')


def whole_exists(fig: str) -> bool:
    return (DOC.parent / WHOLE / f"{fig}.svg").is_file()


def group_sdl(body: str) -> str:
    """Wrap each SDL figure's printed pages in a section with a whole-state
    viewer (pan and zoom), shown by default on screen. Print, and figures
    without a whole-state file, keep the printed pages."""
    out, pos, run = [], 0, []

    def flush():
        if not run:
            return
        fig = run[0][0]
        pages = "".join(h for _, h in run)
        if not whole_exists(fig):
            out.append(pages)
        else:
            cap = re.search(r"<figcaption>(.*?)</figcaption>", run[0][1], re.S).group(1)
            label = "C" + fig[4:]
            rest = re.sub(r"^Figure C[0-9a-z.]+\s*", "", cap)
            cap = f"Figure {label} {rest}".replace(" (Continued)", "")
            out.append(
                f'<section class="sdl-set" id="sdl-{fig}" data-fig="{fig}" '
                f'data-src="{WHOLE}/{fig}.svg" data-index="{WHOLE}/{fig}.json">'
                '<div class="sdl-bar">'
                '<span class="sdl-mode"><button type="button" data-mode="whole" aria-pressed="true">Whole state</button>'
                f'<button type="button" data-mode="pages" aria-pressed="false">Printed pages ({len(run)})</button></span>'
                '<span class="sdl-zoom"><button type="button" data-zoom="out" aria-label="Zoom out">&minus;</button>'
                '<button type="button" data-zoom="in" aria-label="Zoom in">+</button>'
                '<button type="button" data-zoom="fit">Fit</button>'
                '<select aria-label="Go to event"><option value="">Go to&hellip;</option></select></span>'
                '<span class="sdl-hint">Drag to move. Ctrl+scroll or pinch to zoom.</span></div>'
                '<div class="sdl-whole" tabindex="0"></div>'
                f'<p class="sdl-cap">{cap}</p>'
                f'<div class="sdl-pages">{pages}</div></section>')
        run.clear()

    for m in SDL_PAGE.finditer(body):
        between = body[pos:m.start()]
        fm = PAGE_SRC.search(m.group(0))
        fig = fm.group(1) if fm else None
        if run and (between.strip() or fig != run[0][0]):
            flush()
        if not run:
            out.append(between)
        run.append((fig, m.group(0) + "\n"))
        pos = m.end()
    flush()
    out.append(body[pos:])
    return "".join(out)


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
    body = group_sdl(body)
    body = re.sub(r"<table>", '<div class="scroll"><table>', body)
    body = re.sub(r"</table>", "</table></div>", body)
    body = re.sub(r'href="([^":#]+\.md)(#[^"]*)?"',
                  lambda m: f'href="{BLOB}{m.group(1)}{m.group(2) or ""}"', body)
    return body


def stamp(srcs: list[Path]) -> str:
    """The last commit that touched the markdown or any file it shows, with
    its time, linked to the commit on GitHub. Empty outside a git checkout,
    except on CI, where that is an error."""
    rel = [str(f.relative_to(REPO)) for f in srcs]

    def git(*a: str) -> str:
        return subprocess.run(["git", "-C", str(REPO), *a], check=True,
                              capture_output=True, text=True).stdout.strip()
    try:
        if git("rev-parse", "--is-shallow-repository") == "true":
            sys.exit("shallow clone: the source stamp needs full history (fetch-depth: 0)")
        sha, ts = git("log", "-1", "--format=%H %ct", "--", *rel).split()
        dirty = git("status", "--porcelain", "--", *rel) != ""
    except (FileNotFoundError, subprocess.CalledProcessError, ValueError) as e:
        if os.environ.get("GITHUB_ACTIONS"):
            sys.exit(f"source stamp: git failed ({e})")
        return ""
    when = datetime.fromtimestamp(int(ts), timezone.utc).strftime("%d %b %Y %H:%M UTC")
    extra = ", plus uncommitted changes" if dirty else ""
    return (f'<p class="stamp">Source: <a href="{COMMIT}{sha}">{sha[:10]}</a>, '
            f'{when}{extra}</p>')


def page(body: str, title: str, source: str = "") -> str:
    return f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover">
<title>{html.escape(title)}</title>
<link rel="preconnect" href="https://fonts.googleapis.com">
<link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>
<link rel="stylesheet" href="https://fonts.googleapis.com/css2?family=IBM+Plex+Mono:wght@400;500&family=IBM+Plex+Sans:ital,wght@0,400;0,500;0,600;1,400&display=swap">
<style>{CSS}</style>
</head>
<body>
<div class="bar"><strong>{html.escape(title)}</strong><span class="draft">Working draft</span>
<a href="{PDF_NAME}">PDF</a>
<a href="https://github.com/packethacking/ax25spec">Source on GitHub</a></div>
<main>
{source}
{body}
</main>
<script>{JS}</script>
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
    ids = set(re.findall(r'\sid="([^"]+)"', body))
    broken = sorted({h for h in re.findall(r'href="#([^"]+)"', body) if html.unescape(h) not in ids})
    if broken:
        sys.exit("broken internal links: " + ", ".join(f"#{h}" for h in broken))
    title = "AX.25 Link Access Protocol v2.3 (draft)"
    images = sorted({(DOC.parent / s).resolve() for s in re.findall(r'<img\s+src="([^":]+)"', body)})
    whole = DOC.parent / WHOLE
    wholes = sorted(f for f in whole.glob("figc*.*") if f.suffix in (".svg", ".json")) if whole.is_dir() else []
    index = out / "index.html"
    index.write_text(page(body, title, stamp([DOC, *images, *wholes])), encoding="utf-8")

    # The whole-state figures the viewer loads.
    for f in wholes:
        d = out / WHOLE / f.name
        d.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(f, d)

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
