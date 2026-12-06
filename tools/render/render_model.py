#!/usr/bin/env python3
"""Render print pages of an SDL state from its transcription (*.sdl.yaml).

Prototype of an ax25sdl render backend. The transcription is the model the
code generators use: per event, every path from the event to the next state,
each step typed (processing, signal up/down, subroutine, internal signal,
decision branch, loop). This draws that model as printed SDL pages, with its
own layout; yEd coordinates play no part.

Per state:
  1. Each event's paths are folded into a decision tree (shared prefixes),
     identical tails are shared (joins), and runs of processing steps are
     grouped into one box.
  2. Each event is laid out as a column: the bigger branch of a decision
     goes straight down, the other to the right; every line is horizontal
     or vertical. A join that cannot be routed cleanly, or a column taller
     than a page, is cut: the cut-off part becomes a continuation with an
     off-page connector pair.
  3. Columns are packed onto A4 landscape pages at a fixed scale, so text
     is never below MIN_FONT_PT on paper. Event pages carry the state
     symbol, title, bus and "Page N" connectors; continuations go on their
     own pages, as figc4.5d does in the 1998 spec.
  4. check() re-reads every path from the drawn pages and compares them
     with the transcription, so a drawing that loses or invents a path
     fails.

Python stdlib only; deterministic.

Usage (from the repo root):
  python3 tools/render/render_model.py              # all data-link states
  python3 tools/render/render_model.py timer_recovery
"""

from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import render_graphml_svg as rgs  # noqa: E402
from render_graphml_svg import esc, fnum  # noqa: E402

REPO = Path(__file__).resolve().parents[2]
PALETTE = REPO / "spec-sdl" / "ax25-sdl-all-shapes.graphml"

# Paper and scale. Text is 12 units; MIN_FONT_PT fixes units per mm.
PAGE_W_MM, PAGE_H_MM, PAGE_MARGIN_MM = 297.0, 210.0, 10.0
MIN_FONT_PT = 4.8  # what the 1998 figures print at on A4
PT_MM = 25.4 / 72.0
TEXT = 12.0
MM_PER_UNIT = MIN_FONT_PT * PT_MM / TEXT
AREA_W = (PAGE_W_MM - 2 * PAGE_MARGIN_MM) / MM_PER_UNIT
AREA_H = (PAGE_H_MM - 2 * PAGE_MARGIN_MM) / MM_PER_UNIT

# Layout, in units.
PITCH = 160.0  # nominal lane width
LANE_GAP = 26.0  # between the widest symbols of neighbouring lanes; the gutter
TERM_W = 112.0
SHARE_MIN = 3  # symbols a tail needs before two events share it
BOX_W, BOX_H = 130.0, 56.0
DEC_W, DEC_H = 140.0, 84.0
GAP_Y = 30.0
CONN_W, CONN_H = 70.0, 56.0
HEADER_H = 130.0  # title, state symbol and bus above the event heads
PIECE_GAP = 24.0
MAX_GROUP_LINES = 5
TITLE_SIZE = 30.0
BAND_GAP = 60.0  # above a second row of event heads, for its bus
LINE = TEXT * rgs.LINE_PITCH

# Data Link state numbers and names, as the figures print them. The model
# should carry these; until it does they live here.
STATE_NAMES = {
    "Disconnected": (0, "Disconnected"),
    "AwaitingConnection": (1, "Awaiting Connection"),
    "AwaitingRelease": (2, "Awaiting Release"),
    "Connected": (3, "Connected"),
    "TimerRecovery": (4, "Timer Recovery"),
    "AwaitingV22Connection": (5, "Awaiting V2.2 Connection"),
}
MACHINE_NAMES = {"data_link": "Data Link"}


# ── transcription reader ─────────────────────────────────────────────────


def _unquote(s):
    s = s.strip()
    if len(s) >= 2 and s[0] == s[-1] == '"':
        return s[1:-1].replace('\\"', '"').replace("\\\\", "\\")
    if len(s) >= 2 and s[0] == s[-1] == "'":
        return s[1:-1].replace("''", "'")
    return s


def _flow_map(s):
    """Parse a one-line YAML flow mapping: { a: x, b: "y, z" }."""
    s = s.strip()[1:-1]
    out, key, buf, q = {}, None, "", None
    for ch in s + ",":
        if q:
            buf += ch
            if ch == q:
                q = None
        elif ch in "\"'":
            q = ch
            buf += ch
        elif ch == ":" and key is None:
            key, buf = buf.strip(), ""
        elif ch == ",":
            if key is not None:
                out[key] = _unquote(buf)
            key, buf = None, ""
        else:
            buf += ch
    return out


def read_sdl_yaml(path):
    """Read the generated *.sdl.yaml subset: top-level scalars, the
    decisions list and the transitions list with nested loop bodies."""
    lines = [ln for ln in path.read_text().splitlines()
             if ln.strip() and not ln.lstrip().startswith("#")]
    model = {"decisions": {}, "transitions": []}
    i = 0

    def indent(ln):
        return len(ln) - len(ln.lstrip(" "))

    def parse_steps(i, base):
        steps = []
        while i < len(lines) and indent(lines[i]) == base and lines[i].lstrip().startswith("- "):
            body = lines[i].strip()[2:]
            if body.startswith("{"):
                steps.append(_flow_map(body))
                i += 1
            elif body.startswith("loop_while:"):
                step = {"loop_while": _unquote(body.split(":", 1)[1])}
                i += 1
                while i < len(lines) and indent(lines[i]) == base + 2:
                    k, v = lines[i].strip().split(":", 1)
                    if k == "body":
                        step["body"], i = parse_steps(i + 1, base + 4)
                    else:
                        step[k] = _unquote(v)
                        i += 1
                steps.append(step)
            else:
                raise ValueError(f"{path}: unexpected step: {body}")
        return steps, i

    section = None
    while i < len(lines):
        ln = lines[i]
        if indent(ln) == 0:
            k, v = ln.split(":", 1)
            section = k
            if v.strip():
                model[k] = _unquote(v)
            i += 1
            continue
        if section == "decisions" and ln.strip().startswith("- id:"):
            d = {"id": _unquote(ln.split(":", 1)[1])}
            i += 1
            while i < len(lines) and indent(lines[i]) == indent(ln) + 2:
                k, v = lines[i].strip().split(":", 1)
                d[k] = _unquote(v)
                i += 1
            model["decisions"][d["id"]] = d
        elif section == "subroutines" and ln.strip().startswith("- name:"):
            # A subroutine reads as an event of its own: its paths become
            # transitions that end in a return (next: None).
            name = _unquote(ln.split(":", 1)[1])
            base = indent(ln) + 2
            i += 1
            while i < len(lines) and indent(lines[i]) >= base:
                k = lines[i].strip().split(":", 1)[0]
                i += 1
                if k == "decisions":
                    while i < len(lines) and indent(lines[i]) == base + 2:
                        d = {"id": _unquote(lines[i].split(":", 1)[1])}
                        i += 1
                        while i < len(lines) and indent(lines[i]) == base + 4:
                            dk, dv = lines[i].strip().split(":", 1)
                            d[dk] = _unquote(dv)
                            i += 1
                        model["decisions"][d["id"]] = d
                elif k == "paths":
                    while i < len(lines) and indent(lines[i]) == base + 2:
                        t = {"id": _unquote(lines[i].split(":", 1)[1]), "on": name,
                             "on_label": subroutine_label(name), "next": None}
                        i += 1
                        while i < len(lines) and indent(lines[i]) == base + 4:
                            pk, pv = lines[i].strip().split(":", 1)
                            if pk == "path":
                                t["path"], i = parse_steps(i + 1, base + 6)
                            else:
                                t[pk] = _unquote(pv)
                                i += 1
                        model["transitions"].append(t)
            model["kind"] = "subroutines"
        elif section == "transitions" and ln.strip().startswith("- id:"):
            t = {"id": _unquote(ln.split(":", 1)[1])}
            base = indent(ln) + 2
            i += 1
            while i < len(lines) and indent(lines[i]) == base:
                k, v = lines[i].strip().split(":", 1)
                if k == "path":
                    t["path"], i = parse_steps(i + 1, base + 2)
                else:
                    t[k] = _unquote(v)
                    i += 1
            model["transitions"].append(t)
        else:
            i += 1
    return model


