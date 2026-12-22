"""HTML (ELI) i PDF (Dziennik Ustaw) -> wspólny format linii.

Format linii (wejście dla tree.parse_units i parser.segment):
    Rozdział 6 | Podstawa obliczenia i wysokość podatku   nagłówek systematyzujący
    Art. 27. 1. treść                                     artykuł (+ pierwszy ustęp)
    2. treść / 3a) treść / b) treść / – treść             ustęp / punkt / litera / tiret
    @cw[pkt] treść                                         część wspólna jednostki danego typu
    | k1 | k2 |                                            wiersz tabeli (kontynuacja tekstu)
    „…”                                                    cytat (nowe brzmienie) w ustawie zmieniającej
Spacje twarde są zamieniane na zwykłe; odnośniki (przypisy) są usuwane.
"""
from __future__ import annotations

import hashlib
import io
import json
import os
import pathlib
import re
from typing import Iterable

from bs4 import BeautifulSoup, NavigableString, Tag

NBSP = re.compile(r"[    ]")
WS = re.compile(r"\s+")

HEADING_TYPES = {"part": "DZIAŁ", "bran": "DZIAŁ", "chpt": "Rozdział", "schp": "Oddział", "sect": "Oddział", "book": "KSIĘGA",
                 "titl": "TYTUŁ", "dzial": "DZIAŁ"}
UNIT_KIND = {"arti": "art", "para": "par", "pass": "ust", "pint": "pkt", "lett": "lit", "tire": "tir",
             "dtir": "tir2"}


def clean(s: str) -> str:
    s = WS.sub(" ", NBSP.sub(" ", s)).strip()
    s = re.sub(r"\s*\[Słowa kluczowe\]", "", s)   # pozostałość edytora w HTML części t.j. z ELI
    s = re.sub(r"\]\s*\[", "", s)            # [1][a] -> [1a]
    # „Art. 112 [1].” (get_text(" ") wokół <sup>) -> „Art. 112[1].”: inaczej art. 112[1]–112[8] zlewają się
    # z art. 112, a odesłania „art. 112 [1]” różnią się od tekstu z PDF
    s = re.sub(r"(?<=\d)\s+(\[\d{1,3}[a-z]{0,2}\])", r"\1", s)
    s = re.sub(r"([(„])\s+", r"\1", s)
    s = re.sub(r"\s+([),;:”])", r"\1", s)
    s = re.sub(r"\s+\.(?=\s|$)", ".", s)
    return s


# ======================================================================= HTML

MONTHS = {"stycznia": 1, "lutego": 2, "marca": 3, "kwietnia": 4, "maja": 5, "czerwca": 6, "lipca": 7,
          "sierpnia": 8, "września": 9, "października": 10, "listopada": 11, "grudnia": 12}
RX_FUT = re.compile(r"(?:wejdzie|wchodzi)\s+w\s+życie\s+z\s+dniem\s+(\d{1,2})\s+(\w+)\s+(\d{4})")


RX_GLOSS_REF = re.compile(r"o\s+której\s+mowa\s+w\s+odnośniku\s+(\d+)")
RX_SRC = re.compile(r"ustawy\s+z\s+dnia\s+\d{1,2}\s+\w+\s+(\d{4})\s+r\..*?\(Dz\.\s*U\.\s*(?:z\s+(\d{4})\s+r\.\s*)?poz\.\s*(\d+)")


def source_eli(note: str) -> str:
    """Odnośnik „… ustawy z dnia 16 czerwca 2023 r. o … (Dz. U. poz. 1598) …” -> 'DU/2023/1598'."""
    m = RX_SRC.search(re.sub(r"\s+", " ", note))
    if not m:
        return ""
    return f"DU/{m.group(2) or m.group(1)}/{m.group(3)}"


def _bold_text(u: Tag) -> bool:
    """Tekst jednostki złożony pogrubieniem – w t.j. z ELI tak wyróżnia się brzmienie, które wejdzie w życie."""
    t = u.select_one('div[data-template="xText"]')
    if t is None:
        return False
    b = t.find("b", class_="b")
    return b is not None and clean(b.get_text(" ")) == clean(t.get_text(" ")) and len(clean(t.get_text(" "))) > 0


