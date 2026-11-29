"""Analiza przebiegu procesów ustawodawczych z API Sejmu.

Stan projektu wyznaczamy z najdalszego etapu, do którego projekt doszedł. Czas oczekiwania liczymy od daty
etapu, który rozpoczął obecny stan. Na tej podstawie liczymy „zamrażarkę” (projekty bez postępu) oraz
statystyki marszałków Sejmu i prezydentów (kto ile projektów skierował, podpisał, zawetował).
"""
from __future__ import annotations

import datetime as dt
import pathlib
import re
import statistics
from typing import Optional

import yaml

from . import sejm

ROOT = pathlib.Path(__file__).resolve().parent.parent

# Stany projektu w toku. "sejm": stan zależy od Sejmu lub marszałka (tu działa „zamrażarka”).
STATES = {
    "skierowanie": ("czeka na skierowanie do I czytania", "sejm"),
    "i_czytanie": ("skierowany, czeka na I czytanie", "sejm"),
    "komisja": ("w komisji po I czytaniu", "sejm"),
    "ii_czytanie": ("sprawozdanie komisji czeka na II czytanie", "sejm"),
    "iii_czytanie": ("po II czytaniu, czeka na III czytanie", "sejm"),
    "senat": ("w Senacie", "senat"),
    "poprawki_senatu": ("stanowisko Senatu czeka na rozpatrzenie", "sejm"),
    "prezydent": ("u Prezydenta", "prezydent"),
    "tk": ("w Trybunale Konstytucyjnym przed podpisaniem", "tk"),
    "weto": ("weto czeka na rozpatrzenie przez Sejm", "sejm"),
}
STATE_LABEL = {**{k: v[0] for k, v in STATES.items()}, "i_czytanie_sejm": "czeka na I czytanie na posiedzeniu Sejmu",
               "i_czytanie": "czeka na I czytanie"}
# Wyniki zakończonych projektów.
OUTCOMES = {
    "uchwalona": "uchwalona",
    "odrzucony": "odrzucony",
    "wycofany": "wycofany",
    "weto_utrzymane": "weto utrzymane",
    "przepadl": "przepadł z końcem kadencji",
    "przeniesiony": "przeniesiony do następnej kadencji (projekt obywatelski)",
    "inny": "zakończony",
}
FROZEN_STATES = [k for k, (_, who) in STATES.items() if who == "sejm"]


def officials() -> dict:
    return yaml.safe_load((ROOT / "config" / "urzednicy.yaml").read_text(encoding="utf-8"))


def _d(x) -> str:
    return str(x)[:10] if x else ""


def holder(lst: list[dict], date: str) -> Optional[dict]:
    """Osoba na urzędzie w dniu `date` (ostatnia, która objęła urząd nie później niż tego dnia)."""
    best = None
    for o in lst:
        if _d(o["od"]) <= date and (not o.get("do") or date <= _d(o["do"])):
            if best is None or _d(o["od"]) >= _d(best["od"]):
                best = o
    return best


def term_dates() -> dict[int, tuple[str, str]]:
    out = {}
    for t in sejm.terms():
        out[int(t["num"])] = (_d(t.get("from")), _d(t.get("to")) or "")
    return out


def flat(p: dict) -> list[dict]:
    return [s for s in sejm.walk(p.get("stages") or [])]


def _reading(s: dict) -> int:
    """Numer czytania (1, 2, 3) dla etapów czytań; 0 dla innych."""
    if s.get("stageType") == "Reading":
        return 1
    if s.get("stageType") == "SejmReading":
        n = (s.get("stageName") or "").split()[0]
        return {"I": 1, "II": 2, "III": 3}.get(n, 0)
    return 0


def milestones(p: dict) -> dict[str, str]:
    """Pierwsza data każdego kamienia milowego procesu."""
    m: dict[str, str] = {}

    def put(k, d):
        if d and (k not in m or d < m[k]):
            m[k] = d
    for s in flat(p):
        t, d = s.get("stageType"), _d(s.get("date"))
        r = _reading(s)
        if t == "Start":
            put("start", d)
        elif t == "ReadingReferral":
            put("skierowanie", d)
        elif r:
            put(f"czytanie{r}", d)
        elif t == "CommitteeReport" and not s.get("subCommittee"):
            put("sprawozdanie", d)
        elif t in ("SenatePosition", "SenatePositionConsideration", "ToPresident", "PresidentSignature", "Veto",
                   "PresidentToTribunal", "PresidentMotionConsideration"):
            put(t, d)
    m.setdefault("start", _d(p.get("processStartDate") or p.get("documentDate")))
    return m