# ── flow graph ───────────────────────────────────────────────────────────


class N:
    """A drawn symbol. kind: head, box, decision, loop, term, conn_out."""

    _seq = 0

    def __init__(self, kind, lines, shape, key=None):
        N._seq += 1
        self.uid = N._seq
        self.kind, self.lines, self.shape = kind, list(lines), shape
        self.key = key  # step identity, for folding paths
        self.steps = []  # model steps this symbol stands for
        self.kids = []  # [(branch label or None, N)]
        self.body = None  # loop: first body node
        self.ref = None  # conn_out: the continuation it points to
        # layout
        self.w = self.h = 0.0
        self.top = 0.0
        self.lane = 0
        self.x = self.y = 0.0

    @property
    def bottom(self):
        return self.top + self.h


ACTION_SHAPE = {
    "processing": "Processing description",
    "signal_lower": "Signal generation to lower layer",
    "signal_upper": "Signal generation to upper layer",
    "subroutine": "Subroutine call",
    "internal_out": "Internal Signal Generation",
}


_PRIMITIVE = re.compile(r"\b(DL|LM|PH|MDL)[-_]([A-Z0-9][A-Z0-9-]*) (Request|Indication|Confirm)\b")


def display(text):
    """Label text as the v2.3 draft writes it: primitives in SDL dot
    notation ("DL-DATA.Request"), and the transcription's v2.2 misspellings
    ("LM_RELEASE", "SIEZE") normalised."""
    text = text.replace("SIEZE", "SEIZE")
    return _PRIMITIVE.sub(lambda m: f"{m[1]}-{m[2]}.{m[3]}", text)


def subroutine_label(name):
    """Display name of a subroutine from its identifier, as the figures and
    the calls to it print it: N_r_Error_Recovery -> "N(r) Error Recovery",
    Set_Version_2_2 -> "Set Version 2.2". The model should carry this."""
    name = re.sub(r"(\d)_(\d)", r"\1.\2", name)
    name = re.sub(r"(?<![A-Za-z])([A-Z])_([a-z])_", r"\1(\2) ", name)
    return name.replace("_", " ")


def figure_title(model):
    machine = MACHINE_NAMES.get(model["machine"], model["machine"])
    if model.get("kind") == "subroutines":
        return f"{machine} Subroutines"
    return f"{machine} {STATE_NAMES.get(model['state'], (None, model['state']))[1]} State"


def head_shape(on):
    """Input symbol per Appendix C1.2: notch left for higher layers and
    timer expiry, notch right for the lower layer, internal reception for
    a queue pop."""
    if on == "I_frame_pops_off_queue":
        return "Internal Signal Reception"
    if on.startswith("DL_") or on.endswith("from_upper_layer") or re.fullmatch(r"T\d+_expiry", on):
        return "Signal reception from upper layer"
    return "Signal reception from lower layer"


def state_label(state):
    num, name = STATE_NAMES.get(state, (None, re.sub(r"(?<!^)(?=[A-Z])", " ", state)))
    return f"{num} {name}" if num is not None else name


def step_node(step, decisions):
    if "action" in step:
        n = N("box", [display(step["action"])], ACTION_SHAPE[step["kind"]],
              key=("a", step["action"], step["kind"]))
        n.steps = [("a", step["action"], step["kind"])]
        return n
    if "decision" in step:
        q = decisions[step["decision"]]["question"]
        # Keyed by what the decision tests, not its id: the transcription
        # gives each event's copy of a test its own id (rr_..., rnr_...).
        n = N("decision", [" ".join(q.split())], "Test or decision",
              key=("d", decisions[step["decision"]]["predicate"]))
        return n
    if "loop_while" in step:
        q = decisions[step["loop_while"]]["question"]
        n = N("loop", [" ".join(q.split())], "Test or decision",
              key=("l", step["loop_while"], repr(step["body"])))
        n.loop_test = step["loop_while"]
        return n
    raise ValueError(step)


def build_events(model):
    """Fold each event's paths into a tree. Returns [(on, head)] in model order."""
    decisions = model["decisions"]
    events = {}
    for t in model["transitions"]:
        on = t["on"]
        if on not in events:
            shape = "Subroutine start" if model.get("kind") == "subroutines" else head_shape(on)
            h = N("head", [display(t.get("on_label", on))], shape, key=("h", on))
            events[on] = h
        cur, label = events[on], None
        for step in t["path"]:
            if step.get("test") == "tail":
                cur, label = tail_loop(cur, label, step, decisions)
                continue
            key = step_node(step, decisions).key
            nxt = next((c for lb, c in cur.kids if lb == label and c.key == key), None)
            if nxt is None:
                nxt = step_node(step, decisions)
                if nxt.kind == "loop":
                    nxt.body = loop_body(step["body"], decisions, nxt)
                cur.kids.append((label, nxt))
            cur = nxt
            label = step.get("branch") if "decision" in step else ("No" if cur.kind == "loop" else None)
        if t["next"] is None:
            # One return symbol per subroutine: share_events merges these.
            term = N("ret", [], "", key=("r",))
        else:
            term = N("term", [state_label(t["next"])], "State", key=("t", t["next"]))
        term.next_state = t["next"]
        cur.kids.append((label, term))
    return list(events.items())


def tail_loop(cur, label, step, decisions):
    """A loop tested at its end: the body runs, then the test; the
    `branch` answer goes back to the top of the body. Returns the test
    node and the label of the way out."""
    key = ("lt", step["loop_while"], repr(step["body"]))
    first = next((c for lb, c in cur.kids if lb == label and c.key == key), None)
    if first is None:
        nodes = [step_node(s, decisions) for s in step["body"]]
        for a, b in zip(nodes, nodes[1:]):
            a.kids.append((None, b))
        q = decisions[step["loop_while"]]["question"]
        test = N("loopt", [" ".join(q.split())], "Test or decision", key=("ltd", step["loop_while"]))
        test.loop_test = step["loop_while"]
        test.back_to, test.back_label = nodes[0], step["branch"]
        nodes[-1].kids.append((None, test))
        first = nodes[0]
        first.key, first.loop_end = key, test
        cur.kids.append((label, first))
    test = first.loop_end
    return test, ("Yes" if test.back_label == "No" else "No")


