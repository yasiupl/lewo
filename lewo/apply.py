"""Aplikowanie operacji do drzewa aktu ("git apply") + diff.

Każda operacja daje wpis w raporcie: ok | fuzzy | conflict.
  ok       – dokładne dopasowanie, jednoznaczne,
  fuzzy    – dopasowanie po normalizacji (spacje twarde, „4%” vs „4 %”,
             łączniki), zastosowane, ale wymaga przeglądu,
  conflict – brak jednostki / brak wyrazów / kolizja numeracji;
             operacja NIE jest stosowana (jak konflikt w git apply).
"""
from __future__ import annotations

import copy
import difflib
import re
import unicodedata
from dataclasses import dataclass
from typing import Optional

from .model import Address, Operation, OpKind, Seg, Unit, UnitType
from .tree import parse_units, render, render_unit


class TargetNotFound(Exception):
    pass


@dataclass
class Result:
    op: Operation
    status: str            # ok | fuzzy | conflict
    message: str
    before: str = ""
    after: str = ""


def locate(root: Unit, addr: Address) -> Unit:
    node = root
    for seg in addr.segs:
        nxt = node.find(seg)
        if nxt is None:
            raise TargetNotFound(f"brak jednostki {seg} (szukano: {addr})")
        node = nxt
    return node


# ---------------------------------------------------------------- normalizacja

def norm(s: str) -> str:
    s = unicodedata.normalize("NFC", s)
    s = s.replace(" ", " ").replace(" ", " ").replace(" ", " ")
    s = re.sub(r"(\d)\s*%", r"\1 %", s)          # „4%” == „4 %”
    s = re.sub(r"[‐‑‒–—]", "–", s)               # warianty myślnika
    s = re.sub(r"[ \t]+", " ", s)
    return s


def _iter_units(u: Unit):
    yield u
    for c in u.children:
        yield from _iter_units(c)


RX_DZU = re.compile(r"\((?:t\.\s?j\.\s*)?Dz\.\s?U\.[^()]*(?:\([^()]*\)[^()]*)*\)")
DZU_ANY = r"\((?:t\.\s?j\.\s*)?Dz\.\s?U\.[^()]*(?:\([^()]*\)[^()]*)*\)"


def _tolerant(old: str) -> str:
    """Wzorzec tolerancyjny na odstępy i myślniki. Cytat Dz.U. w nawiasie pasuje do dowolnego cytatu Dz.U.:
    tekst jednolity aktualizuje odesłania redakcyjnie (§ 107 ust. 1 ZTP), a ustawa zmieniająca cytuje
    brzmienie z chwili jej uchwalenia."""
    parts = RX_DZU.split(norm(old))
    esc = [re.escape(p).replace(r"\ ", r"[\s   ]*").replace("–", "[‐‑‒–—-]").replace(r"\-", "[‐‑‒–—-]")
           for p in parts]
    return DZU_ANY.join(esc)


def _replace_in_unit(u: Unit, old: str, new: str) -> tuple[int, bool]:
    """Zastępuje we wszystkich tekstach poddrzewa. Zwraca (liczba, fuzzy?)."""
    count = 0
    for x in _iter_units(u):
        for attr in ("text", "tail"):
            val = getattr(x, attr)
            if old in val:
                count += val.count(old)
                setattr(x, attr, val.replace(old, new))
    if count:
        return count, False
    # dopasowanie po normalizacji: regex tolerancyjny na spacje, myślniki i cytaty Dz.U.
    rx = re.compile(_tolerant(old))
    for x in _iter_units(u):
        for attr in ("text", "tail"):
            val = getattr(x, attr)
            n = len(rx.findall(val))
            if n:
                count += n
                setattr(x, attr, rx.sub(new.replace("\\", "\\\\"), val))
    return count, bool(count)