def _annotate_future(root: Tag) -> None:
    """Jednostka w brzmieniu odroczonym (§ 106a ZTP): odnośnik w nagłówku mówi „wejdzie w życie z dniem …”
    albo odsyła do odnośnika, który to mówi („Dodany przez art. 1 pkt 12 ustawy, o której mowa w odnośniku 6”),
    a tekst jest pogrubiony. data-lewo-kind: „dodana” albo „zmieniona” – według początku odnośnika."""
    notes: dict[str, str] = {}
    for a in root.select("a.gloss-link"):
        sup = a.find("sup")
        inner = a.select_one(".pro-gloss-inner")
        if sup is not None and inner is not None:
            notes.setdefault(sup.get_text("").strip().rstrip(")"), NBSP.sub(" ", inner.get_text(" ")))
    for u in root.select("div.unit"):
        own = [g for g in u.select(".pro-gloss-inner") if g.find_parent("div", class_="unit") is u]
        txt = NBSP.sub(" ", " ".join(g.get_text(" ") for g in own))
        m = RX_FUT.search(txt)
        src_txt = txt
        ref = RX_GLOSS_REF.search(txt)
        if ref and ref.group(1) in notes:
            src_txt = notes[ref.group(1)]
            if not m and _bold_text(u):
                m = RX_FUT.search(src_txt)
        if m and m.group(2) in MONTHS:
            u["data-lewo-from"] = f"{int(m.group(3)):04d}-{MONTHS[m.group(2)]:02d}-{int(m.group(1)):02d}"
            src = source_eli(src_txt)
            if src:
                u["data-lewo-src"] = src
            head = txt.strip().lower()
            u["data-lewo-kind"] = "dodana" if head.startswith("dodan") else "zmieniona"


def _strip_glosses(root: Tag) -> None:
    for a in root.select("a.gloss-link, div.gloss-section, div.gloss"):
        a.decompose()
    # indeks górny w oznaczeniach (art. 22¹) -> zapis ZTP § 89: 22[1]
    for sup in root.find_all(["sup", "SUP"]):
        sup.replace_with("[" + sup.get_text("").strip() + "]")
    for a in root.select("span.xHidden"):
        # xHidden zawiera cytowanie Dz.U. w ustawach zmieniających – zachowujemy jego tekst
        if a.name == "span" and "xHidden" in (a.get("class") or []):
            a.unwrap()
            continue
        a.decompose()


def _table_lines(tbl: Tag) -> list[str]:
    rows = []
    for tr in tbl.find_all("tr"):
        if tr.find("table"):
            continue
        cells = [clean(td.get_text("")) for td in tr.find_all(["td", "th"], recursive=False)]
        cells = [c for c in cells]
        if any(cells):
            # pierwsza kolumna w tabelach ELI bywa techniczna (pusta)
            if cells and cells[0] == "" and len(cells) > 2:
                cells = cells[1:]
            rows.append("| " + " | ".join(cells) + " |")
    return rows


def _label(unit: Tag) -> str:
    h = unit.find("h3", recursive=False)
    if h is None:
        inner = unit.find(class_="unit-inner", recursive=False)
        h = inner.find("h3", recursive=False) if inner else None
    return re.sub(r"\s+([.)])", r"\1", clean(h.get_text(" "))) if h else ""


def _unit_kind(unit: Tag) -> str:
    did = unit.get("data-id") or ""
    return did.split("_")[0]


