"""Przepis o wejściu w życie -> data dla każdej operacji (częściowe daty wejścia w życie).

  Art. 89. Ustawa wchodzi w życie z dniem 1 stycznia 2022 r., z wyjątkiem:
  1) art. 6, art. 61 i art. 85–87, które wchodzą w życie z dniem następującym po dniu ogłoszenia;
  2) art. 1 pkt 59, pkt 67 lit. i, pkt 76 w zakresie art. 45b, pkt 77 i 78, art. 2 pkt 51, 58 i 64 …,
     które wchodzą w życie po upływie 3 miesięcy od dnia ogłoszenia;

Wynik: EntryRules(main=date|None, exceptions=[(spec, date|None, opis)]), gdzie spec to krotka
(art, pkt, lit, tiret) z None jako „cała jednostka”. Operacja należy do wyjątku, gdy jej
source_ref ('Art. 1 pkt 39 lit. a tiret pierwsze') zaczyna się od spec.
Daty względne liczone od daty ogłoszenia (promulgation z ELI). „W komunikacie” = None.
"""
from __future__ import annotations

import calendar
import datetime as dt
import re
from dataclasses import dataclass, field
from typing import Optional

MONTHS = {"stycznia": 1, "lutego": 2, "marca": 3, "kwietnia": 4, "maja": 5, "czerwca": 6, "lipca": 7,
          "sierpnia": 8, "września": 9, "października": 10, "listopada": 11, "grudnia": 12}
NUMWORDS = {"jednego": 1, "dwóch": 2, "trzech": 3, "czterech": 4, "pięciu": 5, "sześciu": 6, "siedmiu": 7,
            "ośmiu": 8, "dziewięciu": 9, "dziesięciu": 10, "dwunastu": 12}
ORD = {"pierwsze": "1", "drugie": "2", "trzecie": "3", "czwarte": "4", "piąte": "5", "szóste": "6"}


def add_months(d: dt.date, n: int) -> dt.date:
    m = d.month - 1 + n
    y = d.year + m // 12
    m = m % 12 + 1
    return dt.date(y, m, min(d.day, calendar.monthrange(y, m)[1]))


def parse_date(phrase: str, promulgated: Optional[str]) -> Optional[str]:
    p = re.sub(r"\s+", " ", phrase)
    m = re.search(r"z dniem (\d{1,2}) (\w+) (\d{4})", p)
    if m and m.group(2) in MONTHS:
        return f"{int(m.group(3)):04d}-{MONTHS[m.group(2)]:02d}-{int(m.group(1)):02d}"
    if not promulgated:
        return None
    d0 = dt.date.fromisoformat(promulgated)
    if "z dniem ogłoszenia" in p:
        return d0.isoformat()
    if "następującym po dniu ogłoszenia" in p:
        return (d0 + dt.timedelta(days=1)).isoformat()
    m = re.search(r"pierwszego dnia (\w+ )?miesiąca następującego po (?:upływie (\d+|\w+) (?:miesięcy|miesiąca|miesiące) od )?(?:dniu|dnia|miesiącu) ogłoszenia", p)
    if m:
        n = 0
        if m.group(2):
            n = int(m.group(2)) if m.group(2).isdigit() else NUMWORDS.get(m.group(2), 0)
        d = add_months(d0, n)
        d = add_months(d.replace(day=1), 1)
        return d.isoformat()
    m = re.search(r"po upływie (\d+|\w+) (dni|miesięcy|miesiąca|miesiące) od dnia ogłoszenia", p)
    if m:
        n = int(m.group(1)) if m.group(1).isdigit() else NUMWORDS.get(m.group(1), 0)
        if not n:
            return None
        if m.group(2) == "dni":
            return (d0 + dt.timedelta(days=n + 1)).isoformat()
        return (add_months(d0, n) + dt.timedelta(days=1)).isoformat()
    return None


Spec = tuple  # (art, pkt, lit, tiret)


@dataclass
class EntryRules:
    main: Optional[str] = None
    main_text: str = ""
    exceptions: list[tuple[Spec, Optional[str], str]] = field(default_factory=list)

    def date_for(self, source_ref: str) -> tuple[Optional[str], str]:
        ref = ref_tuple(source_ref)
        best = None
        for spec, date, txt in self.exceptions:
            if spec_match(spec, ref) and (best is None or _spec_len(spec) > _spec_len(best[0])):
                best = (spec, date, txt)
        if best:
            return best[1], best[2]
        return self.main, self.main_text


def _spec_len(s: Spec) -> int:
    return sum(1 for x in s if x is not None)


def ref_tuple(source_ref: str) -> Spec:
    """'Art. 1 pkt 39 lit. a tiret pierwsze' -> ('1','39','a','1')."""
    art = re.search(r"Art\.\s*(\d+[a-z]*)", source_ref)
    pkt = re.search(r"\bpkt\s+(\d+[a-z]*)", source_ref)
    lit = re.search(r"\blit\.\s+([a-z]+)", source_ref)
    tir = re.search(r"\btiret\s+(\w+)", source_ref)
    return (art.group(1) if art else None, pkt.group(1) if pkt else None,
            lit.group(1) if lit else None, ORD.get(tir.group(1), tir.group(1)) if tir else None)