ABBR = ("Dz.", "U.", "r.", "poz.", "ust.", "art.", "pkt", "lit.", "zm.", "t.j.", "np.", "nr", "tj.", "Nr")
SENT_ORD = {"pierwsz": 0, "drug": 1, "trzeci": 2, "czwart": 3, "piąt": 4, "ostatni": -1}


def split_sentences(text: str) -> list[str]:
    """Dzieli treść jednostki na zdania, chroniąc skróty („ust. 4”, „Dz. U.”)."""
    parts, start = [], 0
    for m in re.finditer(r"\.\s+(?=[A-ZĄĆĘŁŃÓŚŹŻ])", text):
        word = text[:m.start() + 1].split()[-1]
        if word in ABBR:
            continue
        parts.append(text[start:m.start() + 1])
        start = m.end()
    parts.append(text[start:])
    return parts


def sentence_index(scope: str) -> int:
    for k, v in SENT_ORD.items():
        if k in scope:
            return v
    raise ValueError(scope)


def _contains(u: Unit, s: str) -> bool:
    ns = norm(s)
    return any(ns in norm(x.text) or ns in norm(x.tail) for x in _iter_units(u))


def _replace_inflected(u: Unit, old: str, new: str) -> int:
    """Zastąpienie „w różnej liczbie i przypadku”: każdy wyraz dopasowany po temacie,
    końcówka przenoszona na nowy wyraz. Heurystyka – wynik zawsze do przeglądu."""
    ow, nw = old.split(), new.split()
    if len(ow) != len(nw):
        pat = re.compile(r"\b" + r"\s+".join(re.escape(w[:max(len(w) - 3, 2)]) + r"\w*" for w in ow))
        def rep(m):
            return new
    else:
        pat = re.compile(r"\b" + r"\s+".join("(" + re.escape(w[:max(len(w) - 3, 2)]) + r"\w*)" for w in ow) + r"\b",
                         re.IGNORECASE if ow[0][:1].islower() else 0)
        def rep(m):
            out = []
            for k, (o, n_) in enumerate(zip(ow, nw)):
                got = m.group(k + 1)
                cp = 0
                while cp < min(len(o), len(got)) and o[cp] == got[cp]:
                    cp += 1
                ending = got[cp:]
                cut = len(o) - cp
                out.append((n_[:len(n_) - cut] if cut else n_) + ending)
            return " ".join(out)
    count = 0
    for x in _iter_units(u):
        for attr in ("text", "tail"):
            val = getattr(x, attr)
            new_val, k = pat.subn(rep, val)
            if k:
                count += k
                setattr(x, attr, new_val)
    return count


def _last_text_unit(u: Unit) -> Unit:
    if u.tail:
        return u
    if u.children:
        return _last_text_unit(u.children[-1])
    return u


PL_ORDER = "aąbcćdeęfghijklłmnńoópqrsśtuvwxyzźż"


def _sort_key(num: str):
    """Kolejność oznaczeń wg polskiego alfabetu: 1l < 1ł < 1m; 5 < 5[1] < 5a."""
    m = re.match(r"^(\d+)([a-ząćęłńóśźż]*)(?:\[(\d+)([a-z]?)\])?$", num)
    if not m:
        return (0, (), 0)
    n, suf, sup, _ = m.groups()
    return (int(n), tuple(PL_ORDER.find(c) for c in suf), int(sup or 0))


def _slot(parent: Unit, seg: Seg) -> int:
    """Miejsce nowej jednostki bez kotwicy: przed pierwszym rodzeństwem tego samego typu o wyższym
    numerze, a w przeciwnym razie zaraz po ostatnim rodzeństwie tego typu (np. przed załącznikami)."""
    key, last = _sort_key(seg.num), -1
    for i, c in enumerate(parent.children):
        if c.seg.type != seg.type:
            continue
        if seg.type not in (UnitType.TIR, UnitType.TIR2) and _sort_key(c.seg.num) > key:
            return i
        last = i
    return last + 1 if last >= 0 else len(parent.children)


