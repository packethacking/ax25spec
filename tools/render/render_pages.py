#!/usr/bin/env python3
"""Render print pages of the SDL figures, one A4 landscape SVG per page.

The graphml figures draw each state as one canvas: a single state node with
an edge fanning out to every event column. The printed spec splits that
canvas into pages (figc4.5a..e for Timer Recovery) in a fixed style: the
state symbol top left, a title, a horizontal bus with a drop to each event
column, and an off-page connector at the right-hand end of the bus.

This tool paginates by event column, not by rectangle. pages.yaml (next to
the graphml) lists the columns on each page. For each page it:

  - takes every node reachable from those columns (a node reachable from
    several columns belongs to the first of them in pages.yaml order);
  - groups columns joined by shared nodes into blocks, and packs the blocks
    left to right with even gaps, keeping yEd's relative positions inside
    each block and yEd's y coordinates;
  - drops the fan edges and draws the bus, state symbol, title and off-page
    connectors instead;
  - draws a labelled connector pair for any edge into a node on another page;
  - scales the result to fit A4 landscape.

check() returns the problems CI should fail on (column on no page or two,
column subtrees overlapping, text below 7 pt on paper) and the cross-page
merges. Python stdlib only; output is deterministic.

Usage (from the repo root):
  python3 tools/render/render_pages.py            # render every page
  python3 tools/render/render_pages.py --check    # checks only, exit 1 on errors
  python3 tools/render/render_pages.py --survey   # merge/overlap survey, Data Link figures
"""

from __future__ import annotations

import argparse
import copy
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import render_graphml_svg as rgs  # noqa: E402
from render_graphml_svg import esc, fnum  # noqa: E402

# Layout, in graphml units (yEd px; a column head is 120 wide).
BLOCK_GAP = 45.0  # between packed blocks
HEAD_Y = 0.0  # top of the event-column heads
BUS_DROP = 32.0  # bus to head top
STATE_GAP = 30.0  # state symbol bottom to bus
TITLE_SIZE = 36.0
CONNECTOR_W, CONNECTOR_H = 64.0, 52.0
MARGIN = 20.0  # around the content, before scaling
BRANCH_LABEL_SCALE = 1.5
HEAD_NOTCH = 16.0  # each side of an event head lost to its notch

# Paper: A4 landscape with a 10 mm margin.
PAGE_W_MM, PAGE_H_MM, PAGE_MARGIN_MM = 297.0, 210.0, 10.0
MIN_FONT_PT = 7.0
PT_MM = 25.4 / 72.0


# ── pages.yaml ───────────────────────────────────────────────────────────


def _scalar(s):
    s = s.strip()
    if len(s) >= 2 and s[0] == s[-1] and s[0] in "'\"":
        return s[1:-1]
    return s


def parse_pages_yaml(text):
    """Parse the strict subset pages.yaml uses:

        figid:
          key: scalar
          columns:
            - scalar

    Returns {figid: {"graphml":.., "title":.., "columns": [..]}} in file order.
    """
    figs = {}
    fig = None
    listkey = None
    for lineno, raw in enumerate(text.splitlines(), 1):
        line = raw.split(" #", 1)[0].rstrip() if not raw.lstrip().startswith("#") else ""
        if not line.strip():
            continue
        indent = len(line) - len(line.lstrip(" "))
        body = line.strip()
        if indent == 0:
            if not body.endswith(":"):
                raise ValueError(f"pages.yaml:{lineno}: expected 'figid:'")
            fig = {"columns": []}
            figs[_scalar(body[:-1])] = fig
            listkey = None
        elif body.startswith("- "):
            if fig is None or listkey is None:
                raise ValueError(f"pages.yaml:{lineno}: list item outside a list")
            fig[listkey].append(_scalar(body[2:]))
        else:
            if fig is None or ":" not in body:
                raise ValueError(f"pages.yaml:{lineno}: expected 'key: value'")
            k, v = body.split(":", 1)
            k = k.strip()
            if v.strip():
                fig[k] = _scalar(v)
                listkey = None
            else:
                fig.setdefault(k, [])
                listkey = k
    return figs


