"""Parsowanie tekstu aktu (jednolitego lub pierwotnego) do drzewa jednostek
redakcyjnych i renderowanie z powrotem do tekstu.

Format wejściowy: jedna jednostka na linię, tak jak w tekstach z ISAP/ELI
po ekstrakcji z PDF (np. pdftotext -layout + normalizacja). Linie bez
oznaczenia doklejane są do ostatniej otwartej jednostki (kontynuacja,
tabele). Znaczniki:
    Art. 27. 1. ...      artykuł (+ opcjonalnie pierwszy ustęp w tej linii)
    § 6. ...             paragraf (kodeksy, Ordynacja podatkowa)
    2. ...               ustęp
    3a) ...              punkt
    b) ...               litera
    – ...                tiret
    – – ...              podwójne tiret
Indeks górny zapisujemy jako 5[1] (zgodnie z § 89 ZTP w brzmieniu z 2026 r.).
"""
from __future__ import annotations

import re
from typing import Iterable, Optional

from .model import Seg, Unit, UnitType

NUM = r"\d+[a-ząćęłńóśźż]{0,3}(?:\[\d+[a-z]?\])?"

RX_ART = re.compile(rf"^Art\.\s*({NUM})\s?\.\s*(.*)$")
RX_PAR = re.compile(rf"^§\s*({NUM})\s?\.\s*(.*)$")
RX_UST = re.compile(rf"^({NUM})\.\s+(.*)$")
RX_PKT = re.compile(rf"^({NUM})\)\s*(.*)$")
RX_LIT = re.compile(r"^([a-z]{1,3}(?:\[\d+\])?)\)\s*(.*)$")
RX_TIR2 = re.compile(r"^[–-]\s+[–-]\s+(.*)$")
RX_TIR = re.compile(r"^[–-]\s+(.*)$")

# liczebnik słowny w nagłówkach kodeksów (KSIĘGA PIERWSZA, TYTUŁ WSTĘPNY, CZĘŚĆ OGÓLNA, DZIAŁ DRUGI)
ORDINAL = (r"(?i:wstępn[ya]|ogóln[ay]|szczególn[ay]|wojskow[ay]|końcow[ya]|pierwsz[ya]|drug[ia]|trzeci[a]?|"
           r"czwart[ya]|piąt[ya]|szóst[ya]|siódm[ya]|ósm[ya]|dziewiąt[ya]|dziesiąt[ya]|jedenast[ya]|dwunast[ya]|"
           r"trzynast[ya]|czternast[ya]|piętnast[ya])(?![a-ząćęłńóśźż])")
RX_HEAD = re.compile(r"^(DZIAŁ|Dział|Rozdział|Oddział|KSIĘGA|Księga|TYTUŁ|Tytuł|CZĘŚĆ|Część)\s+"
                     rf"([0-9IVXLC]+[a-z]*\b|{ORDINAL})\s*(?:\|\s*)?(.*)$")
RX_CW = re.compile(r"^@cw(?:\[(\^?\w+)\])?\s*(.*)$")
REPEALED = re.compile(r"^\((?:uchylony|uchylona|uchylone|skreślony)\)$")


RX_ZAL = re.compile(r"^(?:@zal\s+|Załącznik\s+nr\s+)(\S+?)\s*(?:\|\s*|[–-]\s+|$)(.*)$")


def _classify(line: str) -> Optional[tuple[UnitType, Optional[str], str]]:
    m = RX_ZAL.match(line)
    if m and (line.startswith("@zal") or len(line) < 400):
        return UnitType.ZAL, m.group(1), m.group(2)
    m = RX_ART.match(line)
    if m:
        return UnitType.ART, m.group(1), m.group(2)
    m = RX_PAR.match(line)
    if m:
        return UnitType.PAR, m.group(1), m.group(2)
    m = RX_UST.match(line)
    if m:
        return UnitType.UST, m.group(1), m.group(2)
    m = RX_PKT.match(line)
    if m:
        return UnitType.PKT, m.group(1), m.group(2)
    m = RX_LIT.match(line)
    if m:
        return UnitType.LIT, m.group(1), m.group(2)
    m = RX_TIR2.match(line)
    if m:
        return UnitType.TIR2, None, m.group(1)
    m = RX_TIR.match(line)
    if m:
        return UnitType.TIR, None, m.group(1)
    return None


