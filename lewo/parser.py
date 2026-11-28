"""Parser przepisów zmieniających ("diffów w języku prawnym").

Wejście: tekst ustawy zmieniającej (artykuły „W ustawie … wprowadza się
następujące zmiany:” z wyliczeniem 1) / a) / – / – –).
Wyjście: AmendingAct z listą Operation dla każdego zmienianego aktu.

Architektura:
  1. segmentacja linii -> drzewo pozycji (Item) z blokami treści „…”,
  2. maskowanie cudzysłowów, podział pozycji na klauzule („… i dodaje się …”),
  3. dopasowanie adresu (art./§/ust./pkt/lit./tiret, zdanie, wprowadzenie do wyliczenia),
  4. dopasowanie formuły (katalog FORMULAS) -> Operation,
  5. brak dopasowania -> Unparsed (kolejka do LLM fallback, patrz llm_fallback.py).
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Optional

from .model import Address, AmendingAct, Operation, OpKind, Seg, UnitType

NUM = r"\d+[a-ząćęłńóśźż]{0,3}(?:\[\d+[a-z]?\])?"
LETTER = r"[a-z]{1,3}(?:\[\d+\])?"
ORDINALS = {
    "pierwsze": "1", "drugie": "2", "trzecie": "3", "czwarte": "4", "piąte": "5",
    "szóste": "6", "siódme": "7", "ósme": "8", "dziewiąte": "9", "dziesiąte": "10",
    "pierwszym": "1", "drugim": "2", "trzecim": "3", "czwartym": "4", "piątym": "5",
    "szóstym": "6", "siódmym": "7", "ósmym": "8", "dziewiątym": "9", "dziesiątym": "10",
}
TYPE_TOKENS = {"art.": UnitType.ART, "§": UnitType.PAR, "ust.": UnitType.UST,
               "pkt": UnitType.PKT, "lit.": UnitType.LIT, "tiret": UnitType.TIR}

# --------------------------------------------------------------- segmentacja

RX_ACT_HEAD = re.compile(
    r"^Art\.\s*(?P<art>\d+[a-z]*)\.\s*W\s+(?P<title>ustawie\s+z\s+dnia\s+.+?|rozporządzeniu\s+.+?)"
    r"\s*\((?P<cit>Dz\.\s*U\..+?)\)\s*(?P<rest>.*)$")
RX_ITEM = [
    (1, re.compile(rf"^({NUM})\)\s+(.*)$")),
    (2, re.compile(rf"^({LETTER})\)\s+(.*)$")),
    (4, re.compile(r"^[–-]\s+[–-]\s+(.*)$")),
    (3, re.compile(r"^[–-]\s+(.*)$")),
]
RX_ANY_ART = re.compile(r"^Art\.\s*(\d+[a-z]*)\.\s+(.*)$")
ENTRY: list[str] = []
TIRET_ORD = ["pierwsze", "drugie", "trzecie", "czwarte", "piąte", "szóste", "siódme", "ósme",
             "dziewiąte", "dziesiąte"]
CONTENT_OPENERS = re.compile(r"(?:otrzymuj[eą]\s+brzmienie|w\s+brzmieniu)\s*:\s*$")


@dataclass
class Item:
    level: int                     # 0 = artykuł ustawy zmieniającej
    label: str
    text: str
    content: list[str] = field(default_factory=list)   # linie bloku „…”
    children: list["Item"] = field(default_factory=list)
    ref: str = ""                  # np. 'Art. 1 pkt 3 lit. b tiret 2'


@dataclass
class Unparsed:
    ref: str
    text: str
    context: str
    reason: str


def _quote_balance(s: str) -> int:
    return s.count("„") - s.count("”")


def segment(text: str) -> list[tuple[Item, dict]]:
    """Zwraca listę (artykuł-zmieniający-jako-Item, metadane aktu)."""
    lines = [l.rstrip() for l in text.splitlines()]
    arts: list[tuple[Item, dict]] = []
    stack: list[Item] = []
    i = 0
    tiret_n: dict[int, int] = {}
    while i < len(lines):
        line = lines[i].strip()
        i += 1
        if not line:
            continue
        line = re.sub(r"(zm\.)\d+\)\)", r"\1)", line)   # odnośnik „z późn. zm.1))”
        m = RX_ACT_HEAD.match(line)
        if m:
            meta = {
                "art": m.group("art"),
                "title": re.sub(r"\s+", " ", m.group("title")).strip(),
                "citation": re.sub(r"\d+\)\)$", "", m.group("cit")).strip(),
            }
            root = Item(0, f"Art. {m.group('art')}", m.group("rest"),
                        ref=f"Art. {m.group('art')}")
            arts.append((root, meta))
            stack = [root]
            cur = root
        elif RX_ANY_ART.match(line):
            # artykuł niezmieniający (przejściowy, końcowy) – zamyka poprzedni
            stack = []
            mm = RX_ANY_ART.match(line)
            if "wchodzi w życie" in mm.group(2):
                ENTRY.append(mm.group(2))
            continue
        elif not stack:
            continue  # tekst przed pierwszym artykułem (tytuł, podstawa)
        else:
            cur = None
            for lvl, rx in RX_ITEM:
                mm = rx.match(line)
                if mm:
                    if lvl in (3, 4):
                        label, body = None, mm.group(1)
                    else:
                        label, body = mm.group(1), mm.group(2)
                    while stack and stack[-1].level >= lvl:
                        stack.pop()
                    parent = stack[-1]
                    if label is None:
                        k = id(parent) * 10 + lvl
                        tiret_n[k] = tiret_n.get(k, 0) + 1
                        label = str(tiret_n[k])
                    kind = {1: "pkt", 2: "lit.", 3: "tiret", 4: "podwójne tiret"}[lvl]
                    shown = TIRET_ORD[int(label) - 1] if lvl in (3, 4) and int(label) <= 10 else label
                    cur = Item(lvl, label, body, ref=f"{parent.ref} {kind} {shown}")
                    parent.children.append(cur)
                    stack.append(cur)
                    break
            if cur is None:
                # kontynuacja zawiniętej linii polecenia
                stack[-1].text += " " + line
                cur = stack[-1]
        # blok treści po „… brzmienie:” / „… w brzmieniu:”
        if CONTENT_OPENERS.search(cur.text) and i < len(lines) and lines[i].strip().startswith("„"):
            bal = 0
            while i < len(lines):
                l = lines[i].strip()
                i += 1
                if not l:
                    continue
                cur.content.append(l)
                bal += _quote_balance(l)
                if bal <= 0 and re.search(r"”[;,.]?\s*$", l):
                    break
    return arts


# --------------------------------------------------------------- adresy

# słowa porządkowe przed literami: inaczej „tiret drugim” daje literę „dru”
ORD = "(?:" + "|".join(sorted(ORDINALS, key=len, reverse=True)) + ")"
RX_ADDR_TOKEN = re.compile(
    rf"^(?P<po>po\s+)?(?:w\s+)?(?P<t>art\.|§|ust\.|pkt|lit\.|tiret)\s*"
    rf"(?P<n>(?:{ORD}(?![\wąćęłńóśźż])|{NUM}|{LETTER}))"
    rf"(?P<range>\s*[–-]\s*(?:{NUM}|{LETTER}))?"
    rf"(?P<list>(?:\s*(?:,|\bi\b|\boraz\b)\s*(?:(?:art\.|§|ust\.|pkt|lit\.)\s*)?(?!w\s+(?:art\.|§|ust\.|pkt|lit\.|tiret|zdani|wprowadz|częś|różn|odpowiedn|brzmieni))(?:{NUM}|{LETTER})(?=[\s,;:]|$))*)"
    rf"\s*")
RX_SCOPE = re.compile(
    r"^(?:we?\s+)?(?P<s>zdani(?:u|e)\s+(?:pierwsz|drug|trzeci|czwart|piąt|ostatni)\w*|"
    r"wprowadzeni(?:u|e)\s+do\s+wyliczenia|częś(?:ci|ć)\s+wspóln\w+)\s*")


@dataclass
class AddrMatch:
    addr: Address
    after: Optional[Address]
    multi: list[Address]
    scope: Optional[str]
    rest: str


RX_REPEAT_TYPE = re.compile(rf"\b(art\.|§|ust\.|pkt|lit\.)\s*({NUM}|{LETTER})(\s*,|\s+i|\s+oraz)\s+w\s+\1\s*(?=\d|[a-z])")


def parse_address(s: str) -> AddrMatch:
    """Zjada adres z początku klauzuli. Zwraca adres i resztę tekstu."""
    # „w ust. 1 i w ust. 3” -> „w ust. 1 i 3” (ten sam typ jednostki)
    while (n := RX_REPEAT_TYPE.sub(r"\1 \2\3 ", s, count=1)) != s:
        s = n
    segs: list[Seg] = []
    after: Optional[Address] = None
    multi: list[Address] = []
    scope = None
    while True:
        m = RX_ADDR_TOKEN.match(s)
        if m:
            t = TYPE_TOKENS[m.group("t")]
            n = ORDINALS.get(m.group("n"), m.group("n"))
            # pkt 3 lit. a -> gdy kolejny typ jest płytszy niż ostatni, to adres "rodzeństwa"
            while segs and segs[-1].type.depth >= t.depth:
                segs.pop()
            seg = Seg(t, n)
            if m.group("po"):
                after = Address(tuple(segs) + (seg,))
            else:
                segs.append(seg)
                if m.group("list"):
                    cleaned = re.sub(r"art\.|§|ust\.|pkt|lit\.|,|\bi\b|\boraz\b", " ", m.group("list"))
                    nums = [n] + cleaned.split()
                    multi = [Address(tuple(segs[:-1]) + (Seg(t, x),)) for x in nums]
                if m.group("range"):
                    # „pkt 2–4 otrzymują brzmienie”, „w ust. 1-3 wyrazy …”: tyle celów, ile jednostek w zakresie
                    hi = re.sub(r"^\s*[–-]\s*", "", m.group("range"))
                    units = expand_range(f"{n}-{hi}", t)
                    multi = [Address(tuple(segs[:-1]) + (u,)) for u in units] if len(units) > 1 else []
                    segs[-1] = Seg(t, n)
            s = s[m.end():]
            continue
        m = RX_SCOPE.match(s)
        if m:
            scope = re.sub(r"^we?\s+", "", m.group("s"))
            scope = re.sub(r"^zdaniu", "zdanie", scope)
            scope = re.sub(r"^wprowadzeniu", "wprowadzenie", scope)
            scope = re.sub(r"^części", "część", scope)
            s = s[m.end():]
            continue
        break
    return AddrMatch(Address(tuple(segs)), after, multi, scope, s.strip())


def resolve(ctx: Address, rel: Address) -> Address:
    """Łączy kontekst nadrzędny z adresem względnym klauzuli."""
    if not rel.segs:
        return ctx
    d = rel.segs[0].type.depth
    base = tuple(s for s in ctx.segs if s.type.depth < d)
    return Address(base + rel.segs)


RX_MORE_PLACES = re.compile(r"^(?:we?\s+\S+.*?)?(?:,|\bi\b|\boraz\b)\s+w\s+(?:art\.|§|ust\.|pkt|lit\.).*zastępuje\s+się")


def where_list(where: str, ctx: Address) -> list[Address]:
    """'w art. 11 w ust. 2 w pkt 4, w art. 12a w ust. 1 i 2, w art. 26 w ust. 1-3' -> adresy."""
    out: list[Address] = []
    cur = ctx
    for chunk in re.split(r",\s*(?=w\s+(?:art|§|ust|pkt|lit))|\s+(?:i|oraz)\s+(?=w\s+(?:art|§|ust|pkt|lit))", where):
        chunk = chunk.strip()
        if not chunk:
            continue
        am = parse_address(chunk)
        # kolejne miejsce bez artykułu odnosi się do poprzedniego miejsca („… w lit. c i w pkt 3 w lit. a”)
        base = resolve(cur if am.addr.segs and am.addr.segs[0].type.depth > 0 else ctx, am.addr)
        cur = base
        rng = re.search(r"(\d+[a-z]*)\s*[–-]\s*(\d+[a-z]*)\s*$", chunk)
        if rng and am.addr.last:
            out += [base.parent().child(sg) for sg in expand_range(f"{rng.group(1)}-{rng.group(2)}", am.addr.last.type)]
        elif am.multi:
            out += [resolve(base.parent(), Address((x.last,))) for x in am.multi]
        else:
            out.append(base)
    return out


def expand_range(seg_text: str, t: UnitType) -> list[Seg]:
    """'1g–1k' -> [1g,1h,1i,1j,1k]; '6c–6e' -> [6c,6d,6e]; '3' -> [3]."""
    m = re.match(r"^(\d+)([a-z]*)\s*[–-]\s*(\d+)([a-z]*)$", seg_text.strip())
    if not m:
        return [Seg(t, seg_text)]
    n1, s1, n2, s2 = m.groups()
    if n1 == n2 and len(s1) == len(s2) >= 1 and s1[:-1] == s2[:-1]:
        return [Seg(t, f"{n1}{s1[:-1]}{chr(c)}") for c in range(ord(s1[-1]), ord(s2[-1]) + 1)]
    if not s1 and not s2:
        return [Seg(t, str(k)) for k in range(int(n1), int(n2) + 1)]
    return [Seg(t, seg_text)]


# --------------------------------------------------------------- formuły

WORD = r"(?:wyraz|wyrazy|liczbę|liczby|znak|znaki|symbol|cyfrę|kwotę|oznaczenie)"
WORD_INSTR = r"(?:wyrazem|wyrazami|liczbą|liczbami|znakiem|znakami|symbolem|cyfrą|kwotą|oznaczeniem)"
Q = r"\x00(\d+)\x00"
PUNCT = {"kropkę": ".", "kropka": ".", "średnik": ";", "średnikiem": ";",
         "przecinek": ",", "przecinkiem": ",", "kropką": ".", "dwukropek": ":",
         "dwukropkiem": ":"}

# Katalog formuł (kolejność ma znaczenie). Każda: (nazwa, regex na resztę klauzuli).
RX_ART_IN_CONTENT = re.compile(r"(?m)^„?Art\.\s+(\d+[a-ząćęłńóśźż]{0,3})\.")

FORMULAS = [
    ("tytul_rozdzialu", re.compile(
        r"^(?:w\s+(?:dziale|rozdziale)\s+\S+\s+)?(?:w\s+)?tytu[łl]\w*\s+(?P<kind>rozdziału|oddziału|działu)\s+(?P<num>\S+)\s+"
        r"otrzymuje\s+brzmienie\s*:?\s*(?:\x00(?P<inlt>\d+)\x00)?$")),
    ("nadanie_brzmienia", re.compile(r"^otrzymuj[eą]\s+brzmienie\s*:?\s*(?:\x00(?P<inlb>\d+)\x00)?$")),
    ("zastapienie_wszystkie_formy", re.compile(
        rf"^użyte\s+w\s+różnej\s+liczbie\s+i\s+przypadku\s+{WORD}\s+{Q}\s+zastępuje\s+się\s+"
        rf"użyt\w+\s+w\s+odpowiedniej\s+liczbie\s+i\s+przypadku\s+{WORD_INSTR}\s+{Q}$")),
    ("zastapienie_wielu_miejsc", re.compile(
        rf"^użyt\w*\s+(?P<where>.+?)(?P<infl>,?\s+w\s+różn\w+\s+(?:liczbie\s+i\s+)?przypadku,?)?\s+{WORD}\s+{Q}\s+"
        rf"zastępuje\s+się\s+.*?{WORD_INSTR}\s+{Q}$")),
    ("zastapienie_wyrazow", re.compile(
        rf"^(?:(?:dwu|trzy|cztero|pięcio|kilka)krotnie\s+użyt\w*\s+)?{WORD}\s+{Q}\s+zastępuje\s+się\s+{WORD_INSTR}\s+{Q}"
        rf"(?P<more>(?:\s*,\s*a\s+{WORD}\s+{Q}\s*[–-]\s*{WORD_INSTR}\s+{Q})*)$")),
    ("skreslenie_wyrazow", re.compile(rf"^(?:skreśla\s+się\s+{WORD}\s+{Q}|{WORD}\s+{Q}\s+skreśla\s+się)$")),
    ("dodanie_wyrazow_po", re.compile(
        rf"^po\s+(?:wyrazie|wyrazach|liczbie|znaku)\s+{Q}\s+dodaje\s+się\s+(?:przecinek\s+i\s+)?{WORD}\s+{Q}$")),
    ("skreslenie_po_wyrazach", re.compile(
        rf"^po\s+(?:wyrazie|wyrazach|liczbie|znaku)\s+{Q}\s+skreśla\s+się\s+{WORD}\s+{Q}$")),
    ("dodanie_wyrazow_przed", re.compile(
        rf"^przed\s+(?:wyrazem|wyrazami)\s+{Q}\s+dodaje\s+się\s+{WORD}\s+{Q}$")),
    ("dodanie_na_koncu", re.compile(rf"^(?:na\s+końcu\s+)?dodaje\s+się\s+{WORD}\s+{Q}$")),
    ("koniec_interpunkcja", re.compile(r"^(?:na\s+końcu\s+)?(?:dodaje\s+się\s+(?P<add>przecinek|średnik)|skreśla\s+się\s+(?P<rm>kropkę|średnik|przecinek))$")),
    ("dodanie_czesci_wspolnej", re.compile(r"^dodaje\s+się\s+część\s+wspólną\s+w\s+brzmieniu\s*:?\s*(?:\x00(?P<inlc>\d+)\x00)?$")),
    ("zmiana_interpunkcji", re.compile(
        r"^(kropkę|średnik|przecinek|dwukropek)\s+zastępuje\s+się\s+(średnikiem|kropką|przecinkiem|dwukropkiem)$")),
    ("uchylenie", re.compile(r"^(?:uchyla|skreśla)\s+się\s*(?P<what>.*)$")),
    ("uchylenie_postpos", re.compile(r"^(?:uchyla|skreśla)\s+się$")),
    ("dodanie_zdania", re.compile(r"^dodaje\s+się\s+zdani[ea]\s+(?P<which>\w+)(?:\s+i\s+\w+)?\s+w\s+brzmieniu\s*:?\s*(?:\x00(?P<inlz>\d+)\x00)?$")),
    ("skreslenie_zdania", re.compile(r"^(?:uchyla|skreśla)\s+się\s+zdanie\s+(?P<which>\w+)$")),
    ("dodanie_rozdzialu", re.compile(
        r"^(?:w\s+(?:dziale|rozdziale|księdze|tytule)\s+\S+\s+)?(?:(?:po|przed)\s+(?:rozdziałem|rozdziale|oddziałem|"
        r"oddziale|działem|dziale|art\.)\s+\S+\s+)?dodaje\s+się\s+(?:rozdział|rozdziały|oddział|oddziały|dział|działy)\s+"
        r"(?P<num>.+?)\s+w\s+brzmieniu\s*:?$")),
    ("dodanie_jednostki", re.compile(r"^dodaje\s+(?:się\s+)?(?P<what>.+?)\s+w\s+brzmieniu\s*:?\s*(?:\x00(?P<inl>\d+)\x00)?$")),
    ("przenumerowanie", re.compile(r"^dotychczasową\s+treść\s+oznacza\s+się\s+jako\s+(?P<what>.+)$")),
    ("kontekst", re.compile(r"^(?:wprowadza\s+się\s+następujące\s+zmiany)?\s*(?:\bw\s*)?:?$")),
]

RX_SPLIT = re.compile(r"(?<!lit\.)\s*,?\s+(?:i|oraz)\s+(?=(?:dodaje\s+się|dodaje\s+(?:art\.|§|ust\.|pkt|lit\.|tiret)|uchyla\s+się|po\s+(?:art\.|§|ust\.|pkt|lit\.)|"
                      r"(?:kropkę|średnik|przecinek)\s+zastępuje|dodaje\s+się\s+część))")


def _mask(s: str) -> tuple[str, list[str]]:
    quotes: list[str] = []

    def rep(m):
        quotes.append(m.group(1))
        return f"\x00{len(quotes) - 1}\x00"
    return re.sub(r"„(.*?)”", rep, s), quotes


def _strip_content(lines: list[str]) -> str:
    """Usuwa zewnętrzny cudzysłów bloku: „…”; / „…”, / „…”."""
    if not lines:
        return ""
    txt = "\n".join(lines)
    txt = re.sub(r"^„", "", txt)
    txt = re.sub(r"”[;,.]?\s*$", "", txt)
    return txt


class AmendmentParser:
    def __init__(self) -> None:
        self.unparsed: list[Unparsed] = []

    # ---- API
    def parse(self, text: str, title: str = "") -> AmendingAct:
        act = AmendingAct(title=title)
        ENTRY.clear()
        segs = segment(text)
        act.entry_into_force = ENTRY[0] if ENTRY else None
        for root, meta in segs:
            key = f"{meta['title']} ({meta['citation']})"
            ops = act.targets.setdefault(key, [])
            act.target_refs.setdefault(key, []).append(root.ref)
            ctx = Address()
            head = root.text.strip()
            # „W ustawie … w art. 6 wprowadza się następujące zmiany:” albo pojedyncza zmiana
            ops += self._parse_item_text(head, root.content, ctx, root.ref, root, ctx_out := [])
            ctx = ctx_out[0] if ctx_out else ctx
            for ch in root.children:
                ops += self._walk(ch, ctx)
        return act

    # ---- rekurencja po wyliczeniu
    def _walk(self, item: Item, ctx: Address) -> list[Operation]:
        out: list[Operation] = []
        ctx_out: list[Address] = []
        out += self._parse_item_text(item.text, item.content, ctx, item.ref, item, ctx_out)
        child_ctx = ctx_out[0] if ctx_out else ctx
        for ch in item.children:
            out += self._walk(ch, child_ctx)
        return out

    # ---- pojedyncza pozycja
    def _parse_item_text(self, text: str, content: list[str], ctx: Address, ref: str,
                         item: Item, ctx_out: list[Address]) -> list[Operation]:
        raw = text.strip()
        t = re.sub(r"[;,.]\s*$", "", raw).strip()
        masked, quotes = _mask(t)
        clauses = RX_SPLIT.split(masked)
        ops: list[Operation] = []
        prev: Optional[Operation] = None
        content_txt = _strip_content(content)
        for ci, cl in enumerate(clauses):
            am = parse_address(cl.strip())
            # „w art. 52zo w ust. 1 … i w ust. 2 oraz w art. 52zp–52zr wyrazy „A” zastępuje się wyrazami „B””:
            # kilka miejsc bez słowa „użyte” – czytamy jak formułę „użyte w …”
            if (cl.strip().startswith("w ") and RX_MORE_PLACES.match(am.rest)
                    and not any(rx.match(am.rest) for _, rx in FORMULAS)):
                am = parse_address("użyte " + cl.strip())
            target = resolve(ctx, am.addr)
            am.multi = [resolve(ctx, x) for x in am.multi]
            rest = am.rest
            matched = False
            for name, rx in FORMULAS:
                m = rx.match(rest)
                if not m:
                    continue
                matched = True
                q = lambda k: quotes[int(m.group(k))]
                base = dict(target=target, source_ref=ref, source_text=raw, scope=am.scope)
                if name == "kontekst":
                    if am.addr.segs:
                        ctx_out.append(target)
                elif name == "nadanie_brzmienia":
                    targets = am.multi or [target]
                    txt = quotes[int(m.group("inlb"))] if m.group("inlb") else content_txt
                    for tg in targets:
                        ops.append(Operation(OpKind.REPLACE_UNIT, **{**base, "target": tg}, new=txt))
                elif name == "tytul_rozdzialu":
                    txt = quotes[int(m.group("inlt"))] if m.group("inlt") else content_txt
                    label = {"rozdziału": "Rozdział", "oddziału": "Oddział", "działu": "DZIAŁ"}[m.group("kind")]
                    ops.append(Operation(OpKind.REPLACE_TEXT, **{**base, "target": Address(),
                                         "scope": f"tytuł {label} {m.group('num')}"}, old="*",
                                         new=re.sub(r"\s+", " ", txt).strip()))
                elif name == "zastapienie_wszystkie_formy":
                    ops.append(Operation(OpKind.REPLACE_TEXT, **base, old=q(1), new=q(2), all_forms=True,
                                         confidence=0.6))
                elif name == "zastapienie_wielu_miejsc":
                    a_, b_ = [quotes[int(x)] for x in re.findall(r"\x00(\d+)\x00", rest)[-2:]]
                    infl = bool(m.group("infl"))
                    for tg in where_list(m.group("where"), ctx):
                        ops.append(Operation(OpKind.REPLACE_TEXT, **{**base, "target": tg}, old=a_, new=b_,
                                             all_forms=infl, confidence=0.8 if infl else 1.0))
                elif name == "zastapienie_wyrazow":
                    pairs = [(q(1), q(2))]
                    more = m.group("more") or ""
                    for a, b in re.findall(Q + r".*?" + Q, more):
                        pairs.append((quotes[int(a)], quotes[int(b)]))
                    for tg in (am.multi or [target]):
                        for a, b in pairs:
                            ops.append(Operation(OpKind.REPLACE_TEXT, **{**base, "target": tg}, old=a, new=b))
                elif name == "skreslenie_po_wyrazach":
                    a_, b_ = q(1), q(2)
                    sep = "" if b_[:1] in ",;.)" else " "
                    for tg in (am.multi or [target]):
                        ops.append(Operation(OpKind.REPLACE_TEXT, **{**base, "target": tg}, old=a_ + sep + b_, new=a_))
                elif name == "skreslenie_wyrazow":
                    g = [x for x in m.groups() if x is not None][0]
                    ops.append(Operation(OpKind.DELETE_TEXT, **base, old=quotes[int(g)]))
                elif name == "dodanie_wyrazow_po":
                    ops.append(Operation(OpKind.INSERT_TEXT, **base, old=q(1), new=q(2)))
                elif name == "dodanie_wyrazow_przed":
                    ops.append(Operation(OpKind.INSERT_TEXT, **{**base, "scope": "przed"}, old=q(1), new=q(2)))
                elif name == "dodanie_na_koncu":
                    ops.append(Operation(OpKind.INSERT_TEXT, **{**base, "scope": "na końcu"}, old=None, new=q(1)))
                elif name == "koniec_interpunkcja":
                    if m.group("add"):
                        ops.append(Operation(OpKind.REPLACE_PUNCT, **base, old="", new=PUNCT.get(m.group("add"), ",")))
                    else:
                        ops.append(Operation(OpKind.REPLACE_PUNCT, **base, old=PUNCT[m.group("rm")], new=""))
                elif name == "dodanie_czesci_wspolnej":
                    txt = quotes[int(m.group("inlc"))] if m.group("inlc") else content_txt
                    src = target if am.addr.segs or prev is None else prev.target
                    tg = src.parent() if src.last and src.last.type in (UnitType.PKT, UnitType.LIT, UnitType.TIR) else src
                    ops.append(Operation(OpKind.REPLACE_UNIT, **{**base, "target": tg, "scope": "część wspólna"}, new=txt))
                elif name == "zmiana_interpunkcji":
                    ops.append(Operation(OpKind.REPLACE_PUNCT, **base, old=PUNCT[m.group(1)], new=PUNCT[m.group(2)]))
                elif name in ("uchylenie", "uchylenie_postpos"):
                    what = m.groupdict().get("what") or ""
                    if what:
                        wm = parse_address(what)
                        if not wm.addr.segs or wm.rest.strip(" ,;."):
                            matched = False     # np. „uchyla się poz. 10” (załącznik) – nie zgadujemy;
                            continue            # „skreśla się zdanie drugie” – kolejna formuła
                        anchor = target if am.addr.segs else ctx
                        targets = [resolve(anchor, x) for x in wm.multi] or [resolve(anchor, wm.addr)]
                    else:
                        targets = am.multi or [target]
                    for tg in targets:
                        ops.append(Operation(OpKind.REPEAL_UNIT, **{**base, "target": tg}))
                elif name == "dodanie_zdania":
                    inline = quotes[int(m.group("inlz"))] if m.group("inlz") else content_txt
                    ops.append(Operation(OpKind.INSERT_TEXT, **{**base, "scope": "na końcu"}, old=None,
                                         new=re.sub(r"\s+", " ", inline).strip()))
                elif name == "skreslenie_zdania":
                    ops.append(Operation(OpKind.DELETE_TEXT, **{**base, "scope": "zdanie " + m.group("which")},
                                         old="*"))
                elif name == "dodanie_rozdzialu":
                    # Rozdziały nie są jednostkami drzewa: nagłówek „Rozdział N | tytuł” trafia do
                    # pierwszego artykułu, a artykuły wstawiamy w korzeniu aktu w porządku numeracji.
                    arts = [Seg(UnitType.ART, n) for n in RX_ART_IN_CONTENT.findall(content_txt)]
                    if not arts:
                        matched = False
                        continue
                    ops.append(Operation(OpKind.INSERT_UNIT, **{**base, "target": Address()}, after=None,
                                         new_units=arts, new=content_txt))
                elif name == "dodanie_jednostki":
                    what = m.group("what")
                    wm = re.match(r"^(art\.|§|ust\.|pkt|lit\.)\s*(.+)$", what)
                    if not wm:
                        matched = False
                        continue
                    ut = TYPE_TOKENS[wm.group(1)]
                    new_units: list[Seg] = []
                    for part in re.split(r"\s+i\s+|\s*,\s*", wm.group(2)):
                        part = re.sub(r"^(art\.|§|ust\.|pkt|lit\.)\s*", "", part.strip())
                        new_units += expand_range(part, ut)
                    after = resolve(ctx, am.after) if am.after else None
                    parent = target
                    if prev is not None and prev.kind == OpKind.RENUMBER and after is None:
                        parent = prev.target
                        rn = re.match(r"^(art\.|§|ust\.|pkt|lit\.)\s*(\S+)", prev.new or "")
                        if rn:
                            after = prev.target.child(Seg(TYPE_TOKENS[rn.group(1)], rn.group(2)))
                    elif after is not None:
                        parent = after.parent()
                    elif prev is not None and prev.target.last and prev.target.last.type == ut:
                        after = prev.target       # „… kropkę zastępuje się średnikiem i dodaje się pkt 6”
                        parent = prev.target.parent()
                    inline = quotes[int(m.group("inl"))] if m.group("inl") else None
                    ops.append(Operation(OpKind.INSERT_UNIT, **{**base, "target": parent}, after=after,
                                         new_units=new_units, new=inline or content_txt))
                elif name == "przenumerowanie":
                    what = re.sub(r"\s+i\s*$", "", m.group("what")).strip()
                    ops.append(Operation(OpKind.RENUMBER, **base, new=what))
                break
            if not matched:
                self.unparsed.append(Unparsed(ref, raw, str(ctx), f"brak formuły dla: {rest!r}"))
            if ops:
                prev = ops[-1]
        return ops