def _last(p: dict, kind: str) -> Optional[dict]:
    xs = [s for s in flat(p) if s.get("stageType") == kind]
    return max(xs, key=lambda s: _d(s.get("date"))) if xs else None


def closure(p: dict, term_ended: bool = False) -> Optional[tuple[str, str]]:
    """(wynik, data) dla zakończonego projektu, None dla projektu w toku.

    Etap API „Uchwalono” oznacza uchwalenie przez Sejm, a nie koniec procesu: ustawa jest prawem dopiero po
    podpisie Prezydenta i ogłoszeniu (proces ma wtedy ELI). Weto bez rozpatrzenia przez Sejm zatrzymuje ustawę."""
    ss = flat(p)
    last_date = max((_d(s.get("date")) for s in ss if s.get("date")), default="") or _d(p.get("closureDate"))
    end = next((s for s in ss if s.get("stageType") == "End"), None)
    name = ((end or {}).get("stageName") or "").lower()
    sig, veto = _last(p, "PresidentSignature"), _last(p, "Veto")
    pmc = _last(p, "PresidentMotionConsideration")
    signed_after_veto = sig and (not veto or _d(sig.get("date")) >= _d(veto.get("date")))
    if p.get("ELI") or signed_after_veto:
        return "uchwalona", _d((sig or {}).get("date")) or _d(p.get("closureDate")) or last_date
    if "nie uchwalona ponownie" in name or (pmc and (pmc.get("decision") or "").startswith("nie uchwalona")):
        return "weto_utrzymane", _d((pmc or {}).get("date")) or last_date
    if name.startswith("odrzucon"):
        return "odrzucony", _d(p.get("closureDate")) or last_date
    if name.startswith("wycofan"):
        return "wycofany", _d(p.get("closureDate")) or last_date
    if end and not name.startswith("uchwalon"):
        return "inny", _d(p.get("closureDate")) or last_date
    if term_ended and name.startswith("uchwalon") and not veto and not _last(p, "PresidentToTribunal") \
            and not _last(p, "ToPresident"):
        return "uchwalona", _d(p.get("closureDate")) or last_date     # starsze dane bez etapów Prezydenta
    return None


def senate_amended(p: dict) -> bool:
    sp = _last(p, "SenatePosition")
    pos = (sp or {}).get("position") or ""
    return bool(sp) and "nie wniósł" not in pos and "bez poprawek" not in pos


def plenary_first_reading(p: dict) -> bool:
    """Czy projekt skierowano do I czytania na posiedzeniu Sejmu (a nie w komisjach)."""
    return any(s.get("stageType") == "ReadingReferral" and "posiedzeniu" in (s.get("stageName") or "") for s in flat(p))


def state_of(m: dict, senate_amend: bool, asof: Optional[str] = None) -> tuple[str, str]:
    """(stan, data rozpoczęcia stanu) z kamieni milowych `m` do dnia `asof` włącznie."""
    m = {k: v for k, v in m.items() if v and (not asof or v <= asof)}
    if "Veto" in m and m.get("PresidentMotionConsideration", "") < m["Veto"]:
        return "weto", m["Veto"]
    if "PresidentToTribunal" in m and "PresidentSignature" not in m:
        return "tk", m["PresidentToTribunal"]
    if "ToPresident" in m:
        return "prezydent", m["ToPresident"]
    if "czytanie3" in m:
        if "SenatePosition" in m and senate_amend and "SenatePositionConsideration" not in m:
            return "poprawki_senatu", m["SenatePosition"]
        if "SenatePosition" in m:
            return "prezydent", m.get("SenatePositionConsideration") or m["SenatePosition"]
        return "senat", m["czytanie3"]
    if "czytanie2" in m:
        return "iii_czytanie", m["czytanie2"]
    if "sprawozdanie" in m and m["sprawozdanie"] >= m.get("czytanie1", ""):
        return "ii_czytanie", m["sprawozdanie"]
    if "czytanie1" in m:
        return "komisja", m["czytanie1"]
    if "skierowanie" in m:
        return "i_czytanie", m["skierowanie"]
    return "skierowanie", m.get("start", "")