def loop_body(steps, decisions, loop):
    first = prev = None
    for s in steps:
        n = step_node(s, decisions)
        if n.kind != "box":
            raise ValueError("only actions supported in loop bodies")
        if prev is None:
            first = n
        else:
            prev.kids.append((None, n))
        prev = n
    prev.loop_back = loop
    return first


def group_boxes(heads):
    """Merge chains of processing boxes into one multi-line box."""
    everything, seen = [], set()
    for h in heads:
        for n in walk(h):
            if n.uid not in seen:
                seen.add(n.uid)
                everything.append(n)
    parents = {}
    for n in everything:
        for _, c in n.kids:
            parents[c.uid] = parents.get(c.uid, 0) + 1
    for n in everything:
        while (n.kind == "box" and n.shape == ACTION_SHAPE["processing"]
               and len(n.kids) == 1 and not getattr(n, "loop_back", None)):
            c = n.kids[0][1]
            if (c.kind != "box" or c.shape != n.shape or parents.get(c.uid, 0) != 1
                    or getattr(c, "loop_end", None) is not None
                    or len(n.lines) + len(c.lines) > MAX_GROUP_LINES):
                break
            n.lines += c.lines
            n.steps += c.steps
            n.kids = c.kids
            if getattr(c, "loop_back", None):
                n.loop_back = c.loop_back


def walk(head):
    seen, order, stack = set(), [], [head]
    while stack:
        n = stack.pop()
        if n.uid in seen:
            continue
        seen.add(n.uid)
        order.append(n)
        nxt = [c for _, c in n.kids]
        if n.body is not None:
            nxt.append(n.body)
        stack.extend(reversed(nxt))
    return order


# ── sizes and text ───────────────────────────────────────────────────────


# Share of a symbol's width that text may use: diamonds and the notched
# signal symbols lose their points.
INNER = {
    "Test or decision": 0.62,
    "Processing description": 0.9,
    "Subroutine call": 0.76,
    "State": 0.82,
}


def inner_share(n):
    return INNER.get(n.shape, 0.72)


def wrap(text, max_w):
    """Greedy word wrap that may also break after a hyphen, as the printed
    figures do ("DL-" / "DISCONNECT")."""
    # Keep a parenthesised group such as "(P = 0)" on one line, if it fits.
    toks, depth = [], 0
    for w in text.split(" "):
        if depth > 0 and toks:
            toks[-1] += " " + w
        else:
            toks.append(w)
        depth += w.count("(") - w.count(")")
    if any(" " in t and rgs.est_width(t, TEXT) > max_w for t in toks):
        toks = text.split(" ")
    # Pieces: (text, glued to the previous piece). A too-wide word splits
    # after its hyphens and dots, then pieces fill lines greedily.
    pieces = []
    for w in toks:
        if rgs.est_width(w, TEXT) > max_w:
            parts = re.split(r"(?<=[-.])(?=[A-Z])", w)
        else:
            parts = [w]
        pieces += [(part, i > 0) for i, part in enumerate(parts)]
    lines, cur = [], ""
    for w, glued in pieces:
        cand = w if not cur else cur + ("" if glued else " ") + w
        if cur and rgs.est_width(cand, TEXT) > max_w:
            lines.append(cur)
            cur = w
        else:
            cur = cand
    return lines + ([cur] if cur else [])


def wrapped(n):
    w = n.w or (DEC_W if n.kind in ("decision", "loop", "loopt") else BOX_W)
    out = []
    for ln in n.lines:
        out += wrap(ln, w * inner_share(n))
    return out


def size(n):
    if n.kind == "ret":
        n.w = n.h = 52.0
    elif n.kind in ("decision", "loop", "loopt"):
        n.w = DEC_W
        n.h = max(DEC_H, len(wrapped(n)) * LINE * 1.9)
    elif n.kind == "conn_out":
        n.w, n.h = CONN_W, CONN_H
    elif n.kind == "term":
        n.w, n.h = TERM_W, 48.0
    else:
        n.w = BOX_W
        n.h = max(BOX_H, len(wrapped(n)) * LINE + 16)


# ── piece layout ─────────────────────────────────────────────────────────


class Piece:
    """An event column (or a group of events sharing symbols, each with its
    own head under the bus), or a continuation cut off one."""

    def __init__(self, heads, event):
        self.heads = heads if isinstance(heads, list) else [heads]
        self.root, self.event = self.heads[0], event
        self.cont = self.root.kind != "head"
        self.nodes = []
        self.edges = []  # (src, dst, label, route points)
        self.lanes = 1
        self.width = PITCH
        self.height = 0.0
        self.px = self.py = 0.0  # position on its page
        self.letter = None
        self.page = None


def order_kids(n, size_of):
    """Down branch first: the bigger subtree goes straight down."""
    if n.kind == "loop":
        return [("Yes", n.body)] + list(n.kids)
    if n.kind != "decision" or len(n.kids) < 2:
        return list(n.kids)
    return sorted(n.kids, key=lambda kv: (-size_of(kv[1]), kv[0] != "No"))