def _set_text(u: Unit, text: str) -> None:
    text = text.strip()
    if REPEALED.match(text):
        u.repealed = True
        u.text = ""
    else:
        u.text = text


RX_GLUED_ART = re.compile(r"(?<=[.)])\s*(?=Art\.\s*\d+[a-z]*(?:\[\d+\])?\.\s)")


def _presplit(lines: Iterable[str]) -> list[str]:
    """Rozdziela artykuły sklejone w źródle: '… (uchylony)Art. 37. (uchylony) Art. 38. 1. …' albo
    '1. … ustawy. Art. 26. 1. Osoby prawne …' (CIT, Dz.U. 2022 poz. 2587). Nie dotyczy cytatów („…)."""
    out = []
    for raw in lines:
        line = raw.strip()
        if not line.startswith("„") and RX_GLUED_ART.search(line, 1):
            parts = RX_GLUED_ART.split(line)
            out += [p.strip() for p in parts if p.strip()]
        else:
            out.append(line)
    return out


def parse_units(lines: Iterable[str]) -> list[Unit]:
    """Parsuje ciąg linii do listy jednostek najwyższego poziomu."""
    lines = _presplit(lines)
    root = Unit(seg=None)
    stack: list[tuple[Unit, int]] = [(root, -1)]
    tiret_counter: dict[int, int] = {}

    def push(t: UnitType, num: Optional[str], text: str) -> Unit:
        while stack[-1][1] >= t.depth:
            stack.pop()
        parent = stack[-1][0]
        if num is None:  # tiret: numer porządkowy w obrębie rodzica
            key = id(parent) * 10 + t.depth
            tiret_counter[key] = tiret_counter.get(key, 0) + 1
            num = str(tiret_counter[key])
        u = Unit(seg=Seg(t, num))
        _set_text(u, text)
        parent.children.append(u)
        stack.append((u, t.depth))
        return u

    pending_head: list[str] = []
    for raw in lines:
        line = raw.strip()
        if not line or line.startswith("@dup"):
            continue
        mh = RX_HEAD.match(line)
        if mh:
            pending_head.append(f"{mh.group(1)} {mh.group(2)} | {mh.group(3).strip()}".rstrip(" |"))
            continue
        mc = RX_CW.match(line)
        if mc:
            want = mc.group(1)
            # część wspólna: właściciel = jednostka danego typu albo rodzic ostatniego wyliczenia
            idx = len(stack) - 1
            if want and want.startswith("^"):
                # rodzic najbliższej jednostki typu want[1:]
                while idx > 0 and (stack[idx][0].seg is None or stack[idx][0].seg.type.value != want[1:]):
                    idx -= 1
                if idx == 0:
                    # brak takiej jednostki (np. tabela w załączniku): to zwykła kontynuacja tekstu
                    cur = stack[-1][0]
                    cur.text = (cur.text + "\n– " + mc.group(2)) if cur.text else "– " + mc.group(2)
                    continue
                idx = max(idx - 1, 0)
            elif want:
                while idx > 0 and (stack[idx][0].seg is None or stack[idx][0].seg.type.value != want):
                    idx -= 1
            else:
                while idx > 0 and stack[idx][0].seg.type not in (UnitType.PKT, UnitType.LIT, UnitType.TIR, UnitType.TIR2):
                    idx -= 1
                idx = max(idx - 1, 0)
            owner = stack[idx][0]
            owner.tail = (owner.tail + " " + mc.group(2)).strip() if owner.tail else mc.group(2).strip()
            del stack[idx + 1:]
            continue
        c = _classify(line)
        if c is None:
            cur = stack[-1][0]
            cur.text = (cur.text + "\n" + line) if cur.text else line
            continue
        t, num, rest = c
        u = push(t, num, rest)
        if pending_head and t == UnitType.ART:
            u.heading, pending_head = pending_head, []
        # „Art. 27. 1. Podatek …” albo „Art. 70. § 1. …” – pierwszy ustęp/§ w tej samej linii
        if t == UnitType.ART and rest:
            c2 = _classify(rest)
            if c2 and c2[0] in (UnitType.UST, UnitType.PAR):
                u.text = ""
                push(c2[0], c2[1], c2[2])
    return root.children


def parse_act(text: str) -> Unit:
    root = Unit(seg=None)
    root.children = parse_units(text.splitlines())
    return root


