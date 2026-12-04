"""Dane Sejmu z API (api.sejm.gov.pl): procesy legislacyjne, głosowania imienne, komisje, posłowie.

Zakres API: przebiegi procesów i głosowania imienne od III kadencji (1997), druki od VI kadencji (2007).
Dane zamkniętych kadencji się nie zmieniają, więc trafiają do trwałego cache. Szczegóły procesu bieżącej
kadencji pobieramy ponownie tylko wtedy, gdy lista procesów podaje nowszą datę zmiany (changeDate).
"""
from __future__ import annotations

import concurrent.futures as cf
import gzip
import json
import os
import pathlib
import re
import threading
from typing import Optional

from . import eli

FIRST_TERM_WITH_PROCESSES = 3
INITIATORS = [            # początek tytułu druku -> wnioskodawca
    ("Rządowy", "Rada Ministrów"), ("Poselski", "posłowie"), ("Komisyjny", "komisja sejmowa"),
    ("Senacki", "Senat"), ("Obywatelski", "obywatele"), ("Przedstawiony przez Prezydenta", "Prezydent"),
    ("Prezydencki", "Prezydent"),
]


# Limit nowych zapytań do API Sejmu w jednym buildzie. Dane zamkniętych kadencji trafiają do cache, więc
# kolejne buildy uzupełniają brakujące dane. LEWO_SEJM_BUDGET=0 wyłącza nowe zapytania.
_BUDGET = {"n": int(os.environ.get("LEWO_SEJM_BUDGET", "6000")), "used": 0}
_LOCK = threading.Lock()
SNAPSHOTS = pathlib.Path(__file__).resolve().parent.parent / "data" / "sejm"


class BudgetExceeded(RuntimeError):
    pass


def spend(path: str) -> None:
    """Zużyj jedno zapytanie z limitu, jeśli `path` nie ma w cache."""
    if eli._path(path).exists():
        return
    with _LOCK:
        if _BUDGET["n"] <= 0:
            raise BudgetExceeded(path)
        _BUDGET["n"] -= 1
        _BUDGET["used"] += 1


def budget_used() -> int:
    return _BUDGET["used"]


def terms() -> list[dict]:
    return eli.get("/sejm/term", force=False)


def term_of(date: str) -> Optional[int]:
    for t in terms():
        if t["from"] <= date and (not t.get("to") or date <= t["to"]):
            return int(t["num"])
    return None


def process_list(term: int, fresh: bool = False) -> list[dict]:
    """Lista procesów kadencji. `fresh` pomija cache – tak sprawdzamy, co zmieniło się w Sejmie od ostatniego builda."""
    out, off = [], 0
    while True:
        page = eli.get(f"/sejm/term{term}/processes?limit=500&offset={off}", force=fresh, retries=3 if fresh else 7)
        out += page
        if len(page) < 500:
            return out
        off += 500