def state(p: dict, asof: Optional[str] = None) -> tuple[str, str]:
    return state_of(milestones(p), senate_amended(p), asof)


def days(a: str, b: str) -> Optional[int]:
    try:
        return (dt.date.fromisoformat(b) - dt.date.fromisoformat(a)).days
    except (TypeError, ValueError):
        return None


def _add_months(d: str, n: int) -> str:
    x = dt.date.fromisoformat(d)
    y, mo = divmod(x.month - 1 + n, 12)
    day = min(x.day, [31, 29 if (x.year + y) % 4 == 0 else 28, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31][mo])
    return dt.date(x.year + y, mo + 1, day).isoformat()


def carried_over(p: dict) -> bool:
    """Projekt obywatelski z poprzedniej kadencji (art. 4 ust. 3 ustawy o wykonywaniu inicjatywy ustawodawczej przez obywateli)."""
    return bool(re.search(r"art\.\s*4\.?\s*ust\.\s*3|następnej kadencji|poprzedniej kadencji", p.get("comments") or ""))


def citizen_deadline(p: dict, term_from: str) -> Optional[str]:
    """Termin I czytania projektu obywatelskiego: 3 miesiące od wniesienia, a dla projektu z poprzedniej
    kadencji 6 miesięcy od pierwszego posiedzenia Sejmu (art. 13 ustawy z 24.06.1999, Dz.U. 1999 poz. 688)."""
    if sejm.initiator(p.get("title")) != "obywatele":
        return None
    if carried_over(p) and term_from:
        return _add_months(term_from, 6)
    start = milestones(p).get("start")
    return _add_months(start, 3) if start else None


def bill_row(p: dict, today: str, term_to: str = "", term_from: str = "") -> dict:
    """Jeden wiersz analizy: inicjator, stan lub wynik, czas oczekiwania."""
    term = int(p.get("term") or 0)
    m = milestones(p)
    row = {"term": term, "number": str(p.get("number")), "title": p.get("title") or "",
           "titleFinal": (p.get("titleFinal") or "").strip() or None, "initiator": sejm.initiator(p.get("title")),
           "start": m.get("start"), "urgent": p.get("urgencyStatus") == "URGENT", "milestones": m,
           "url": f"https://www.sejm.gov.pl/Sejm{term}.nsf/PrzebiegProc.xsp?nr={p.get('number')}",
           "partial": not p.get("stages"), "senate_amend": senate_amended(p), "plenary": plenary_first_reading(p),
           "carried": carried_over(p)}
    c = closure(p, bool(term_to and term_to < today))
    if c:
        row.update(outcome=c[0], closed=c[1])
        return row
    st, since = state(p)
    if term_from and since and since < term_from:      # projekt z poprzedniej kadencji: czas liczymy od początku kadencji
        since = term_from
    end = term_to if term_to and term_to < today else today
    row.update(state=st, since=since, days=days(since, end))
    if term_to and term_to < today:
        # zasada dyskontynuacji; projekt obywatelski Sejm następnej kadencji rozpatruje dalej (art. 4 ust. 3 ustawy z 24.06.1999)
        row.update(outcome="przeniesiony" if row["initiator"] == "obywatele" else "przepadl", closed=term_to, state_at_end=st)
    return row


def rows(terms: list[int], today: str, log=print) -> list[dict]:
    td = term_dates()
    out = []
    for t in terms:
        try:
            bs = sejm.bills(t, log=log)
        except Exception as e:  # noqa: BLE001
            log(f"  ! projekty kadencji {t}: {e}")
            continue
        tf, tt = td.get(t, ("", ""))
        for p in bs:
            p.setdefault("term", t)
            r = bill_row(p, today, tt, tf)
            dl = citizen_deadline(p, tf)
            if dl:
                r["deadline"] = dl
                done = r["milestones"].get("czytanie1")
                r["deadline_missed"] = (done or today) > dl
            out.append(r)
    return out


# ---------------------------------------------------------------- statystyki urzędów