def norm(s):
    return " ".join(s.split()).casefold()


# ── graph analysis ───────────────────────────────────────────────────────


def label_of(node):
    return " ".join(node.labels[0]["text"].split()) if node.labels else node.id


class State:
    """One state's canvas: the root state node, its event columns and the
    subtree reachable from each."""

    def __init__(self, nodes, edges):
        self.nodes, self.edges = nodes, edges
        self.out = {i: [] for i in nodes}
        indeg = {i: 0 for i in nodes}
        for e in edges:
            if e.src in nodes and e.tgt in nodes:
                self.out[e.src].append(e.tgt)
                indeg[e.tgt] += 1
        # The root is the entry node with the widest fan-out.
        self.root = max(
            (i for i in nodes if indeg[i] == 0),
            key=lambda i: (len(self.out[i]), -nodes[i].y),
        )
        self.columns = sorted(
            dict.fromkeys(self.out[self.root]), key=lambda i: (nodes[i].x, i)
        )
        self.reach = {}
        for c in self.columns:
            seen, stack = {c}, [c]
            while stack:
                for v in self.out[stack.pop()]:
                    if v not in seen and v != self.root:
                        seen.add(v)
                        stack.append(v)
            self.reach[c] = seen

    def resolve(self, labels):
        """Map pages.yaml labels to column ids. Repeated labels take
        successive occurrences left to right. Returns (ids, errors)."""
        pool = {}
        for c in self.columns:
            pool.setdefault(norm(label_of(self.nodes[c])), []).append(c)
        ids, errors = [], []
        for lab in labels:
            left = pool.get(norm(lab))
            if not left:
                errors.append(f"no column labelled {lab!r}")
                continue
            ids.append(left.pop(0))
        return ids, errors

    def merge_groups(self, cols=None):
        """Columns joined by shared nodes, as lists in x order."""
        cols = list(cols or self.columns)
        parent = {c: c for c in cols}

        def find(c):
            while parent[c] != c:
                parent[c] = parent[parent[c]]
                c = parent[c]
            return c

        for i, a in enumerate(cols):
            for b in cols[i + 1:]:
                if self.reach[a] & self.reach[b]:
                    parent[find(a)] = find(b)
        groups = {}
        for c in cols:
            groups.setdefault(find(c), []).append(c)
        return sorted(groups.values(), key=lambda g: cols.index(g[0]))


def xrange_of(nodes, ids):
    return min(nodes[i].x for i in ids), max(nodes[i].x + nodes[i].w for i in ids)


def private_overlaps(state, cols, nodes=None):
    """Pairs of columns whose own nodes (reachable from that column only)
    overlap horizontally."""
    nodes = nodes or state.nodes
    shared = {}
    for c in cols:
        for n in state.reach[c]:
            shared[n] = shared.get(n, 0) + 1
    own = {c: [n for n in state.reach[c] if shared[n] == 1 and n in nodes] for c in cols}
    found = []
    for i, a in enumerate(cols):
        for b in cols[i + 1:]:
            if not own[a] or not own[b]:
                continue
            a0, a1 = xrange_of(nodes, own[a])
            b0, b1 = xrange_of(nodes, own[b])
            if a0 < b1 - 0.5 and b0 < a1 - 0.5:
                found.append((a, b, min(a1, b1) - max(a0, b0)))
    return found


# ── page layout ──────────────────────────────────────────────────────────


def moved(node, dx, dy):
    n = copy.copy(node)
    n.x, n.y = node.x + dx, node.y + dy
    return n


def is_diamond(node, resources):
    ring = rgs.node_ring(node, resources)
    if not ring or len(ring) != 4:
        return False
    corners = {(node.x, node.y), (node.x + node.w, node.y),
               (node.x, node.y + node.h), (node.x + node.w, node.y + node.h)}
    return not any(
        min(abs(px - cx) + abs(py - cy) for cx, cy in corners) < 2 for px, py in ring
    )


SNAP = 8.0  # a bend this close to straight is straightened