def _render_unit(unit: Tag, out: list[str], seen: set) -> None:
    kind = _unit_kind(unit)
    label = _label(unit)
    if kind in HEADING_TYPES:
        title = ""
        t = unit.find(class_=re.compile("title"))
        if t is not None:
            title = clean(t.get_text(" "))
        # nagłówek: 'Rozdział 6 | tytuł'
        name = label or f"{HEADING_TYPES[kind]} {(unit.get('data-id') or '').split('_', 1)[-1]}"
        if title and title in name:
            name = name.replace(title, "").strip(" -–")
        inner = unit.find(class_="unit-inner", recursive=False) or unit
        # podtytuł w treści jednostki systematyzacyjnej (KPC: Dział I „Właściwość sądu” + „Przepis wstępny”)
        for x in inner.find_all("div", attrs={"data-template": "xText"}, recursive=False):
            title = f"{title} {clean(x.get_text(' '))}".strip()
        out.append(f"{name} | {title}".rstrip(" |"))
        for ch in inner.find_all(recursive=False):
            if isinstance(ch, Tag) and "unit" in (ch.get("class") or []):
                _render_unit(ch, out, seen)
        return
    # duplikaty jednostek w t.j. (to samo oznaczenie w dwóch brzmieniach: obecnym i przyszłym)
    key = (id(unit.parent), unit.get("data-id"))
    fut_from = unit.get("data-lewo-from") or ""
    if key in seen or (fut_from and FUTURES is not None and _has_sibling_twin(unit)):
        fut: list[str] = []
        seen2 = set()
        _render_unit_plain(unit, fut, seen2)
        if FUTURES is not None:
            FUTURES.append((fut_from, unit.get("id") or "", fut, "brzmienie", unit.get("data-lewo-src") or ""))
        out.append(f"@dup {unit.get('id')} {fut_from}")
        return
    if fut_from and FUTURES is not None and ASOF and fut_from > ASOF:
        fut = []
        _render_unit_plain(unit, fut, set())
        if unit.get("data-lewo-kind") == "dodana":
            # jednostka dodana przepisem, który wejdzie w życie później: nie należy do stanu w dniu t.j.
            FUTURES.append((fut_from, unit.get("id") or "", fut, "nowa", unit.get("data-lewo-src") or ""))
            return
        # brzmienie przyszłe bez obecnego obok: zostaje w tekście, build podmienia je na obecne z rekonstrukcji
        FUTURES.append((fut_from, unit.get("id") or "", fut, "zmieniona", unit.get("data-lewo-src") or ""))
    seen.add(key)

    inner = unit.find(class_="unit-inner", recursive=False)
    texts_before: list[str] = []
    child_lines: list[str] = []
    tail: list[str] = []
    had_children = False
    if inner is not None:
        for ch in inner.children:
            if isinstance(ch, NavigableString):
                continue
            cls = ch.get("class") or []
            if "trailer" in cls:
                continue          # interpunkcja po cytacie – dołączona w _cite_lines
            if "unit" in cls:
                had_children = True
                _render_unit(ch, child_lines, seen)
            elif "cite-box" in cls:
                had_children = True
                child_lines.extend(_cite_lines(ch, seen))
            elif ch.name == "ul" and "enum" in cls:
                if MODE_TJ and len(ch.find_all("li", recursive=False)) <= 1:
                    t = clean(ch.get_text(""))
                    t = re.sub(r"^[–-]\s*", "", t)
                    if t:
                        tail.append("@cwp " + t)
                else:
                    had_children = True
                    child_lines.extend(_enum_lines(ch, 1, seen))
            elif ch.get("data-template") or ch.name in ("div", "p", "span"):
                tables = ch.find_all("table")
                if ch.name == "tr" or tables:
                    for tb in ch.find_all("table", recursive=True):
                        if tb.find("table"):
                            continue
                        (tail if had_children else texts_before).extend(_table_lines(tb))
                    # tekst poza tabelą
                    for tb in tables:
                        tb.extract()
                txt = clean(ch.get_text(""))
                if txt:
                    (tail if had_children else texts_before).append(txt)
            elif ch.name in ("tr", "table"):
                (tail if had_children else texts_before).extend(_table_lines(ch))

    first = texts_before[0] if texts_before else ""
    prefix = label if kind != "tire" else "–"
    if kind == "dtir":
        prefix = "– –"
    out.append(f"{prefix} {first}".strip())
    out.extend(texts_before[1:])
    out.extend(child_lines)
    for t in tail:
        if t.startswith("|"):
            out.append(t)
        elif t.startswith("@cwp "):
            out.append("@cw " + t[5:])     # część wspólna rodzica (wyliczenia)
        else:
            out.append(f"@cw[{UNIT_KIND.get(kind, kind)}] {t.lstrip('–- ').strip()}")


FUTURES: list | None = None
MODE_TJ = False
ASOF: str | None = None     # data tekstu jednolitego: jednostki „wejdzie w życie” po niej są przyszłe (§ 106a ZTP)


