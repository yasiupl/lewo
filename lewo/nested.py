"""Nowelizacja nowelizacji (§ 91 ZTP): zmiany ustawy zmieniającej przed jej wejściem w życie.

Ustawa B może zmienić ustawę zmieniającą A w okresie vacatio legis: przesunąć termin wejścia w życie
(art. o wejściu w życie), uchylić punkt, nadać punktowi nowe brzmienie albo zmienić tekst, który punkt A
wprowadza do ustawy zmienianej („w art. 1 w pkt 34, w art. 145l ust. 1 otrzymuje brzmienie: …”).

Zamiast osobnych reguł dla każdej postaci takiej zmiany stosujemy B do tekstu A tymi samymi regułami
parsera i tym samym silnikiem zmian (apply.py), a dopiero tak zmieniony tekst A parsujemy jako ustawę
zmieniającą ustawy śledzone. Dzięki temu termin wejścia w życie i treść zmian pochodzą z A w brzmieniu,
w jakim weszła w życie.

Tekst A to linie z textify. Jednostki A (art., ust., pkt, lit., tiret) rozpoznajemy po oznaczeniach na
początku linii poza cudzysłowem; bloki „…” należą do jednostki, która je otwiera.
"""
from __future__ import annotations

import copy
import dataclasses
import re
from typing import Optional

from . import eli
from .apply import append_at_end, apply_op
from .model import Address, OpKind, Operation, Unit, UnitType
from .parser import NUM, AmendmentParser, boundary
from .textify import text_to_lines
from .tree import parse_units, render_unit

LEVEL = {UnitType.ART: 0, UnitType.PAR: 1, UnitType.UST: 1, UnitType.PKT: 2, UnitType.LIT: 3,
         UnitType.TIR: 4, UnitType.TIR2: 5}
RX = [
    (UnitType.ART, re.compile(rf"^(Art\.\s*({NUM})\.\s*)(.*)$")),
    (UnitType.UST, re.compile(rf"^(({NUM})\.\s+)(.*)$")),
    (UnitType.PKT, re.compile(rf"^(({NUM})\)\s*)(.*)$")),
    (UnitType.LIT, re.compile(r"^(([a-z]{1,3})\)\s*)(.*)$")),
    (UnitType.TIR2, re.compile(r"^(()[–−-]\s+[–−-]\s+)(.*)$")),
    (UnitType.TIR, re.compile(r"^(()[–−-]\s+)(.*)$")),
]
RX_UST_AFTER_ART = re.compile(rf"^(({NUM})\.\s+)(.*)$")


@dataclasses.dataclass
class Node:
    type: UnitType
    label: str
    start: int
    level: int
    prefix: str = ""                 # tekst przed oznaczeniem w tej samej linii („Art. 22. ” przed „1.”)
    end: int = -1
    children: list = dataclasses.field(default_factory=list)


def index(lines: list[str]) -> list[Node]:
    """Drzewo jednostek A: lista artykułów z dziećmi i zakresami linii [start, end]."""
    arts: list[Node] = []
    order: list[Node] = []
    stack: list[Node] = []
    bal = 0
    for i, raw in enumerate(lines):
        line = raw.strip()
        structural = bal <= 0 and line and not line.startswith("„")
        bal = max(bal + line.count("„") - line.count("”"), 0)
        if not structural:
            continue
        for t, rx in RX:
            m = rx.match(line)
            if not m:
                continue
            if t is not UnitType.ART and not stack:
                break
            lvl = LEVEL[t]
            while stack and stack[-1].level >= lvl:
                stack.pop()
            label = m.group(2)
            if t in (UnitType.TIR, UnitType.TIR2):
                label = str(1 + sum(1 for c in stack[-1].children if c.type is t))
            node = Node(t, label, i, lvl)
            (stack[-1].children if stack else arts).append(node)
            order.append(node)
            stack.append(node)
            if t is UnitType.ART:
                m2 = RX_UST_AFTER_ART.match(m.group(3))
                if m2:
                    u = Node(UnitType.UST, m2.group(2), i, LEVEL[UnitType.UST], prefix=m.group(1))
                    node.children.append(u)
                    order.append(u)
                    stack.append(u)
            break
    for k, n in enumerate(order):
        nxt = next((o for o in order[k + 1:] if o.level <= n.level and o.start > n.start), None)
        n.end = (nxt.start - 1) if nxt else len(lines) - 1
    for n in order:                       # dziecko nie wychodzi poza rodzica
        for c in n.children:
            c.end = min(c.end, n.end)
    return arts