def layout_piece(p, roots):
    """Lay out one piece. `roots` holds every piece root; an edge into one
    other than p.root becomes an off-page connector. Returns the nodes that
    must be cut into continuations (unroutable joins), or []."""
    top0 = CONN_H + GAP_Y if p.cont else 0.0
    # Collect this piece's nodes; replace edges into other pieces.
    nodes, seen, stack = [], set(), list(reversed(p.heads))
    out_of = {}
    while stack:
        n = stack.pop()
        if n.uid in seen:
            continue
        seen.add(n.uid)
        nodes.append(n)
        kids = []
        for lb, c in n.kids:
            if c.uid in roots and roots[c.uid] is not p:
                stub = out_of.get((n.uid, lb, c.uid))
                if stub is None:
                    stub = N("conn_out", [], None)
                    stub.ref = c
                    out_of[(n.uid, lb, c.uid)] = stub
                kids.append((lb, stub))
            else:
                kids.append((lb, c))
        n.pkids = kids
        nxt = [c for _, c in kids] + ([n.body] if n.body is not None else [])
        stack.extend(reversed(nxt))
    for n in nodes:
        if not hasattr(n, "pkids") or n.kind == "conn_out":
            n.pkids = []
        size(n)

    # Subtree sizes for branch order.
    memo = {}

    def sz(n):
        if n.uid not in memo:
            memo[n.uid] = 1
            memo[n.uid] = 1 + sum(sz(c) for _, c in n.pkids) + (sz(n.body) if n.body else 0)
        return memo[n.uid]

    # y: below every parent (loop-back edges excluded).
    parents = {n.uid: [] for n in nodes}
    for n in nodes:
        for _, c in order_kids_p(n, sz):
            parents[c.uid].append(n)
    indeg = {n.uid: len(parents[n.uid]) for n in nodes}
    for n in nodes:
        n.top = 0.0
    ready = list(p.heads)
    for h in p.heads:
        h.top = top0
    while ready:
        n = ready.pop(0)
        for _, c in order_kids_p(n, sz):
            c.top = max(c.top, n.bottom + GAP_Y)
            indeg[c.uid] -= 1
            if indeg[c.uid] == 0:
                ready.append(c)

    # x: lanes, by footprint packing. Entries are (lane, y0, y1).
    claimed = set()
    joins = []

    def free(entries, add):
        for la, a0, a1 in add:
            for lb, b0, b1 in entries:
                if la == lb and a0 < b1 + 6 and b0 < a1 + 6:
                    return False
        return True

    def fp(n):
        claimed.add(n.uid)
        n.rel = 0
        entries = [(0, n.top, n.bottom)]
        members = [n]
        for idx, (lb, c) in enumerate(order_kids_p(n, sz)):
            if c.uid in claimed:
                joins.append((n, c, lb))
                continue
            sub_entries, sub_members = fp(c)
            if idx == 0:
                k = 0
                edge = [(0, n.bottom, c.top)]
            else:
                cy = n.top + n.h / 2
                k = 1
                while True:
                    edge = [(j, cy - 2, cy + 2) for j in range(1, k)] + [(k, cy - 2, c.top)]
                    shifted = [(la + k, a0, a1) for la, a0, a1 in sub_entries]
                    if free(entries, shifted + edge):
                        break
                    k += 1
            for m in sub_members:
                m.rel += k
            entries += [(la + k, a0, a1) for la, a0, a1 in sub_entries] + edge
            members += sub_members
        return entries, members

    entries, members = fp(p.heads[0])
    last = 0
    for h in p.heads[1:]:
        # Further heads of a group go to the right, in order, as close as
        # their symbols allow.
        sub_entries, sub_members = fp(h)
        k = last + 1
        while not free(entries, [(la + k, a0, a1) for la, a0, a1 in sub_entries]):
            k += 1
        for m in sub_members:
            m.rel += k
        entries += [(la + k, a0, a1) for la, a0, a1 in sub_entries]
        members += sub_members
        last = k
    lo = min(m.rel for m in members)
    for m in nodes:
        m.lane = m.rel - lo
    p.lanes = max(m.lane for m in nodes) + 1
    # Each lane is as wide as its widest symbol, so a lane of terminals is
    # narrower than one with a decision in it.
    lane_w = [LANE_GAP + max((m.w for m in nodes if m.lane == la), default=BOX_W)
              for la in range(p.lanes)]
    lane_x = [0.0]
    for w_ in lane_w:
        lane_x.append(lane_x[-1] + w_)
    for m in nodes:
        m.lane_l, m.lane_r = lane_x[m.lane], lane_x[m.lane + 1]
        m.x = m.lane_l + (lane_w[m.lane] - m.w) / 2
        m.y = m.top
    p.nodes = nodes
    p.width = lane_x[-1]
    p.height = max(m.bottom for m in nodes)

    # Edges.
    p.edges = []
    rects = [(m.x, m.y, m.w, m.h, m) for m in nodes]

    def clear(pts, s, t):
        """No segment crosses a symbol. Only the first segment may touch the
        source and only the last the target."""
        segs = list(zip(pts, pts[1:]))
        for i, ((x0, y0), (x1, y1)) in enumerate(segs):
            sx0, sx1 = sorted((x0, x1))
            sy0, sy1 = sorted((y0, y1))
            for rx, ry, rw, rh, m in rects:
                if (m is s and i == 0) or (m is t and i == len(segs) - 1):
                    continue
                if sx0 < rx + rw + 3 and rx - 3 < sx1 and sy0 < ry + rh + 3 and ry - 3 < sy1:
                    return False
        return True

    cut = []
    join_set = {(s.uid, c.uid, lb) for s, c, lb in joins}
    for n in nodes:
        kids = order_kids_p(n, sz)
        for idx, (lb, c) in enumerate(kids):
            if (n.uid, c.uid, lb) in join_set:
                continue
            p.edges.append((n, c, lb, primary_route(n, c, idx)))
        if n.kind == "loopt" and n.back_to.uid in seen:
            p.edges.append((n, n.back_to, n.back_label, tail_back_route(n, n.back_to)))
        lb_back = getattr(n, "loop_back", None)
        if lb_back is not None and lb_back.uid in seen:
            p.edges.append((n, lb_back, None, loop_back_route(n, lb_back)))
    for s, t, lb in joins:
        side = (s.kind in ("decision", "loop") and lb is not None
                and order_kids_p(s, sz)[0][1] is not t)
        for pts in join_routes(s, t, side):
            if clear(pts, s, t):
                p.edges.append((s, t, lb, pts))
                break
        else:
            cut.append(t)
    return cut


def order_kids_p(n, sz):
    kids = list(n.pkids)
    if n.kind == "loop":
        body = [("Yes", n.body)] if n.body is not None else []
        return body + kids
    if n.kind != "decision" or len(kids) < 2:
        return kids
    return sorted(kids, key=lambda kv: (-sz(kv[1]), kv[0] != "No"))


def cx(n):
    return n.x + n.w / 2


def primary_route(n, c, idx):
    if idx == 0:
        return [(cx(n), n.bottom), (cx(n), c.y)]
    cy = n.y + n.h / 2
    return [(n.x + n.w, cy), (cx(c), cy), (cx(c), c.y)]


def join_routes(s, t, side):
    """Candidate routes for a join, best first. A side exit runs straight
    across and drops onto the target, merging with its incoming line; else
    it drops in the gutter. A bottom exit drops to a merge line just above
    the target."""
    my = t.y - 14
    if side:
        cy = s.y + s.h / 2
        if cx(t) > s.x + s.w and t.y > cy + 10:
            yield [(s.x + s.w, cy), (cx(t), cy), (cx(t), t.y)]
        gx = s.lane_r
        yield [(s.x + s.w, cy), (gx, cy), (gx, my), (cx(t), my), (cx(t), t.y)]
    else:
        yield [(cx(s), s.bottom), (cx(s), my), (cx(t), my), (cx(t), t.y)]
    # Round the obstacles: out to a gutter beside the target, down it, and
    # in along a merge line just above the target.
    y0 = (s.y + s.h / 2) if side else s.bottom + 12
    start = [(s.x + s.w, y0)] if side else [(cx(s), s.bottom), (cx(s), y0)]
    for g in sorted((t.lane_l, t.lane_r), key=lambda g: abs(g - cx(s))):
        yield start + [(g, y0), (g, my), (cx(t), my), (cx(t), t.y)]


def tail_back_route(test, first):
    cy = test.y + test.h / 2
    gx = test.lane_r
    return [(test.x + test.w, cy), (gx, cy), (gx, first.y - 12),
            (cx(first), first.y - 12), (cx(first), first.y)]


def loop_back_route(last, loop):
    gx = loop.lane_l
    return [(cx(last), last.bottom), (cx(last), last.bottom + 12), (gx, last.bottom + 12),
            (gx, loop.y - 12), (cx(loop), loop.y - 12), (cx(loop), loop.y)]


# ── state pagination ─────────────────────────────────────────────────────


