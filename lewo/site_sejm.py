"""Strony o Sejmie w buildzie strony: głosowania i komisje projektów z Lewo, zamrażarka, marszałkowie, prezydenci."""
from __future__ import annotations

import array
import concurrent.futures as cf

from . import eli, legis, sejm
from . import render as R
from . import render_sejm as RS
from .build import _rss_mb, _trim_memory


class _MpVotes(dict):
    """Głosy posłów do ich stron: (kadencja, poseł) -> [imię, nazwisko, array('q')].

    Głos to jedna liczba 64-bit: posiedzenie, numer głosowania, indeks głosu i indeks klubu
    (wspólny słownik napisów obok). Przy ~3,3 mln głosów krotka na głos kosztowała ~300 MB RAM,
    liczba w tablicy ~26 MB – a liczba głosowań rośnie z każdym posiedzeniem, na runnerze bez swapu."""

    def __init__(self):
        super().__init__()
        self.names: list[str] = []
        self._idx: dict[str, int] = {}

    def code(self, s: str) -> int:
        i = self._idx.get(s)
        if i is None:
            if len(self.names) >= 1024:
                raise ValueError("ponad 1024 różnych głosów i klubów – za mało bitów w kodzie głosu")
            i = self._idx[s] = len(self.names)
            self.names.append(s)
        return i

    def add(self, t: int, mp, first: str, last: str, s: int, n: int, vote: str, club: str) -> None:
        if not (0 <= s < 1 << 23 and 0 <= n < 1 << 20):
            raise ValueError(f"głosowanie poza zakresem kodu: posiedzenie {s}, nr {n}")
        m = self.get((t, mp))
        if m is None:
            m = self[(t, mp)] = [first, last, array.array("q")]
        m[2].append((s << 40) | (n << 20) | (self.code(vote) << 10) | self.code(club))

    def rows(self, packed) -> list[tuple]:
        nm = self.names
        return [(c >> 40, (c >> 20) & 0xFFFFF, nm[(c >> 10) & 0x3FF], nm[c & 0x3FF]) for c in packed]


def _write_mp_pages(site, write, per: _MpVotes, vmeta: dict, pv: dict, log=print) -> None:
    by_term: dict[int, list] = {}
    n_pages = len(per)
    for key in list(per):
        t, mp = key
        first, last, packed = per.pop(key)                 # dane posła zwalniane strona po stronie
        rows = per.rows(packed)
        del packed
        rows.sort(key=lambda r: (vmeta[(t, r[0], r[1])][0], r[0], r[1]), reverse=True)
        write(f"posel/{t}/{mp}.html", RS.page_mp(site, t, {"MP": mp, "firstName": first, "lastName": last}, rows, vmeta, pv))
        by_term.setdefault(t, []).append({"MP": mp, "firstName": first, "lastName": last, "club": rows[0][3],
                                          "n": len(rows), "k": sum(vmeta[(t, r[0], r[1])][2] for r in rows)})
    write("poslowie.html", RS.page_mps(site, by_term))
    log(f"  posłowie: {n_pages} stron")


def _collect_mp_votes(k: tuple, v: dict, per: _MpVotes, vmeta: dict) -> int:
    t, s, n = k
    vmeta[k] = (str(v.get("date") or ""), v.get("topic") or v.get("description") or "",
                R.is_key_vote(v), R.voting_result(v))
    nv = 0
    for x in v.get("votes") or []:
        if not x.get("MP"):
            continue
        vote = "LIST" if x.get("vote") == "VOTE_VALID" else (x.get("vote") or "")
        per.add(t, x["MP"], x.get("firstName") or "", x.get("lastName") or "", s, n, vote, x.get("club") or "")
        nv += 1
    return nv