# ---------------------------------------------------------------- render

def _label(seg: Seg) -> str:
    t, n = seg.type, seg.num
    return {
        UnitType.ART: f"Art. {n}.",
        UnitType.PAR: f"§ {n}.",
        UnitType.UST: f"{n}.",
        UnitType.PKT: f"{n})",
        UnitType.LIT: f"{n})",
        UnitType.TIR: "–",
        UnitType.TIR2: "– –",
        UnitType.ZAL: f"@zal {n} |",
    }[t]


def _body(u: Unit) -> str:
    return "(uchylony)" if u.repealed else u.text


def render_unit(u: Unit, indent: int = 0) -> list[str]:
    out: list[str] = []
    pad = "  " * indent
    if u.seg is None:
        for c in u.children:
            out += render_unit(c, 0)
        return out
    label = _label(u.seg)
    for h in u.heading:
        out.append(h)
    if (u.seg.type == UnitType.ART and not u.text and not u.repealed
            and u.children and u.children[0].seg.type in (UnitType.UST, UnitType.PAR)):
        first, rest = u.children[0], u.children[1:]
        sub = render_unit(first, 0)
        out.append(f"{label} {sub[0]}")
        out += [("  " + s) for s in sub[1:]]
        for c in rest:
            out += render_unit(c, 1)
        return out
    body = _body(u).split("\n")
    out.append(f"{pad}{label} {body[0]}".rstrip())
    out += [f"{pad}  {b}" for b in body[1:]]
    for c in u.children:
        out += render_unit(c, indent + 1)
    if u.tail:
        out.append(f"{pad}  @cw[{u.seg.type.value}] {u.tail}")
    return out


def render(root: Unit) -> str:
    return "\n".join(render_unit(root)) + "\n"


def unit_plain_text(u: Unit) -> str:
    """Cała treść jednostki z podjednostkami (do wyszukiwania wyrazów)."""
    return "\n".join(render_unit(u))


ABBR_BEFORE = re.compile(r"(?:art|ust|pkt|lit|poz|Nr|nr|§|r|zm|Dz|U|t\.j|tiret|zdanie)\.?$")


def _next_label(n: str):
    m = re.match(r"^(\d+)([a-z]*)$", n)
    return m.groups() if m else None


def split_glued(root: Unit) -> int:
    """Rozdziela jednostki sklejone w źródle (np. tekst ust. 6bc zawiera ' 6c. … 6d. …').
    Dzielimy tylko, gdy kolejne oznaczenia rosną i nie istnieją jako rodzeństwo."""
    fixed = 0

    def walk(parent: Unit):
        nonlocal fixed
        i = 0
        while i < len(parent.children):
            u = parent.children[i]
            if u.seg.type in (UnitType.UST, UnitType.PKT) and not u.children and u.text:
                sep = r"\.(?=\s)" if u.seg.type == UnitType.UST else r"\)(?=\s)"
                rx = re.compile(r"(?<=[.;:])\s+(\d+[a-z]{0,3})" + sep)
                pieces, last, cur_num = [], 0, u.seg.num
                for m in rx.finditer(u.text):
                    num = m.group(1)
                    a, b = _next_label(cur_num), _next_label(num)
                    if not a or not b or parent.find(Seg(u.seg.type, num)):
                        continue
                    if (int(b[0]), b[1]) <= (int(a[0]), a[1]) or int(b[0]) > int(a[0]) + 1:
                        continue
                    nxt = u.text[m.end():].lstrip()[:1]
                    if not (nxt.isupper() or u.seg.type == UnitType.PKT):
                        continue
                    pieces.append((m.start(), m.end(), num))
                    cur_num = num
                if pieces:
                    texts, nums, prev_end = [], [u.seg.num], 0
                    for st, en, num in pieces:
                        texts.append(u.text[prev_end:st].strip())
                        prev_end = en
                        nums.append(num)
                    texts.append(u.text[prev_end:].strip())
                    u.text = texts[0]
                    new = [Unit(seg=Seg(u.seg.type, n), text=t) for n, t in zip(nums[1:], texts[1:])]
                    for nu in new:
                        _set_text(nu, nu.text)
                    parent.children[i + 1:i + 1] = new
                    fixed += len(new)
            walk(u)
            i += 1
    walk(root)
    return fixed