def _cached(path: str) -> Optional[dict]:
    p = eli._path(path)
    if p.exists():
        try:
            return json.loads(p.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None
    return None


def process(term: int, number: str, change: str = "") -> dict:
    """Szczegóły procesu; pobierane ponownie, gdy lista ma nowszą datę zmiany niż kopia w cache."""
    path = f"/sejm/term{term}/processes/{number}"
    c = _cached(path)
    if c is not None and (not change or (c.get("changeDate") or "") >= change):
        return c
    if c is None:
        spend(path)
    return eli.get(path, force=True)


SNAP_STAGE = ("date", "stageType", "stageName", "decision", "position", "printNumber", "committeeCode", "sittingNum",
              "subCommittee", "proposal", "rapporteurName", "minorityMotions")
SNAP_VOTE = ("sitting", "votingNumber", "yes", "no", "abstain", "notParticipating", "majorityType", "majorityVotes", "date",
             "title", "topic", "description", "kind")
SNAP_PROC = ("term", "number", "title", "titleFinal", "documentDate", "processStartDate", "closureDate", "changeDate", "passed",
             "ELI", "comments", "urgencyStatus", "printsConsideredJointly", "documentType")


def compact(p: dict) -> dict:
    """Zwięzła kopia procesu do pliku kadencji: etapy spłaszczone, tylko pola używane w analizie."""
    st = []
    for s in walk(p.get("stages") or []):
        x = {k: s[k] for k in SNAP_STAGE if s.get(k) not in (None, "", [])}
        if s.get("voting"):
            x["voting"] = {k: s["voting"][k] for k in SNAP_VOTE if s["voting"].get(k) is not None}
        st.append(x)
    return {**{k: p[k] for k in SNAP_PROC if p.get(k) not in (None, "", [])}, "stages": st}


def snapshot_path(term: int) -> pathlib.Path:
    return SNAPSHOTS / f"kadencja-{term}.json.gz"


def load_snapshot(term: int) -> Optional[list[dict]]:
    f = snapshot_path(term)
    if not f.exists():
        return None
    return json.loads(gzip.decompress(f.read_bytes()).decode("utf-8"))


def write_snapshot(term: int, bills_: list[dict]) -> pathlib.Path:
    f = snapshot_path(term)
    f.parent.mkdir(parents=True, exist_ok=True)
    data = json.dumps([compact(p) for p in sorted(bills_, key=lambda p: str(p.get("number")))], ensure_ascii=False,
                      separators=(",", ":"), sort_keys=True).encode("utf-8")
    f.write_bytes(gzip.compress(data, mtime=0))
    return f


_BILLS: dict[int, list[dict]] = {}


def bills(term: int, workers: int = 8, log=print) -> list[dict]:
    """Projekty ustaw kadencji ze szczegółami etapów. Dla zamkniętej kadencji czytamy plik data/sejm/kadencja-N.json.gz,
    jeśli istnieje. Gdy limit zapytań się wyczerpie, projekt ma tylko dane z listy (bez etapów)."""
    if term in _BILLS:
        return _BILLS[term]
    if term < eli.TERM:
        snap = load_snapshot(term)
        if snap is not None:
            _BILLS[term] = snap
            return snap
    lst = [p for p in process_list(term) if p.get("documentType") == "projekt ustawy"]
    skipped = []

    def one(p):
        try:
            d = process(term, str(p["number"]), p.get("changeDate") or "")
        except BudgetExceeded:
            skipped.append(p["number"])
            d = dict(p)
        except Exception as e:  # noqa: BLE001
            log(f"  ! proces {term}/{p['number']}: {e}")
            d = dict(p)
        d.setdefault("term", term)
        return d
    with cf.ThreadPoolExecutor(workers) as ex:
        out = list(ex.map(one, lst))
    if skipped:
        log(f"  ! kadencja {term}: {len(skipped)} procesów bez szczegółów (limit zapytań LEWO_SEJM_BUDGET)")
    _BILLS[term] = out
    return out


def initiator(title: str) -> str:
    t = re.sub(r"\s+", " ", title or "").strip()
    for prefix, who in INITIATORS:
        if t.startswith(prefix):
            return who
    return "inny"


def sitting_votings(term: int, sitting: int) -> list[dict]:
    return eli.get(f"/sejm/term{term}/votings/{sitting}")


def voting(term: int, sitting: int, num: int) -> dict:
    path = f"/sejm/term{term}/votings/{sitting}/{num}"
    spend(path)
    return eli.get(path)


def proceedings(term: int, fresh: bool = False) -> list[dict]:
    """Posiedzenia Sejmu kadencji: numer, dni, flaga trwającego. Jedno zapytanie na build."""
    return eli.get(f"/sejm/term{term}/proceedings", force=fresh, retries=3 if fresh else 7) or []


def sittings(term: int, log=print, fresh: bool = False) -> list[dict]:
    """Posiedzenia w formie, której używa strona. Numer 0 mają posiedzenia dopiero zaplanowane."""
    out = []
    try:
        raw = proceedings(term, fresh=fresh)
    except Exception as e:  # noqa: BLE001
        log(f"  ! posiedzenia kadencji {term}: {e}")
        return []
    for p in raw:
        days = sorted(d for d in (p.get("dates") or []) if d)
        if not days:
            continue
        out.append({"term": term, "number": int(p.get("number") or 0), "from": days[0], "to": days[-1],
                    "days": days, "current": bool(p.get("current")), "title": " ".join((p.get("title") or "").split())})
    return sorted(out, key=lambda s: (s["from"], s["number"]))


def committees(term: int) -> list[dict]:
    return eli.get(f"/sejm/term{term}/committees")


FIRST_TERM_WITH_COMMITTEE_SITTINGS = 7   # dla III–VI kadencji API odpowiada HTTP 500 (stan na XI 2026)


def committee_sittings(term: int, code: str) -> list[dict]:
    """Posiedzenia komisji. Zapytanie trwa 10–40 s; przy błędzie serwera nie ponawiamy go wielokrotnie."""
    if term < FIRST_TERM_WITH_COMMITTEE_SITTINGS:
        return []
    return eli.get(f"/sejm/term{term}/committees/{code}/sittings", retries=2)


def mps(term: int) -> list[dict]:
    return eli.get(f"/sejm/term{term}/MP")


# ------------------------------------------------------------------ etapy procesu

def walk(stages: list[dict]):
    for s in stages or []:
        yield s
        yield from walk(s.get("children") or [])


def bill_prints(p: dict) -> set[str]:
    """Numery druków procesu: projekt, druki rozpatrywane wspólnie, sprawozdania komisji."""
    out = {str(p.get("number"))}
    out |= {str(x) for x in p.get("printsConsideredJointly") or []}
    for s in walk(p.get("stages") or []):
        if s.get("printNumber"):
            out.add(str(s["printNumber"]))
    return {x for x in out if x and x != "None"}


RX_DRUK = re.compile(r"druk\w*\s+nr\s+([\d\s,i-]+[\dA-Z-]*)", re.I)


def _prints_in(text: str) -> set[str]:
    out = set()
    for m in RX_DRUK.finditer(text or ""):
        out |= set(re.findall(r"\d+(?:-[A-Z])?", m.group(1)))
    return out


def process_votings(p: dict) -> list[dict]:
    """Wszystkie głosowania nad projektem na posiedzeniach Sejmu: z etapów procesu oraz z list głosowań
    posiedzeń, w których tytule występuje druk projektu (poprawki, wnioski mniejszości, całość)."""
    term = int(p.get("term") or 0)
    prints = bill_prints(p)
    sittings = set()
    found: dict[tuple, dict] = {}
    for s in walk(p.get("stages") or []):
        v = s.get("voting")
        if v and v.get("sitting"):
            sittings.add(int(v["sitting"]))
            found[(int(v["sitting"]), int(v["votingNumber"]))] = v
        if s.get("sittingNum"):
            sittings.add(int(s["sittingNum"]))
    for sit in sorted(sittings):
        try:
            lst = sitting_votings(term, sit)
        except Exception:  # noqa: BLE001
            continue
        for v in lst:
            txt = " ".join(str(v.get(k) or "") for k in ("title", "topic", "description"))
            if prints & _prints_in(txt):
                found.setdefault((int(v["sitting"]), int(v["votingNumber"])), v)
    out = []
    for (sit, num), v in sorted(found.items()):
        out.append({"term": term, "sitting": sit, "num": num, "date": v.get("date"), "title": v.get("title"),
                    "topic": v.get("topic"), "description": v.get("description"), "yes": v.get("yes"),
                    "no": v.get("no"), "abstain": v.get("abstain"), "notParticipating": v.get("notParticipating"),
                    "kind": v.get("kind"), "majorityType": v.get("majorityType"), "majorityVotes": v.get("majorityVotes")})
    return out


def club_table(v: dict) -> list[tuple[str, dict]]:
    """Wynik według klubów: [(klub, {YES: n, NO: n, ABSTAIN: n, ABSENT: n, …})]."""
    by: dict[str, dict] = {}
    for x in v.get("votes") or []:
        vote = x.get("vote")
        if vote == "VOTE_VALID":                    # głosowanie „na liście” (wybór osób)
            vote = "LIST"
        c = by.setdefault(x.get("club") or "–", {})
        c[vote] = c.get(vote, 0) + 1
    return sorted(by.items(), key=lambda kv: -sum(kv[1].values()))