def prepare(pr_data: dict, log=print, site=None, write=None) -> dict:
    """Przed stronami procesów: nazwy komisji i wyniki imienne głosowań (z limitem nowych zapytań).

    Gdy przekazano `site` i `write`, głosowania są przetwarzane strumieniowo partiami: strona
    głosowania jest zapisywana od razu, w pamięci zostają tylko kompaktowe krotki dla stron posłów
    i rozkład klubowy w `R.STATIC_VOTES` (bez trzymania tysięcy pełnych list głosów w RAM).
    """
    terms = sorted({int(p["term"]) for p in pr_data.values() if p.get("term")})
    cnames, coms = {}, {}
    for t in terms:
        try:
            coms[t] = {c["code"]: c for c in sejm.committees(t)}
            cnames[t] = {k: c.get("name") for k, c in coms[t].items()}
        except Exception as e:  # noqa: BLE001
            log(f"  ! komisje kadencji {t}: {e}")
            coms[t], cnames[t] = {}, {}
    keys = sorted({(int(v["term"]), int(v["sitting"]), int(v["num"])) for p in pr_data.values() for v in p.get("votings") or []})

    def one(k):
        try:
            return k, sejm.voting(*k)
        except sejm.BudgetExceeded:
            return k, None
        except Exception as e:  # noqa: BLE001
            log(f"  ! głosowanie {k}: {e}")
            return k, None

    R.STATIC_VOTES.clear()
    if site is not None and write is not None:
        pv = _procs_for_vote(pr_data)
        vmeta: dict[tuple, tuple] = {}
        per = _MpVotes()
        n_ok, n_votes = 0, 0
        # partie po 32 głosowania: w RAM naraz tylko mała porcja surowych odpowiedzi z API
        with cf.ThreadPoolExecutor(8) as ex:
            for i in range(0, len(keys), 32):
                for k, v in ex.map(one, keys[i:i + 32]):
                    if not v:
                        continue
                    t, s, n = k
                    clubs = sejm.club_table(v)
                    write(f"glosowanie/{t}/{s}/{n}.html", R.page_voting(site, {**v, "term": t}, pv.get(k, []), clubs))
                    n_votes += _collect_mp_votes(k, v, per, vmeta)
                    R.STATIC_VOTES[k] = {"clubs": clubs}
                    n_ok += 1
        log(f"  głosowania: {n_ok} z {len(keys)} ze stronami wyników imiennych ({n_votes} głosów strumieniowo)")
        try:
            _write_mp_pages(site, write, per, vmeta, pv, log=log)
        except Exception as e:  # noqa: BLE001
            log(f"  ! strony posłów: {e}")
        per.clear()
        vmeta.clear()
        pv.clear()
        _trim_memory()
        log(f"  pamięć po głosowaniach i posłach: szczyt {_rss_mb()} MB")
        return {"cnames": cnames, "coms": coms, "votes": {}, "votes_written": True}

    with cf.ThreadPoolExecutor(8) as ex:
        votes = {k: v for k, v in ex.map(one, keys) if v}
    R.STATIC_VOTES.update(votes)
    log(f"  głosowania: {len(votes)} z {len(keys)} ze stronami wyników imiennych")
    return {"cnames": cnames, "coms": coms, "votes": votes, "votes_written": False}


def _short(t: str, n: int = 110) -> str:
    t = " ".join(t.split())
    return t if len(t) <= n else t[:n].rsplit(" ", 1)[0] + "…"


def _procs_for_vote(pr_data: dict) -> dict:
    out: dict[tuple, list] = {}
    for key, p in pr_data.items():
        for v in p.get("votings") or []:
            out.setdefault((int(v["term"]), int(v["sitting"]), int(v["num"])), []).append(
                (f"/pr/{key}", f'druk {p.get("number")}: {_short(p.get("titleFinal") or p.get("title") or "")}'))
    return out


def mp_pages(site, write, votes: dict, pv: dict, log=print) -> None:
    """Strony posłów. Głos posła to krotka (posiedzenie, nr, głos, klub); data, temat, waga i wynik
    głosowania leżą raz w `vmeta`. Przy 4 tys. głosowań i 460 posłach to ~2 mln pozycji, więc słownik
    na każdą z nich kosztował kilkaset megabajtów pamięci ponad same dane z API."""
    vmeta: dict[tuple, tuple] = {}
    per = _MpVotes()
    for k, v in votes.items():
        _collect_mp_votes(k, v, per, vmeta)
    _write_mp_pages(site, write, per, vmeta, pv, log=log)