def _enum_lines(ul: Tag, level: int, seen: set) -> list[str]:
    """Lista tiretów w ustawie zmieniającej (ul.enum > li): '– polecenie' + cytat + podlisty."""
    out: list[str] = []
    for li in ul.find_all("li", recursive=False):
        parts = li.find_all("div", recursive=False)
        body = parts[1] if len(parts) > 1 else li
        texts: list[str] = []
        sub: list[str] = []

        def walk(node: Tag):
            for ch in node.children:
                if isinstance(ch, NavigableString):
                    continue
                cls = ch.get("class") or []
                if "cite-box" in cls:
                    sub.extend(_cite_lines(ch, seen))
                elif ch.name == "ul" and "enum" in cls:
                    sub.extend(_enum_lines(ch, level + 1, seen))
                elif "unit" in cls:
                    _render_unit(ch, sub, seen)
                elif ch.get("data-template"):
                    t = clean(ch.get_text(""))
                    if t:
                        (texts if not sub else sub).append(t)
                else:
                    walk(ch)
        walk(body)
        mark = "– – " if level > 1 else "– "
        first = re.sub(r"^[–-]\s*", "", " ".join(texts)).strip()
        out.append(mark + first)
        out.extend(sub)
    return out


def _has_sibling_twin(unit: Tag) -> bool:
    did = unit.get("data-id")
    for sib in unit.find_previous_siblings("div"):
        if sib.get("data-id") == did:
            return True
    return False


def _render_unit_plain(unit: Tag, out: list[str], seen: set) -> None:
    global FUTURES
    saved, FUTURES = FUTURES, None
    try:
        _render_unit(unit, out, seen)
    finally:
        FUTURES = saved


def _cite_lines(box: Tag, seen: set) -> list[str]:
    body = box.find(class_="cite-body") or box
    lines: list[str] = []
    for ch in body.children:
        if isinstance(ch, NavigableString):
            t = clean(str(ch))
            if t:
                lines.append(t)
            continue
        if "unit" in (ch.get("class") or []):
            _render_unit(ch, lines, set())
        elif ch.name == "table" or ch.find("table"):
            lines.extend(_table_lines(ch))
        else:
            t = clean(ch.get_text(""))
            if t:
                lines.append(t)
    if not lines:
        return []
    trailer = ""
    inner_tr = box.find(class_="trailer", recursive=False)
    nxt = box.find_next_sibling()
    if inner_tr is not None:
        trailer = clean(inner_tr.get_text(""))
    elif nxt is not None and "trailer" in (nxt.get("class") or []):
        trailer = clean(nxt.get_text(""))
    lines[0] = "„" + lines[0]
    lines[-1] = lines[-1] + "”" + trailer
    return lines


def html_to_lines(html: bytes | str, obwieszczenie: bool = False, futures: list | None = None,
                  asof: str | None = None) -> list[str]:
    """futures: jeśli podana, dostaje (data, id-HTML, linie, rodzaj) dla brzmień odroczonych (duplikatów w t.j.,
    rodzaj „brzmienie”) i jednostek dodanych z późniejszą datą wejścia w życie niż `asof` (rodzaj „nowa”)."""
    out = _html_to_lines(html, obwieszczenie, futures, asof, "lxml")
    if not out:
        # część starszych HTML z ELI ma <div> wewnątrz <span>/<h1> (dymki objaśnień); parser lxml zamyka wtedy
        # znaczniki inaczej i cała treść trafia do dymka, który usuwamy. html.parser zachowuje jawne domknięcia.
        out = _html_to_lines(html, obwieszczenie, futures, asof, "html.parser")
    return out