# ---------------------------------------------------------------- apply

SYST_ORDER = {"KSIĘGA": 0, "TYTUŁ": 1, "DZIAŁ": 2, "Rozdział": 3, "Oddział": 4}


def _headings(root: Unit):
    """(artykuł, indeks nagłówka, etykieta, numer, kontekst {etykieta: numer}) w kolejności tekstu."""
    cur: dict[str, str] = {}
    for u in root.children:
        for i, h in enumerate(u.heading or []):
            m = re.match(r"^(KSIĘGA|TYTUŁ|DZIAŁ|Dział|Rozdział|Oddział)\s+([^\s|]+)", h)
            if not m:
                continue
            lab = "DZIAŁ" if m.group(1) == "Dział" else m.group(1)
            for k in [k for k in cur if SYST_ORDER.get(k, 9) >= SYST_ORDER.get(lab, 9)]:
                cur.pop(k)
            cur[lab] = m.group(2)
            yield u, i, m.group(1), m.group(2), dict(cur)


def _retitle(root: Unit, op: Operation) -> Result:
    """„tytuł rozdziału 5 otrzymuje brzmienie” – nagłówek trzyma pierwszy artykuł rozdziału.
    Zakres: „tytuł Rozdział 5” albo „tytuł DZIAŁ IV/Rozdział 3” (z kontekstem „w dziale IV”)."""
    path = [p.split(" ", 1) for p in op.scope[len("tytuł "):].split("/")]
    label, num = path[-1]
    for u, i, lab, n, ctx in _headings(root):
        if lab.lower() == label.lower() and n == num and all(ctx.get(l2) == n2 for l2, n2 in path[:-1]):
            h = u.heading[i]
            if True:
                title = h.split("|", 1)[1].strip() if "|" in h else ""
                if op.kind == OpKind.INSERT_TEXT:
                    if not op.old or op.old not in title:
                        return Result(op, "conflict", f"nie znaleziono kotwicy „{op.old}” w tytule: {label} {num}")
                    sep = "" if (op.new or "")[:1] in ",;.)" else " "
                    new_title = title.replace(op.old, op.old + sep + (op.new or "").strip(), 1)
                elif op.old and op.old != "*":
                    # „w tytule rozdziału 2 wyrazy „…” zastępuje się wyrazami „…””
                    if op.old not in title:
                        return Result(op, "conflict", f"nie znaleziono „{op.old}” w tytule: {label} {num}")
                    new_title = re.sub(r"\s+([,;.])", r"\1", title.replace(op.old, (op.new or "").strip() if (op.new or "").strip()[:1] in ",;." else (op.new or "")))
                    new_title = re.sub(r"\s{2,}", " ", new_title).strip()
                else:
                    new_title = op.new
                new = f"{lab} {num} | {new_title}"
                if h == new:
                    return Result(op, "skip", "tytuł już w tym brzmieniu")
                u.heading[i] = new
                return Result(op, "ok", f"zmieniono tytuł: {label.lower()} {num}", h, new)
    return Result(op, "conflict", f"nie znaleziono nagłówka: {label} {num}")


def append_at_end(text: str, new: str) -> str:
    """„na końcu dodaje się wyrazy „…””: po przecinku (albo bez znaku) dopisujemy na końcu; przed kropką,
    średnikiem i dwukropkiem wstawiamy przed znakiem, chyba że nowy fragment sam kończy się znakiem."""
    piece = new.strip()
    text = text.rstrip()
    sep = "" if piece[:1] in ",;.)" else " "
    m = re.search(r"[.;:]$", text)
    if not m:
        return text + sep + piece
    core = text[:-1].rstrip()
    return core + sep + piece + ("" if re.search(r"[.;:,]$", piece) else m.group(0))