def write_pages(site, write, pr_data: dict, ctx: dict, today: str, log=print) -> None:
    if not ctx.get("votes_written"):
        # ---- wyniki imienne głosowań
        pv = _procs_for_vote(pr_data)
        for (t, s, n), v in ctx["votes"].items():
            v = {**v, "term": t}
            write(f"glosowanie/{t}/{s}/{n}.html", R.page_voting(site, v, pv.get((t, s, n), []), sejm.club_table(v)))
        # ---- posłowie: głosy nad projektami z Lewo
        try:
            mp_pages(site, write, ctx["votes"], pv, log=log)
        except Exception as e:  # noqa: BLE001
            log(f"  ! strony posłów: {e}")
        # ---- wyniki imienne zrobiły swoje: zostaw sam rozkład klubowy, zwolnij listy głosów (setki MB)
        nvotes = 0
        for v in ctx["votes"].values():
            if v.get("votes") is None:
                continue
            nvotes += len(v["votes"])
            v["clubs"] = sejm.club_table(v)
            v["votes"] = None
        log(f"  zwolnione wyniki imienne: {nvotes} głosów z {len(ctx['votes'])} głosowań")

    # ---- komisje
    used: dict[tuple, list] = {}
    for key, p in pr_data.items():
        prints = {str(p.get("number"))} | {str(st["print"]) for st in p.get("stages") or [] if st.get("print")}
        for c in p.get("committees") or []:
            used.setdefault((int(p["term"]), c), []).append((key, p, prints))
    clist = []
    for (t, code), procs in sorted(used.items()):
        c = ctx["coms"].get(t, {}).get(code)
        if not c:
            continue
        try:
            sittings = sejm.committee_sittings(t, code)
        except Exception as e:  # noqa: BLE001
            log(f"  ! posiedzenia komisji {t}/{code}: {e}")
            sittings = []
        by_print: dict[str, list] = {}
        for key, p, prints in procs:
            for pr in prints:
                by_print.setdefault(pr, []).append((f"/pr/{key}", f'druk {p.get("number")}'))
        write(f"komisja/{t}/{code}.html", R.page_committee(site, t, c, sittings, by_print))
        clist.append((t, code, c.get("name") or code))
    # ---- analiza procesów od III kadencji
    first, last = sejm.FIRST_TERM_WITH_PROCESSES, eli.TERM
    td = legis.term_dates()
    rows = legis.rows(list(range(first, last + 1)), today, log=log)
    allbills = [b for t in range(first, last + 1) for b in sejm.bills(t, log=log)]
    log(f"  sejm: {len(rows)} projektów ustaw z kadencji {first}–{last}, nowe zapytania do API: {sejm.budget_used()}")
    site_prs = set(pr_data)
    cov = []
    for t in sorted(td, reverse=True):
        f, to = td[t]
        bs = sejm._BILLS.get(t)
        cov.append({"term": t, "from": f, "to": to, "bills": len(bs) if bs is not None else None,
                    "detail": sum(1 for b in bs if b.get("stages")) if bs is not None else None,
                    "votings": t >= first, "prints": t >= 6})
    live = [r for r in rows if r["term"] == last and not r.get("outcome")]
    write("proces.html", RS.page_sejm(site, cov, sorted(clist, key=lambda x: (-x[0], x[2])),
                                      live=live, term=last, tracked=site_prs))
    write("zamrazarka.html", RS.page_freezer(site, rows, legis.term_summary(rows), today, last, site_prs))
    write("marszalkowie.html", RS.page_marshals(site, legis.marshal_stats(rows, today), site_prs))
    write("prezydenci.html", RS.page_presidents(site, legis.president_stats(allbills, today), td.get(first, ("1997-10-20",))[0], site_prs))
    write("glosowania.html", RS.page_votings(site, list(range(first, last + 1)), last))


def snapshot_closed_terms(log=print) -> list:
    """Zapisz pliki data/sejm/kadencja-N.json.gz dla zamkniętych kadencji (dane się nie zmieniają)."""
    out = []
    for t in range(sejm.FIRST_TERM_WITH_PROCESSES, eli.TERM):
        bs = sejm.bills(t, log=log)
        missing = sum(1 for b in bs if not b.get("stages"))
        if missing > 0.02 * len(bs):           # pojedyncze błędy serwera API (HTTP 500) dopuszczamy
            log(f"  kadencja {t}: {missing} projektów bez szczegółów – pomijam plik")
            continue
        out.append(sejm.write_snapshot(t, bs))
        log(f"  kadencja {t}: {len(bs)} projektów → {out[-1]}")
    return out


# ------------------------------------------------------------------ „Teraz w Sejmie”: stan projektów i posiedzenia
def _as_process(p: dict) -> dict:
    """Nasze znormalizowane etapy w postaci, którą rozumie maszyna stanów z `legis`."""
    return {"term": p.get("term"), "number": p.get("number"), "title": p.get("title"),
            "stages": [{"stageType": s.get("kind"), "stageName": s.get("name"), "date": s.get("date"),
                        "decision": s.get("decision"), "comment": s.get("comment")} for s in p.get("stages") or []]}