def best_cut(pc, roots, limit):
    """Choose one node to move into a continuation so that a too-tall piece
    fits. Every candidate is tried by laying the piece out again. A cut that
    makes the piece fit wins, the one moving the fewest symbols first, so
    the flow stays together; if none fits, the cut that lowers the piece
    most, and the caller cuts again."""
    cands = []
    for n in pc.nodes:
        for _, c in n.pkids:
            if c.kind in ("conn_out", "term") or c in pc.heads or c.uid in roots:
                continue
            if c not in cands:
                cands.append(c)
    if not cands:
        raise RuntimeError(f"{pc.event}: cannot cut to fit a page")
    base = pc.height
    best = None
    for c in cands:
        trial = Piece(c, pc.event)
        roots[c.uid] = trial
        try:
            if layout_piece(pc, roots):
                continue  # the cut would leave an unroutable join
            h1 = pc.height
            moved = len(pc_nodes_from(c, roots))
        finally:
            del roots[c.uid]
        fits = h1 <= limit
        score = (0, moved, -h1) if fits else (1, h1, moved)
        if best is None or score < best[0]:
            best = (score, c)
    layout_piece(pc, roots)
    if best is None or (best[0][0] == 1 and best[0][1] >= base):
        raise RuntimeError(f"{pc.event}: no cut makes it shorter")
    return best[1]


def pc_nodes_from(c, roots):
    seen, stack = set(), [c]
    while stack:
        n = stack.pop()
        if n.uid in seen or (n is not c and n.uid in roots):
            continue
        seen.add(n.uid)
        stack += [k for _, k in n.kids] + ([n.body] if n.body is not None else [])
    return seen


def share_events(events):
    """Share identical tails: any size within one event, and SHARE_MIN
    symbols or more between neighbouring events (a run of consecutive
    events in model order), as the printed figures merge e.g. RR and RNR.
    Returns the events grouped by what they share, in model order."""
    memo = {}

    def skey(n):
        """Structural key and size of the subtree under n."""
        if n.uid not in memo:
            subs = [(lb, skey(c)) for lb, c in n.kids]
            k = (n.kind, n.shape, tuple(n.lines), n.key, tuple((lb, kk) for lb, (kk, _) in subs))
            memo[n.uid] = (k, (n.kind != "term") + sum(sz_ for _, (_, sz_) in subs))
        return memo[n.uid]

    order = {on: i for i, (on, _) in enumerate(events)}
    where = {}
    for on, h in events:
        for n in walk(h):
            k, size_ = skey(n)
            if n.kind != "term" and size_ >= SHARE_MIN:
                where.setdefault(k, set()).add(order[on])
    shareable = {k for k, idx in where.items() if max(idx) - min(idx) + 1 == len(idx)}

    canon, users, done = {}, {}, set()

    def visit(n, on):
        k, _ = skey(n)
        if n.kind == "term":
            return n
        c = canon.setdefault(k if k in shareable else (on, k), n)
        users.setdefault(c.uid, set()).add(on)
        if c.uid not in done:
            done.add(c.uid)
            c.kids = [(lb, visit(x, on)) for lb, x in c.kids]
        return c

    for on, h in events:
        visit(h, on)
    parent = {on: on for on, _ in events}

    def find(a):
        while parent[a] != a:
            parent[a] = parent[parent[a]]
            a = parent[a]
        return a

    for ons in users.values():
        ons = sorted(ons)
        for o in ons[1:]:
            parent[find(o)] = find(ons[0])
    groups = {}
    for on, h in events:
        groups.setdefault(find(on), []).append((on, h))
    return list(groups.values())


def build_state(model):
    events = build_events(model)
    groups = share_events(events)
    group_boxes([h for _, h in events])
    roots = {}  # uid -> Piece
    pieces = []
    for g in groups:
        pc = Piece([h for _, h in g], g[0][0])
        for _, h in g:
            roots[h.uid] = pc
        pieces.append(pc)
    limit = AREA_H - HEADER_H - 25
    changed = True
    while changed:
        changed = False
        owner = {}
        for pc in list(pieces):
            cut = layout_piece(pc, roots)
            if not cut and pc.height > limit:
                cut = [best_cut(pc, roots, limit)]
            # A node reached from two pieces must start a piece of its own;
            # only the first such node on each path, not everything below it.
            dup = set()
            for n in pc.nodes:
                if n.kind == "conn_out" or n in pc.heads:
                    continue
                if owner.setdefault(n.uid, pc) is not pc:
                    dup.add(n.uid)
            if dup:
                inner = {c.uid for n in pc.nodes if n.uid in dup for _, c in n.pkids}
                cut += [n for n in pc.nodes if n.uid in dup and n.uid not in inner]
            for c in cut:
                if c.uid not in roots:
                    np_ = Piece(c, pc.event)
                    roots[c.uid] = np_
                    pieces.append(np_)
                    changed = True
    return events, pieces, roots


def paginate(events, pieces, roots):
    """Place pieces on pages. Event columns go along the top row under the
    bus, in model order. Each continuation follows its source in reading
    order and goes wherever it fits on the current page, preferring the
    space under shorter columns, so the top row stays free for events."""
    seq, seen = [], set()

    def emit(pc):
        if id(pc) in seen:
            return
        seen.add(id(pc))
        seq.append(pc)
        stubs = sorted((n for n in pc.nodes if n.kind == "conn_out"),
                       key=lambda n: (n.top, n.lane))
        for n in stubs:
            q = roots[n.ref.uid]
            if id(q) not in seen:
                q.src = pc
            emit(q)

    for pc in pieces:
        if not pc.cont:
            emit(pc)
    for pc in pieces:  # anything no event leads to still gets a page
        emit(pc)

    # Room left after the margins and the bus's off-page connector.
    usable = AREA_W - 2 * PIECE_GAP - CONN_H - 50
    limit = AREA_H - HEADER_H - 25

    def new_page():
        return {"pieces": [], "sky": [(0.0, usable, 0.0)], "ev_right": 0.0, "band": 0.0}

    def fit(pg, w, h, event, near=None):
        band = pg["band"]
        best = None
        for x in sorted({x0 for x0, _, _ in pg["sky"]} | {pg["ev_right"]}):
            if (event and x < pg["ev_right"]) or x + w > usable + 0.01:
                continue
            y = max((sh for x0, x1, sh in pg["sky"] if x0 < x + w - 0.01 and x < x1 - 0.01),
                    default=0.0)
            if event:
                if y > band + 0.01:
                    continue
                y = band
            if y + h > limit:
                continue
            # A continuation keeps out of the open part of the event row
            # when it can.
            blocks = int(y <= band + 0.01 and x + 0.01 >= pg["ev_right"])
            # and sits as close to its source as it can.
            dist = 0.0 if near is None else abs(x - near)
            score = (0, y, x) if event else (blocks, dist, y, x)
            if best is None or score < best[0]:
                best = (score, x, y)
        return None if best is None else best[1:]

    def new_band(pg, h):
        """Open a second (third...) row of events below everything on the
        page, fed by the bus. False if it would not fit."""
        top = max(sh for _, _, sh in pg["sky"]) + BAND_GAP
        if not pg["pieces"] or top + h > limit:
            return False
        pg["sky"] = [(0.0, usable, top)]
        pg["band"], pg["ev_right"] = top, 0.0
        return True

    def occupy(pg, x, w, top):
        sky = []
        for x0, x1, sh in pg["sky"]:
            if x1 <= x or x0 >= x + w:
                sky.append((x0, x1, sh))
                continue
            if x0 < x:
                sky.append((x0, x, sh))
            if x1 > x + w:
                sky.append((x + w, x1, sh))
        sky.append((x, x + w, top))
        pg["sky"] = sorted(sky)

    pages, page = [], None
    for pc in seq:
        w, h = pc.width + PIECE_GAP, pc.height
        src = getattr(pc, "src", None)
        near = src.px if src is not None and page and src in page["pieces"] else None
        spot = fit(page, w, h, not pc.cont, near) if page else None
        if spot is None and page and not pc.cont and new_band(page, h):
            spot = fit(page, w, h, True)
        if spot is None:
            page = new_page()
            pages.append(page)
            spot = fit(page, w, h, not pc.cont) or (0.0, 0.0)
        x, y = spot
        pc.px, pc.py = x, y
        pc.band_top = page["band"]
        occupy(page, x, w, y + h + 2 * PIECE_GAP)
        if not pc.cont:
            page["ev_right"] = x + w
        page["pieces"].append(pc)
    pages = [pg["pieces"] for pg in pages]

    for i, page in enumerate(pages, 1):
        for pc in page:
            pc.page = i
            pc.src_pages = set()
    for pc in seq:
        for n in pc.nodes:
            if n.kind == "conn_out":
                roots[n.ref.uid].src_pages.add(pc.page)
    letter = 0
    for page in pages:
        for pc in sorted(page, key=lambda q: (q.px, q.py)):
            if pc.cont:
                pc.letter = chr(ord("A") + letter) if letter < 26 else f"A{chr(ord('A') + letter - 26)}"
                letter += 1
    return pages