def locate(arts: list[Node], segs) -> Optional[Node]:
    nodes, found = arts, None
    for sg in segs:
        t = UnitType.UST if sg.type is UnitType.PAR else sg.type
        cand = [n for n in nodes if (n.type is t or (t is UnitType.UST and n.type is UnitType.PAR)) and n.label == sg.num]
        if not cand:                        # „art. 23 pkt 4” przy artykule z ustępami: szukamy głębiej
            stack, cand = list(nodes), []
            while stack and not cand:
                n = stack.pop(0)
                if n.type is t and n.label == sg.num:
                    cand = [n]
                stack += n.children
        if not cand:
            return None
        found = cand[0]
        nodes = found.children
    return found


def _head_end(n: Node) -> int:
    """Ostatnia linia tekstu własnego jednostki (przed pierwszą podjednostką)."""
    firsts = [c.start for c in n.children if c.start > n.start]
    return (min(firsts) - 1) if firsts else n.end


def _blocks(lines: list[str], n: Node) -> list[tuple[int, int]]:
    out, i = [], n.start
    while i <= n.end:
        if lines[i].strip().startswith("„"):
            bal, j = 0, i
            while j <= n.end:
                bal += lines[j].count("„") - lines[j].count("”")
                if bal <= 0:
                    break
                j += 1
            out.append((i, min(j, n.end)))
            i = j + 1
        else:
            i += 1
    return out


def _sep(new: str) -> str:
    return "" if new[:1] in ",;.)" else " "


def _text_edit(text: str, op: Operation) -> Optional[str]:
    old, new = op.old or "", op.new or ""
    if op.kind is OpKind.REPLACE_TEXT:
        if old == "*" or old not in text:
            return None
        return text.replace(old, new)
    if op.kind is OpKind.DELETE_TEXT:
        if old == "*" or old not in text:
            return None
        out = text.replace(old, "")
        return re.sub(r" {2,}", " ", re.sub(r"\s+([,;.])", r"\1", out))
    if op.kind is OpKind.INSERT_TEXT:
        if op.scope == "na końcu":
            return append_at_end(text, new)
        if not old or old not in text:
            return None
        if op.scope == "przed":
            return text.replace(old, new + " " + old, 1)
        return text.replace(old, old + _sep(new) + new, 1)
    if op.kind is OpKind.REPLACE_PUNCT:
        m = re.search(r"([.;:,]?)\s*$", text)
        if (op.old or "") != m.group(1) and op.old:
            return None
        return text[:m.start()] + (op.new or "")
    return None


