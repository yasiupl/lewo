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
        # treść zaczęta w linii polecenia („… otrzymuje brzmienie: „ Niniejsza ustawa wdraża:”) i niedomknięta:
        # kolejne linie to treść, nie punkty ustawy zmieniającej
        m_open = re.search(r"(?:otrzymuj[eą]\s+brzmienie|w\s+brzmieniu)\s*:\s*(„.*)$", cur.text)
        if m_open and _quote_balance(m_open.group(1)) > 0 and not cur.content:
            cur.text = cur.text[:m_open.start(1)].rstrip()
            cur.content.append(m_open.group(1))
            bal = _quote_balance(m_open.group(1))
            while i < len(lines) and bal > 0:
                l = lines[i].strip()
                i += 1
                if not l:
                    continue
                cur.content.append(l)
                bal += _quote_balance(l)
            continue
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
    rf"(?P<list>(?:\s*(?:,|\bi\b|\boraz\b)\s*(?:(?P=t)\s*)?(?!w\s+(?:art\.|§|ust\.|pkt|lit\.|tiret|zdani|wprowadz|częś|różn|odpowiedn|brzmieni|dzia|rozdzia|oddzia|tytu|księ))(?:{NUM}|{LETTER})(?=[\s,;:]|$))*)"
    rf"\s*")
RX_SCOPE = re.compile(
    r"^(?:we?\s+)?(?P<s>zdani(?:u|e)\s+(?:pierwsz|drug|trzeci|czwart|piąt|ostatni)\w*|"
    r"wprowadzeni(?:u|e)\s+do\s+wyliczeni[ea]|częś(?:ci|ć)\s+wspóln\w+|polecenie\s+nowelizacyjne|"
    r"tytu(?:le|ł)\s+(?:rozdziału|oddziału|działu)\s+[0-9IVXLC]+[a-z]*|"
    r"odnośnik(?:u)?\s+nr\s+\d+(?:\s+do\s+tytułu\s+ustawy)?)\s*")
RX_FOOTNOTE = re.compile(r"^(?:do\s+tytułu\s+ustawy\s+)?dodaje\s+się\s+odnośnik\s+nr\s+\d+|^odnośnik\s+nr\s+\d+")
# „w dziale II”, „w rozdziale 3” przed adresem: jednostki systematyzacyjne nie są węzłami drzewa
RX_SYST = re.compile(r"^w\s+(?:dziale|rozdziale|oddziale|księdze)\s+[0-9IVXLC]+[a-z]*\s+(?=\S)")
SYST_LABEL = {"rozdziału": "Rozdział", "oddziału": "Oddział", "działu": "DZIAŁ"}
SYST_LOC = {"dziale": "DZIAŁ", "rozdziale": "Rozdział", "oddziale": "Oddział", "księdze": "KSIĘGA"}


@dataclass
class AddrMatch:
    addr: Address
    after: Optional[Address]
    multi: list[Address]
    scope: Optional[str]
    rest: str


# Nowelizacja nowelizacji (§ 91 ZTP): adres „w art. 1 w pkt 34 w art. 145l ust. 1” łączy jednostki ustawy
# zmieniającej (art. 1 pkt 34) z jednostkami aktu, który ten punkt zmienia (art. 145l ust. 1). Granica to pierwszy
# art./§ po punkcie, literze albo tiret. Tryb włącza parser dla artykułów zmieniających ustawę „o zmianie …”.
NESTED = False
POINT_TYPES = (UnitType.PKT, UnitType.LIT, UnitType.TIR, UnitType.TIR2)


IN = Seg(UnitType.IN, "")


def boundary(segs) -> Optional[int]:
    """Indeks pierwszej jednostki „wewnętrznej” w adresie zagnieżdżonym (po znaczniku IN) albo None."""
    for i, sg in enumerate(segs):
        if sg.type is UnitType.IN:
            return i + 1
    return None


def _opens_inner(segs, t: UnitType) -> bool:
    """Adres wewnętrzny zaczyna się od art./§ po punkcie, literze albo tiret ustawy zmieniającej
    („w pkt 34 w art. 145l”) albo od jednostki nie głębszej niż ostatni punkt („w lit. e: – ust. 5a …”)."""
    if not NESTED or boundary(segs) is not None or not segs:
        return False
    if t in (UnitType.ART, UnitType.PAR):
        return any(x.type in POINT_TYPES for x in segs)
    last = segs[-1].type
    return last in POINT_TYPES and t not in (UnitType.TIR, UnitType.TIR2) and t.depth <= last.depth