def _html_to_lines(html, obwieszczenie, futures, asof, parser: str) -> list[str]:
    global FUTURES, MODE_TJ, ASOF
    ASOF = asof
    if futures is not None:
        futures.clear()
    soup = BeautifulSoup(html, parser)
    _annotate_future(soup)
    _strip_glosses(soup)
    FUTURES = futures
    MODE_TJ = obwieszczenie
    out: list[str] = []
    seen: set = set()
    parts = soup.select("div.part")
    # w części HTML (np. Dz.U. 2009 poz. 11) w div.part są tylko załączniki, a treść ustawy jest poza nimi
    outside = [u for u in soup.select("div.unit")
               if u.find_parent("div", class_="unit") is None and u.find_parent("div", class_="part") is None]
    if not parts:
        parts = [soup]
    elif outside:
        parts = [None] + parts
    body_done = False
    for part in parts:
        if part is None:
            for u in outside:
                _render_unit(u, out, seen)
            body_done = True
            continue
        h = part.find("h2", recursive=False)
        title = clean(h.get_text(" ")) if h is not None else ""
        if title.startswith("Treść obwieszczenia"):
            continue
        mz = re.match(r"^Załącznik\s+nr\s+(\S+)\s*[–-]?\s*(.*)$", title)
        if mz and body_done:
            if not obwieszczenie:
                break          # załączniki ustawy zmieniającej – poza zakresem parsera
            out.append(f"@zal {mz.group(1)} | {mz.group(2).strip()}")
            for blk in part.find_all(recursive=False):
                if blk.name == "h2":
                    continue
                for ch in (blk.find_all(recursive=False) if blk.name == "div" and "block" in (blk.get("class") or []) else [blk]):
                    if isinstance(ch, Tag) and "unit" in (ch.get("class") or []):
                        _render_unit(ch, out, seen)
                    elif isinstance(ch, Tag) and (ch.name in ("table", "tr") or ch.find("table")):
                        out.extend(_table_lines(ch))
                    elif isinstance(ch, Tag):
                        t = clean(ch.get_text(""))
                        if t and not re.fullmatch(r"\[?\d+\)?\]?", t):
                            out.append(t)
            continue
        tops = [u for u in part.select("div.unit") if u.find_parent("div", class_="unit") is None]
        for u in tops:
            kind = _unit_kind(u)
            if obwieszczenie and kind in ("pass", "pint", "para") and parts == [soup]:
                continue  # treść samego obwieszczenia (HTML bez podziału na części)
            _render_unit(u, out, seen)
        body_done = True
    FUTURES = None
    return out


HTML_ID_TYPES = {"arti": "art.", "para": "§", "pass": "ust.", "pint": "pkt", "lett": "lit.", "tire": "tiret"}


def html_id_to_address(hid: str) -> str:
    """'chpt_6-arti_26hb-pass_1-pint_2' -> 'art. 26hb ust. 1 pkt 2'."""
    parts = []
    for seg in hid.split("-"):
        if "_" not in seg:
            continue
        k, n = seg.split("_", 1)
        if k in HTML_ID_TYPES:
            lab = HTML_ID_TYPES[k]
            parts.append(f"{lab} {n}")
    return " ".join(parts)


# ======================================================================= PDF

RX_PAGE_HEAD = re.compile(r"^Dziennik Ustaw\s*[–-]\s*\d+\s*[–-]\s*Poz\.\s*\d+\s*$")
# indeks górny w numerze jednostki (art. 9[1], § 2[1a]) – w PDF złożony mniejszą czcionką, patrz _keep_indices
IDX = r"(?:\[\d+[a-z]{0,2}\])?"
# liczebnik słowny w nagłówkach kodeksów: „KSIĘGA PIERWSZA”, „TYTUŁ WSTĘPNY”, „CZĘŚĆ OGÓLNA” (tree.ORDINAL)
from .tree import ORDINAL  # noqa: E402
RX_MARKER = re.compile(
    rf"^(?:„)?(?:Art\.\s*\d+[a-ząćęłńóśźż]*{IDX}\.|§\s*\d+[a-ząćęłńóśźż]*{IDX}\.|\d+[a-ząćęłńóśźż]{{0,3}}{IDX}\.\s|"
    rf"\d+[a-ząćęłńóśźż]{{0,3}}{IDX}\)|[a-z]{{1,3}}\)|[–-]\s|"
    rf"DZIAŁ\s|Rozdział\s+\d|Oddział\s+\d|(?:KSIĘGA|TYTUŁ|CZĘŚĆ)\s+(?:[IVXLC]+\b|\d|{ORDINAL})|"
    rf"Załącznik\s+nr\s+\d|@zal\s)")
# grupa drobnych znaków będąca indeksem górnym: „[1]”, „[12a]” albo (starsze PDF-y) gołe „1” tuż za cyfrą
RX_IDX_GROUP = re.compile(r"^\[\d{1,3}[a-z]{0,2}\]$")
RX_IDX_BARE = re.compile(r"^\d{1,3}[a-z]{0,2}$")