# kolejność etapów na stronie głównej: od wniesienia projektu do wejścia w życie
TRACK = [
    ("skierowanie", "czeka na skierowanie"),
    ("i_czytanie", "czeka na I czytanie"),
    ("komisja", "w komisji"),
    ("ii_czytanie", "czeka na II czytanie"),
    ("iii_czytanie", "czeka na III czytanie"),
    ("senat", "w Senacie"),
    ("poprawki_senatu", "poprawki Senatu w Sejmie"),
    ("prezydent", "u Prezydenta"),
    ("tk", "w Trybunale Konstytucyjnym"),
    ("weto", "weto czeka na Sejm"),
    ("ogloszona", "ogłoszona, czeka na wejście w życie"),
]


# tory tablicy kanban: etapy procesu zgrupowane w kolumny, w kolejności drogi ustawy
LANES = [
    ("wplynal", "Czeka na I czytanie", ("skierowanie", "i_czytanie")),
    ("komisja", "W komisji", ("komisja",)),
    ("czytania", "Czytania w Sejmie", ("ii_czytanie", "iii_czytanie")),
    ("senat", "W Senacie", ("senat", "poprawki_senatu")),
    ("prezydent", "U Prezydenta", ("prezydent", "tk")),
    ("weto", "Weto wraca do Sejmu", ("weto",)),
    ("ogloszona", "Czeka na wejście w życie", ("ogloszona",)),
]
LANE_OF = {st: key for key, _, sts in LANES for st in sts}


def now_in_sejm(pr_data: dict, pr_index: list, pr_acts: dict, acts: dict, commits: list, today: str, log=print) -> list[dict]:
    """Projekty w toku pogrupowane po etapie procesu: od wniesienia do wejścia w życie.

    Stan liczy maszyna stanów z `legis` na naszych etapach, więc działa też w lekkim buildzie
    strony, bez odpytywania API."""
    meta = {p["key"]: p for p in pr_index}
    by_state: dict[str, list] = {}

    def names(key: str) -> list:
        return sorted({R.short_name(acts[a]["title"]) for a in pr_acts.get(key, []) if a in acts})

    for key, p in pr_data.items():
        state = (meta.get(key) or {}).get("state") or p.get("state") or ""
        if state in ("merged", "superseded"):
            continue
        raw = _as_process(p)
        st, since = legis.state_of(legis.milestones(raw), legis.senate_amended(raw), today)
        last = next((s for s in reversed(p.get("stages") or []) if s.get("date")), {})
        by_state.setdefault(st, []).append({
            "key": key, "number": str(p.get("number")), "title": p.get("titleFinal") or p.get("title") or "",
            "initiator": p.get("initiator") or "", "since": since, "days": legis.days(since, today),
            "acts": names(key), "state": state,
            "last": " ".join(x for x in (last.get("name") or "", last.get("decision") or "") if x).strip()})

    # ogłoszone w Dzienniku Ustaw, ale jeszcze nieobowiązujące: wejście w życie dopiero przed nami
    soon: dict[str, list] = {}
    for c in commits:
        if c.get("pr") and c["date"] > today:
            soon.setdefault(c["pr"], []).append(c)
    for key, cs in soon.items():
        c = min(cs, key=lambda x: x["date"])
        p = pr_data.get(key) or {}
        by_state.setdefault("ogloszona", []).append({
            "key": key, "number": str(p.get("number") or key.split("-")[-1]),
            "title": p.get("titleFinal") or p.get("title") or c["subject"], "initiator": p.get("initiator") or "",
            "since": c["date"], "days": None, "entry": c["date"], "parts": len(cs),
            "acts": sorted({R.short_name(acts[a]["title"]) for a in c.get("acts") or [] if a in acts}),
            "state": "merged", "last": c["subject"]})

    out = []
    for st, label in TRACK:
        items = by_state.get(st) or []
        items.sort(key=lambda x: str(x.get("since") or ""), reverse=(st != "ogloszona"))
        if items:
            out.append({"state": st, "label": label, "items": items})
    log(f"  teraz w Sejmie: {sum(len(g['items']) for g in out)} projektów w {len(out)} etapach")
    return out