def _content_edit(lines: list[str], node: Node, op: Operation, b: int) -> Optional[list[str]]:
    """Zmiana tekstu wprowadzanego przez punkt A (adres po znaczniku IN)."""
    inner = Address(op.target.segs[b:])
    after = None
    if op.after is not None:
        ab = boundary(op.after.segs)
        after = Address(op.after.segs[ab:]) if ab is not None else None
    for s, e in _blocks(lines, node):
        block = [l.strip() for l in lines[s:e + 1]]
        first, last = block[0], block[-1]
        m = re.search(r"”([;,.]?)\s*$", last)
        suffix = m.group(1) if m else ""
        body = [first[1:]] + block[1:]
        body[-1] = re.sub(r"”[;,.]?\s*$", "", body[-1]) if len(body) > 1 else re.sub(r"”[;,.]?\s*$", "", body[0])
        base = Unit(seg=None, children=parse_units(body))
        root = None
        # „w pkt 2, w art. 193a § 1a pkt 2 …”, gdy punkt wprowadza tylko § 1a: adres bez początkowych jednostek
        for k in range(0, max(1, min(3, len(inner.segs)))):
            cand = copy.deepcopy(base)
            aft = Address(after.segs[k:]) if after is not None and len(after.segs) > k else after
            res = apply_op(cand, dataclasses.replace(op, target=Address(inner.segs[k:]), after=aft))
            if res.status in ("ok", "fuzzy"):
                root = cand
                break
        if root is None:
            continue
        out = [l.strip() for l in render_unit(root)]
        if not out:
            return None
        out[0] = "„" + out[0]
        out[-1] = out[-1] + "”" + suffix
        return lines[:s] + out + lines[e + 1:]
    # punkt bez bloku treści („w ust. 15 wyrazy „…” zastępuje się wyrazami „…””): zmiana wyrazów w jego tekście
    if op.kind in (OpKind.REPLACE_TEXT, OpKind.DELETE_TEXT, OpKind.INSERT_TEXT) and op.scope != "na końcu":
        text = re.sub(r"\s*\n\s*", " ", "\n".join(lines[node.start:node.end + 1]))
        out = _text_edit(text, op)
        if out is not None:
            return lines[:node.start] + [out] + lines[node.end + 1:]
    return None


def apply_ops(lines: list[str], ops: list[Operation]) -> tuple[list[str], int, list[str]]:
    """Stosuje operacje B do linii A. Zwraca (linie, liczba zastosowanych, opisy niezastosowanych)."""
    done, failed = 0, []
    i = 0
    while i < len(ops):
        op = ops[i]
        # „lit. b i c otrzymują brzmienie: „b) …”, „c) …”” – jedna treść dla kolejnych jednostek
        group = [op]
        while (i + len(group) < len(ops) and ops[i + len(group)].kind is op.kind is OpKind.REPLACE_UNIT
               and ops[i + len(group)].new == op.new and ops[i + len(group)].source_ref == op.source_ref):
            group.append(ops[i + len(group)])
        i += len(group)
        arts = index(lines)
        b = boundary(op.target.segs)
        try:
            new_lines = _apply_one(lines, arts, group, b)
        except Exception as e:  # noqa: BLE001
            new_lines = None
            failed.append(f"{op.source_ref}: {type(e).__name__}: {e}")
            continue
        if new_lines is None:
            failed.append(f"{op.source_ref}: {op.kind.value} {op.target}")
        else:
            lines = new_lines
            done += len(group)
    return lines, done, failed


def _apply_one(lines, arts, group, b) -> Optional[list[str]]:
    op = group[0]
    if b is not None:
        node = locate(arts, op.target.segs[:b - 1])
        return _content_edit(lines, node, op, b) if node else None
    if op.kind is OpKind.INSERT_UNIT:
        anchor = locate(arts, op.after.segs) if op.after else (locate(arts, op.target.segs) if op.target.segs else None)
        if anchor is None and op.target.segs:
            return None
        at = (anchor.end + 1) if anchor else len(lines)
        return lines[:at] + (op.new or "").split("\n") + lines[at:]
    nodes = [locate(arts, o.target.segs) for o in group]
    if not nodes or any(n is None for n in nodes):
        return None
    node = nodes[0]
    if op.kind is OpKind.REPLACE_UNIT:
        new = (op.new or "").split("\n")
        if op.scope and (op.scope.startswith("wprowadzenie") or op.scope.startswith("polecenie")):
            he = _head_end(node)
            m = next(rx for t, rx in RX if t is node.type).match(lines[node.start].strip()) if not node.prefix else None
            label = m.group(1) if m else node.prefix
            return lines[:node.start] + [label + " ".join(new)] + lines[he + 1:]
        if node.prefix:
            new[0] = node.prefix + new[0]
        return lines[:node.start] + new + lines[nodes[-1].end + 1:]
    if op.kind is OpKind.REPEAL_UNIT:
        if node.prefix:
            return None
        return lines[:node.start] + lines[node.end + 1:]
    if op.kind in (OpKind.REPLACE_TEXT, OpKind.DELETE_TEXT, OpKind.INSERT_TEXT, OpKind.REPLACE_PUNCT):
        head = op.scope and op.scope.startswith("wprowadzenie") or op.kind in (OpKind.REPLACE_PUNCT,) or op.scope == "na końcu"
        e = _head_end(node) if head else node.end
        text = "\n".join(lines[node.start:e + 1])
        out = _text_edit(text, op)
        if out is None:
            # wyrazy przełamane między liniami
            flat = re.sub(r"\s*\n\s*", " ", text)
            out = _text_edit(flat, op)
            if out is None:
                return None
        return lines[:node.start] + out.split("\n") + lines[e + 1:]
    return None


