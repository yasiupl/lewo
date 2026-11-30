"""Graf gałęzi jednego aktu, jak `git log --graph --date-order`.

Gałąź `prawo` to kolumna 0. Każdy proces legislacyjny to osobny tor: odchodzi od wersji aktu
obowiązującej w dniu wniesienia projektu, ma węzły etapów (projekt, uchwalenie, Senat, Prezydent)
i wraca do kolumny 0 scaleniem w dniu wejścia w życie albo kończy się wetem lub zastąpieniem.

Wynik to wiersze (do HTML) i SVG z liniami torów, wyrównane do stałej wysokości wiersza.
"""
from __future__ import annotations

import heapq
from dataclasses import dataclass, field
from typing import Optional


@dataclass
class Node:
    id: str
    date: str
    lane: Optional[str]          # None = gałąź prawo, inaczej klucz procesu
    label: str
    href: str
    kind: str = "commit"         # commit | tj | planned | stage | veto | superseded | today
    chips: list = field(default_factory=list)   # [(klasa, tekst, href|None)]
    parents: list = field(default_factory=list)
    seq: int = 0


@dataclass
class Lane:
    key: str
    state: str                   # merged | changes_requested | superseded | open
    title: str
    nodes: list                  # id węzłów od najstarszego
    base: Optional[str]          # id węzła prawo, od którego tor odchodzi
    merge: Optional[str]         # id węzła prawo, w który tor wchodzi
    col: int = 0
    broken: bool = False         # długie oczekiwanie na wejście w życie: tor przerwany, wraca krótkim odcinkiem
    col2: int = 0                # kolumna odcinka scalenia (dla toru przerwanego)


def build(main: list[Node], lanes: list[Lane], extra: dict[str, Node], today: str) -> dict:
    """main: węzły gałęzi prawo od najstarszego; extra: węzły torów (id -> Node)."""
    nodes = {n.id: n for n in main}
    for i, n in enumerate(main):
        n.seq = i
        n.parents = [main[i - 1].id] if i else []
    nodes.update(extra)
    for ln in lanes:
        prev = ln.base
        for j, nid in enumerate(ln.nodes):
            nodes[nid].seq = j
            nodes[nid].parents = [prev] if prev else []
            prev = nid
        if ln.merge:
            nodes[ln.merge].parents.append(ln.nodes[-1])

    # kolejność od najnowszego: węzeł wychodzi, gdy wyszły już wszystkie jego dzieci (topologicznie),
    # a spośród gotowych – najpóźniejsza data (jak --date-order)
    children: dict[str, set] = {k: set() for k in nodes}
    for n in nodes.values():
        for p in n.parents:
            children[p].add(n.id)
    pending = {k: len(v) for k, v in children.items()}

    def key(n: Node):
        return (_neg(n.date), 0 if n.lane is None else 1, -n.seq, n.id)
    heap = [key(n) for n in nodes.values() if pending[n.id] == 0]
    heapq.heapify(heap)
    order = []
    done: set = set()
    while heap or len(order) < len(nodes):
        if not heap:
            # cykl (niezgodne daty torów): wypuść najnowszy z pozostałych węzłów, żeby graf powstał w całości
            heapq.heappush(heap, min(key(n) for n in nodes.values() if n.id not in done))
        nid = heapq.heappop(heap)[-1]
        if nid in done:
            continue
        done.add(nid)
        order.append(nodes[nid])
        for p in nodes[nid].parents:
            pending[p] -= 1
            if pending[p] == 0 and p not in done:
                heapq.heappush(heap, key(nodes[p]))

    # wiersz „dziś” między wersjami zaplanowanymi a obowiązującymi
    rows: list[Node] = []
    marked = False
    for n in order:
        if not marked and n.date <= today and any(m.date > today for m in rows):
            rows.append(Node("today", today, None, "dziś", "", kind="today"))
            marked = True
        rows.append(n)
    row = {n.id: i for i, n in enumerate(rows)}

    # tory: przedział wierszy od scalenia (lub ostatniego etapu) do bazy (lub pierwszego etapu)
    cols: list[list[tuple[int, int]]] = [[]]
    spans = []
    for ln in lanes:
        r = [row[x] for x in ln.nodes]
        top = row[ln.merge] if ln.merge and not ln.broken else min(r)
        bottom = row[ln.base] if ln.base else max(r)
        spans.append((top, bottom, ln, "col"))
        if ln.merge and ln.broken:
            spans.append((row[ln.merge], row[ln.merge] + 1, ln, "col2"))

    def place(top, bottom):
        c = 1
        while True:
            if c >= len(cols):
                cols.append([])
            if all(bottom <= t or top >= b for t, b in cols[c]):
                cols[c].append((top, bottom))
                return c
            c += 1
    for top, bottom, ln, attr in sorted(spans, key=lambda s: (s[0], s[1])):
        setattr(ln, attr, place(top, bottom))
    return {"rows": rows, "row": row, "lanes": lanes, "ncols": max(1, len(cols))}


def _neg(d: str) -> tuple:
    return tuple(-int(x) for x in d.split("-"))


COLOR = {"merged": "var(--lane)", "changes_requested": "var(--red)", "superseded": "var(--mute)",
         "open": "var(--red)", "approved": "var(--red)"}