def _median(xs):
    return round(statistics.median(xs)) if xs else None


# Stany, w których o dalszym biegu projektu decyduje marszałek Sejmu (porządek obrad, skierowanie):
# skierowanie do I czytania, I czytanie na posiedzeniu Sejmu, II czytanie, rozpatrzenie stanowiska Senatu i weta.
MARSHAL_STATES = ("skierowanie", "i_czytanie_sejm", "ii_czytanie", "poprawki_senatu", "weto")


def queue_at(r: dict, at: str, term_from: str) -> Optional[tuple[str, int]]:
    """Stan projektu i liczba dni oczekiwania w dniu `at`, jeżeli projekt czekał wtedy na decyzję marszałka."""
    if not r.get("start") or r["start"] > at or (r.get("closed") and r["closed"] <= at and r.get("outcome") != "przepadl") \
            or (r.get("outcome") in ("przepadl", "przeniesiony") and r["closed"] < at):
        return None
    st, since = state_of(r["milestones"], r.get("senate_amend"), at)
    if st == "i_czytanie":
        st = "i_czytanie_sejm" if r.get("plenary") else "i_czytanie"
    if st not in MARSHAL_STATES:
        return None
    return st, days(max(since, term_from), at) or 0


def marshal_stats(rs: list[dict], today: str) -> list[dict]:
    """Dla każdego marszałka: skierowania do I czytania (liczba, mediana dni) i projekty, które na koniec
    urzędowania czekały na decyzję marszałka (skierowanie, porządek obrad)."""
    out = []
    td = term_dates()
    for o in officials()["marszalkowie_sejmu"]:
        a, b = _d(o["od"]), _d(o.get("do")) or today
        terms = {t for t, (f, to) in td.items() if f and f <= b and (not to or to >= a)}
        mine = [r for r in rs if r["term"] in terms and not r.get("partial")]
        tf = {t: td[t][0] for t in terms}
        referred = [r for r in mine if a <= r["milestones"].get("skierowanie", "") <= b]
        waits = [days(max(r["start"], tf[r["term"]]), r["milestones"]["skierowanie"]) for r in referred if r.get("start")]
        at = min(b, max((td[t][1] or today) for t in terms)) if terms else b
        queue = []
        for r in mine:
            q = queue_at(r, at, tf[r["term"]])
            if q:
                queue.append({**r, "q_state": q[0], "waited": q[1]})
        filed = [r for r in mine if r.get("start") and a <= r["start"] <= b and not r.get("carried")]
        by_state: dict[str, int] = {}
        for r in queue:
            by_state[r["q_state"]] = by_state.get(r["q_state"], 0) + 1
        out.append({"who": o["kto"], "od": a, "do": _d(o.get("do")), "at": at, "filed": len(filed),
                    "referred": len(referred), "median_days": _median([w for w in waits if w is not None]),
                    "slow": sum(1 for w in waits if w is not None and w > 90),
                    "queue": sorted(queue, key=lambda r: -(r["waited"] or 0)), "by_state": by_state,
                    "queue90": sum(1 for r in queue if (r["waited"] or 0) > 90),
                    "by_init": _by([r for r in queue if (r["waited"] or 0) > 90]), "data": bool(mine)})
    return out


def _by(rs: list[dict]) -> dict[str, int]:
    c: dict[str, int] = {}
    for r in rs:
        c[r["initiator"]] = c.get(r["initiator"], 0) + 1
    return dict(sorted(c.items(), key=lambda kv: -kv[1]))