def clip_end(inside, outside, node, resources):
    """Clip like edge_polyline, but keep a port that already lies outside
    the outline. (edge_polyline returns the far point then, which collapses
    a bendless edge to nothing: the Push I Frame branches of figc4.5a are
    missing from the full render for that reason.)"""
    p = rgs.clip_to_node(inside, outside, node, resources)
    return inside if p == outside else p


def print_polyline(e, nodes, resources):
    """Edge route in print style: every segment horizontal or vertical.

    yEd's own bends are kept; a diagonal segment gets elbows. Out of a
    decision a diagonal leaves sideways. Into a node below, the last
    segment drops onto a merge line just above it and enters from the top,
    as the printed figures draw converging branches."""
    s, t = nodes[e.src], nodes[e.tgt]
    a = (s.x + s.w / 2 + e.sx, s.y + s.h / 2 + e.sy)
    z = (t.x + t.w / 2 + e.tx, t.y + t.h / 2 + e.ty)
    bends = [list(b) for b in e.bends]
    # Straighten near-orthogonal bends against their predecessor.
    prev = a
    for b in bends:
        if abs(b[0] - prev[0]) < SNAP:
            b[0] = prev[0]
        if abs(b[1] - prev[1]) < SNAP:
            b[1] = prev[1]
        prev = b
    pts = [a] + [tuple(b) for b in bends] + [z]
    diamond = is_diamond(s, resources)
    out = [pts[0]]
    last = len(pts) - 2
    for i in range(len(pts) - 1):
        (x0, y0), (x1, y1) = pts[i], pts[i + 1]
        if abs(x1 - x0) < SNAP:
            # Boxes a few units out of line: draw the drop straight, at
            # whichever end's x still lands inside the other node.
            if i == last and len(out) > 1:
                x1 = x0
                pts[i + 1] = (x1, y1)
            elif i == 0 and s.x < x1 < s.x + s.w:
                x0 = x1
                out[0] = pts[0] = (x0, y0)
            elif i == last == 0 and t.x < x0 < t.x + t.w:
                x1 = x0
                pts[i + 1] = (x1, y1)
        if abs(x1 - x0) >= 1 and abs(y1 - y0) >= 1:
            if i == 0 and diamond:
                out.append((x1, y0))
            elif i == last and y1 > y0 and t.y > y0:
                floor = s.y + s.h + 10 if i == 0 else y0
                my = max(floor, t.y - 18)
                out += [(x0, my), (x1, my)]
            else:
                out.append((x0, y1))
        out.append(pts[i + 1])
    out[0] = clip_end(out[0], out[1], s, resources)
    out[-1] = clip_end(out[-1], out[-2], t, resources)
    return out


class Page:
    def __init__(self, figid, spec, state, cols, number):
        self.figid, self.spec, self.state = figid, spec, state
        self.cols, self.number = cols, number
        self.prev = self.next = None  # neighbouring Page objects
        self.nodes = {}  # translated nodes on this page
        self.edges = []  # translated in-page edges
        self.out_conn = []  # (src node id, target page, target node id)
        self.in_conn = []  # (tgt node id, source page, source node id)
        self.blocks = []  # lists of column ids
        self.font_sizes = []
        self.scale_mm = None