# ── drawing ──────────────────────────────────────────────────────────────


class Palette:
    def __init__(self):
        nodes, _, self.resources = rgs.load(PALETTE)
        self.refid = {n.labels[0]["text"]: n.refid for n in nodes.values() if n.labels}
        self.shape = {n.labels[0]["text"]: n.shape for n in nodes.values() if n.labels}


def draw_symbol(out, pal, n, ox, oy, sizes):
    node = rgs.Node()
    node.id = f"u{n.uid}"
    node.x, node.y, node.w, node.h = n.x + ox, n.y + oy, n.w, n.h
    node.refid = pal.refid.get(n.shape)
    node.shape = pal.shape.get(n.shape)
    lines = wrapped(n)
    inner = n.w * inner_share(n)
    th = len(lines) * LINE
    node.labels = [{
        "text": "\n".join(lines),
        "x": (n.w - inner) / 2,
        "y": (n.h - th) / 2 - TEXT * 0.2,
        "w": inner + 4,
        "size": TEXT,
    }]
    sizes += rgs.draw_nodes(out, {node.id: node}, pal.resources)


CIRCLE_R = 16.0


def circle(out, cxv, top, label, sizes):
    """In-page connector: a small circle with the continuation's letter."""
    cy = top + CIRCLE_R
    out.append(
        f'<circle cx="{fnum(cxv)}" cy="{fnum(cy)}" r="{fnum(CIRCLE_R)}" '
        'fill="#FFFFFF" stroke="#000000"/>'
    )
    out.append(
        f'<text x="{fnum(cxv)}" y="{fnum(cy + TEXT * 0.35)}" font-size="{fnum(TEXT)}" '
        f'text-anchor="middle">{esc(label)}</text>'
    )
    sizes.append(TEXT)


def connector(out, cxv, top, lines, sizes, down=True):
    w, h = CONN_W, CONN_H
    x0, x1, yb = cxv - w / 2, cxv + w / 2, top + h * 0.62
    out.append(
        f'<polygon points="{fnum(x0)},{fnum(top)} {fnum(x1)},{fnum(top)} '
        f'{fnum(x1)},{fnum(yb)} {fnum(cxv)},{fnum(top + h)} {fnum(x0)},{fnum(yb)}" '
        'fill="#FFFFFF" stroke="#000000"/>'
    )
    for i, t in enumerate(lines):
        out.append(
            f'<text x="{fnum(cxv)}" y="{fnum(top + 16 + i * LINE)}" font-size="{fnum(TEXT)}" '
            f'text-anchor="middle">{esc(t)}</text>'
        )
        sizes.append(TEXT)


def connector_right(out, left, cy, label, sizes):
    w, h = CONN_H, CONN_W
    xb = left + w * 0.62
    y0, y1 = cy - h / 2, cy + h / 2
    out.append(
        f'<polygon points="{fnum(left)},{fnum(y0)} {fnum(xb)},{fnum(y0)} '
        f'{fnum(left + w)},{fnum(cy)} {fnum(xb)},{fnum(y1)} {fnum(left)},{fnum(y1)}" '
        'fill="#FFFFFF" stroke="#000000"/>'
    )
    tx = left + w * 0.4
    out.append(
        f'<text x="{fnum(tx)}" y="{fnum(cy)}" font-size="{fnum(TEXT)}" text-anchor="middle" '
        f'dominant-baseline="central" transform="rotate(-90 {fnum(tx)} {fnum(cy)})">'
        f"{esc(label)}</text>"
    )
    sizes.append(TEXT)


def path(out, pts, arrow=True):
    d = "M " + " L ".join(f"{fnum(x)} {fnum(y)}" for x, y in pts)
    out.append(
        f'<path d="{d}" fill="none" stroke="#000000" stroke-width="1"'
        + (' marker-end="url(#arrow)"' if arrow else "") + "/>"
    )


def branch_label(out, pts, lb, sizes):
    if not lb:
        return
    (x0, y0), (x1, y1) = pts[0], pts[1]
    if abs(y1 - y0) > abs(x1 - x0):  # leaves downwards
        x, y, anchor = x0 + 5, y0 + 13, "start"
    else:
        x, y, anchor = x0 + 6, y0 - 5, "start"
    out.append(
        f'<text x="{fnum(x)}" y="{fnum(y)}" font-size="{fnum(TEXT)}" text-anchor="{anchor}" '
        f'stroke="#FFFFFF" stroke-width="3" paint-order="stroke">{esc(lb)}</text>'
    )
    sizes.append(TEXT)