def _keep_indices(chars: list[dict], min_size: float) -> set[int]:
    """Znaki indeksu górnego, które przeżywają filtr drobnej czcionki.

    Przypisy (odnośniki „2)”, treść przypisu) są złożone poniżej min_size i wypadają, ale tą samą
    drobną czcionką Dziennik Ustaw składa indeks górny w numerach jednostek: „Art. 9[1].”, „§ 2[1].”,
    „art. 505[1]”. Bez niego art. 9[1] zlewa się z art. 9 – w KPC to setki jednostek.
    Grupa drobnych znaków w jednej linii jest indeksem, gdy ma postać „[1]”, albo gdy jest gołą liczbą
    („1”, „1a”) doklejoną do cyfry pełnej wielkości i nie kończy się nawiasem odnośnika – wtedy
    dopisujemy nawiasy (zapis § 89 ZTP)."""
    keep: set[int] = set()
    # kolejność znaków w strumieniu PDF nie zawsze jest wzrokowa: składamy linie (tolerancja 3 pt jak
    # w pdfplumber) i porządkujemy je od lewej
    rows: list[list[dict]] = []
    for ch in sorted(chars, key=lambda x: x["top"]):
        if rows and abs(ch["top"] - rows[-1][0]["top"]) <= 3:
            rows[-1].append(ch)
        else:
            rows.append([ch])
    for row in rows:
        row.sort(key=lambda x: x["x0"])
        n = len(row)
        i = 0
        while i < n:
            c = row[i]
            if c.get("size", 10) >= min_size:
                i += 1
                continue
            j = i
            while j + 1 < n and row[j + 1].get("size", 10) < min_size and row[j + 1]["x0"] - row[j]["x1"] < 1.5:
                j += 1
            grp = row[i:j + 1]
            txt = "".join(x["text"] for x in grp).strip()   # drobna spacja za indeksem należy do grupy
            prev = row[i - 1] if i > 0 else None
            nxt = row[j + 1] if j + 1 < n else None
            glued = (prev is not None and prev.get("size", 10) >= min_size and prev["text"].isdigit()
                     and c["x0"] - prev["x1"] < 1.0)
            if RX_IDX_GROUP.match(txt):
                keep.update(id(x) for x in grp)
            elif glued and RX_IDX_BARE.match(txt) and not (nxt is not None and nxt["text"] == ")"):
                body = [x for x in grp if x["text"].strip()]
                body[0]["text"] = "[" + body[0]["text"]
                body[-1]["text"] = body[-1]["text"] + "]"
                keep.update(id(x) for x in grp)
            i = j + 1
    return keep


# Wydobycie tekstu z PDF-a to najdroższy krok builda, a jest funkcją samych bajtów pliku –
# trzymamy więc wynik na dysku w cache API (LEWO_CACHE, w CI leci w artefakcie razem z nim).
# Numer wersji podbijamy przy każdej zmianie reguł ekstrakcji, żeby stary wynik nie przeżył poprawki.
PDF_TEXT_VERSION = "2"   # 2: indeksy górne „[1]” i nagłówki KSIĘGA/TYTUŁ/CZĘŚĆ


def _pdf_cache_dir() -> pathlib.Path:
    """Katalog cache czytany przy wywołaniu, żeby LEWO_CACHE dało się ustawić także w testach."""
    return pathlib.Path(os.environ.get("LEWO_CACHE",
                                       pathlib.Path(__file__).resolve().parents[1] / "data" / "cache")) / "pdftext"


def pdf_to_lines(pdf: bytes, min_size: float = 9.5) -> list[str]:
    """Wynik z dysku, gdy ten sam PDF był już czytany (patrz PDF_TEXT_VERSION)."""
    key = hashlib.sha1(pdf).hexdigest()
    f = _pdf_cache_dir() / f"{key}-{min_size}-{PDF_TEXT_VERSION}.json"
    try:
        if f.is_file():
            lines = json.loads(f.read_text(encoding="utf-8"))
            if isinstance(lines, list) and all(isinstance(x, str) for x in lines):
                return lines
    except Exception:  # noqa: BLE001 – uszkodzony plik cache nie może zatrzymać builda
        pass
    lines = _pdf_to_lines(pdf, min_size)
    try:
        f.parent.mkdir(parents=True, exist_ok=True)
        tmp = f.with_name(f"{f.name}.{os.getpid()}.tmp")   # zapis atomowy: build czyta cache z wielu wątków
        tmp.write_text(json.dumps(lines, ensure_ascii=False), encoding="utf-8")
        tmp.replace(f)
    except Exception:  # noqa: BLE001
        pass
    return lines