# ------------------------------------------------------------------ wszystkie projekty ustaw, nie tylko śledzone
OVERVIEW_REL = "data/sejm-projekty.json"


def _event_rows(p: dict) -> dict[int, list]:
    """Co się działo z projektem na posiedzeniach Sejmu: etapy z numerem posiedzenia i głosowania z etapów."""
    out: dict[int, list] = {}
    for s in sejm.walk(p.get("stages") or []):
        sit = s.get("sittingNum")
        if sit:
            out.setdefault(int(sit), []).append({"k": "etap", "d": str(s.get("date") or "")[:10],
                                                 "name": " ".join((s.get("stageName") or "").split()),
                                                 "dec": " ".join((s.get("decision") or "").split())})
        v = s.get("voting") or {}
        if v.get("sitting"):
            out.setdefault(int(v["sitting"]), []).append(
                {"k": "glos", "d": str(v.get("date") or "")[:10], "num": v.get("votingNumber"),
                 "desc": " ".join((v.get("description") or v.get("topic") or "").split()),
                 "y": v.get("yes"), "n": v.get("no"), "a": v.get("abstain")})
    for k in out:
        out[k].sort(key=lambda e: (e["d"], e["k"] != "etap"))
    return out


def overview(term: int, today: str, tracked: set, log=print) -> dict:
    """Wszystkie projekty ustaw kadencji z API Sejmu: stan w procesie, przebieg na posiedzeniach i to,
    które z nich zmieniają ustawy z pełnym tekstem w Lewie.

    Wymaga pełnych danych API (cache na runnerze), więc powstaje tylko w pełnym buildzie. Lekki build
    czyta plik z poprzedniego builda – dane bywają wtedy o dobę starsze."""
    bills, events = [], {}
    for p in sejm.bills(term, log=log):
        p.setdefault("term", term)
        item, evs = _item(p, term, today, tracked)
        bills.append(item)
        if evs:
            events[item["n"]] = evs
    return _pack(bills, events, term, today, log=log)


def _item(p: dict, term: int, today: str, tracked: set) -> tuple[dict, dict]:
    """Jeden projekt przeglądu: skrócony rekord i jego zdarzenia na posiedzeniach."""
    r = legis.bill_row(p, today)
    num = str(r["number"])
    item = {"n": num, "title": (r.get("titleFinal") or r.get("title") or "").strip(),
            "ini": r["initiator"], "lewo": f"{term}-{num}" in tracked, "url": r["url"]}
    for k in ("state", "since", "days", "outcome", "closed"):     # puste pola pomijamy: plik czyta przeglądarka
        if r.get(k) is not None:
            item[k] = r[k]
    why = _short(p.get("description") or "", 300)      # „projekt dotyczy…” – jedyne miejsce, gdzie API mówi o treści
    if why:
        item["why"] = why[0].upper() + why[1:]
    if r.get("urgent"):
        item["urgent"] = True
    if p.get("ELI"):
        item["eli"] = p["ELI"]
    if p.get("changeDate"):
        item["chg"] = str(p["changeDate"])
    return item, _event_rows(p)


def _pack(bills: list[dict], events: dict[str, dict], term: int, today: str, log=print) -> dict:
    """Przegląd w postaci zapisywanej do pliku: projekty i zdarzenia pogrupowane po posiedzeniu."""
    by_sitting: dict[str, list] = {}
    for num, evs in events.items():
        for sit, ev in evs.items():
            by_sitting.setdefault(str(sit), []).append({"n": num, "ev": ev})
    for k in by_sitting:
        by_sitting[k].sort(key=lambda x: int(x["n"]) if str(x["n"]).isdigit() else 0)
    live = [b for b in bills if not b.get("outcome")]
    log(f"  wszystkie projekty kadencji {term}: {len(bills)}, w toku {len(live)}, "
        f"zmieniających ustawy z Lewa {sum(1 for b in bills if b['lewo'])}, posiedzeń ze zdarzeniami {len(by_sitting)}")
    return {"term": term, "today": today, "bills": sorted(bills, key=lambda b: int(b["n"]) if b["n"].isdigit() else 0),
            "events": by_sitting}