def render_page(pal, model, pages, idx, roots):
    page = pages[idx - 1]
    out, sizes = [], []
    title = figure_title(model)
    subs = model.get("kind") == "subroutines"
    # Subroutines have no state symbol or bus: each starts on its own.
    events_page = any(not pc.cont for pc in page) and not subs

    oy0 = HEADER_H if events_page else 70.0
    right = max(pc.px + pc.width for pc in page)

    for pc in page:
        ox, oy = pc.px, oy0 + pc.py
        for s, t, lb, pts in pc.edges:
            q = [(a + ox, b + oy) for a, b in pts]
            path(out, q)
            if s.kind in ("decision", "loop", "loopt"):
                branch_label(out, q, lb, sizes)
        for n in pc.nodes:
            if n.kind == "conn_out":
                tgt = roots[n.ref.uid]
                if tgt.page == idx:
                    circle(out, cx(n) + ox, n.y + oy, tgt.letter, sizes)
                else:
                    connector(out, cx(n) + ox, n.y + oy, [f"Page {tgt.page}", tgt.letter], sizes)
            else:
                draw_symbol(out, pal, n, ox, oy, sizes)
        if pc.cont:
            r = pc.root
            if pc.src_pages == {idx}:
                circle(out, cx(r) + ox, oy, pc.letter, sizes)
                path(out, [(cx(r) + ox, oy + 2 * CIRCLE_R), (cx(r) + ox, r.y + oy)])
            else:
                connector(out, cx(r) + ox, oy, [f"Page {idx}", pc.letter], sizes)
                path(out, [(cx(r) + ox, oy + CONN_H), (cx(r) + ox, r.y + oy)])

    oy = oy0
    head_top = oy - 46.0
    if events_page:
        bus_y = oy - 28.0
        bands = {}
        for pc in page:
            if not pc.cont:
                bands.setdefault(pc.py, []).extend(cx(h) + pc.px for h in pc.heads)
        band_tops = sorted(bands)
        heads = sorted(bands[band_tops[0]])
        first = heads[0]

        def has_events(i):
            return any(not pc.cont for pc in pages[i - 1])

        prev_ev = next((i for i in range(idx - 1, 0, -1) if has_events(i)), None)
        next_ev = next((i for i in range(idx + 1, len(pages) + 1) if has_events(i)), None)
        sym_y = bus_y - 30 - 48
        if prev_ev is None:
            st = N("term", [state_label(model["state"])], "State")
            st.w, st.h = BOX_W, 48.0
            st.x, st.y = first - BOX_W / 2, sym_y
            draw_symbol(out, pal, st, 0, 0, sizes)
            path(out, [(first, sym_y + 48), (first, bus_y)], arrow=False)
            sym_cy = sym_y + 24
        else:
            connector(out, first, sym_y - 8, [f"Page {idx}"], sizes)
            path(out, [(first, sym_y - 8 + CONN_H), (first, bus_y)], arrow=False)
            sym_cy = sym_y + 20
        for bt in band_tops:
            by = bus_y + bt
            for hx in bands[bt]:
                path(out, [(hx, by), (hx, oy + bt)])
        left_x = min(pc.px for pc in page)
        tw = rgs.est_width(title, TITLE_SIZE)
        if first - CONN_W / 2 - left_x > tw + 40:
            # Continuations on the left leave room above them.
            title_x = left_x + tw / 2
        else:
            title_x = max((left_x + right) / 2, first + BOX_W / 2 + 30 + tw / 2)
        end = max(right + 20, title_x + tw / 2 + 20)
        if len(band_tops) > 1:
            # Further rows hang off a trunk down the right-hand side.
            path(out, [(first, bus_y), (end, bus_y), (end, bus_y + band_tops[-1])], arrow=False)
            for bt in band_tops[1:]:
                path(out, [(end, bus_y + bt), (min(bands[bt]), bus_y + bt)], arrow=False)
        if next_ev is not None:
            path(out, [(first, bus_y), (end, bus_y), (end, sym_cy), (end + 24, sym_cy)])
            connector_right(out, end + 24, sym_cy, f"Page {next_ev}", sizes)
            right = end + 24 + CONN_H
        elif len(band_tops) > 1:
            right = end
        else:
            path(out, [(first, bus_y), (heads[-1], bus_y)], arrow=False)
        head_top = sym_cy - TITLE_SIZE
        title_y = sym_cy + TITLE_SIZE * 0.35
    else:
        title_x = max(right / 2, rgs.est_width(title, TITLE_SIZE) / 2)
        title_y = 30.0
        head_top = 0.0
    out.append(
        f'<text x="{fnum(title_x)}" y="{fnum(title_y)}" font-size="{fnum(TITLE_SIZE)}" '
        f'text-anchor="middle">{esc(title)}</text>'
    )
    sizes.append(TITLE_SIZE)
    right = max(right, title_x + rgs.est_width(title, TITLE_SIZE) / 2)

    bottom = max(pc.py + pc.height for pc in page) + oy
    min_x, min_y = -PIECE_GAP, head_top - 20
    w = max(right + PIECE_GAP - min_x, 1.0)
    h = bottom + 20 - min_y
    # Fixed scale and the full A4 width, so text is the same size in every
    # figure however it is displayed; the height is trimmed to the content.
    margin = PAGE_MARGIN_MM / MM_PER_UNIT
    vb_w = PAGE_W_MM / MM_PER_UNIT
    vb_h = h + 2 * margin
    vb_x, vb_y = min_x - margin, min_y - margin
    overflow = w > AREA_W + 1 or h > AREA_H + 1
    svg = [
        f'<svg xmlns="{rgs.SVGNS}" width="{fnum(PAGE_W_MM)}mm" height="{fnum(vb_h * MM_PER_UNIT)}mm" '
        f'viewBox="{fnum(vb_x)} {fnum(vb_y)} {fnum(vb_w)} {fnum(vb_h)}" '
        f'font-family="{rgs.FONT_FAMILY}">',
        rgs.ARROW_DEFS,
        f'<rect x="{fnum(vb_x)}" y="{fnum(vb_y)}" width="{fnum(vb_w)}" '
        f'height="{fnum(vb_h)}" fill="#FFFFFF"/>',
    ] + out + ["</svg>"]
    return "\n".join(svg) + "\n", min(sizes), overflow, (w, h)


# ── checks ───────────────────────────────────────────────────────────────


def model_paths(model):
    """The transcription's paths, as comparable tuples. Decisions compare by
    what they test, as they are drawn."""
    pred = {k: d["predicate"] for k, d in model["decisions"].items()}

    def steps(path):
        out = []
        for s in path:
            if "action" in s:
                out.append(("a", s["action"], s["kind"]))
            elif "decision" in s:
                out.append(("d", pred[s["decision"]], s["branch"]))
            else:
                out.append(("l", s["loop_while"], tuple(steps(s["body"]))))
        return out
    return sorted((t["on"], tuple(steps(t["path"])), t["next"]) for t in model["transitions"])


def drawn_paths(events, roots, model):
    """Every path through the drawn symbols, following connectors."""
    found = []

    def step_of(n):
        if n.kind == "box":
            return list(n.steps)
        return []

    def go(n, acc, on):
        if n.kind == "conn_out":
            go(n.ref, acc, on)
            return
        if n.kind in ("term", "ret"):
            found.append((on, tuple(acc), n.next_state))
            return
        if getattr(n, "loop_end", None) is not None:
            body, b = [], n
            while b is not n.loop_end:
                body += b.steps
                b = b.kids[0][1]  # the model's chain, whatever page it is on
            acc = acc + [("l", n.loop_end.loop_test, tuple(body))]
            for lb, c in n.loop_end.pkids:
                go(c, acc, on)
            return
        acc = acc + step_of(n)
        if n.kind == "loop":
            body, b = [], n.body
            while b is not None:
                body += b.steps
                b = b.kids[0][1] if b.kids else None
            acc = acc + [("l", n.loop_test, tuple(body))]
            for lb, c in n.pkids:
                go(c, acc, on)
            return
        for lb, c in n.pkids:
            if n.kind == "decision":
                go(c, acc + [("d", n.key[1], lb)], on)
            else:
                go(c, acc, on)

    for on, h in events:
        go(h, [], on)
    return sorted(found)