def _pdf_to_lines(pdf: bytes, min_size: float = 9.5) -> list[str]:
    """Ekstrakcja z PDF Dziennika Ustaw: bez przypisów i odnośników (czcionka < 9,5 pt), bez nagłówków
    stron, z połączonymi przeniesieniami i liniami zawiniętymi.
    Część wspólna: linia '– …' na wcięciu znacznika wyliczenia (pkt/lit) – a nie głębiej, jak tiret."""
    import pdfplumber

    raw: list[tuple[float, str]] = []
    # „Załącznik nr 3” albo jedyny załącznik: „Załącznik do ustawy z dnia …” (nie: „… do obwieszczenia”)
    rx_zal = re.compile(r"^Załącznik\s+(?:nr\s+(\d+[a-z]*)$|do\s+ustawy\s+z\s+dnia\b)")
    with pdfplumber.open(io.BytesIO(pdf)) as doc:
        for page in doc.pages:
            keep = _keep_indices(page.chars, min_size)
            p = page.filter(lambda o: o.get("object_type") != "char" or o.get("size", 10) >= min_size
                            or id(o) in keep)
            lines = [(ln["top"], ln["x0"], NBSP.sub(" ", ln["text"]).strip())
                     for ln in p.extract_text_lines(layout=False, strip=True)]
            # nagłówki załączników bywają złożone mniejszą czcionką (9 pt) – dodajemy je wprost
            if "Załącznik" in (page.extract_text() or ""):
                for ln in page.extract_text_lines(layout=False, strip=True):
                    m = rx_zal.match(NBSP.sub(" ", ln["text"]).strip())
                    if m:
                        lines.append((ln["top"], 0.0, f"@zal {m.group(1) or '1'} |"))
            for top, x0, t in sorted(lines, key=lambda z: (round(z[0], 1), z[1])):
                if not t or RX_PAGE_HEAD.match(t):
                    continue
                raw.append((x0, t))
            # pdfplumber trzyma obiekty każdej strony do końca pliku; t.j. ma kilkaset stron (szczyt ok. 1,9 GB)
            for pg in (p, page):
                (getattr(pg, "close", None) or getattr(pg, "flush_cache", lambda: None))()
    out: list[str] = []
    x_of: dict[str, float] = {}       # ostatnie wcięcie znacznika danego typu
    for x0, t in raw:
        starts = bool(RX_MARKER.match(t))
        # „… do ukończenia / 25. roku życia” – liczba z kropką na początku zawiniętej linii, nie ustęp
        # (tekst ustępu zaczyna się wielką literą albo nawiasem „(uchylony)”)
        if starts and re.match(r"^\d+[a-z]*\.\s+[a-ząćęłńóśźż]", t):
            starts = False
        if out and not starts:
            prev = out[-1]
            if prev.endswith("-") and t[:1].islower() and not prev.endswith(" -"):
                out[-1] = prev[:-1] + t
            else:
                out[-1] = prev + " " + t
            continue
        if t.startswith("– ") and not t.startswith("– –"):
            lvl = None
            for k in ("lit", "pkt"):
                if k in x_of and abs(x0 - x_of[k]) < 3:
                    lvl = k
                    break
            if lvl:
                out.append(f"@cw[^{lvl}] " + t[2:])
                continue
        if re.match(r"^(?:„)?[a-z]{1,3}\)", t):
            x_of["lit"] = x0
        elif re.match(r"^(?:„)?\d+[a-z]{0,3}\)", t):
            x_of["pkt"] = x0
            x_of.pop("lit", None)
        elif re.match(r"^(?:„)?(?:Art\.|\d+[a-z]{0,3}(?:\[\d+[a-z]{0,2}\])?\.\s)", t):
            x_of.clear()
        out.append(t)
    return out


def text_to_lines(kind: str, data: bytes, obwieszczenie: bool = False, futures: list | None = None,
                  asof: str | None = None) -> list[str]:
    if kind == "html":
        return html_to_lines(data, obwieszczenie=obwieszczenie, futures=futures, asof=asof)
    return pdf_to_lines(data)