def refresh(prev: dict, term: int, today: str, tracked: set, log=print) -> dict:
    """Przegląd odświeżony przyrostowo: z API pobieramy tylko procesy o nowszej dacie zmiany niż w pliku.

    Dzięki temu lekki build strony (runner GitHuba, bez cache historii) potrafi pokazać stan Sejmu sprzed
    kilku minut, zamiast stanu z nocnego builda."""
    lst = [p for p in sejm.process_list(term, fresh=True) if p.get("documentType") == "projekt ustawy"]
    old_b = {str(b["n"]): b for b in prev.get("bills") or []}
    old_ev: dict[str, dict] = {}
    for sit, rows in (prev.get("events") or {}).items():
        for x in rows:
            old_ev.setdefault(str(x["n"]), {})[int(sit)] = x["ev"]
    bills, events, stale = [], {}, []
    for p in lst:
        num = str(p.get("number"))
        b = old_b.get(num)
        if b and b.get("chg") and str(p.get("changeDate") or "") <= b["chg"]:
            b = dict(b)
            b["lewo"] = f"{term}-{num}" in tracked
            if b.get("since"):                      # dni na etapie liczymy na dziś, bez pytania API
                b["days"] = legis.days(b["since"], b.get("closed") or today)
            bills.append(b)
            if old_ev.get(num):
                events[num] = old_ev[num]
            continue
        stale.append(p)
    def one(p):
        try:
            d = sejm.process(term, str(p["number"]), p.get("changeDate") or "")
        except Exception as e:  # noqa: BLE001
            log(f"  ! proces {term}/{p['number']}: {e}")
            d = dict(p)
        d.setdefault("term", term)
        return _item(d, term, today, tracked)
    if stale:
        with cf.ThreadPoolExecutor(8) as ex:
            for item, evs in ex.map(one, stale):
                bills.append(item)
                if evs:
                    events[item["n"]] = evs
    log(f"  odświeżenie przeglądu Sejmu: {len(stale)} {'proces' if len(stale) == 1 else 'procesów'} ze zmianą "
        f"od poprzedniego builda, {len(bills) - len(stale)} bez zmian")
    return _pack(bills, events, term, today, log=log)


def changed_since(prev: dict, term: int) -> tuple[bool, str]:
    """Czy w Sejmie coś się zmieniło od zapisanego przeglądu: (tak/nie, powód)."""
    lst = [p for p in sejm.process_list(term, fresh=True) if p.get("documentType") == "projekt ustawy"]
    old_b = {str(b["n"]): b for b in prev.get("bills") or []}
    new = [p for p in lst if str(p.get("number")) not in old_b]
    chg = [p for p in lst if (b := old_b.get(str(p.get("number")))) and str(p.get("changeDate") or "") > (b.get("chg") or "")]
    if new or chg:
        return True, f"{len(new)} nowych projektów, {len(chg)} ze zmianą etapu"
    return False, f"bez zmian w {len(lst)} projektach"


def overview_index(ov: dict | None) -> dict:
    """Projekty z przeglądu po numerze druku – do łączenia z listą posiedzeń."""
    return {b["n"]: b for b in (ov or {}).get("bills") or []}


def sitting_events(pr_data: dict) -> dict:
    """Co się działo na posiedzeniach w sprawie śledzonych ustaw: etapy czytań i głosowania."""
    ev: dict[tuple, list] = {}
    for key, p in pr_data.items():
        term = int(p.get("term") or 0)
        num = str(p.get("number"))
        for s in p.get("stages") or []:
            if not s.get("sitting"):
                continue
            ev.setdefault((term, int(s["sitting"])), []).append(
                {"kind": "etap", "key": key, "number": num, "date": str(s.get("date") or "")[:10],
                 "name": s.get("name") or s.get("kind") or "", "decision": s.get("decision") or "",
                 "title": p.get("titleFinal") or p.get("title") or ""})
        for v in p.get("votings") or []:
            if not v.get("sitting"):
                continue
            ev.setdefault((term, int(v["sitting"])), []).append(
                {"kind": "glosowanie", "key": key, "number": num, "date": str(v.get("date") or "")[:10],
                 "topic": v.get("topic") or v.get("title") or "", "yes": v.get("yes"), "no": v.get("no"),
                 "abstain": v.get("abstain"), "num": v.get("num"), "result": R.voting_result(v),
                 "key_vote": R.is_key_vote(v), "title": p.get("titleFinal") or p.get("title") or ""})
    for k in ev:
        ev[k].sort(key=lambda e: (e["date"], e["kind"] != "etap"))
    return ev
