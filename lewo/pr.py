"""Procesy legislacyjne jako pull requesty.

* PR scalony  = nowelizacja ogłoszona w Dz.U. (commit w `prawo`); proces z pola ELI `prints`.
* PR otwarty/zamknięty = projekt bez publikacji (np. weto): gałąź `druk/<kadencja>/<nr>`
  odbita od stanu prawa w dniu wniesienia projektu, z commitem na każdy tekst projektu
  (druk, sprawozdanie komisji, tekst po III czytaniu). Każdy commit jest liczony od bazy,
  więc diff między commitami = zmiany wprowadzone na danym etapie.

Zdarzeń, których API jeszcze nie ma (np. weto ogłoszone dziś), dopisuje się w
config/zdarzenia.yaml – zawsze ze źródłem.
"""
from __future__ import annotations

import datetime as dt
import json
import pathlib
import re
import subprocess
from typing import Optional

import yaml

from . import eli, latex, sejm
from .apply import apply_all
from .build import TZ, Git, norm_title, signature, display
from .parser import AmendmentParser
from .textify import pdf_to_lines

ROOT = pathlib.Path(__file__).resolve().parents[1]

REVIEW = {
    "Start": ("Wnioskodawca", "opened", "Projekt wpłynął do Sejmu"),
    "ReadingReferral": ("Marszałek Sejmu", "assign", ""),
    "SejmReading": ("Sejm", "comment", ""),
    "CommitteeWork": ("Komisja", "review", ""),
    "CommitteeReport": ("Komisja", "review", ""),
    "SenatePosition": ("Senat", "approve", ""),
    "SejmAcceptance": ("Sejm", "comment", ""),
    "ToPresident": ("Marszałek Sejmu", "ready", ""),
    "PresidentSignature": ("Prezydent", "approve", ""),
    "Veto": ("Prezydent", "request_changes", ""),
    "PresidentMotionConsideration": ("Sejm", "comment", ""),
    "ConstitutionalTribunal": ("Trybunał Konstytucyjny", "check", ""),
    "End": ("", "end", ""),
}


def manual_events() -> list[dict]:
    p = ROOT / "config" / "zdarzenia.yaml"
    if not p.exists():
        return []
    return yaml.safe_load(p.read_text(encoding="utf-8")) or []


def _vote(v: Optional[dict]) -> Optional[dict]:
    if not v:
        return None
    return {k: v.get(k) for k in ("yes", "no", "abstain", "notParticipating", "votingNumber", "sitting",
                                  "majorityType", "majorityVotes", "totalVoted", "title", "topic", "date")}


def flatten(stages: list[dict], depth: int = 0, parent: Optional[dict] = None) -> list[dict]:
    """Etapy API -> płaska oś czasu. Głosowanie trafia do etapu-rodzica, skierowania do komisji
    są dopisywane do rodzica, etapy techniczne (CommitteeWork) są pomijane, a ich dzieci zostają."""
    out: list[dict] = []
    for s in stages:
        kind = s.get("stageType", "")
        children = s.get("children", []) or []
        if kind == "Voting":
            v = _vote(s.get("voting"))
            if parent is not None and not parent.get("vote"):
                parent["vote"] = v
            elif v:
                out.append({"date": s.get("date"), "kind": "Voting", "name": s.get("stageName", "Głosowanie"),
                            "actor": "Sejm", "review": "comment", "decision": "", "vote": v, "depth": depth})
            continue
        if kind == "Referral":
            if parent is not None and s.get("committeeCode") and s.get("committeeCode") != "Sejm":
                parent.setdefault("referred", []).append(s.get("committeeCode"))
            continue
        if kind == "CommitteeWork":
            out += flatten(children, depth + 1, None)
            continue
        actor, review, _ = REVIEW.get(kind, ("", "comment", ""))
        dec = (s.get("decision") or s.get("position") or "")
        if kind == "SenatePosition" and "popraw" in dec and "bez" not in dec and "nie wniósł" not in dec:
            review = "request_changes"
        if kind == "SejmReading" and "uchwalono" in dec:
            review = "approve"
        if kind == "SejmReading" and "odrzucon" in dec:
            review = "close"
        item = {
            "date": s.get("date"), "kind": kind, "name": s.get("stageName", ""), "actor": actor, "review": review,
            "decision": dec, "comment": s.get("comment"), "print": s.get("printNumber"),
            "sitting": s.get("sittingNum"), "rapporteur": s.get("rapporteurName"),
            "minority": s.get("minorityMotions"), "textAfter3": s.get("textAfter3"), "proposal": s.get("proposal"),
            "vote": _vote(s.get("voting")), "depth": depth,
        }
        if kind == "End" and not s.get("date"):
            continue
        out.append(item)
        out += flatten(children, depth + 1, item)
    return out


