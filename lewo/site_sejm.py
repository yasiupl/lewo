"""Strony o Sejmie w buildzie strony: głosowania i komisje projektów z Lewo, zamrażarka, marszałkowie, prezydenci."""
from __future__ import annotations

import concurrent.futures as cf
import sys

from . import eli, legis, sejm
from . import render as R
from . import render_sejm as RS


def prepare(pr_data: dict, log=print) -> dict:
    """Przed stronami procesów: nazwy komisji i wyniki imienne głosowań (z limitem nowych zapytań)."""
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
    with cf.ThreadPoolExecutor(8) as ex:
        votes = {k: v for k, v in ex.map(one, keys) if v}
    R.STATIC_VOTES.clear()
    R.STATIC_VOTES.update(votes)
    log(f"  głosowania: {len(votes)} z {len(keys)} ze stronami wyników imiennych")
    return {"cnames": cnames, "coms": coms, "votes": votes}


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
    per: dict[tuple, list] = {}
    for (t, s, n), v in votes.items():
        vmeta[(t, s, n)] = (str(v.get("date") or ""), v.get("topic") or v.get("description") or "",
                            R.is_key_vote(v), R.voting_result(v))
        for x in v.get("votes") or []:
            if not x.get("MP"):
                continue
            m = per.setdefault((t, x["MP"]), [x.get("firstName") or "", x.get("lastName") or "", []])
            vote = "LIST" if x.get("vote") == "VOTE_VALID" else (x.get("vote") or "")
            m[2].append((s, n, sys.intern(vote), sys.intern(x.get("club") or "")))
    by_term: dict[int, list] = {}
    for (t, mp), (first, last, rows) in per.items():
        rows.sort(key=lambda r: (vmeta[(t, r[0], r[1])][0], r[0], r[1]), reverse=True)
        write(f"posel/{t}/{mp}.html", RS.page_mp(site, t, {"MP": mp, "firstName": first, "lastName": last}, rows, vmeta, pv))
        by_term.setdefault(t, []).append({"MP": mp, "firstName": first, "lastName": last, "club": rows[0][3],
                                          "n": len(rows), "k": sum(vmeta[(t, r[0], r[1])][2] for r in rows)})
    write("poslowie.html", RS.page_mps(site, by_term))
    log(f"  posłowie: {len(per)} stron")


def write_pages(site, write, pr_data: dict, ctx: dict, today: str, log=print) -> None:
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
    write("proces.html", RS.page_sejm(site, cov, sorted(clist, key=lambda x: (-x[0], x[2]))))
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