def _push(segs: list, t: UnitType) -> None:
    """Zdejmuje ze stosu jednostki co najmniej tak głębokie jak t (z uwzględnieniem granicy zagnieżdżenia)."""
    if _opens_inner(segs, t):
        segs.append(IN)
        return
    floor = boundary(segs) or 0
    while len(segs) > floor and segs[-1].type.depth >= t.depth:
        segs.pop()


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
    syst: list[str] = []
    while True:
        m = RX_ADDR_TOKEN.match(s)
        if m:
            t = TYPE_TOKENS[m.group("t")]
            n = ORDINALS.get(m.group("n"), m.group("n"))
            # pkt 3 lit. a -> gdy kolejny typ jest płytszy niż ostatni, to adres "rodzeństwa"
            _push(segs, t)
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
        m = RX_SYST.match(s)
        if m and not segs:
            w = m.group(0).split()
            syst.append(f"{SYST_LOC[w[1]]} {w[2]}")
            s = s[m.end():]
            continue
        m = RX_SCOPE.match(s)
        if m:
            scope = re.sub(r"^we?\s+", "", m.group("s"))
            mt = re.match(r"^tytu(?:le|ł)\s+(\w+)\s+(\S+)$", scope)
            if mt:
                scope = "tytuł " + "/".join(syst + [f"{SYST_LABEL[mt.group(1)]} {mt.group(2)}"])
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
    if rel.segs[0].type in (UnitType.ART, UnitType.PAR) and boundary(rel.segs) is not None:
        return rel                              # pełny adres zagnieżdżony
    if NESTED:
        b = boundary(ctx.segs)
        if b is None and _opens_inner(ctx.segs, rel.segs[0].type):
            return Address(ctx.segs + (IN,) + rel.segs)
        if b is not None:
            base = ctx.segs[:b] + tuple(s for s in ctx.segs[b:] if s.type.depth < d)
            return Address(base + rel.segs)
    base = tuple(s for s in ctx.segs if s.type.depth < d)
    return Address(base + rel.segs)


RX_MORE_PLACES = re.compile(r"^(?:we?\s+\S+.*?)?(?:,|\bi\b|\boraz\b)\s+w\s+(?:art\.|§|ust\.|pkt|lit\.).*zastępuje\s+się")


def where_list(where: str, ctx: Address, titles: Optional[list] = None) -> list[Address]:
    """'w art. 11 w ust. 2 w pkt 4, w art. 12a w ust. 1 i 2, w art. 26 w ust. 1-3' -> adresy.
    titles: jeśli podana, dostaje zakresy „tytuł …” miejsc w tytułach jednostek systematyzacyjnych."""
    out: list[Address] = []
    cur = ctx
    for chunk in re.split(r",\s*(?=w\s+(?:art|§|ust|pkt|lit|dzia|rozdzia|oddzia|tytu))|"
                          r"\s+(?:i|oraz)\s+(?=w\s+(?:art|§|ust|pkt|lit|dzia|rozdzia|oddzia|tytu))", where):
        chunk = chunk.strip()
        if not chunk:
            continue
        am = parse_address(chunk)
        if NESTED and out and am.addr.segs and _opens_inner(out[-1].segs, am.addr.segs[0].type):
            # „użyte w pkt 2, w art. 29a w ust. 13b i 15c” – miejsca wewnątrz treści punktu 2
            outer = out.pop()
            cur = Address(outer.segs + (IN,))
            base = Address(cur.segs + am.addr.segs)
            if am.multi:
                out += [Address(cur.segs + x.segs) for x in am.multi]
            else:
                out.append(base)
            continue
        if not am.addr.segs:
            # „w dziale XIII w tytule rozdziału 1c” – tytuł jednostki systematyzacyjnej
            if titles is not None and am.scope and am.scope.startswith("tytuł "):
                titles.append(am.scope)
            continue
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

WORD = r"(?:wyraz|wyrazy|słowo|słowa|liczbę|liczby|znak|znaki|symbol|cyfrę|kwotę|oznaczenie)"
WORD_INSTR = r"(?:wyrazem|wyrazami|słowem|słowami|liczbą|liczbami|znakiem|znakami|symbolem|cyfrą|kwotą|oznaczeniem)"
Q = r"\x00(\d+)\x00"
PUNCT = {"kropkę": ".", "kropka": ".", "średnik": ";", "średnikiem": ";",
         "przecinek": ",", "przecinkiem": ",", "kropką": ".", "dwukropek": ":",
         "dwukropkiem": ":"}