def plan(state, figs, resources):
    """Lay out every page of one graphml. Returns (pages, errors)."""
    errors = []
    pages = []
    for figid, spec in figs:
        ids, errs = state.resolve(spec["columns"])
        errors += [f"{figid}: {m}" for m in errs]
        letter = figid[-1]
        number = ord(letter) - ord("a") + 1 if letter.isalpha() else len(pages) + 1
        pages.append(Page(figid, spec, state, ids, number))
    for a, b in zip(pages, pages[1:]):
        a.next, b.prev = b, a

    count = {}
    for p in pages:
        for c in p.cols:
            count[c] = count.get(c, []) + [p.figid]
    for c in state.columns:
        where = count.get(c, [])
        if len(where) != 1:
            errors.append(
                f"column {label_of(state.nodes[c])!r} is on {len(where)} pages"
                + (f" ({', '.join(where)})" if where else "")
            )

    # Each node lives on the page of the first column (pages.yaml order)
    # that reaches it.
    page_of = {}
    for p in pages:
        for c in p.cols:
            for n in sorted(state.reach[c]):
                page_of.setdefault(n, p)

    nodes = state.nodes
    for p in pages:
        mine = {n for n, q in page_of.items() if q is p}
        internal = [
            e for e in state.edges
            if e.src in mine and e.tgt in mine and e.src != state.root
        ]
        for e in state.edges:
            if e.src in mine and e.tgt in page_of and page_of[e.tgt] is not p:
                p.out_conn.append((e.src, page_of[e.tgt], e.tgt))
                page_of[e.tgt].in_conn.append((e.tgt, p, e.src))

        # Blocks: columns joined by edges among this page's nodes.
        parent = {n: n for n in mine}

        def find(n):
            while parent[n] != n:
                parent[n] = parent[parent[n]]
                n = parent[n]
            return n

        for e in internal:
            parent[find(e.src)] = find(e.tgt)
        blocks = {}
        for c in p.cols:
            blocks.setdefault(find(c), []).append(c)
        p.blocks = list(blocks.values())  # first-appearance order
        members = {}
        for n in mine:
            members.setdefault(find(n), []).append(n)

        dy = HEAD_Y - min(nodes[c].y for c in p.cols) if p.cols else 0.0
        cursor = 0.0
        shift = {}
        for blk in p.blocks:
            ids = members[find(blk[0])]
            xs = [nodes[i].x for i in ids] + [nodes[i].x + nodes[i].w for i in ids]
            for e in internal:
                if e.src in ids:
                    xs += [bx for bx, _ in e.bends]
            dx = cursor - min(xs)
            cursor = max(xs) + dx + BLOCK_GAP
            for i in ids:
                shift[i] = dx
        p.nodes = {i: moved(nodes[i], shift[i], dy) for i in sorted(mine)}
        for c in p.cols:
            # Wrap head labels inside the notched signal symbol, not its box.
            h = p.nodes[c]
            h.labels = [dict(lab, x=lab["x"] + HEAD_NOTCH, w=lab["w"] - 2 * HEAD_NOTCH)
                        for lab in h.labels]
        for e in internal:
            m = copy.copy(e)
            m.bends = [(bx + shift[e.src], by + dy) for bx, by in e.bends]
            # The printed figures set Yes/No larger than the box text.
            m.labels = [dict(lab, size=lab["size"] * BRANCH_LABEL_SCALE) for lab in e.labels]
            p.edges.append(m)
    return pages, errors


# ── drawing ──────────────────────────────────────────────────────────────


def connector_down(cx, top, label, out, sizes):
    """Off-page connector pointing down (page-in, or a mid-column exit)."""
    w, h = CONNECTOR_W, CONNECTOR_H
    x0, x1, yb = cx - w / 2, cx + w / 2, top + h * 0.6
    out.append(
        f'<polygon points="{fnum(x0)},{fnum(top)} {fnum(x1)},{fnum(top)} '
        f'{fnum(x1)},{fnum(yb)} {fnum(cx)},{fnum(top + h)} {fnum(x0)},{fnum(yb)}" '
        'fill="#FFFFFF" stroke="#000000"/>'
    )
    out.append(
        f'<text x="{fnum(cx)}" y="{fnum(top + h * 0.38)}" font-size="11" '
        f'text-anchor="middle">{esc(label)}</text>'
    )
    sizes.append(11.0)
    return top + h  # tip


def connector_right(left, cy, label, out, sizes):
    """Off-page connector pointing right, text rotated (bus exit)."""
    w, h = CONNECTOR_H, CONNECTOR_W  # tall
    xb = left + w * 0.6
    y0, y1 = cy - h / 2, cy + h / 2
    out.append(
        f'<polygon points="{fnum(left)},{fnum(y0)} {fnum(xb)},{fnum(y0)} '
        f'{fnum(left + w)},{fnum(cy)} {fnum(xb)},{fnum(y1)} {fnum(left)},{fnum(y1)}" '
        'fill="#FFFFFF" stroke="#000000"/>'
    )
    tx = left + w * 0.38
    out.append(
        f'<text x="{fnum(tx)}" y="{fnum(cy)}" font-size="11" text-anchor="middle" '
        f'dominant-baseline="central" transform="rotate(-90 {fnum(tx)} {fnum(cy)})">'
        f"{esc(label)}</text>"
    )
    sizes.append(11.0)