def process_view(term: int, number: str) -> dict:
    p = eli.process(term, number)
    stages = flatten(p.get("stages", []))
    for ev in manual_events():
        if not ev.get("typ"):
            continue
        if str(ev.get("druk")) == str(number) and int(ev.get("kadencja", term)) == term:
            stages.append({"date": str(ev["data"]), "kind": ev["typ"], "name": ev.get("nazwa", ev["typ"]),
                           "actor": REVIEW.get(ev["typ"], ("",))[0], "review": REVIEW.get(ev["typ"], ("", "comment"))[1],
                           "decision": ev.get("opis", ""), "source": ev.get("zrodlo"), "manual": True,
                           "vote": None, "depth": 0})
    for i, st in enumerate(stages):
        st["_i"] = i
    stages.sort(key=lambda s: (s["date"] or "9999", s["_i"]))   # kolejność z API w obrębie dnia
    for st in stages:
        st.pop("_i", None)
    kinds = {s["kind"] for s in stages}
    replaced = next((str(e["zastapiony_przez"]) for e in manual_events()
                     if str(e.get("druk")) == str(number) and e.get("zastapiony_przez")), None)
    if replaced:
        state = "superseded"
    elif "Veto" in kinds and "PresidentSignature" not in kinds:
        state = "changes_requested"
    elif p.get("passed") and ("ToPresident" in kinds):
        state = "approved"
    else:
        state = "open"
    for st in stages:
        if st.get("vote"):
            st["vote"]["term"] = term
    p.setdefault("term", term)
    try:
        votings = sejm.process_votings(p)
    except Exception:  # noqa: BLE001
        votings = []
    return {"term": term, "number": number, "title": p.get("title"), "titleFinal": p.get("titleFinal"),
            "documentDate": p.get("documentDate"), "rclNum": p.get("rclNum"), "passed": p.get("passed"),
            "state": state, "stages": stages, "superseded_by": replaced, "initiator": sejm.initiator(p.get("title")),
            "urgent": p.get("urgencyStatus") == "URGENT", "votings": votings,
            "committees": sorted({c for st in stages for c in st.get("referred") or [] if c}),
            "url": f"https://www.sejm.gov.pl/Sejm{term}.nsf/PrzebiegProc.xsp?nr={number}"}


RX_PRINT_FOOT = re.compile(r"\s*Liczba stron\s*:\s*\d+\s*Data\s*:\s*[\d-]+\s*Nazwa pliku\s*:\s*\S+(?:\s+\d+)?")
RX_PRINT_HEAD = re.compile(r"\s*\b[IVXL]+\s+kadencja/druk(?:\s+nr)?\s*[\d]+(?:-[A-Z])?")
# przypis o tekście jednolitym wklejony w linię tekstu (z numerem strony za nim) i numery stron „– 2 –”
RX_PRINT_NOTE = re.compile(r"\s*(?:\d+\)\s*)?Zmiany tekstu jednolitego (?:wymienion\w+ |tej )?ustaw\w* zostały ogłoszone w Dz\.\s?U\."
                           r"(?:\s*z \d{4} r\.)?\s*poz\.\s*[\d ,i]+(?:\s*(?:oraz|i)(?: z \d{4} r\.)?\s*poz\.\s*[\d ,i]+)*\.(?:\s\d{1,3}\b)?")
RX_PAGE_NO = re.compile(r"^[–-]\s*\d{1,3}\s*[–-]$")


def bill_lines(pdf: bytes) -> list[str]:
    lines = [RX_PRINT_NOTE.sub("", RX_PRINT_HEAD.sub("", RX_PRINT_FOOT.sub("", l))).strip() for l in pdf_to_lines(pdf)]
    lines = [l for l in lines if not RX_PAGE_NO.match(l)]
    out = []
    for l in lines:
        if not l:
            continue
        if re.match(r"^(UZASADNIENIE|Uzasadnienie)\b", l):
            break
        if re.match(r"^(Liczba stron|X kadencja/druk|Druk nr|Tłoczono z polecenia)", l):
            continue
        out.append(l)
    return out


def stage_texts(term: int, number: str, view: dict) -> list[tuple[str, str, bytes]]:
    """(data, etykieta, pdf) dla kolejnych wersji tekstu projektu."""
    out = []
    for s in view["stages"]:
        try:
            if s["kind"] == "Start" and s.get("print"):
                out.append((s["date"], f"projekt (druk {s['print']})",
                            eli.print_attachment(term, s["print"], f"{s['print']}.pdf")))
            elif s["kind"] == "CommitteeReport" and s.get("print"):
                out.append((s["date"], f"sprawozdanie komisji (druk {s['print']})",
                            eli.print_attachment(term, s["print"], f"{s['print']}.pdf")))
            elif s.get("textAfter3"):
                name = s["textAfter3"].rsplit("/", 1)[-1]
                out.append((s["date"], "tekst uchwalony przez Sejm (po III czytaniu)",
                            eli.process_attachment(term, number, name)))
        except Exception as e:  # noqa: BLE001
            print(f"  ! {number} {s['kind']}: {e}")
    return out