# Katalog formuł (kolejność ma znaczenie). Każda: (nazwa, regex na resztę klauzuli).
RX_ART_IN_CONTENT = re.compile(r"(?m)^„?Art\.\s+(\d+[a-ząćęłńóśźż]{0,3})\.")

WORD_LOC = r"(?:wyrazie|wyrazach|liczbie|znaku|znakach|symbolu|cyfrze|kwocie|oznaczeniu)"
PN_ACC = r"(?:kropkę|średniki|średnik|przecinki|przecinek|dwukropek)"
PN_INS = r"(?:kropką|średnikiem|średnikami|przecinkiem|przecinkami|dwukropkiem)"
FRAG_ACC = rf"(?:{WORD}\s+{Q}|{PN_ACC}(?:\s+(?:i|oraz)\s+{WORD}\s+{Q})?)"
FRAG_INS = rf"(?:{WORD_INSTR}\s*:?\s*{Q}|{PN_INS}(?:\s+(?:i|oraz)\s+{WORD_INSTR}\s+{Q})?)"
PUNCT.update({"średniki": ";", "przecinki": ",", "średnikami": ";", "przecinkami": ","})

FORMULAS = [
    ("nadanie_brzmienia", re.compile(r"^otrzymuj[eą]\s+brzmienie\s*[:;]?\s*(?:\x00(?P<inlb>\d+)\x00)?$")),
    # § 88: jedno określenie w wielu przepisach (albo w całej ustawie) – zastąpienie albo skreślenie
    ("zmiana_wielu_miejsc", re.compile(
        rf"^(?P<del>skreśla\s+się\s+)?użyt\w*,?\s+(?P<where>we?\s+(?!różn).+?)?(?P<infl>,?\s*w\s+różn\w+\s+"
        rf"(?:liczbie\s+i\s+(?:różnym\s+)?)?przypadku,?)?\s*{WORD}\s+{Q}"
        rf"(?:\s+zastępuje\s+się\s+.*?{WORD_INSTR}\s*:?\s+{Q})?$")),
    # § 87 ust. 3: zastąpienie, dodanie albo skreślenie wyrazów, liczb lub znaków w jednym przepisie
    ("zmiana_fragmentu", re.compile(
        rf"^(?:(?:(?:dwu|trzy|cztero|pięcio|kilka)krotnie\s+użyt\w*\s+)?(?P<r_old>{FRAG_ACC})\s+zastępuje\s+się\s+"
        rf"(?P<r_new>{FRAG_INS})(?P<more>(?:\s*,\s*a\s+{WORD}\s+{Q}\s*[–-]\s*{WORD_INSTR}\s+{Q})*)"
        rf"|(?:(?P<a_pos>po|przed)\s+(?:{WORD_LOC}|{WORD_INSTR})\s+(?P<a_anc>{Q})\s+|(?P<a_end>na\s+końcu)\s+)?"
        rf"dodaje\s+się\s+(?P<a_new>{FRAG_ACC})"
        rf"|(?:po\s+{WORD_LOC}\s+(?P<d_anc>{Q})\s+|(?P<d_end>na\s+końcu)\s+)?skreśla\s+się\s+(?P<d_old>{FRAG_ACC})"
        rf"|(?P<d_old2>{WORD}\s+{Q})\s+skreśla\s+się)$")),
    ("zmiana_zdania", re.compile(
        r"^(?:(?P<add>dodaje)|uchyla|skreśla)\s+się\s+zdani[ea]\s+(?P<which>\w+)(?:\s+i\s+(?P<which2>\w+))?"
        r"(?:\s+w\s+brzmieniu\s*:?\s*(?:\x00(?P<inlz>\d+)\x00)?)?$")),
    ("uchylenie", re.compile(r"^(?:uchyla|skreśla)\s+się\s*(?P<what>.*)$")),
    ("dodanie_rozdzialu", re.compile(
        r"^(?:w\s+(?:dziale|rozdziale|księdze|tytule)\s+\S+\s+)?(?:(?:po|przed)\s+(?:rozdziałem|rozdziale|oddziałem|"
        r"oddziale|działem|dziale|art\.)\s+\S+\s+)?dodaje\s+się\s+(?:rozdział|rozdziały|oddział|oddziały|dział|działy)\s+"
        r"(?P<num>.+?)\s+w\s+brzmieniu\s*:?$")),
    ("dodanie_jednostki", re.compile(r"^dodaje\s+(?:się\s+|sią\s+)?(?P<what>.+?)\s+w\s+brzmieniu\s*:?\s*(?:\x00(?P<inl>\d+)\x00)?$")),
    ("przenumerowanie", re.compile(r"^dotychczasową\s+treść\s+oznacza\s+się\s+jako\s+(?P<what>.+)$")),
    ("kontekst", re.compile(r"^(?:wprowadza\s+się\s+następujące\s+zmiany)?\s*(?:\bw\s*)?:?$")),
]