def _repeal_syst(root: Unit, op: Operation) -> Result:
    """„w dziale II uchyla się rozdział 3a”: artykuły od nagłówka do następnego nagłówka tego samego
    lub wyższego stopnia stają się uchylone, nagłówek dostaje tytuł „(uchylony)”.
    Zakres „w dziale III uchyla się rozdziały 1a–1c” obejmuje kolejne nagłówki tego stopnia od pierwszego
    do ostatniego z zakresu, w kolejności tekstu (bez zgadywania numeracji pośredniej)."""
    path = [p.split(" ", 1) for p in op.scope.split("/")]
    label, num = path[-1]
    lo, _, hi = (x.strip() for x in re.sub(r"\s*[–-]\s*", "-", num).partition("-"))
    hi = hi or lo
    within = path[:-1]
    lvl = SYST_ORDER.get(label, 9)
    cur: dict[str, str] = {}
    hit, open_, n = False, False, 0
    for u in root.children:
        for i, h in enumerate(u.heading or []):
            m = re.match(r"^(KSIĘGA|TYTUŁ|DZIAŁ|Dział|Rozdział|Oddział)\s+(\S+)", h)
            if not m:
                continue
            lab = "DZIAŁ" if m.group(1) == "Dział" else m.group(1)
            cur[lab] = m.group(2)
            for k in [k for k in cur if SYST_ORDER.get(k, 9) > SYST_ORDER.get(lab, 9)]:
                cur.pop(k)
            same = lab == label and all(cur.get(l2) == n2 for l2, n2 in within)
            if hit and SYST_ORDER.get(lab, 9) <= lvl and not (same and open_):
                hit = open_ = False
            if same and (m.group(2) == lo or hit):
                hit, open_ = True, m.group(2) != hi
                u.heading[i] = f"{m.group(1)} {m.group(2)} | (uchylony)"
        if hit and u.seg is not None and u.seg.type is UnitType.ART:
            if not u.repealed:
                u.repealed, u.text, u.children, u.tail = True, "", [], ""
                n += 1
    if n == 0:
        return Result(op, "conflict", f"nie znaleziono jednostki: {op.scope.replace('/', ' ')}")
    return Result(op, "ok", f"uchylono {label.lower()} {num} ({n} art.)")