def president_stats(bills: list[dict], today: str) -> list[dict]:
    """Dla każdego prezydenta: ustawy otrzymane, podpisane, zawetowane (i co dalej z wetem),
    skierowane do TK przed podpisaniem, niepodpisane bez etapu w API oraz własne projekty.

    W danych IX kadencji (2019–2023) API Sejmu nie ma etapów „weto” i „wniosek do TK”. Ustawa, którą przekazano
    Prezydentowi, a której nie podpisano ani nie ogłoszono, to wtedy weto albo wniosek do TK; liczymy ją osobno."""
    pres = officials()["prezydenci"]
    acc = {i: {"who": o["kto"], "od": _d(o["od"]), "do": _d(o.get("do")), "acting": bool(o.get("pelniacy")),
               "ref_vetoes": o.get("weta_pap"), "received": 0, "signed": 0, "vetoes": [], "tk": [], "unsigned": [], "own": [], "own_passed": 0} for i, o in enumerate(pres)}

    def slot(date):
        h = holder(pres, date)
        return pres.index(h) if h else None
    seen: set[tuple] = set()
    for p in bills:
        term = int(p.get("term") or 0)
        tf = (p.get("titleFinal") or "").strip()
        r = {"term": term, "number": str(p.get("number")), "title": p.get("title") or "", "titleFinal": tf or None,
             "url": f"https://www.sejm.gov.pl/Sejm{term}.nsf/PrzebiegProc.xsp?nr={p.get('number')}"}
        fl = flat(p)
        tps = sorted(_d(s.get("date")) for s in fl if s.get("stageType") == "ToPresident" and s.get("date"))
        vprints = {s.get("printNumber") for s in fl if s.get("stageType") == "Veto" and s.get("printNumber")}
        # projekty rozpatrywane wspólnie dają jedną ustawę: ten sam ELI, ten sam druk weta albo ten sam tytuł i data
        law = p.get("ELI") or (tf, tps[0]) if (p.get("ELI") or (tf and tps)) else None
        if (law and law in seen) or (vprints and vprints & seen):
            continue
        if law:
            seen.add(law)
        seen |= vprints
        kinds = set()
        for s in fl:
            t, d = s.get("stageType"), _d(s.get("date"))
            i = slot(d) if d else None
            if i is None:
                continue
            kinds.add(t)
            if t == "ToPresident":
                acc[i]["received"] += 1
            elif t == "PresidentSignature":
                acc[i]["signed"] += 1
            elif t == "Veto":
                pmc = [x for x in fl if x.get("stageType") == "PresidentMotionConsideration" and _d(x.get("date")) >= d]
                v = next((x.get("voting") for x in sejm.walk(pmc[0].get("children") or []) if x.get("voting")), None) if pmc else None
                dec = (pmc[0].get("decision") or "") if pmc else ""
                fate = "utrzymane" if dec.startswith("nie") else "odrzucone" if dec else "nierozpatrzone"
                acc[i]["vetoes"].append({**r, "date": d, "fate": fate, "decision": dec, "voting": v, "print": s.get("printNumber")})
            elif t == "PresidentToTribunal":
                acc[i]["tk"].append({**r, "date": d})
        if tps and not p.get("ELI") and not kinds & {"PresidentSignature", "Veto", "PresidentToTribunal"}:
            if days(tps[-1], today) and days(tps[-1], today) > 30:
                i = slot(tps[-1])
                if i is not None:
                    acc[i]["unsigned"].append({**r, "date": tps[-1]})
        if sejm.initiator(p.get("title")) == "Prezydent":
            st = milestones(p).get("start")
            i = slot(st) if st else None
            if i is not None:
                c = closure(p, True)
                acc[i]["own"].append({**r, "date": st, "outcome": c[0] if c else None})
                acc[i]["own_passed"] += 1 if c and c[0] == "uchwalona" else 0
    return list(acc.values())


def term_summary(rs: list[dict]) -> list[dict]:
    """Na kadencję i wnioskodawcę: wniesione, uchwalone, odrzucone, przepadłe w „zamrażarce”, w toku."""
    out: dict[tuple, dict] = {}
    for r in rs:
        k = (r["term"], r["initiator"])
        x = out.setdefault(k, {"term": r["term"], "initiator": r["initiator"], "filed": 0, "uchwalona": 0, "odrzucony": 0,
                               "wycofany": 0, "weto_utrzymane": 0, "przepadl": 0, "przepadl_zamrazarka": 0, "przeniesiony": 0,
                               "w_toku": 0, "inny": 0})
        x["filed"] += 1
        o = r.get("outcome")
        if o:
            x[o] = x.get(o, 0) + 1
            if o == "przepadl" and r.get("state_at_end") in ("skierowanie", "i_czytanie", "komisja"):
                x["przepadl_zamrazarka"] += 1
        else:
            x["w_toku"] += 1
    return sorted(out.values(), key=lambda x: (-x["term"], -x["filed"]))