def spec_match(spec: Spec, ref: Spec) -> bool:
    for s, r in zip(spec, ref):
        if s is None:
            return True
        if s != r:
            return False
    return True


def _expand(a: str, b: str) -> list[str]:
    ma, mb = re.match(r"^(\d+)([a-z]*)$", a), re.match(r"^(\d+)([a-z]*)$", b)
    if ma and mb and not ma.group(2) and not mb.group(2):
        return [str(k) for k in range(int(a), int(b) + 1)]
    return [a, b]


def parse_specs(s: str) -> list[Spec]:
    """'art. 1 pkt 59, pkt 67 lit. i, pkt 77 i 78, art. 2 pkt 51, 58 i 64 oraz art. 85–87' -> specy."""
    s = re.sub(r"\bw zakresie [^,;]*?(?=,|\s+(?:i|oraz)\s+(?:art|pkt)|$)", "", s)   # zawężenia pomijamy
    toks = re.findall(r"art\.|§|ust\.|zdani[ea]|pkt|lit\.|tiret|\d+[a-z]*|[a-z]{1,2}\b|pierwsze|drugie|trzecie|czwarte|"
                      r"[–-]|,|\bi\b|\boraz\b", s)
    out: list[Spec] = []
    cur = [None, None, None, None]
    level = None
    pending_range = False
    LV = {"art.": 0, "pkt": 1, "lit.": 2, "tiret": 3}
    for t in toks:
        if t in LV:
            level = LV[t]
            continue
        if t in ("§", "ust.", "zdanie", "zdania"):
            level = None        # jednostki aktu zmienianego („art. 20zw § 2”) – nie wyznaczają przepisu
            continue
        if t in (",", "i", "oraz"):
            continue
        if t in ("–", "-"):
            pending_range = True
            continue
        if level is None:
            continue
        val = ORD.get(t, t)
        if level == 2 and not re.match(r"^[a-z]{1,2}$", val):
            continue
        if level in (0, 1) and not re.match(r"^\d", val):
            continue
        if pending_range and out:
            prev = out[-1][level]
            out.pop()
            vals = _expand(prev, val) if prev else [val]
            pending_range = False
        else:
            vals = [val]
        for v in vals:
            cur[level] = v
            for k in range(level + 1, 4):
                cur[k] = None
            out.append(tuple(cur))
    # usuń prefiksy, które są tylko kontekstem (np. ('1',None..) przed ('1','59'..))
    res = []
    for i, sp in enumerate(out):
        nxt = out[i + 1] if i + 1 < len(out) else None
        if nxt and _spec_len(nxt) > _spec_len(sp) and spec_match(sp, nxt) and toks_context(sp, nxt):
            continue
        res.append(sp)
    return res


def toks_context(a: Spec, b: Spec) -> bool:
    return all(x == y for x, y in zip(a, b) if x is not None)


def parse_entry(lines: list[str], promulgated: Optional[str]) -> EntryRules:
    """lines: linie ustawy zmieniającej (format textify). Szuka ostatniego artykułu 'wchodzi w życie'."""
    idx = None
    for i, l in enumerate(lines):
        if re.match(r"^Art\.\s*\d+[a-z]*\.\s+(?:Ustawa|Niniejsza ustawa)\s+wchodzi w życie", l):
            idx = i
    rules = EntryRules()
    if idx is None:
        return rules
    # artykuły samej ustawy zmieniającej: odesłania „w zakresie art. 20zw …” wskazują akt zmieniany
    own_arts, bal = set(), 0
    for l in lines:
        if bal <= 0 and (m := re.match(r"^Art\.\s*(\d+[a-z]*)\.", l)):
            own_arts.add(m.group(1))
        bal = max(0, bal + l.count("„") - l.count("”"))
    if "1" not in own_arts:     # niepełny tekst (np. sam przepis końcowy) – nie filtrujemy
        own_arts = set()
    head = lines[idx]
    main_part = head.split(", z wyjątkiem")[0]
    rules.main = parse_date(main_part, promulgated)
    rules.main_text = main_part
    m = re.search(r"z wyjątkiem\s+(.*)$", head)
    tails = []
    if m and m.group(1).strip() and not m.group(1).strip().endswith(":"):
        tails.append(m.group(1))
    for l in lines[idx + 1:]:
        if re.match(r"^Art\.\s*\d+", l) or l.startswith(("Prezydent", "@")):
            break
        mm = re.match(r"^\d+[a-z]*\)\s*(.*)$", l)
        if mm:
            tails.append(mm.group(1))
    for t in tails:
        mk = re.search(r",?\s*(?:które|który|która)\s+(?:wchodz\w+|wejd\w+)\s+w\s+życie\s+(.*)$", t)
        if not mk:
            continue
        specs = [sp for sp in parse_specs(t[:mk.start()]) if not own_arts or sp[0] in own_arts]
        date = parse_date(mk.group(1), promulgated)
        for sp in specs:
            rules.exceptions.append((sp, date, mk.group(1).strip(" ;.")))
    return rules