def build_pr_branch(repo: pathlib.Path, term: int, number: str, acts: list[str], log=print) -> Optional[dict]:
    """Tworzy gałąź druk/<term>/<number> w repo `prawo`."""
    git = Git(repo)
    view = process_view(term, number)
    start = view["documentDate"]
    # koniec dnia wpłynięcia projektu w czasie warszawskim, z jawnym przesunięciem: git czyta „--before”
    # w strefie maszyny, a CI działa w UTC – bez tego gałąź druku miałaby inną bazę lokalnie i w CI
    cutoff = dt.datetime.fromisoformat(f"{start}T23:59:59").replace(tzinfo=TZ).isoformat()
    base = git.run("rev-list", "-1", f"--before={cutoff}", "prawo")
    if not base:
        return None
    texts = stage_texts(term, number, view)
    branch = f"druk/{term}/{number}"
    titles = {a: signature(eli.act(a)["title"]) for a in acts}
    git.run("checkout", "-q", "-B", branch, base)
    commits = []
    for date, label, pdf in texts:
        lines = bill_lines(pdf)
        p = AmendmentParser()
        bill = p.parse("\n".join(lines), view["title"])
        touched = []
        for a in acts:
            ops = []
            for key, o in bill.targets.items():
                if titles[a] in norm_title(key):
                    ops += o
            if not ops:
                continue
            tex = git.run("show", f"{base}:{a}.tex")
            root, meta = latex.parse(tex)
            new, results = apply_all(root, ops)
            (repo / f"{a}.tex").write_text(latex.render(new, meta["eli"], meta["title"]), encoding="utf-8")
            touched.append({"act": a, "ops": len(ops),
                            "results": [{"ref": r.op.source_ref, "status": r.status, "target": str(r.op.target),
                                         "message": r.message, "source_text": r.op.source_text[:300]} for r in results]})
        if not touched:
            log(f"  PR {number}: {label} – brak tekstu projektu (np. lista poprawek), pomijam")
            continue
        cdate = max(date, git.run("log", "-1", "--format=%ad", "--date=short"))
        msg = (f"Druk {number}: {label}\n\n{view['title']}\n\nDruk: {term}/{number}\nEtap: {label}\n"
               f"Akty: {', '.join(t['act'] for t in touched)}\n")
        sha = git.commit(msg, cdate, "Sejm RP – proces legislacyjny")
        git.note(sha, {"kind": "pr-stage", "druk": number, "label": label, "acts": touched,
                       "unparsed": [u.__dict__ for u in p.unparsed][:20]})
        commits.append({"sha": sha, "date": date, "label": label, "acts": touched})
        log(f"  PR {number}: {label} -> {sum(t['ops'] for t in touched)} op.")
    git.run("checkout", "-q", "prawo")
    view["branch"] = branch
    view["base"] = base
    view["commits"] = commits
    if view["state"] == "changes_requested":
        git.tag(f"weto/{term}/{number}", f"refs/heads/{branch}")
    return view


def merged_pr(amend_eli: str) -> Optional[dict]:
    prints = eli.act(amend_eli).get("prints") or []
    if not prints:
        return None
    p = prints[0]
    try:
        v = process_view(int(p["term"]), str(p["number"]))
    except Exception:  # noqa: BLE001
        return None
    v["state"] = "merged"
    v["merged_as"] = amend_eli
    return v


def discover_projects(subjects: list[str], today: str, active_days: int = 150, term: Optional[int] = None) -> list[dict]:
    """Projekty ustaw kadencji, które zmieniają śledzone akty i nie są jeszcze ogłoszone w Dz.U.:
    zawetowane lub czekające na podpis albo ogłoszenie (passed, bez ELI) oraz te w toku, z aktywnością
    w ostatnich `active_days` dniach. Ogłoszone ustawy trafiają do historii jako scalone procesy."""
    term = term or eli.TERM
    found: dict[str, dict] = {}
    t0 = dt.date.fromisoformat(today)
    for subj in subjects:
        key = re.sub(r"\s+", " ", subj).strip(" -–.").strip()
        if not key:
            continue
        for p in eli.processes(term, key):
            title = re.sub(r"\s+", " ", (p.get("title") or "").replace("\xa0", " "))
            if p.get("ELI") or p.get("documentType") != "projekt ustawy" or key.lower() not in title.lower():
                continue
            if not p.get("passed"):
                last = (p.get("changeDate") or p.get("documentDate") or "1900-01-01")[:10]
                if (t0 - dt.date.fromisoformat(last)).days > active_days:
                    continue
            found[str(p["number"])] = {"kadencja": term, "druk": str(p["number"]), "auto": True, "title": title}
    return sorted(found.values(), key=lambda x: int(re.sub(r"\D", "", x["druk"]) or 0))
