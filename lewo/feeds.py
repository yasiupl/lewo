"""Kanały Atom: zmiany ustaw (według ogłoszenia w Dzienniku Ustaw) i etapy projektów w Sejmie.

Identyfikator wpisu zależy tylko od pozycji Dz.U. albo od druku i etapu (nie od adresu strony), więc kolejny
build ani zmiana domeny nie dublują wpisów w czytnikach. Data wpisu to dzień ogłoszenia zmiany albo dzień etapu procesu.
"""
from __future__ import annotations

import re
from xml.sax.saxutils import escape

from . import eli

TAG = "tag:yasiu.pl,2026:lewo"     # stały prefiks identyfikatorów wpisów (niezależny od domeny strony)

# etapy, które trafiają też do kanału głównego i kanałów ustaw (pełna lista etapów: /pr/feed.xml)
KEY_STAGES = {"Start", "SenatePosition", "PresidentSignature", "Veto", "PresidentToTribunal", "ConstitutionalTribunalRuling",
              "PresidentMotionConsideration", "PublicHearing"}
STAGE_SKIP = {"Referral", "ReadingReferral", "Opinion", "GovermentPosition", "CommitteeWork", "Reading"}
PART = re.compile(r"\s*\(część \d+/\d+\)")


def _short(t: str, n: int = 90) -> str:
    t = " ".join((t or "").split())
    t = re.sub(r"^(?:Rządowy|Poselski|Senacki|Komisyjny|Prezydencki|Obywatelski) projekt ustawy\s+", "", t)
    return t if len(t) <= n else t[:n].rsplit(" ", 1)[0] + "…"


def _ts(d: str) -> str:
    return f"{d[:10]}T12:00:00Z"


def _announced(e: str, fallback: str) -> str:
    """Data ogłoszenia z cache ELI; bez sieci, gdy wpisu nie ma na dysku (build samej strony)."""
    if not eli._path(f"/eli/acts/{e}").exists():
        return fallback
    try:
        return (eli.act(e).get("announcementDate") or fallback)[:10]
    except Exception:  # noqa: BLE001
        return fallback


def law_entries(commits: list, act_titles: dict, today: str) -> list[dict]:
    """Jeden wpis na pozycję Dz.U. (części z różnymi datami wejścia w życie razem)."""
    groups: dict[str, list] = {}
    for c in commits:
        if c.get("kind") in ("tekst-ogloszony",) or not c.get("eli"):
            continue
        groups.setdefault(c["eli"], []).append(c)
    out = []
    for e, cs in groups.items():
        cs.sort(key=lambda c: c["date"])
        first = cs[0]
        acts = sorted({a for c in cs for a in c.get("acts") or []})
        names = [act_titles.get(a, a) for a in acts]
        dates = sorted({c["date"] for c in cs})
        tj = first.get("kind") == "tekst-jednolity"
        when = ", ".join(dates[:4]) + ("…" if len(dates) > 4 else "")
        verb = "obowiązuje od" if dates[0] <= today else "wejdzie w życie"
        summary = (f"Tekst jednolity: {'; '.join(names)}." if tj else
                   f"Zmienia: {'; '.join(names)}. {verb.capitalize()} {when}.")
        if first.get("pr"):
            summary += f" Projekt: druk {first['pr'].split('-', 1)[-1]}."
        out.append({"id": f"{TAG}/dzu/{e}", "date": _announced(e, first["date"]),
                    "title": PART.sub("", first["subject"]), "link": f"/zmiana/{first['sha'][:12]}",
                    "summary": summary, "acts": acts, "category": "tekst jednolity" if tj else "zmiana ustawy"})
    return out


def pr_entries(pr_data: dict, pr_acts: dict) -> list[dict]:
    out = []
    for key, p in pr_data.items():
        num = key.split("-", 1)[-1]
        title = (p.get("titleFinal") or "").strip() or p.get("title") or ""
        seen: dict[str, int] = {}
        for i, s in enumerate(p.get("stages") or []):
            d = (s.get("date") or "")[:10]
            if not d or s.get("kind") in STAGE_SKIP:
                continue
            name = s.get("name") or s.get("kind") or "etap"
            dec = s.get("decision")
            lab = f"{name}{': ' + dec if dec else ''}"
            veto = s.get("kind") == "Veto"
            # identyfikator z daty i rodzaju etapu (nie z pozycji na liście), żeby nowy etap nie zmienił starych wpisów
            base_id = f"{d}-{s.get('kind')}"
            seen[base_id] = seen.get(base_id, 0) + 1
            out.append({"id": f"{TAG}/pr/{key}/{base_id}-{seen[base_id]}", "date": d,
                        "title": f"{'Prezydent: weto' if veto else lab} – {_short(title)} (druk {num})",
                        "link": f"/pr/{key}#e-{i}", "summary": title, "acts": pr_acts.get(key, []),
                        "category": "weto" if veto else "projekt",
                        "key": s.get("kind") in KEY_STAGES or (s.get("kind") == "SejmReading" and name.startswith("III"))})
    return out