def line(out, pts, arrow=False):
    d = "M " + " L ".join(f"{fnum(x)} {fnum(y)}" for x, y in pts)
    out.append(
        f'<path d="{d}" fill="none" stroke="#000000" stroke-width="1"'
        + (' marker-end="url(#arrow)"' if arrow else "")
        + "/>"
    )


def render_page(p, resources):
    nodes, state = p.nodes, p.state
    body, sizes = [], []

    sizes += rgs.draw_edges(body, nodes, p.edges, resources, polyline=print_polyline)
    sizes += rgs.draw_nodes(body, nodes, resources)

    # Cross-page edges: an exit connector under the source, an entry
    # connector to the left of the target.
    for src, q, tgt in p.out_conn:
        n = nodes[src]
        cx, top = n.x + n.w / 2, n.y + n.h + 30
        line(body, [(cx, n.y + n.h), (cx, top)], arrow=True)
        connector_down(cx, top, f"Page {q.number}", body, sizes)
    for tgt, q, src in p.in_conn:
        n = nodes[tgt]
        cy = n.y + n.h / 2
        left = n.x - 30 - CONNECTOR_W
        connector_down(left + CONNECTOR_W / 2, cy - CONNECTOR_H / 2 - 40,
                       f"Page {q.number}", body, sizes)
        line(body, [(left + CONNECTOR_W / 2, cy - 40 + CONNECTOR_H / 2),
                    (left + CONNECTOR_W / 2, cy), (n.x, cy)], arrow=True)

    # Bus, state symbol (or page-in connector), title, page-out connector.
    heads = [nodes[c] for c in p.cols]
    drops = sorted(h.x + h.w / 2 for h in heads)
    bus_y = HEAD_Y - BUS_DROP
    top = []
    root = state.nodes[state.root]
    x_first = drops[0]
    if p.prev is None:
        sym = moved(root, x_first - root.w / 2 - root.x, bus_y - STATE_GAP - root.h - root.y)
        sizes += rgs.draw_nodes(top, {sym.id: sym}, resources)
        sym_cy, sym_top = sym.y + sym.h / 2, sym.y
        line(top, [(x_first, sym.y + sym.h), (x_first, bus_y)])
    else:
        sym_top = bus_y - STATE_GAP - CONNECTOR_H
        tip = connector_down(x_first, sym_top, f"Page {p.number}", top, sizes)
        sym_cy = sym_top + CONNECTOR_H / 2
        line(top, [(x_first, tip), (x_first, bus_y)])
    for x in drops:
        line(top, [(x, bus_y), (x, min(h.y for h in heads if abs(h.x + h.w / 2 - x) < 0.01))],
             arrow=True)

    xs = [n.x for n in nodes.values()] + [n.x + n.w for n in nodes.values()]
    ys = [n.y + n.h for n in nodes.values()]
    for e in p.edges:
        xs += [bx for bx, _ in e.bends]
        ys += [by for _, by in e.bends]
    ys += [nodes[s].y + nodes[s].h + 30 + CONNECTOR_H for s, _, _ in p.out_conn]
    xs += [nodes[t].x - 30 - CONNECTOR_W for t, _, _ in p.in_conn]
    right = max(xs)
    if p.next is not None:
        bus_end = right + 20
        line(top, [(drops[0], bus_y), (bus_end, bus_y), (bus_end, sym_cy),
                   (bus_end + 30, sym_cy)], arrow=True)
        connector_right(bus_end + 30, sym_cy, f"Page {p.next.number}", top, sizes)
        right = bus_end + 30 + CONNECTOR_H
    else:
        line(top, [(drops[0], bus_y), (drops[-1], bus_y)])

    left = min(xs + [x_first - root.w / 2])
    title = p.spec.get("title") or f"{label_of(root)} State"
    title_x = (left + right) / 2
    # Keep the title clear of the state symbol.
    est = rgs.est_width(title, TITLE_SIZE)
    title_x = max(title_x, x_first + root.w / 2 + 30 + est / 2)
    top.append(
        f'<text x="{fnum(title_x)}" y="{fnum(sym_cy + TITLE_SIZE * 0.35)}" '
        f'font-size="{fnum(TITLE_SIZE)}" text-anchor="middle">{esc(title)}</text>'
    )
    sizes.append(TITLE_SIZE)
    right = max(right, title_x + est / 2)

    min_x, max_x = left - MARGIN, right + MARGIN
    min_y = min(sym_top, sym_cy - TITLE_SIZE * 0.7) - MARGIN
    max_y = max(ys) + MARGIN
    w, h = max_x - min_x, max_y - min_y
    avail_w = PAGE_W_MM - 2 * PAGE_MARGIN_MM
    avail_h = PAGE_H_MM - 2 * PAGE_MARGIN_MM
    s = min(avail_w / w, avail_h / h)  # mm per unit
    vb_w, vb_h = PAGE_W_MM / s, PAGE_H_MM / s
    vb_x = min_x - (vb_w - w) / 2
    vb_y = min_y - (vb_h - h) / 2
    p.scale_mm = s
    p.font_sizes = sizes
    p.content = (w, h)

    out = [
        f'<svg xmlns="{rgs.SVGNS}" width="{fnum(PAGE_W_MM)}mm" height="{fnum(PAGE_H_MM)}mm" '
        f'viewBox="{fnum(vb_x)} {fnum(vb_y)} {fnum(vb_w)} {fnum(vb_h)}" '
        f'font-family="{rgs.FONT_FAMILY}">',
        rgs.ARROW_DEFS,
        f'<rect x="{fnum(vb_x)}" y="{fnum(vb_y)}" width="{fnum(vb_w)}" '
        f'height="{fnum(vb_h)}" fill="#FFFFFF"/>',
    ]
    out += top + body
    out.append("</svg>")
    return "\n".join(out) + "\n"