RX_VERB = re.compile(r"\b(?:zastępuje\s+się|dodaje\s+się|skreśla\s+się|uchyla\s+się|otrzymuj[eą]\s+brzmienie)\b")
RX_COMMA_CLAUSE = re.compile(r",\s+(?=we?\s+(?:art\.|§|ust\.|pkt|lit\.|zdaniu|wprowadzeniu)[^\x00]*?\b"
                             r"(?:zastępuje|dodaje|skreśla|uchyla|otrzymuj)\w*\s)")


def split_comma(clause: str) -> list[str]:
    """„… średniki zastępuje się przecinkami, w pkt 2 skreśla się kropkę” -> dwie klauzule (§ 94 ust. 2 ZTP:
    zmiany kolejnych jednostek w jednej pozycji). Dzielimy tylko, gdy lewa część ma już orzeczenie."""
    out = []
    while True:
        for m in RX_COMMA_CLAUSE.finditer(clause):
            if RX_VERB.search(clause[:m.start()]):
                out.append(clause[:m.start()])
                clause = clause[m.end():]
                break
        else:
            out.append(clause)
            return out


def frag_text(frag: str, quotes: list[str]) -> tuple[str, bool]:
    """'przecinek i wyraz \x000\x00' -> (', lub', True); 'kropkę' -> ('.', True); 'wyrazy \x001\x00' -> ('…', False).
    Drugi element: czy fragment zaczyna się znakiem interpunkcyjnym."""
    qs = [quotes[int(x)] for x in re.findall(r"\x00(\d+)\x00", frag)]
    first = frag.split()[0]
    if first in PUNCT:
        p = PUNCT[first]
        return (p + (" " + qs[0].strip() if qs else "")), True
    return (qs[0] if qs else ""), False

