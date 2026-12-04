"""Pokrycie: które ustawy zmieniane przez Sejm ma już Lewo, a których brakuje.

Cel jest taki, żeby każde kolejne posiedzenie Sejmu zastało w Lewie pełną historię tekstu
ustaw, nad którymi obraduje. Kolejność jest więc odwrotna niż w `odwolania`: tam idziemy od
śledzonych aktów do ich sąsiadów, tutaj od projektów w Sejmie do ustaw, których dotyczą.

Źródłem jest tytuł druku („o zmianie ustawy – Kodeks karny”). Tytuł nie wymienia ustaw
ukrytych pod „oraz niektórych innych ustaw”, więc wynik jest dolnym oszacowaniem – pełną
listę zmienianych ustaw ma dopiero tekst druku albo, po ogłoszeniu, pole „Akty zmienione”.
"""
from __future__ import annotations

import collections
import re
import urllib.parse

from . import eli

# „Poselski projekt ustawy o zmianie…”, „Przedstawiony przez Prezydenta … projekt ustawy o zmianie…”
RX_PREFIX = re.compile(r"^.*?projekt ustawy\s+", re.I)
RX_CHANGE = re.compile(r"\bo zmianie ustaw[ya]?\b", re.I)
# „oraz ustawy o …”, „, ustawy – Kodeks …”, „i ustawy o …”
RX_SPLIT = re.compile(r"\s*(?:,|\boraz\b|\bi\b)\s+ustawy\s+", re.I)
RX_TAIL = re.compile(r"\s*(?:,|\boraz\b|\bi\b)?\s*(?:o\s+)?(?:zmianie\b|niektórych innych ustaw|niektórych ustaw)\b.*$", re.I)
RX_DASH = re.compile(r"^(?:z dnia .*? r\.)?\s*[-–—]?\s*")


def amended_names(title: str) -> tuple[list[str], bool]:
    """Nazwy ustaw zmienianych przez projekt + czy tytuł kryje jeszcze „niektóre inne ustawy”.

    Zwraca nazwy w postaci z tytułu aktu: „o podatku dochodowym od osób fizycznych”,
    „Kodeks karny”, „Karta Nauczyciela”.
    """
    t = " ".join((title or "").split())
    rest = RX_PREFIX.sub("", t, count=1)
    m = RX_CHANGE.search(rest)
    if not m:
        return [], False
    rest = rest[m.end():]
    more = bool(re.search(r"niektórych (?:innych )?ustaw", rest, re.I))
    rest = RX_TAIL.sub("", rest)
    out = []
    for part in RX_SPLIT.split(rest):
        name = RX_DASH.sub("", part.strip(" .,;")).strip()
        # „o zmianie ustawy o zmianie ustawy …” – nowelizacja nowelizacji, nie osobny akt
        if not name or re.match(r"^o zmianie\b", name, re.I):
            continue
        out.append(name)
    return out, more


def _norm(s: str) -> str:
    return " ".join(re.sub(r"[^a-ząćęłńóśźż0-9 ]", " ", (s or "").lower()).split())


def _matches(title: str, want: str) -> bool:
    """Tytuł aktu kończy się nazwą z druku.

    Samo „zawiera” dawałoby fałszywe trafienia: „o ochronie zwierząt” pasowałoby do ustawy
    „o ochronie zwierząt wykorzystywanych do celów naukowych”."""
    t = _norm(title)
    return t == want or t.endswith(" " + want)


def search(title: str, limit: int = 50) -> list[dict]:
    q = urllib.parse.urlencode({"title": title, "limit": limit, "inForce": 1})
    return (eli.get(f"/eli/acts/search?{q}") or {}).get("items", [])


def resolve(name: str) -> dict | None:
    """Nazwa ustawy z tytułu druku → akt bazowy w ELI.

    Obwieszczenie z tekstem jednolitym wskazuje akt bazowy polem „Tekst jednolity dla aktu”
    i to jest najpewniejsza droga. Gdy kandydatów jest kilku, wygrywa ten z największą liczbą
    ustaw zmieniających – akt bazowy zbiera je wszystkie, a pomyłkowy imiennik prawie żadnej."""
    want = _norm(name)
    try:
        items = search(name)
    except Exception:                                      # noqa: BLE001 – brak sieci: bez rozstrzygnięcia
        return None
    cand: set[str] = set()
    for it in items:
        if not _matches(it.get("title"), want):
            continue
        base = [r["id"] for r in (it.get("references") or {}).get("Tekst jednolity dla aktu", [])]
        if base:
            cand.add(base[0])
        elif it.get("type") == "Ustawa" and "o zmianie" not in _norm(it.get("title")):
            cand.add(it["ELI"])          # nowelizacja też kończy się nazwą zmienianej ustawy
    best, best_n = None, -1
    for e in sorted(cand):
        try:
            meta = eli.act(e)
        except Exception:                                  # noqa: BLE001
            continue
        if (meta.get("type") != "Ustawa" or not _matches(meta.get("title"), want)
                or "o zmianie" in _norm(meta.get("title"))):
            continue
        n = len((meta.get("references") or {}).get("Akty zmieniające", []))
        if n > best_n:
            best, best_n = meta, n
    return best


def amending_count(meta: dict, start: str, until: str) -> int:
    """Ile ustaw zmieniających akt mieści się w horyzoncie builda – miara kosztu dodania aktu."""
    refs = (meta.get("references") or {}).get("Akty zmieniające", [])
    return sum(1 for r in refs if start <= (r.get("date") or "") <= until)


def coverage(bills: list[dict], tracked: set[str], start: str, until: str,
             only_live: bool = True, log=print) -> list[dict]:
    """[{nazwa, projekty, druki, eli, tytuł, nowelizacje, pokryte}] malejąco po liczbie projektów."""
    by_name: dict[str, dict] = {}
    hidden = 0
    for b in bills:
        if only_live and b.get("outcome"):
            continue
        names, more = amended_names(b.get("title") or "")
        hidden += bool(more)
        for n in names:
            e = by_name.setdefault(_norm(n), {"name": n, "prints": []})
            e["prints"].append(str(b.get("n") or b.get("number") or ""))
    log(f"  projekty: {len(bills)}, nazwy ustaw z tytułów: {len(by_name)}, "
        f"projektów z „niektórymi innymi ustawami”: {hidden}")
    out = []
    for key, e in sorted(by_name.items(), key=lambda kv: -len(kv[1]["prints"])):
        meta = resolve(e["name"])
        eli_id = (meta or {}).get("ELI") or ""
        out.append({"name": e["name"], "bills": len(e["prints"]), "prints": sorted(set(e["prints"])),
                    "eli": eli_id, "title": (meta or {}).get("title", ""),
                    "amending": amending_count(meta or {}, start, until),
                    "covered": eli_id in tracked})
    return out