def check(model, events, pieces, roots, pages, results):
    errors, notes = [], []
    want, got = model_paths(model), drawn_paths(events, roots, model)
    if want != got:
        missing = [p for p in want if p not in got]
        extra = [p for p in got if p not in want]
        errors.append(f"drawn paths differ from the transcription: "
                      f"{len(missing)} missing, {len(extra)} extra")
    for i, page in enumerate(pages, 1):
        svg, min_size, overflow, (w, h) = results[i - 1]
        pt = min_size * MM_PER_UNIT / PT_MM
        if pt < MIN_FONT_PT - 1e-6:
            errors.append(f"page {i}: text {pt:.1f} pt")
        if overflow:
            errors.append(f"page {i}: content {w:.0f}x{h:.0f} exceeds the page")
        for pc in page:
            for s_, t_, _lb, pts in pc.edges:
                segs = list(zip(pts, pts[1:]))
                for k, ((x0, y0), (x1, y1)) in enumerate(segs):
                    for m in pc.nodes:
                        if (m is s_ and k == 0) or (m is t_ and k == len(segs) - 1):
                            continue
                        sx0, sx1 = sorted((x0, x1))
                        sy0, sy1 = sorted((y0, y1))
                        if sx0 < m.x + m.w - 1 and m.x + 1 < sx1 + 0.01 and sy0 < m.y + m.h - 1 and m.y + 1 < sy1 + 0.01:
                            errors.append(f"page {i}: a line crosses '{' '.join(m.lines)[:30]}' in {pc.event}")
            boxes = [(n.x, n.y, n.w, n.h) for n in pc.nodes]
            for a in range(len(boxes)):
                for b in range(a + 1, len(boxes)):
                    if rgs.rects_intersect(boxes[a], boxes[b]):
                        errors.append(f"page {i}: symbols overlap in {pc.event}")
    for pc in pieces:
        if pc.cont:
            notes.append(f"{pc.event}: continued on page {pc.page} ({pc.letter}) "
                         f"from '{' '.join(pc.root.lines)[:40]}'")
    return errors, notes


# ── driver ───────────────────────────────────────────────────────────────


def layout_dump(model, pages, roots):
    """Everything the layout decided, as plain data: a porting oracle (the
    C# backend must reproduce it exactly) and a debugging aid."""
    r = lambda v: round(v + 0.0, 2)  # noqa: E731
    out = {"figure_title": figure_title(model), "pages": []}
    for i, page in enumerate(pages, 1):
        pcs = []
        for pc in page:
            index = {n.uid: k for k, n in enumerate(pc.nodes)}
            pcs.append({
                "heads": [" ".join(h.lines) for h in pc.heads],
                "cont": pc.cont, "letter": pc.letter,
                "x": r(pc.px), "y": r(pc.py), "width": r(pc.width), "height": r(pc.height),
                "nodes": [{
                    "kind": n.kind, "shape": n.shape, "lines": wrapped(n) if n.kind != "conn_out" else [],
                    "x": r(n.x), "y": r(n.y), "w": r(n.w), "h": r(n.h),
                    "to": (None if n.kind != "conn_out" else
                           {"page": roots[n.ref.uid].page, "letter": roots[n.ref.uid].letter}),
                } for n in pc.nodes],
                "edges": [{
                    "from": index[a.uid], "to": index.get(b.uid), "label": lb,
                    "points": [[r(x), r(y)] for x, y in pts],
                } for a, b, lb, pts in pc.edges],
            })
        out["pages"].append({"page": i, "pieces": pcs})
    return out


def render_state(yaml_path, out_dir, pal, dump_dir=None):
    model = read_sdl_yaml(yaml_path)
    events, pieces, roots = build_state(model)
    pages = paginate(events, pieces, roots)
    results = [render_page(pal, model, pages, i, roots) for i in range(1, len(pages) + 1)]
    errors, notes = check(model, events, pieces, roots, pages, results)
    if dump_dir is not None:
        import json
        dump_dir.mkdir(parents=True, exist_ok=True)
        (dump_dir / f"{yaml_path.name[:-9]}.layout.json").write_text(
            json.dumps(layout_dump(model, pages, roots), indent=1, sort_keys=True) + "\n")
    fig = re.search(r"figure:\s*(\S+)", yaml_path.read_text())
    fig = fig.group(1) if fig else yaml_path.stem
    written = []
    out_dir.mkdir(parents=True, exist_ok=True)
    for i, (svg, *_rest) in enumerate(results):
        name = f"{fig}{chr(ord('a') + i)}.svg"
        (out_dir / name).write_text(svg)
        written.append(name)
    # Pages left over from a longer earlier run of this figure.
    for old in sorted(out_dir.glob(f"{fig}?.svg")):
        if old.name not in written:
            old.unlink()
    return fig, model, written, errors, notes


def update_doc(doc, fig, model, written, out_dir):
    """Rewrite one figure's entries in a markdown document: the run of
    image-plus-caption entries for, e.g., Figure C4.5 becomes one entry per
    generated page. Line endings are kept."""
    raw = doc.read_bytes().decode()
    nl = "\r\n" if "\r\n" in raw else "\n"
    num = re.escape(fig.replace("figc", "C"))
    entry = (rf"!\[Figure {num}[a-z]?[ .][^\]]*\]\([^)]*\){nl}{nl}"
             rf"\*\*Figure {num}[a-z]?[ .][^*]*\*\*(?:{nl}{nl})?")
    m = re.search(rf"(?:{entry})+", raw)
    if not m:
        raise SystemExit(f"{doc}: no entries for Figure {fig}")
    rel = Path(*[".."] * len(doc.resolve().parent.relative_to(REPO).parts)) / out_dir.relative_to(REPO)
    label = fig.replace("figc", "C")
    out = []
    for i, page in enumerate(written):
        cap = f"Figure {label}{page[-5]} {figure_title(model)}."
        alt = cap[:-1]
        if i:
            cap += " (Continued)"
            alt += " (Continued)"
        out.append(f"![{alt}]({(rel / page).as_posix()}){nl}{nl}**{cap}**{nl}{nl}")
    new = raw[:m.start()] + "".join(out) + raw[m.end():]
    if new != raw:
        doc.write_bytes(new.encode())


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("states", nargs="*", help="yaml stems, e.g. timer_recovery")
    ap.add_argument("-o", "--out", type=Path, help="output directory")
    ap.add_argument("--doc", type=Path, help="markdown document whose figure entries to rewrite")
    ap.add_argument("--layout-json", type=Path, help="also write each figure's layout as JSON here")
    args = ap.parse_args()
    ydir = REPO / "spec-sdl" / "v2.2-errata" / "data-link" / "yaml"
    out_dir = (args.out or REPO / "spec-sdl" / "v2.2-errata" / "data-link" / "svg" / "pages").resolve()
    stems = args.states or sorted(p.name[:-9] for p in ydir.glob("*.sdl.yaml"))
    pal = Palette()
    rc = 0
    for stem in stems:
        fig, model, written, errors, notes = render_state(ydir / f"{stem}.sdl.yaml", out_dir, pal,
                                                          args.layout_json)
        if args.doc:
            update_doc(args.doc, fig, model, written, out_dir)
        print(f"{stem}: {len(written)} pages ({written[0]}..{written[-1]})")
        for n in notes:
            print(f"  note: {n}")
        for e in errors:
            print(f"  error: {e}", file=sys.stderr)
            rc = 1
    return rc


if __name__ == "__main__":
    sys.exit(main())