def atom(title: str, path: str, entries: list[dict], base: str, today: str, subtitle: str = "", limit: int = 150) -> str:
    es = sorted((x for x in entries if x["date"] <= today), key=lambda x: (x["date"], x["id"]), reverse=True)[:limit]
    updated = _ts(es[0]["date"] if es else today)
    items = []
    for x in es:
        items.append(
            "<entry>"
            f"<id>{escape(x['id'])}</id><title>{escape(x['title'])}</title>"
            f'<link rel="alternate" type="text/html" href="{escape(base + x["link"])}"/>'
            f"<updated>{_ts(x['date'])}</updated><published>{_ts(x['date'])}</published>"
            f'<category term="{escape(x["category"])}"/>'
            f"<summary>{escape(x['summary'])}</summary></entry>")
    return ('<?xml version="1.0" encoding="utf-8"?>\n<feed xmlns="http://www.w3.org/2005/Atom" xml:lang="pl">'
            f"<id>{escape(base + path)}</id><title>{escape(title)}</title>"
            + (f"<subtitle>{escape(subtitle)}</subtitle>" if subtitle else "")
            + f'<link rel="self" type="application/atom+xml" href="{escape(base + path)}"/>'
            f'<link rel="alternate" type="text/html" href="{escape(base)}/"/>'
            f"<updated>{updated}</updated><author><name>Lewo</name><uri>{escape(base)}</uri></author>"
            f'<icon>{escape(base)}/assets/icon-192.png</icon>'
            + "".join(items) + "</feed>\n")


def write_all(write, commits: list, pr_data: dict, acts: list[dict], base: str, today: str) -> list[tuple[str, str]]:
    """Zapisuje /feed.xml, /pr/feed.xml i /akt/<slug>/feed.xml; zwraca listę (ścieżka, tytuł)."""
    titles = {a["eli"]: short_title(a["title"]) for a in acts}
    pr_acts: dict[str, set] = {}
    for c in commits:
        if c.get("pr"):
            pr_acts.setdefault(c["pr"], set()).update(c.get("acts") or [])
    law = law_entries(commits, titles, today)
    prs = pr_entries(pr_data, {k: sorted(v) for k, v in pr_acts.items()})
    key_prs = [x for x in prs if x.get("key")]
    made = [("/feed.xml", "Lewo: zmiany ustaw i projekty w Sejmie")]
    write("feed.xml", atom(made[0][1], "/feed.xml", law + key_prs, base, today,
                           "Nowe zmiany śledzonych ustaw (według ogłoszenia w Dzienniku Ustaw), teksty jednolite i najważniejsze etapy projektów: wniesienie, uchwalenie przez Sejm, Senat, podpis albo weto Prezydenta."))
    made.append(("/pr/feed.xml", "Lewo: projekty ustaw w Sejmie"))
    write("pr/feed.xml", atom(made[-1][1], "/pr/feed.xml", prs, base, today, "Etapy prac nad projektami: komisje, głosowania, Senat, Prezydent."))
    for a in acts:
        mine = [x for x in law + key_prs if a["eli"] in x["acts"]]
        path = f"/akt/{a['slug']}/feed.xml"
        write(path.lstrip("/"), atom(f"Lewo: {titles[a['eli']]}", path, mine, base, today, a["title"]))
        made.append((path, f"Lewo: {titles[a['eli']]}"))
    return made


def short_title(t: str) -> str:
    """„Ustawa z dnia … o podatku …” → „ustawa o podatku …”; „Ustawa z dnia … - Kodeks cywilny” → „Kodeks cywilny”."""
    rest = re.sub(r"^Ustawa z dnia \d+ \w+ \d{4} r\.\s*", "", t or "").strip()
    if rest == (t or "").strip():
        return rest
    return rest[1:].strip() if rest.startswith(("-", "–")) else f"ustawa {rest}"
