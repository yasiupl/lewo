"""Odtwarzanie wersji aktu, gdy brak aktualnego tekstu jednolitego.

Strategia ("replay"):
  1. Punkt startowy = najnowszy tekst jednolity (obwieszczenie), a gdy go brak –
     tekst pierwotny. W ELI: references['Tekst jednolity dla aktu'] i
     references['Nowelizacje po tekście jednolitym'].
  2. Nowelizacje po t.j. sortujemy po DACIE WEJŚCIA W ŻYCIE danego przepisu
     (nie po dacie ogłoszenia!) – jedna ustawa może mieć kilka dat.
  3. Każdą operację aplikujemy; wynik = Version(source='reconstructed').
  4. Gdy pojawi się nowy t.j., porównujemy go z naszą rekonstrukcją na ten sam
     dzień (verify). Rozbieżności -> lista per jednostka; t.j. staje się nową bazą
     ("rebase"), a rozbieżności są sygnałem błędu parsera albo "zmian
     niewidocznych" (wyroki TK, sprostowania, błędy w samym t.j.).
"""
from __future__ import annotations

import copy
from dataclasses import dataclass
from datetime import date
from typing import Iterable

from .apply import apply_all, Result
from .model import Operation, Unit, Version
from .tree import render_unit


@dataclass
class Amendment:
    eli: str                     # akt zmieniający, np. 'DU/2026/779'
    effective: date              # data wejścia w życie (per grupa operacji)
    ops: list[Operation]


def replay(base: Version, amendments: Iterable[Amendment], until: date) -> tuple[Version, list[Result]]:
    cur = copy.deepcopy(base.root)
    applied, report = [], []
    for am in sorted(amendments, key=lambda a: (a.effective, a.eli)):
        if am.effective > until:
            continue
        cur, res = apply_all(cur, am.ops)
        applied.append(am.eli)
        report += res
    v = Version(act_eli=base.act_eli, valid_from=until, root=cur, source="reconstructed",
                parent=base.hash(), applied=base.applied + applied,
                consolidated_eli=base.consolidated_eli)
    return v, report


@dataclass
class Mismatch:
    key: str
    ours: str
    official: str


import re as _re


def norm_cmp(s: str) -> str:
    """Normalizacja do porównań rekonstrukcja vs t.j. (różnice typograficzne HTML/PDF)."""
    s = _re.sub(r"[‐‑‒–—−-]", "-", s)
    s = _re.sub(r"[„”“\"]", '"', s)
    s = s.replace("|", " ")
    s = _re.sub(r"\[[0-9a-z]{1,4}\]", "", s)   # indeks górny (PDF go gubi) – poza metryką
    # odesłania do Dz.U. aktualizowane redakcyjnie w t.j. – pomijamy w porównaniu
    s = _re.sub(r"\((?:t\.\s?j\.\s*)?Dz\.\s?U\.[^()]*(?:\([^()]*\)[^()]*)*\)", "", s)
    s = _re.sub(r"(?<=[a-ząćęłńóśźż])-(?=[a-ząćęłńóśźż])", "", s)   # przeniesienia „solidar-nościową”
    s = _re.sub(r"\s+", " ", s).strip()
    s = _re.sub(r"\s+([.,;:)])", r"\1", s)
    s = _re.sub(r"\(\s+", "(", s)
    s = _re.sub(r"\s*-\s*", "-", s)
    return _re.sub(r"\s+", "", s)   # ignorujemy różnice odstępów („Wprzypadku”)


def _index(u: Unit, prefix: str = "") -> dict[str, str]:
    out = {}
    for c in u.children:
        k = f"{prefix}/{c.seg.type.value}-{c.seg.num}"
        own = "(uchylony)" if c.repealed else c.text + (" // " + c.tail if c.tail else "")
        out[k] = norm_cmp(own)
        out.update(_index(c, k))
    return out


def verify(reconstructed: Version, official: Version, with_annexes: bool = False) -> list[Mismatch]:
    """Porównanie jednostka po jednostce. Załączniki (tabele, wykazy) domyślnie pominięte:
    ich zapis w HTML i PDF różni się układem, a nie treścią prawa."""
    a, b = _index(reconstructed.root), _index(official.root)
    if not with_annexes:
        a = {k: v for k, v in a.items() if not k.startswith("/zal-")}
        b = {k: v for k, v in b.items() if not k.startswith("/zal-")}
    keys = sorted(set(a) | set(b))
    return [Mismatch(k, a.get(k, "∅"), b.get(k, "∅")) for k in keys if a.get(k) != b.get(k)]