def min_font_pt(p):
    return min(p.font_sizes) * p.scale_mm / PT_MM


# ── driver and checks ────────────────────────────────────────────────────


def sdl_dirs(repo):
    return sorted({p.parent for p in (repo / "spec-sdl").glob("**/sdl/pages.yaml")})


def build(sdl_dir):
    """Plan and draw every page listed in sdl_dir/pages.yaml.
    Returns ([(page, svg)], errors)."""
    figs = parse_pages_yaml((sdl_dir / "pages.yaml").read_text())
    by_gml = {}
    for figid, spec in figs.items():
        by_gml.setdefault(spec["graphml"], []).append((figid, spec))
    results, errors = [], []
    for stem, fl in by_gml.items():
        nodes, edges, resources = rgs.load(sdl_dir / f"{stem}.graphml")
        state = State(nodes, edges)
        pages, errs = plan(state, fl, resources)
        errors += [f"{stem}: {m}" for m in errs]
        for p in pages:
            if p.cols:
                results.append((p, render_page(p, resources)))
    return results, errors


def check(results, errors):
    """Return (errors, notes). Errors fail CI; notes are cross-page merges
    and other things a reviewer should see."""
    errors = list(errors)
    notes = []
    for p, _ in results:
        st = p.state
        lab = lambda i: label_of(st.nodes[i])  # noqa: E731
        for a, b, ov in private_overlaps(st, p.cols, p.nodes):
            errors.append(
                f"{p.figid}: columns {lab(a)!r} and {lab(b)!r} overlap by {ov:.0f} units"
            )
        boxes = []
        for blk in p.blocks:
            ids = [n for c in blk for n in st.reach[c] if n in p.nodes]
            boxes.append((xrange_of(p.nodes, ids), blk))
        for i, ((a0, a1), ba) in enumerate(boxes):
            for (b0, b1), bb in boxes[i + 1:]:
                if a0 < b1 and b0 < a1:
                    errors.append(f"{p.figid}: blocks {lab(ba[0])!r} and {lab(bb[0])!r} overlap")
        pt = min_font_pt(p)
        if pt < MIN_FONT_PT - 1e-9:
            errors.append(
                f"{p.figid}: smallest text is {pt:.1f} pt on A4 (minimum {MIN_FONT_PT:g})"
            )
        for src, q, tgt in p.out_conn:
            notes.append(
                f"{p.figid}: {lab(src)!r} -> {lab(tgt)!r} on {q.figid} (connector pair)"
            )
        for blk in p.blocks:
            if len(blk) > 1:
                notes.append(
                    f"{p.figid}: merged columns kept together: "
                    + ", ".join(repr(lab(c)) for c in blk)
                )
    return errors, notes