def svg(g: dict, H: int = 34, W: int = 14, start: int = 0, end: Optional[int] = None) -> tuple[str, int]:
    """SVG torów i węzłów dla wierszy [start, end). Zwraca (svg, szerokość)."""
    end = len(g["rows"]) if end is None else min(end, len(g["rows"]))
    rows = g["rows"]
    n = end
    width = 12 + g["ncols"] * W
    x = lambda c: 10 + c * W  # noqa: E731
    y = lambda r: r * H + H / 2  # noqa: E731
    row = g["row"]
    out = []
    # gałąź prawo
    mains = [i for i, nd in enumerate(g["rows"]) if nd.lane is None and nd.kind != "today"]
    for a, b in zip(mains, mains[1:]):
        if a >= n:
            break
        dash = ' stroke-dasharray="3 4"' if g["rows"][a].kind == "planned" else ""
        out.append(f'<path d="M{x(0)} {y(a)}V{y(b)}" stroke="var(--ink)" stroke-width="2.5"{dash}/>')
    for ln in g["lanes"]:
        c, col = ln.col, COLOR.get(ln.state, "var(--lane)")
        rs = [row[i] for i in ln.nodes]
        d = []
        first = max(rs)                  # najstarszy etap = najniższy wiersz
        if ln.base:
            b = row[ln.base]
            d.append(f"M{x(0)} {y(b)}C{x(0)} {y(b) - H * .6} {x(c)} {y(b) - H * .4} {x(c)} {y(b) - H}V{y(first)}")
        else:
            d.append(f"M{x(c)} {y(first) + H * .5}V{y(first)}")
        top = min(rs)
        d.append(f"M{x(c)} {y(first)}V{y(top)}")
        out.append(f'<path d="{"".join(d)}" stroke="{col}" stroke-width="2" fill="none"/>')
        if ln.merge and ln.broken:
            # przerwa: krótki odcinek w górę ze strzałką, a przy wejściu w życie krótki odcinek do gałęzi prawo
            t = y(top)
            out.append(f'<path d="M{x(c)} {t}V{t - H * .55}M{x(c) - 3.5} {t - H * .35}L{x(c)} {t - H * .6}L{x(c) + 3.5} {t - H * .35}" '
                       f'stroke="{col}" stroke-width="2" fill="none" stroke-dasharray="3 3" stroke-linecap="round"/>')
            m, c2 = row[ln.merge], ln.col2
            out.append(f'<path d="M{x(c2)} {y(m) + H * 1.0}V{y(m) + H * .8}C{x(c2)} {y(m) + H * .4} {x(0)} {y(m) + H * .6} {x(0)} {y(m)}" '
                       f'stroke="{col}" stroke-width="2" fill="none" stroke-dasharray="4 3"/>')
        elif ln.merge:
            m = row[ln.merge]
            out.append(f'<path d="M{x(c)} {y(top)}V{y(m) + H}C{x(c)} {y(m) + H * .4} {x(0)} {y(m) + H * .6} {x(0)} {y(m)}" '
                       f'stroke="{col}" stroke-width="2" fill="none" stroke-dasharray="4 3"/>')
    # węzły
    for i, nd in enumerate(rows[:end]):
        if i < start:
            continue
        if nd.kind == "today":
            out.append(f'<path d="M0 {y(i)}H{width}" stroke="var(--red)" stroke-width="1" stroke-dasharray="2 3"/>')
            continue
        lane = next((ln for ln in g["lanes"] if ln.key == nd.lane), None)
        cx, cy = x(lane.col if lane else 0), y(i)
        col = COLOR.get(lane.state, "var(--lane)") if lane else "var(--ink)"
        if nd.kind == "veto":
            out.append(f'<circle cx="{cx}" cy="{cy}" r="7" fill="var(--bg)"/><path d="M{cx - 4} {cy - 4}l8 8M{cx + 4} {cy - 4}l-8 8" '
                       f'stroke="var(--red)" stroke-width="2.5" stroke-linecap="round"/>')
        elif nd.kind == "superseded":
            out.append(f'<circle cx="{cx}" cy="{cy}" r="5" fill="var(--bg)" stroke="{col}" stroke-width="2"/>'
                       f'<path d="M{cx - 3.5} {cy + 3.5}l7 -7" stroke="{col}" stroke-width="2"/>')
        elif nd.kind == "stage":
            out.append(f'<circle cx="{cx}" cy="{cy}" r="4.5" fill="var(--bg)" stroke="{col}" stroke-width="2"/>')
        elif nd.kind == "planned":
            out.append(f'<circle cx="{cx}" cy="{cy}" r="5.5" fill="var(--bg)" stroke="var(--ink)" stroke-width="2" stroke-dasharray="2.5 2"/>')
        elif nd.kind == "tj":
            out.append(f'<rect x="{cx - 5.5}" y="{cy - 5.5}" width="11" height="11" rx="2" fill="var(--bg)" stroke="var(--ink)" stroke-width="2.5"/>')
        else:
            out.append(f'<circle cx="{cx}" cy="{cy}" r="5.5" fill="var(--ink)"/>')
    h = (end - start) * H
    return (f'<svg class="gsvg" width="{width}" height="{h}" viewBox="0 {start * H} {width} {h}" aria-hidden="true" '
            f'focusable="false">{"".join(out)}</svg>', width)