def apply_op(root: Unit, op: Operation) -> Result:
    if op.kind in (OpKind.REPLACE_TEXT, OpKind.DELETE_TEXT, OpKind.INSERT_TEXT) and op.scope and op.scope.startswith("tytuł "):
        return _retitle(root, op)
    if op.kind == OpKind.REPEAL_UNIT and op.scope and re.match(r"^(?:\S+ \S+/)*(?:KSIĘGA|TYTUŁ|DZIAŁ|Rozdział|Oddział) ", op.scope):
        return _repeal_syst(root, op)
    if not op.target.segs and op.kind != OpKind.INSERT_UNIT:
        return Result(op, "conflict", "operacja wskazuje cały akt – adres nierozpoznany, nie stosuję")
    try:
        tgt = locate(root, op.target)
    except TargetNotFound as e:
        return Result(op, "conflict", str(e))
    before = "\n".join(render_unit(tgt))

    if op.kind == OpKind.REPLACE_UNIT and op.scope:
        txt = re.sub(r"\s+", " ", (op.new or "")).strip()
        if op.scope.startswith("zdani"):
            sents = split_sentences(tgt.text)
            k = sentence_index(op.scope)
            if k >= len(sents):
                return Result(op, "conflict", f"jednostka ma {len(sents)} zdań, brak: {op.scope}")
            sents[k % len(sents)] = txt
            tgt.text = " ".join(sents)
        elif op.scope.startswith("wprowadzenie"):
            tgt.text = txt
        elif op.scope.startswith("część"):
            tgt.tail = txt.lstrip("–- ").strip()
        else:
            return Result(op, "conflict", f"nieobsługiwany zakres: {op.scope}")
        return Result(op, "ok", f"nadano brzmienie: {op.scope}", before, "\n".join(render_unit(tgt)))

    if op.kind == OpKind.REPLACE_UNIT:
        new_units = parse_units((op.new or "").splitlines())
        extra: list[Unit] = []
        if len(new_units) > 1:
            same = [u for u in new_units if u.seg == tgt.seg]
            if same:
                extra = [u for u in new_units if u.seg != tgt.seg]
                new_units = same[:1]
        if len(new_units) != 1:
            return Result(op, "conflict", f"nowe brzmienie zawiera {len(new_units)} jednostek, oczekiwano 1")
        nu = new_units[0]
        nu.heading = tgt.heading
        status, msg = "ok", "nadano nowe brzmienie"
        if nu.seg != tgt.seg:
            status, msg = "fuzzy", f"oznaczenie w nowym brzmieniu ({nu.seg}) ≠ cel ({tgt.seg})"
        parent = locate(root, op.target.parent())
        idx = parent.index_of(tgt.seg)
        parent.children[idx] = nu
        added = []
        for k, ex in enumerate(extra):
            if parent.find(ex.seg) is None:
                parent.children.insert(parent.index_of(nu.seg) + 1 + len(added), ex)
                added.append(str(ex.seg))
        if added:
            status, msg = "fuzzy", msg + f"; w treści także {', '.join(added)} – dodano jako rodzeństwo"
        return Result(op, status, msg, before, "\n".join(render_unit(nu)))

    if op.kind == OpKind.REPEAL_UNIT:
        if tgt.repealed:
            return Result(op, "skip", "jednostka już uchylona (zmiana już w tekście bazowym)")
        tgt.repealed, tgt.text, tgt.children, tgt.tail = True, "", [], ""
        return Result(op, "ok", "uchylono", before, "\n".join(render_unit(tgt)))

    if op.kind == OpKind.INSERT_UNIT:
        new_units = parse_units((op.new or "").splitlines())
        if not new_units:
            return Result(op, "conflict", "brak treści dodawanych jednostek (nie rozpoznano cytatu)")
        got = [u.seg for u in new_units]
        status, msg = "ok", f"dodano {', '.join(str(s) for s in got)}"
        if op.new_units and got != op.new_units:
            status, msg = "fuzzy", f"polecenie: {[str(s) for s in op.new_units]}, treść: {[str(s) for s in got]}"
        existing = [nu for nu in new_units if tgt.find(nu.seg)]
        if existing and len(existing) == len(new_units):
            same = all(render_unit(tgt.find(nu.seg)) == render_unit(nu) for nu in new_units)
            if same:
                return Result(op, "skip", "jednostki już są w tekście (zmiana już zastosowana)")
            # nadpisujemy jak przy nadaniu brzmienia, ale sygnalizujemy
            for nu in new_units:
                tgt.children[tgt.index_of(nu.seg)] = nu
            return Result(op, "fuzzy", f"{', '.join(str(u.seg) for u in existing)} już istniały – nadpisano",
                          before, "\n".join(render_unit(tgt)))
        for nu in new_units:
            if tgt.find(nu.seg):
                return Result(op, "conflict", f"{nu.seg} już istnieje w {op.target}")
        if op.after is not None:
            idx = tgt.index_of(op.after.last)
            if idx < 0:
                return Result(op, "conflict", f"brak jednostki kotwicy {op.after}")
            tgt.children[idx + 1: idx + 1] = new_units
        else:
            tgt.children[_slot(tgt, new_units[0].seg):_slot(tgt, new_units[0].seg)] = new_units
        # walidacja porządku numeracji (§ 89 ZTP: 3a po 3, przed 4)
        nums = [_sort_key(c.seg.num) for c in tgt.children if c.seg.type == new_units[0].seg.type
                and c.seg.type not in (UnitType.TIR, UnitType.TIR2)]
        if nums != sorted(nums):
            status, msg = "fuzzy", msg + "; numeracja poza porządkiem"
        return Result(op, status, msg, before, "\n".join(render_unit(tgt)))

    if op.kind in (OpKind.REPLACE_TEXT, OpKind.DELETE_TEXT):
        new = "" if op.kind == OpKind.DELETE_TEXT else (op.new or "")
        if op.all_forms:
            n = _replace_inflected(tgt, op.old or "", new)
            if n == 0:
                if new and _contains(tgt, new):
                    return Result(op, "skip", "nowe wyrazy już w tekście (zmiana już zastosowana)")
                return Result(op, "conflict", f"nie znaleziono form wyrazów „{op.old}” w {op.target}")
            return Result(op, "fuzzy", f"zastąpiono {n}× z odmianą (heurystyka końcówek)", before,
                          "\n".join(render_unit(tgt)))
        if op.scope and op.scope.startswith("zdani") and op.old == "*":
            sents = split_sentences(tgt.text)
            k = sentence_index(op.scope)
            if k >= len(sents):
                return Result(op, "conflict", f"jednostka ma {len(sents)} zdań, brak: {op.scope}")
            del sents[k]
            tgt.text = " ".join(sents)
            return Result(op, "ok", f"skreślono {op.scope}", before, "\n".join(render_unit(tgt)))
        if op.scope and (op.scope.startswith("wprowadzenie") or op.scope.startswith("część")):
            attr = "text" if op.scope.startswith("wprowadzenie") else "tail"
            tmp = Unit(seg=None, text=getattr(tgt, attr))
            n, fuzzy = _replace_in_unit(tmp, op.old or "", new)
            setattr(tgt, attr, tmp.text)
        elif op.scope and op.scope.startswith("zdani"):
            sents = split_sentences(tgt.text)
            k = sentence_index(op.scope)
            if k >= len(sents):
                return Result(op, "conflict", f"jednostka ma {len(sents)} zdań, brak: {op.scope}")
            k = k % len(sents)
            tmp = Unit(seg=None, text=sents[k])
            n, fuzzy = _replace_in_unit(tmp, op.old or "", new)
            sents[k] = tmp.text
            tgt.text = " ".join(sents)
        else:
            n, fuzzy = _replace_in_unit(tgt, op.old or "", new)
        if n == 0 and new and _contains(tgt, new):
            return Result(op, "skip", "nowe wyrazy już w tekście (zmiana już zastosowana)")
        if n == 0:
            return Result(op, "conflict", f"nie znaleziono wyrazów „{op.old}” w {op.target}"
                                          + (f" ({op.scope})" if op.scope else ""))
        status = "fuzzy" if fuzzy else "ok"
        msg = f"zastąpiono {n}×" + (" (po normalizacji spacji/znaków)" if fuzzy else "")
        if n > 1:
            status, msg = "fuzzy", msg + " – wiele wystąpień, sprawdź zakres"
        return Result(op, status, msg, before, "\n".join(render_unit(tgt)))

    if op.kind == OpKind.INSERT_TEXT:
        if op.scope == "na końcu":
            u = tgt if op.new and op.new[:1].isupper() else _last_text_unit(tgt)
            if op.new and op.new[:1].isupper():   # nowe zdanie: dopisujemy po kropce
                u.text = (u.text.rstrip() + " " + op.new).strip()
            else:
                u.text = append_at_end(u.text, op.new or "")
            return Result(op, "ok", "dopisano na końcu", before, "\n".join(render_unit(tgt)))
        repl = (op.new + " " + op.old) if op.scope == "przed" else (op.old + " " + op.new)
        if op.new and op.new[0] in ",;.":
            repl = op.old + op.new
        n, fuzzy = _replace_in_unit(tgt, op.old or "", repl)
        if n == 0:
            return Result(op, "conflict", f"nie znaleziono kotwicy „{op.old}”")
        return Result(op, "fuzzy" if (fuzzy or n > 1) else "ok", f"wstawiono {n}×", before,
                      "\n".join(render_unit(tgt)))

    if op.kind == OpKind.REPLACE_PUNCT and op.all_forms and op.old:
        # „średniki zastępuje się przecinkami” – koniec każdej podjednostki
        n = 0
        for u in _iter_units(tgt):
            if not u.children and u.text.rstrip().endswith(op.old):
                u.text = u.text.rstrip()[: -len(op.old)] + op.new
                n += 1
        if n == 0:
            return Result(op, "conflict", f"żadna podjednostka nie kończy się znakiem „{op.old}”")
        return Result(op, "ok", f"„{op.old}” → „{op.new}” ({n}×)", before, "\n".join(render_unit(tgt)))

    if op.kind == OpKind.REPLACE_PUNCT:
        u = _last_text_unit(tgt)
        attr = "tail" if u.tail else "text"
        val = getattr(u, attr).rstrip()
        if op.old == "":
            if val.endswith(op.new):
                return Result(op, "skip", "znak już jest")
            setattr(u, attr, re.sub(r"[.;,]$", "", val) + op.new)
            return Result(op, "ok", f"dodano „{op.new}” na końcu", before, "\n".join(render_unit(tgt)))
        if not val.endswith(op.old):
            if op.new and val.endswith(op.new):
                return Result(op, "skip", f"jednostka już kończy się znakiem „{op.new}”")
            return Result(op, "conflict", f"jednostka nie kończy się znakiem „{op.old}”")
        setattr(u, attr, val[: -len(op.old)] + op.new)
        return Result(op, "ok", f"„{op.old}” → „{op.new}”", before, "\n".join(render_unit(tgt)))

    if op.kind == OpKind.RENUMBER:
        m = re.match(r"^(art\.|§|ust\.|pkt|lit\.)\s*(\S+)", op.new or "")
        types = {"art.": UnitType.ART, "§": UnitType.PAR, "ust.": UnitType.UST, "pkt": UnitType.PKT, "lit.": UnitType.LIT}
        if not m:
            return Result(op, "conflict", f"nie rozpoznano oznaczenia: {op.new}")
        from .model import Seg
        nt = types[m.group(1)]
        if tgt.children and any(c.seg.type.depth <= nt.depth for c in tgt.children):
            return Result(op, "conflict", "jednostka ma już podział na jednostki tego stopnia")
        # treść wraz z wyliczeniem (pkt, lit.) i częścią wspólną staje się pierwszą jednostką nowego stopnia
        tgt.children = [Unit(seg=Seg(nt, m.group(2).rstrip(".,;")), text=tgt.text, children=tgt.children, tail=tgt.tail)]
        tgt.text, tgt.tail = "", ""
        return Result(op, "ok", f"dotychczasową treść oznaczono jako {op.new}", before, "\n".join(render_unit(tgt)))

    return Result(op, "conflict", f"operacja {op.kind} nieobsługiwana")


def _safe_apply(root: Unit, op: Operation) -> Result:
    try:
        return apply_op(root, op)
    except Exception as e:  # noqa: BLE001 – jeden przepis nie może zatrzymać builda
        return Result(op, "conflict", f"błąd aplikatora: {type(e).__name__}: {e}")


def apply_all(root: Unit, ops: list[Operation]) -> tuple[Unit, list[Result]]:
    """Nie modyfikuje wejścia. Operacje w kolejności z ustawy zmieniającej."""
    new = copy.deepcopy(root)
    return new, [_safe_apply(new, op) for op in ops]


def unified_diff(before: Unit, after: Unit, name: str, a_label: str, b_label: str) -> str:
    a = render(before).splitlines(keepends=True)
    b = render(after).splitlines(keepends=True)
    return "".join(difflib.unified_diff(a, b, f"{name}@{a_label}", f"{name}@{b_label}", n=1))