def survey(repo, pattern):
    """Merge groups and overlaps for every state figure matching `pattern`,
    paged or not."""
    lines = []
    for gml in sorted(repo.glob(pattern)):
        if "all-shapes" in gml.name:
            continue
        nodes, edges, _ = rgs.load(gml)
        st = State(nodes, edges)
        if len(st.columns) < 2:
            continue  # subroutine page, not a state
        lab = lambda i: label_of(nodes[i])  # noqa: E731
        lines.append(f"{gml.relative_to(repo)}: root {lab(st.root)!r}, {len(st.columns)} columns")
        for g in st.merge_groups():
            if len(g) > 1:
                lines.append("  merge: " + ", ".join(repr(lab(c)) for c in g))
            for a, b, ov in private_overlaps(st, g):
                lines.append(f"  overlap in yEd: {lab(a)!r} / {lab(b)!r} by {ov:.0f}")
        tall = []
        for g in st.merge_groups():
            ids = set().union(*(st.reach[c] for c in g))
            x0, x1 = xrange_of(nodes, ids)
            y0 = min(nodes[i].y for i in g)
            y1 = max(nodes[i].y + nodes[i].h for i in ids)
            # Height alone at 12-unit text and 7 pt: 190 mm / (7 pt / 12) units.
            limit = (PAGE_H_MM - 2 * PAGE_MARGIN_MM) / (MIN_FONT_PT * PT_MM / 12.0)
            if y1 - y0 + 150 > limit:
                tall.append(f"{lab(g[0])!r} ({y1 - y0:.0f} units tall)")
            if x1 - x0 > (PAGE_W_MM - 2 * PAGE_MARGIN_MM) / (MIN_FONT_PT * PT_MM / 12.0):
                tall.append(f"{lab(g[0])!r} ({x1 - x0:.0f} units wide)")
        if tall:
            lines.append("  too big for one A4 page at 7 pt: " + ", ".join(tall))
    return lines


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--check", action="store_true", help="run the checks, write nothing")
    ap.add_argument("--survey", nargs="?", const="spec-sdl/v2.2-errata/data-link/sdl/*.graphml",
                    metavar="GLOB", help="merge/overlap survey (default: the Data Link figures)")
    args = ap.parse_args()
    repo = Path(__file__).resolve().parents[2]

    if args.survey:
        print("\n".join(survey(repo, args.survey)))
        return 0

    all_errors, all_notes = [], []
    for sdl in sdl_dirs(repo):
        results, errors = build(sdl)
        errs, notes = check(results, errors)
        all_errors += errs
        all_notes += notes
        if args.check:
            continue
        out_dir = sdl.parent / "svg" / "pages"
        out_dir.mkdir(parents=True, exist_ok=True)
        for p, svg in results:
            out = out_dir / f"{p.figid}.svg"
            out.write_text(svg)
            print(f"{out.relative_to(repo)}: {len(p.cols)} columns, "
                  f"text {min_font_pt(p):.1f} pt minimum")
    for n in all_notes:
        print(f"note: {n}")
    for e in all_errors:
        print(f"error: {e}", file=sys.stderr)
    return 1 if all_errors else 0


if __name__ == "__main__":
    sys.exit(main())