# Opis reguł: rodzina, podstawa w „Zasadach techniki prawodawczej” (rozporządzenie PRM z 20 czerwca 2002 r.,
# Dz.U. 2016 poz. 283 z późn. zm.), wzorcowy zwrot i działanie. Reguły bez podstawy w ZTP opisują praktykę redakcyjną.
RULE_DOCS: dict[str, dict] = {
    "kontekst": dict(family="adres", ztp="§ 85 ust. 2 i 5",
        pattern="W ustawie … wprowadza się następujące zmiany: / w art. … :",
        effect="Ustawia jednostkę, do której odnoszą się kolejne punkty, litery i tiret."),
    "nadanie_brzmienia": dict(family="brzmienie", ztp="§ 85 ust. 4, § 87 ust. 1–2, § 94 ust. 3",
        pattern="art. … (ust. …, pkt …, zdanie …, wprowadzenie do wyliczenia, tytuł rozdziału …) otrzymuje brzmienie: „…”",
        effect="Zastępuje jednostkę, kilka kolejnych jednostek albo wskazaną część jednostki nowym tekstem."),
    "zmiana_fragmentu": dict(family="fragment", ztp="§ 87 ust. 3 pkt 1–3",
        pattern="wyrazy (kropkę) „…” zastępuje się wyrazami (średnikiem) „…” / po wyrazach „…” (przed wyrazami, na końcu) "
                "dodaje się wyrazy (przecinek i wyrazy) „…” / skreśla się wyrazy (kropkę) „…”",
        effect="Zmienia fragment tekstu jednostki: zastępuje, wstawia albo usuwa wyrazy, liczby lub znaki; "
               "nazwa znaku interpunkcyjnego bez wyrazów dotyczy końca jednostki."),
    "zmiana_wielu_miejsc": dict(family="wiele miejsc", ztp="§ 88 ust. 1",
        pattern="użyte w art. …, w różnej liczbie i różnym przypadku, wyrazy „…” zastępuje się …wyrazami „…” / "
                "skreśla się użyte w art. … wyrazy „…”",
        effect="Zastępuje albo skreśla określenie w każdym z wymienionych przepisów; bez listy przepisów – w całej "
               "ustawie; z klauzulą fleksyjną także w odmianach (dopasowanie przybliżone)."),
    "dodanie_jednostki": dict(family="dodanie", ztp="§ 56 ust. 1, § 85 ust. 3, § 89 ust. 1–6, § 89a, § 94 ust. 3",
        pattern="po art. X dodaje się art. Xa w brzmieniu: „…” / w ust. … dodaje się pkt … w brzmieniu: / "
                "dodaje się część wspólną w brzmieniu:",
        effect="Wstawia nowe jednostki redakcyjne po wskazanej jednostce albo na końcu (lub początku) jednostki "
               "nadrzędnej; wstawia część wspólną wyliczenia."),
    "dodanie_rozdzialu": dict(family="dodanie", ztp="§ 89 ust. 1, § 89a",
        pattern="po rozdziale … dodaje się rozdział …a w brzmieniu:",
        effect="Wstawia jednostkę systematyzacyjną wraz z jej artykułami."),
    "zmiana_zdania": dict(family="fragment", ztp="§ 87 ust. 2",
        pattern="dodaje się zdanie drugie w brzmieniu: „…” / skreśla się zdanie pierwsze i drugie",
        effect="Dopisuje zdanie na końcu jednostki albo usuwa wskazane zdania."),
    "uchylenie": dict(family="uchylenie", ztp="§ 85 ust. 3, § 94 ust. 3",
        pattern="uchyla się art. … / art. … uchyla się / skreśla się pkt … / w dziale II uchyla się rozdział 3a",
        effect="Oznacza jednostkę (lub zakres jednostek) jako uchyloną; numeracja pozostaje. Uchylenie rozdziału, "
               "oddziału albo działu uchyla jego artykuły."),
    "przenumerowanie": dict(family="dodanie", ztp="— (praktyka redakcyjna)",
        pattern="dotychczasową treść oznacza się jako ust. 1 i dodaje się ust. 2 w brzmieniu:",
        effect="Zmienia jednostkę bez podziału w jednostkę podzieloną (treść staje się ust. 1 lub pkt 1)."),
    "brzmienie_odroczone": dict(family="brzmienie", ztp="§ 106a (tekst jednolity)",
        pattern="[Obowiązuje do wejścia w życie …] w tekście jednolitym",
        effect="Brzmienie przyszłe odczytane z tekstu jednolitego, gdy zmiana wchodzi w życie później."),
}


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
        text = text.replace("−", "–")            # znak minus z PDF jako myślnik (tiret, zakres „2−4”)
        segs = segment(text)
        act.entry_into_force = ENTRY[0] if ENTRY else None
        global NESTED
        for root, meta in segs:
            NESTED = bool(re.search(r"\bo\s+zmianie\b|\bzmieniając", meta["title"]))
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
        NESTED = False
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
        clauses, cont = [], set()
        for c in RX_SPLIT.split(masked):
            parts = split_comma(c)
            cont.update(range(len(clauses) + 1, len(clauses) + len(parts)))
            clauses += parts
        clause_base: Optional[Address] = None
        ops: list[Operation] = []
        prev: Optional[Operation] = None
        content_txt = _strip_content(content)
        for ci, cl in enumerate(clauses):
            am = parse_address(cl.strip())
            if NESTED and am.addr.segs and re.match(r"^,\s*(?:we?\s+)?(?:art\.|§|ust\.|pkt|lit\.)", am.rest):
                # „w pkt 5, w art. 106l ust. 1 otrzymuje brzmienie”, „w lit. e, ust. 15c otrzymuje brzmienie”:
                # adres wewnątrz treści punktu ustawy zmieniającej
                outer = resolve(ctx, am.addr)
                am2 = parse_address(am.rest.lstrip(", "))
                join = lambda a: Address(outer.segs + (IN,) + a.segs)
                am = AddrMatch(Address(), join(am2.after) if am2.after else None,
                               [join(x) for x in am2.multi], am2.scope or am.scope, am2.rest)
                am.addr = join(am2.addr)
            # „w art. 52zo w ust. 1 … i w ust. 2 oraz w art. 52zp–52zr wyrazy „A” zastępuje się wyrazami „B””:
            # kilka miejsc bez słowa „użyte” – czytamy jak formułę „użyte w …”
            if (cl.strip().startswith("w ") and RX_MORE_PLACES.match(am.rest)
                    and not any(rx.match(am.rest) for _, rx in FORMULAS)):
                am = parse_address("użyte " + cl.strip())
            # „…, w pkt 2 skreśla się kropkę” – adres względem miejsca poprzedniej klauzuli
            target = resolve(clause_base if ci in cont and clause_base is not None else ctx, am.addr)
            clause_base = target
            am.multi = [resolve(ctx, x) for x in am.multi]
            rest = am.rest
            matched = False
            n0 = len(ops)
            if (am.scope or "").startswith("odnośnik") or RX_FOOTNOTE.match(rest):
                # odnośnik (przypis) do tytułu ustawy – Lewo nie przechowuje przypisów; zmiana nie zmienia tekstu
                continue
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
                    if am.scope and am.scope.startswith("tytuł "):
                        # „tytuł rozdziału 5 otrzymuje brzmienie” – nagłówek jednostki systematyzacyjnej
                        ops.append(Operation(OpKind.REPLACE_TEXT, **{**base, "target": Address()}, old="*",
                                             new=re.sub(r"\s+", " ", txt).strip()))
                    else:
                        for tg in targets:
                            ops.append(Operation(OpKind.REPLACE_UNIT, **{**base, "target": tg}, new=txt))
                elif name == "zmiana_wielu_miejsc":
                    qs = [quotes[int(x)] for x in re.findall(r"\x00(\d+)\x00", rest)]
                    infl = bool(m.group("infl"))
                    where = m.group("where")
                    titles: list[str] = []
                    places = where_list(where, ctx, titles) if where else [Address()]
                    for sc in titles:
                        if m.group("del"):
                            ops.append(Operation(OpKind.DELETE_TEXT, **{**base, "target": Address(), "scope": sc}, old=qs[-1]))
                        elif len(qs) >= 2:
                            ops.append(Operation(OpKind.REPLACE_TEXT, **{**base, "target": Address(), "scope": sc},
                                                 old=qs[-2], new=qs[-1]))
                    for tg in places:
                        if m.group("del"):
                            ops.append(Operation(OpKind.DELETE_TEXT, **{**base, "target": tg}, old=qs[-1],
                                                 all_forms=infl, confidence=0.8 if infl else 1.0))
                        elif len(qs) >= 2:
                            ops.append(Operation(OpKind.REPLACE_TEXT, **{**base, "target": tg}, old=qs[-2], new=qs[-1],
                                                 all_forms=infl or not where,
                                                 confidence=0.6 if not where else (0.8 if infl else 1.0)))
                    if not (places or titles) or (len(qs) < 2 and not m.group("del")):
                        matched = False
                        continue
                elif name == "zmiana_fragmentu":
                    targets = am.multi or [target]
                    g = m.groupdict()
                    if g["r_old"]:
                        old_t, old_p = frag_text(g["r_old"], quotes)
                        new_t, new_p = frag_text(g["r_new"], quotes)
                        pairs = [(old_t, new_t)]
                        for a_, b_ in re.findall(Q + r".*?" + Q, g["more"] or ""):
                            pairs.append((quotes[int(a_)], quotes[int(b_)]))
                        for tg in targets:
                            if old_p and g["r_old"].split()[0] in PUNCT and not re.search(Q, g["r_old"]):
                                # znak interpunkcyjny na końcu jednostki („kropkę zastępuje się średnikiem”)
                                plural = g["r_old"].split()[0] in ("średniki", "przecinki")
                                ops.append(Operation(OpKind.REPLACE_PUNCT, **{**base, "target": tg}, old=old_t, new=new_t,
                                                     all_forms=plural))
                            else:
                                for a_, b_ in pairs:
                                    ops.append(Operation(OpKind.REPLACE_TEXT, **{**base, "target": tg}, old=a_, new=b_))
                    elif g["a_new"]:
                        new_t, new_p = frag_text(g["a_new"], quotes)
                        for tg in targets:
                            if g["a_pos"]:
                                sc = {"scope": "przed"} if g["a_pos"] == "przed" else {}
                                ops.append(Operation(OpKind.INSERT_TEXT, **{**base, "target": tg, **sc},
                                                     old=quotes[int(g["a_anc"].strip("\x00"))], new=new_t))
                            elif new_p and len(new_t) == 1:
                                ops.append(Operation(OpKind.REPLACE_PUNCT, **{**base, "target": tg}, old="", new=new_t))
                            else:
                                ops.append(Operation(OpKind.INSERT_TEXT, **{**base, "target": tg, "scope": "na końcu"},
                                                     old=None, new=new_t))
                    else:
                        frag = g["d_old"] or g["d_old2"]
                        old_t, old_p = frag_text(frag, quotes)
                        for tg in targets:
                            if g["d_anc"]:
                                anc = quotes[int(g["d_anc"].strip("\x00"))]
                                sep = "" if old_p or old_t[:1] in ",;.)" else " "
                                ops.append(Operation(OpKind.REPLACE_TEXT, **{**base, "target": tg},
                                                     old=anc + sep + old_t, new=anc))
                            elif old_p and len(old_t) == 1:
                                ops.append(Operation(OpKind.REPLACE_PUNCT, **{**base, "target": tg}, old=old_t, new=""))
                            else:
                                ops.append(Operation(OpKind.DELETE_TEXT, **{**base, "target": tg}, old=old_t))
                elif name == "zmiana_zdania":
                    which = [w for w in (m.group("which"), m.group("which2")) if w]
                    if m.group("add"):
                        inline = quotes[int(m.group("inlz"))] if m.group("inlz") else content_txt
                        ops.append(Operation(OpKind.INSERT_TEXT, **{**base, "scope": "na końcu"}, old=None,
                                             new=re.sub(r"\s+", " ", inline).strip()))
                    else:
                        # od ostatniego: po skreśleniu zdania pierwszego drugie staje się pierwszym
                        for w in reversed(which):
                            ops.append(Operation(OpKind.DELETE_TEXT, **{**base, "scope": "zdanie " + w}, old="*"))
                elif name == "uchylenie":
                    what = m.groupdict().get("what") or ""
                    ms = re.match(r"^(rozdział|rozdziały|oddział|oddziały|dział|działy)\s+(.+?)[;,.]?$", what)
                    if ms:
                        # uchylenie jednostki systematyzacyjnej; kontekst „w dziale II” z początku klauzuli
                        lab = {"r": "Rozdział", "o": "Oddział", "d": "DZIAŁ"}[ms.group(1)[0]]
                        within = "".join(f"DZIAŁ {x}/" for x in re.findall(r"\bw\s+dziale\s+([IVXLC]+[a-z]*)", cl))
                        within += "".join(f"Rozdział {x}/" for x in re.findall(r"\bw\s+rozdziale\s+(\d+[a-z]*)", cl))
                        for num in re.split(r"\s*(?:,|\bi\b|\boraz\b)\s*", ms.group(2)):
                            if num:
                                ops.append(Operation(OpKind.REPEAL_UNIT, **{**base, "target": Address(),
                                                     "scope": f"{within}{lab} {num}"}))
                        break
                    if what:
                        wm = parse_address(what)
                        if not wm.addr.segs or wm.rest.strip(" ,;."):
                            matched = False     # np. „uchyla się poz. 10” (załącznik) – nie zgadujemy
                            continue
                        anchor = target if am.addr.segs else ctx
                        targets = [resolve(anchor, x) for x in wm.multi] or [resolve(anchor, wm.addr)]
                    else:
                        targets = am.multi or [target]
                    for tg in targets:
                        ops.append(Operation(OpKind.REPEAL_UNIT, **{**base, "target": tg}))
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
                    if re.match(r"^część\s+wspólną$", what):
                        # część wspólna wyliczenia (§ 56 ust. 1 ZTP) – po ostatnim punkcie
                        txt = quotes[int(m.group("inl"))] if m.group("inl") else content_txt
                        src = target if am.addr.segs or prev is None else prev.target
                        tg = src.parent() if src.last and src.last.type in (UnitType.PKT, UnitType.LIT, UnitType.TIR) else src
                        ops.append(Operation(OpKind.REPLACE_UNIT, **{**base, "target": tg, "scope": "część wspólna"}, new=txt))
                        break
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
            if matched:
                for o in ops[n0:]:
                    o.rule = o.rule or name
            if not matched:
                self.unparsed.append(Unparsed(ref, raw, str(ctx), f"brak formuły dla: {rest!r}"))
            if ops:
                prev = ops[-1]
        return ops