# ------------------------------------------------------------------ ustawy zmieniające A

def _targets_act(key: str, a_eli: str, b_year: str) -> bool:
    """Czy klucz celu z parsera B („ustawie z dnia … (Dz. U. poz. 1598, …)”) wskazuje akt A?"""
    _, y, pos = a_eli.split("/")
    m = re.search(r"\(Dz\.\s*U\.\s*(?:z\s+(\d{4})\s+r\.\s*)?(?:Nr\s+\d+,\s*)?poz\.\s*(\d+)", key)
    if not m:
        return False
    # pierwsza pozycja to ogłoszenie aktu; bez roku w cytacie rok = rok z daty w tytule („z dnia 16 czerwca 2023 r.”)
    td = re.search(r"z\s+dnia\s+\d{1,2}\s+\w+\s+(\d{4})\s+r\.", key)
    year = m.group(1) or (td.group(1) if td else b_year)
    return year == y and m.group(2) == pos


_MEMO: dict[str, tuple[list[str], list[dict]]] = {}


def act_lines(e: str) -> list[str]:
    meta = eli.act(e)
    kind, data = eli.act_text(e, meta)
    return text_to_lines(kind, data)


def last_entry(lines: list[str], prom: Optional[str]) -> Optional[str]:
    """Najpóźniejsza data wejścia w życie przepisów ustawy (z artykułu o wejściu w życie)."""
    from .entry import parse_entry
    try:
        r = parse_entry(lines, prom)
    except Exception:  # noqa: BLE001
        return None
    dates = [d for d in [r.main] + [d for _, d, _ in r.exceptions] if d]
    return max(dates) if dates else None


def patch(a_eli: str, lines: list[str], depth: int = 0) -> tuple[list[str], list[dict]]:
    """Tekst ustawy zmieniającej A po zmianach dokonanych przez ustawy B (w kolejności ogłoszenia)."""
    if a_eli in _MEMO:
        return _MEMO[a_eli]
    meta = eli.act(a_eli)
    amending = [r["id"] for r in eli.refs(meta, "Akty zmieniające") if r["id"].startswith("DU/")]
    log: list[dict] = []
    if not amending or depth > 1:
        return lines, log
    prom = meta.get("promulgation") or meta.get("announcementDate")
    dated = []
    for b in amending:
        try:
            mb = eli.act(b)
        except Exception:  # noqa: BLE001
            continue
        dated.append((mb.get("announcementDate") or "", b, mb))
    for ann, b, mb in sorted(dated):
        # § 91 ust. 2 ZTP: zmiana ustawy zmieniającej ma sens tylko przed wejściem w życie jej ostatnich przepisów
        last = last_entry(lines, prom)
        if last and ann and ann >= last:
            continue
        try:
            b_lines, _ = patch(b, act_lines(b), depth + 1)
            act = AmendmentParser().parse("\n".join(b_lines), mb["title"])
        except Exception as e:  # noqa: BLE001
            log.append({"eli": b, "error": f"{type(e).__name__}: {e}"})
            continue
        ops = [o for k, os_ in act.targets.items() if _targets_act(k, a_eli, b.split("/")[1]) for o in os_]
        if not ops:
            continue
        lines, n_ok, failed = apply_ops(list(lines), ops)
        log.append({"eli": b, "ops": len(ops), "ok": n_ok, "failed": failed[:20]})
    _MEMO[a_eli] = (lines, log)
    return lines, log
