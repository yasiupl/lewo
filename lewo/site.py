"""Generator strony statycznej z repo `prawo`: prerenderowane strony HTML + www/data/*.json.

Dane aktu = baza (pełna lista jednostek) + delty kolejnych wersji na poziomie jednostek:
    {"set": {klucz: rekord}, "del": [klucz], "ins": [[klucz_po, [klucze]]]}
Rekord jednostki: {"t": typ, "n": oznaczenie, "x": treść, "c": część wspólna, "r": 1 gdy uchylona,
                   "h": [nagłówki przed jednostką]}
Przeglądarka odtwarza dowolną wersję, diff commita i historię każdej jednostki.
"""
from __future__ import annotations

import datetime as dt
import difflib
import json
import os
import pathlib
import re
import shutil
import subprocess
from typing import Optional

import yaml

from . import eli, latex
from . import graph as G
from . import render as R
from .build import TZ, _rss_mb, _trim_memory, subject
from .model import Unit
from .pr import discover_projects, build_pr_branch, merged_pr

ROOT = pathlib.Path(__file__).resolve().parents[1]


def git(repo, *args) -> str:
    return subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True, check=True).stdout


def flatten(root: Unit) -> list[tuple[str, dict]]:
    out = []

    def walk(u: Unit, prefix: str):
        for c in u.children:
            k = f"{prefix}{c.seg.type.value}-{c.seg.num}"
            rec = {"t": c.seg.type.value, "n": c.seg.num, "x": c.text}
            if c.repealed:
                rec["r"] = 1
            if c.tail:
                rec["c"] = c.tail
            if c.heading:
                rec["h"] = c.heading
            out.append((k, rec))
            walk(c, k + "/")
    walk(root, "")
    return out


def delta(prev: list[tuple[str, dict]], cur: list[tuple[str, dict]]) -> dict:
    pk = [k for k, _ in prev]
    ck = [k for k, _ in cur]
    pm, cm = dict(prev), dict(cur)
    d = {"set": {}, "del": [], "ins": []}
    sm = difflib.SequenceMatcher(None, pk, ck, autojunk=False)
    for tag, i1, i2, j1, j2 in sm.get_opcodes():
        if tag in ("delete", "replace"):
            d["del"] += pk[i1:i2]
        if tag in ("insert", "replace"):
            after = ck[j1 - 1] if j1 > 0 else None
            d["ins"].append([after, ck[j1:j2]])
            for k in ck[j1:j2]:
                d["set"][k] = cm[k]
    for k in ck:
        if k in pm and pm[k] != cm[k]:
            d["set"][k] = cm[k]
    # klucz usunięty i wstawiony ponownie (replace) – zostaje w set i ins
    d["del"] = [k for k in d["del"] if k not in cm]
    return d


def notes(repo, sha: str) -> dict:
    try:
        return json.loads(git(repo, "notes", "--ref=lewo", "show", sha))
    except subprocess.CalledProcessError:
        return {}


def trailers(msg: str) -> dict:
    out = {}
    for line in msg.splitlines():
        m = re.match(r"^([A-Za-z-]+): (.*)$", line)
        if m:
            out[m.group(1)] = m.group(2)
    return out


def _lane_nodes_merged(key: str, pr: dict) -> list[dict]:
    """Etapy procesu scalonego pokazywane na grafie: wniesienie, uchwalenie, Senat, Prezydent."""
    num = key.split("-")[1]
    out = []
    for i, s in enumerate(pr.get("stages") or []):
        k, rev = s.get("kind"), s.get("review")
        if k == "Start":
            lab = "projekt wpłynął do Sejmu"
        elif k == "SejmReading" and rev == "approve":
            lab = "Sejm uchwalił ustawę"
        elif k == "SenatePosition":
            lab = "Senat: " + (s.get("decision") or "stanowisko")
        elif k == "PresidentSignature":
            lab = "Prezydent podpisał"
        elif k == "Veto":
            lab = "Prezydent: weto"
        else:
            continue
        out.append({"date": s["date"], "label": f"druk {num} · {lab}", "href": f"/pr/{key}#e-{i}",
                    "kind": "veto" if k == "Veto" else "stage"})
    return out


def _lane_nodes_branch(key: str, view: dict, act) -> list[dict]:
    """Proces z gałęzią druk/*: commity wersji tekstu dotykające aktu (albo któregoś z zestawu aktów)
    + Senat i koniec (weto, zastąpienie)."""
    num = key.split("-")[1]
    acts = {act} if isinstance(act, str) else set(act)
    out = [{"date": c["date"], "label": f"druk {num} · {c['label']}", "href": f"/pr/{key}#v-{c['sha'][:12]}", "kind": "stage"}
           for c in view.get("commits") or [] if any(t["act"] in acts for t in c["acts"])]
    if not out:
        return []
    last = out[-1]["date"]
    for i, s in enumerate(view.get("stages") or []):
        if s["date"] < last:
            continue
        if s.get("kind") == "SenatePosition":
            out.append({"date": s["date"], "label": f"druk {num} · Senat: {s.get('decision') or 'stanowisko'}",
                        "href": f"/pr/{key}#e-{i}", "kind": "stage"})
        elif s.get("kind") == "Veto":
            out.append({"date": s["date"], "label": f"druk {num} · Prezydent: weto", "href": f"/pr/{key}#e-{i}", "kind": "veto"})
        elif s.get("kind") == "PresidentSignature":
            out.append({"date": s["date"], "label": f"druk {num} · Prezydent podpisał", "href": f"/pr/{key}#e-{i}", "kind": "stage"})
    if view.get("state") == "superseded":
        end = (view.get("stages") or [{}])[-1].get("date") or out[-1]["date"]
        sb = view.get("superseded_by")
        out.append({"date": end, "label": f"druk {num} · zastąpiony" + (f" przez druk {sb}" if sb else ""),
                    "href": f"/pr/{key}", "kind": "superseded"})
    return out


def act_graph(act: str, versions: list, pos: dict, commits: list, prs: dict, today: str) -> tuple[dict, list]:
    """Graf gałęzi jednego aktu. prs: klucz -> {"state", "title", "data", "branch"}."""
    main = []
    for v in versions:
        sh = v["sha"][:12]
        kind = "planned" if v["date"] > today else ("tj" if v["kind"] == "tekst-jednolity" else "commit")
        chips = []
        if v["kind"] == "tekst-jednolity":
            chips.append(("tj", "tekst jednolity", None))
        if v["date"] > today:
            chips.append(("fut", "zaplanowana", None))
        if v.get("pr"):
            chips.append(("druk", f"druk {v['pr'].split('-')[1]}", f"/pr/{v['pr']}"))
        main.append(G.Node(f"m{sh}", v["date"], None, v["subject"], f"/zmiana/{sh}", kind=kind, chips=chips))
    vpos = [(pos[v["sha"]], f"m{v['sha'][:12]}") for v in versions]

    def base_for(p: int):
        b = None
        for q, nid in vpos:
            if q <= p:
                b = nid
        return b
    by_date = [(c["date"], pos[c["sha"]]) for c in commits]
    lanes, extra, info = [], {}, []
    for key, p in prs.items():
        if p.get("branch"):
            pts = _lane_nodes_branch(key, p["data"], act)
            bpos = pos.get(p["data"].get("base"))
        else:
            merges = [v for v in versions if v.get("pr") == key]
            if not merges:
                continue
            pts = _lane_nodes_merged(key, p["data"])
            doc = p["data"].get("documentDate") or (pts[0]["date"] if pts else None)
            bpos = max([q for d, q in by_date if doc and d <= doc], default=None)
        if not pts:
            continue
        pts.sort(key=lambda x: x["date"])
        ids = []
        for j, x in enumerate(pts):
            nid = f"p{key}-{j}"
            extra[nid] = G.Node(nid, x["date"], key, x["label"], x["href"], kind=x["kind"])
            ids.append(nid)
        merge, broken = None, False
        if not p.get("branch"):
            mv = [v for v in versions if v.get("pr") == key][0]
            merge = f"m{mv['sha'][:12]}"
            last = extra[ids[-1]]
            if (dt.date.fromisoformat(mv["date"]) - dt.date.fromisoformat(last.date)).days > 365:
                broken = True
                verb = "wchodzi" if mv["date"] > today else "weszła"
                last.label += f" · {verb} w życie {R.fmt(mv['date'])} ({R.duration(last.date, mv['date'])} później)"
                last.chips.append(("fut", f"w życie od {R.fmt(mv['date'])}", f"#g-{merge}"))
                mnode = next(n for n in main if n.id == merge)
                mnode.chips.insert(0, ("fut", f"podpisana {R.fmt(last.date)}", f"#g-{ids[-1]}"))
        base = base_for(bpos) if bpos is not None else None
        if base == merge:
            base = None
        if base and merge:
            # baza musi być starsza niż wersja scalenia (inaczej graf ma cykl); przy niezgodnych datach
            # (np. druk przypisany do późniejszej części ustawy) bazą jest wersja tuż przed scaleniem
            idx = {n.id: i for i, n in enumerate(main)}
            if idx.get(base, -1) >= idx.get(merge, 0):
                mi = idx.get(merge, 0)
                base = main[mi - 1].id if mi > 0 else None
        lanes.append(G.Lane(key, p["state"], p["title"], ids, base, merge, broken=broken))
        info.append({"key": key, "state": p["state"], "title": p["title"], "first": ids[-1]})
    return G.build(main, lanes, extra, today), info



def law_graph(commits: list, acts_map: dict, pr_index: list, pr_data: dict, today: str,
              back: int = 120, ahead: int = 60, max_lanes: int = 8) -> dict:
    """Graf gałęzi całego prawa na stronę główną: gałąź prawo z ostatnich `back` dni (i zaplanowanymi
    zmianami na `ahead` dni) oraz najświeższe procesy w Sejmie jako tory – odchodzą od tekstu z dnia
    wniesienia i wracają w dniu wejścia w życie albo kończą się wetem."""
    d0 = dt.date.fromisoformat(today)
    lo, hi = (d0 - dt.timedelta(days=back)).isoformat(), (d0 + dt.timedelta(days=ahead)).isoformat()
    real = [c for c in commits if c["kind"] in ("nowelizacja", "tekst-ogloszony") and lo <= c["date"] <= hi
            and any(a in acts_map for a in c["acts"])]
    main = []
    for c in real:
        sh = c["sha"][:12]
        names = ", ".join(dict.fromkeys(R.act_label(acts_map[a]["title"])[0] for a in c["acts"] if a in acts_map))
        chips = [("druk", f"druk {c['pr'].split('-')[1]}", f"/pr/{c['pr']}")] if c.get("pr") else []
        if c["date"] > today:
            chips.append(("fut", "zaplanowana", None))
        main.append(G.Node(f"m{sh}", c["date"], None, f"{names} · {c['subject']}", f"/zmiana/{sh}",
                           kind="planned" if c["date"] > today else "commit", chips=chips))
    idx = {n.id: i for i, n in enumerate(main)}
    merged_in: dict = {}
    for c in real:
        if c.get("pr"):
            merged_in.setdefault(c["pr"], f"m{c['sha'][:12]}")
    cands = []
    for p in pr_index:
        key, data = p["key"], pr_data.get(p["key"])
        if not data:
            continue
        if p.get("branch"):
            pts, merge = _lane_nodes_branch(key, data, set(acts_map)), None
        elif key in merged_in:
            pts, merge = _lane_nodes_merged(key, data), merged_in[key]
        else:
            continue
        pts = sorted((x for x in pts if lo <= x["date"] <= hi), key=lambda x: x["date"])
        if not pts:
            continue
        if merge and pts[-1]["date"] > main[idx[merge]].date:
            merge = None
        cands.append((pts[-1]["date"], key, p, pts, merge))
    cands.sort(key=lambda x: (x[0], x[1]), reverse=True)
    # pół na pół: projekty, które wróciły do gałęzi prawo (widać odejście i scalenie), i te wciąż w toku
    merged = [x for x in cands if x[4]][:max_lanes // 2]
    pick = merged + [x for x in cands if not x[4]][:max_lanes - len(merged)]
    lanes, extra = [], {}
    for _, key, p, pts, merge in sorted(pick, key=lambda x: (x[0], x[1]), reverse=True):
        ids = []
        for j, x in enumerate(pts):
            nid = f"p{key}-{j}"
            extra[nid] = G.Node(nid, x["date"], key, x["label"], x["href"], kind=x["kind"])
            ids.append(nid)
        stop = idx[merge] if merge else len(main)
        base = None
        for n in main[:stop]:
            if n.date <= pts[0]["date"]:
                base = n.id
        lanes.append(G.Lane(key, p["state"], p["title"], ids, base, merge))
    return G.build(main, lanes, extra, today)


def load_from_www(prev: pathlib.Path, repo: pathlib.Path, commits: list, log=print) -> tuple[list, dict, dict]:
    """Wczytaj projekty i powiązania commit → druk z poprzedniej gałęzi www, bez zapytań do API.

    Historia w gałęzi `prawo` (i gotowe `druk/*`) zostaje; zmienia się tylko generator strony.
    Gdy `prawo` było przebudowane nowiej niż `prev` (np. po dodaniu ustaw i przerwaniu strony),
    powiązania commit → druk i `merge_commits` są przemapowane po `(ELI, data, typ)`.
    """
    index = json.loads((prev / "data" / "index.json").read_text(encoding="utf-8"))
    by_sha = {c["sha"]: c.get("pr") for c in index.get("commits") or [] if c.get("pr")}
    by_key = {(c.get("eli"), c.get("date"), c.get("kind")): c.get("pr")
              for c in index.get("commits") or [] if c.get("pr") and c.get("eli")}
    for c in commits:
        pr = by_sha.get(c["sha"]) or by_key.get((c.get("eli"), c.get("date"), c.get("kind")))
        if pr:
            c["pr"] = pr
    commits_by_sha = {c["sha"]: c for c in commits}
    fresh_mc: dict[str, list[dict]] = {}
    for c in commits:
        if c.get("pr"):
            fresh_mc.setdefault(c["pr"], []).append({"sha": c["sha"], "date": c["date"], "subject": c["subject"]})
    pr_data = {}
    remapped = 0
    for f in sorted((prev / "data" / "pr").glob("*.json")):
        view = json.loads(f.read_text(encoding="utf-8"))
        if not view.get("branch"):
            mcs = view.get("merge_commits") or []
            if any(m.get("sha") not in commits_by_sha for m in mcs):
                view["merge_commits"] = fresh_mc.get(f.stem, [])
                remapped += 1
        pr_data[f.stem] = view
    pr_index = list(index.get("prs") or [])
    stage_flats: dict = {}
    n_ok = 0
    for key, view in pr_data.items():
        base, branch = view.get("base"), view.get("branch")
        if not base or not branch:
            continue
        for c in view.get("commits") or []:
            rows = []
            for a in c.get("acts") or []:
                path = f"{a['act']}.tex"
                try:
                    b, _ = latex.parse(git(repo, "show", f"{base}:{path}"))
                    n, _ = latex.parse(git(repo, "show", f"{c['sha']}:{path}"))
                except Exception:  # noqa: BLE001
                    continue
                lb, ln_ = flatten(b), flatten(n)
                rows.append((a["act"], dict(lb), [k for k, _ in lb], dict(ln_), [k for k, _ in ln_], a.get("results") or []))
            if rows:
                stage_flats.setdefault(key, {})[c["sha"]] = rows
                n_ok += 1
    extra = f", przemapowano {remapped} procesów na nowe SHA" if remapped else ""
    log(f"  projekty: {len(pr_data)} wczytane z poprzedniej strony "
        f"(bez przebudowy gałęzi druk/*, {n_ok} wersji tekstu z istniejących commitów{extra})")
    return pr_index, pr_data, stage_flats


def _refresh_chrome(html: str, site) -> str:
    """Nowa ramka (nawigacja, stopka, wersje CSS/JS) na stronie skopiowanej z poprzedniego builda."""
    from . import chrome as C
    nav = "".join(f'<a href="{h}">{t}</a>' for h, t, _ in R.NAV)
    html = re.sub(r'<nav class="main"[^>]*>.*?</nav>', f'<nav class="main" aria-label="Główne">{nav}</nav>', html, count=1, flags=re.S)
    footer = (f'<footer class="foot"><div class="wrap">{site.chrome_footer}'
              'Tekst nieurzędowy, odtworzony automatycznie z Dziennika Ustaw i API Sejmu (api.sejm.gov.pl).\n'
              f'Wiążący jest tekst ogłoszony w Dzienniku Ustaw. Stan danych: {R.fmt_long(site.today)} · '
              '<a href="/o-projekcie">o projekcie</a></div></footer>')
    html = re.sub(r'<footer class="foot">.*?</footer>', footer, html, count=1, flags=re.S)
    html = re.sub(r'/assets/lewo\.css\?v=[a-f0-9]+', f'/assets/lewo.css?v={site.v_css}', html)
    html = re.sub(
        r'/assets/(lewo|link|stan|ztp|glosowania|prawo)\.js\?v=[a-f0-9]+',
        lambda m: f'/assets/{m.group(1)}.js?v={site.v_js}',
        html,
    )
    html = re.sub(r'/assets/kontakt\.js\?v=[a-f0-9]+', f'/assets/kontakt.js?v={C._v("kontakt.js")}', html)
    html = re.sub(r'/assets/pwa\.js\?v=[a-f0-9]+', f'/assets/pwa.js?v={C._v("pwa.js")}', html)
    html = re.sub(r'/assets/og\.png\?v=[a-f0-9]+', f'/assets/og.png?v={site.v_og}', html)
    if 'src="/assets/link.js' not in html and 'src="/assets/lewo.js' in html:
        ins = f'<script src="/assets/link.js?v={site.v_js}" defer></script>'
        html = re.sub(
            r'(<script src="/assets/lewo\.js\?v=[a-f0-9]+" defer></script>)',
            r"\1\n" + ins,
            html,
            count=1,
        )
    return html


def copy_sejm_pages(prev: pathlib.Path, out: pathlib.Path, site, log=print) -> int:
    """Strony Sejmu (głosowania, komisje, zestawienia) z poprzedniego builda, z nową ramką.

    Pełne wyniki imienne i strony posłów wymagają cache API, którego nie ma poza serwerem blade;
    wejdą przy następnym pełnym buildzie historii.
    """
    rels = []
    for name in ("proces.html", "projekty.html", "zamrazarka.html", "marszalkowie.html", "prezydenci.html", "glosowania.html"):
        if (prev / name).is_file():
            rels.append(name)
    for folder in ("glosowanie", "komisja"):
        root = prev / folder
        if root.is_dir():
            rels += [p.relative_to(prev).as_posix() for p in root.rglob("*.html")]
    n = 0
    for rel in rels:
        src = prev / rel
        text = _refresh_chrome(src.read_text(encoding="utf-8"), site)
        dest = out / rel
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_text(text, encoding="utf-8")
        n += 1
    log(f"  strony Sejmu: {n} skopiowane z poprzedniej strony (ramka, style i skrypty z tego builda)")
    return n


def build_site(repo: pathlib.Path, out: pathlib.Path, cfg: dict, log=print, branch_prs: bool = True,
                 reuse_www: pathlib.Path | None = None) -> dict:
    if out.exists():
        shutil.rmtree(out)
    out.mkdir(parents=True)
    (out / "data" / "akty").mkdir(parents=True)
    (out / "data" / "pr").mkdir(parents=True)
    today = dt.datetime.now(TZ).date().isoformat()
    generated = dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")
    assets = ROOT / "www" / "assets"
    site = R.Site((assets / "lewo.css").read_text(encoding="utf-8"),
                  "".join((assets / f).read_text(encoding="utf-8") for f in ("lewo.js", "link.js", "stan.js", "ztp.js", "prawo.js")), today, generated,
                  str(cfg.get("start") or ""), str(cfg.get("adres") or R.SITE_URL), str(cfg.get("plausible") or ""))

    outlines: dict = {}                                  # systematyka ustaw do drzewa na /prawo
    def write(rel: str, text: str):
        p = out / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        path = "/" + rel.removesuffix(".html")
        path = path.removesuffix("/index") or "/"
        p.write_text(text.replace("__OG_PATH__", "" if path == "/" and rel == "index.html" else path), encoding="utf-8")

    # ---- commity gałęzi prawo (razem z notatkami w jednym wywołaniu git)
    raw = git(repo, "log", "--reverse", "--notes=lewo", "--format=%H%x1f%ad%x1f%B%x1f%N%x1e", "--date=short", "prawo")
    commits = []
    for chunk in raw.split("\x1e"):
        chunk = chunk.strip()
        if not chunk:
            continue
        sha, date, body, note_raw = chunk.split("\x1f", 3)
        t = trailers(body)
        note_raw = note_raw.strip()
        try:
            n = json.loads(note_raw) if note_raw else {}
        except json.JSONDecodeError:
            n = notes(repo, sha)
        commits.append({"sha": sha, "date": t.get("Data-zdarzenia") or date, "subject": body.splitlines()[0], "body": body,
                        "eli": t.get("ELI"), "kind": t.get("Typ", ""), "acts": [a.strip() for a in t.get("Akty", "").split(",") if a.strip()],
                        "note": n})
    del raw
    pos = {c["sha"]: i for i, c in enumerate(commits)}
    commits_by_sha = {c["sha"]: c for c in commits}
    tags = {}
    for line in git(repo, "show-ref", "--tags", "-d").splitlines():
        sha, ref = line.split()
        name = ref.replace("refs/tags/", "").replace("^{}", "")
        tags.setdefault(sha, []).append(name)
    for c in commits:
        c["tags"] = sorted(set(tags.get(c["sha"], [])))
        c["stats"] = {a: {**{k: v.get(k) for k in ("ops", "ok", "fuzzy", "conflict", "skip", "score")},
                          "unparsed": len(v.get("unparsed") or []),
                          "nested": len([n for n in (v.get("nested") or []) if not n.get("applied")])}
                      for a, v in (c["note"].get("acts") or {}).items()}

    # ---- PR: z poprzedniej strony (bez API) albo z ELI i gałęzi druk/*
    pr_index, pr_data, stage_flats = [], {}, {}
    reuse_www = pathlib.Path(reuse_www) if reuse_www else None
    if reuse_www:
        pr_index, pr_data, stage_flats = load_from_www(reuse_www, repo, commits, log=log)
    if not reuse_www:
        for c in commits:
            if c["kind"] != "nowelizacja" or not c["eli"]:
                continue
            try:
                prints = eli.act(c["eli"]).get("prints") or []
            except Exception:  # noqa: BLE001
                prints = []
            if prints:
                key = f"{prints[0]['term']}-{prints[0]['number']}"
                c["pr"] = key
                if key not in pr_data:
                    pr = merged_pr(c["eli"])
                    if pr:
                        pr_data[key] = pr
                        pr_index.append({"key": key, "title": pr.get("titleFinal") or pr.get("title"), "state": "merged",
                                         "eli": c["eli"], "date": c["date"], "documentDate": pr.get("documentDate")})
        for c in commits:
            if c.get("pr") in pr_data:
                pr_data[c["pr"]].setdefault("merge_commits", []).append({"sha": c["sha"], "date": c["date"], "subject": c["subject"]})

        # ---- PR-y otwarte / zamknięte (gałęzie druk/*)
        eli.TRACKED.update(x["eli"] for x in cfg["akty"])
        projects = list(cfg.get("projekty", []))
        if branch_prs and cfg.get("projekty_auto", True):
            try:
                subjects = [subject(eli.act(x["eli"])["title"]) for x in cfg["akty"]]
                known = {str(x["druk"]) for x in projects}
                extra = [x for x in discover_projects(subjects, today, int(cfg.get("projekty_aktywne_dni", 150))) if x["druk"] not in known]
                projects += extra
                log(f"  projekty: {len(projects)} (w tym {len(extra)} wykrytych automatycznie)")
            except Exception as e:  # noqa: BLE001
                log(f"  ! wykrywanie projektów: {e}")
        for pcfg in projects if branch_prs else []:
            term, num = int(pcfg["kadencja"]), str(pcfg["druk"])
            try:
                view = build_pr_branch(repo, term, num, [x["eli"] for x in cfg["akty"]], log=log)
            except Exception as e:  # noqa: BLE001
                log(f"  ! PR {num}: {e}")
                continue
            if not view:
                continue
            stage_diffs = []
            for c in view["commits"]:
                per_act = []
                for t in c["acts"]:
                    path = f"{t['act']}.tex"
                    b, _ = latex.parse(git(repo, "show", f"{view['base']}:{path}"))
                    n, _ = latex.parse(git(repo, "show", f"{c['sha']}:{path}"))
                    lb, ln_ = flatten(b), flatten(n)
                    fb, fn = dict(lb), dict(ln_)
                    changes = [{"k": k, "a": fb.get(k), "b": fn.get(k)}
                               for k in [k for k, _ in ln_] + [k for k in fb if k not in fn] if fb.get(k) != fn.get(k)]
                    per_act.append({"act": t["act"], "changes": changes, "results": t["results"]})
                    stage_flats.setdefault(f"{term}-{num}", {}).setdefault(c["sha"], []).append(
                        (t["act"], fb, [k for k, _ in lb], fn, [k for k, _ in ln_], t["results"]))
                stage_diffs.append({"sha": c["sha"], "date": c["date"], "label": c["label"], "acts": per_act})
            view["stage_diffs"] = stage_diffs
            key = f"{term}-{num}"
            pr_data[key] = view
            pr_index.append({"key": key, "title": view.get("titleFinal") or view.get("title"), "state": view["state"],
                             "date": view["stages"][-1]["date"] if view["stages"] else view["documentDate"],
                             "documentDate": view["documentDate"], "branch": view["branch"]})
            log(f"  PR {key}: {view['state']}, {len(view['commits'])} wersji tekstu")
        pr_index.sort(key=lambda p: p["date"] or "", reverse=True)
    for key, p in pr_data.items():
        (out / "data" / "pr" / f"{key}.json").write_text(json.dumps(p, ensure_ascii=False), encoding="utf-8")

    # ---- akty: wersje, delty, strony tekstu i sekcje zmian
    acts_index, sections, graph_info, tex_sample = [], {}, {}, ""
    hero_eli: Optional[str] = None
    hero_graph = None
    first_graph = None
    fdiffs: dict = {}
    act_shas: dict[str, list[str]] = {}
    need_fdiff = {m["sha"] for p in pr_data.values() if not p.get("branch") for m in p.get("merge_commits") or [] if m.get("sha")}
    prs_for = {p["key"]: {"state": p["state"], "title": p["title"], "branch": p.get("branch"), "data": pr_data[p["key"]]}
               for p in pr_index if p["key"] in pr_data}
    cfg_acts = [x["eli"] for x in cfg["akty"]]
    for act_idx, a in enumerate(cfg_acts, 1):
        path = f"{a}.tex"
        shas = git(repo, "log", "--reverse", "--format=%H", "prawo", "--", path).split()
        if not shas:
            continue
        versions, prev, base, title = [], None, None, ""
        history: dict[str, list[int]] = {}
        cur_flat, cur_i, planned_flats = None, None, {}
        meta_act = {"eli": a, "slug": slug_of(a)}
        pending = []

        def emit(item, title, last=False):
            pv, pb, pbo, pa, pao = item
            j = versions.index(pv)
            am = {**meta_act, "title": title}
            if pb is None:
                fd = (f'<p class="note">Stan wyjściowy – tekst, od którego zaczyna się historia tej ustawy. '
                      f'<a href="/akt/{am["slug"]}">Tekst obowiązujący →</a></p>')
            else:
                fd = R.file_diff(am, pb, pbo, pa, pao, j)
                if pv["sha"] in need_fdiff:
                    fdiffs[(pv["sha"], a)] = fd
            sections.setdefault(pv["sha"], []).append(
                R.commit_section(am, pv, fd, versions[j - 1] if j else None, None if last else versions[j + 1]))
        for i, sha in enumerate(shas):
            src = git(repo, "show", f"{sha}:{path}")
            root, meta = latex.parse(src)
            title = meta.get("title", title)
            flat = flatten(root)
            c = commits_by_sha[sha]
            if prev is None:
                base, d = flat, None
                for k, _ in flat:
                    history[k] = [0]
            else:
                d = delta(prev, flat)
                for k in list(d["set"]) + d["del"]:
                    history.setdefault(k, []).append(i)
            res = (c["note"].get("acts") or {}).get(a, {})
            v = {"sha": c["sha"], "date": c["date"], "subject": c["subject"], "kind": c["kind"],
                 "eli": c["eli"], "pr": c.get("pr"), "tags": c["tags"], "delta": d,
                 "results": res.get("results"), "score": res.get("score"),
                 "mismatch": res.get("mismatch_units"), "units": res.get("units"),
                 "warning": res.get("warning"), "unparsed": res.get("unparsed"), "nested": res.get("nested"),
                 "patched_by": res.get("patched_by")}
            versions.append(v)
            pending.append((v, dict(prev) if prev else None, [k for k, _ in prev] if prev else [], dict(flat), [k for k, _ in flat]))
            if c["date"] <= today:
                cur_flat, cur_i = flat, i
            else:
                planned_flats[i] = flat
            if a == cfg_acts[0] and c["date"] <= today:
                tex_sample = src
            prev = flat
            # sekcje zmian renderujemy partiami, bo potrzebują następnej wersji (link „→”)
            while len(pending) > 1:
                emit(pending.pop(0), title)
        for item in pending:
            emit(item, title, last=True)
        act_shas[a] = [v["sha"] for v in versions]
        s = slug_of(a)
        data = {"eli": a, "title": title, "base": base, "versions": versions, "history": history}
        (out / "data" / "akty" / f"{s}.json").write_text(json.dumps(data, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
        current = [v for v in versions if v["date"] <= today]
        checkpoints = [{"date": v["date"], "eli": v["eli"], "score": v["score"], "mismatch": v["mismatch"], "units": v["units"]}
                       for v in versions if v["kind"] == "tekst-jednolity" and v["score"] is not None]
        act = {"eli": a, "slug": s, "title": title, "versions": len(versions), "first": versions[0]["date"],
               "last": current[-1]["date"] if current else None, "future": len(versions) - len(current),
               "checkpoints": checkpoints, "units": len(prev or [])}
        acts_index.append(act)
        if cur_flat is not None:
            outlines[a] = R.act_outline(cur_flat)
        # strony tekstu: obowiązujący i zaplanowane
        planned = [versions[i] for i in sorted(planned_flats)]
        # projekty, z których pochodzą kolejne brzmienia przepisów (blame przepisu na stronie tekstu)
        pr_meta = {}
        for v in versions:
            k = v.get("pr")
            if not k or k in pr_meta:
                continue
            pp = pr_data.get(k) or {}
            pr_meta[k] = {"n": k.split("-")[-1], "i": pp.get("initiator") or "", "st": pp.get("state") or "",
                          "t": pp.get("titleFinal") or pp.get("title") or ""}
            # głosowanie merytoryczne (całość, odrzucenie projektu, ponowne uchwalenie po wecie): ostatnie z nich
            key_votes = [v for v in (pp.get("votings") or []) if R.is_key_vote(v) and v.get("yes") is not None]
            if key_votes:
                v = sorted(key_votes, key=lambda x: str(x.get("date") or ""))[-1]
                num = v.get("votingNumber")
                pr_meta[k]["g"] = {"d": str(v.get("date") or "")[:10], "o": (v.get("topic") or "").strip()[:120],
                                   "y": v.get("yes"), "n": v.get("no"), "a": v.get("abstain"),
                                   "r": R.voting_result(v),
                                   "h": R.voting_href(v["term"], v["sitting"], num) if num and v.get("sitting") else ""}
        if cur_flat is not None:
            write(f"akt/{s}/index.html", R.page_act_text(site, act, cur_flat, history, versions, versions[cur_i], planned,
                                                        pr_meta=pr_meta))
        for i, fl in planned_flats.items():
            pv = {**versions[i], "changed": list((versions[i]["delta"] or {}).get("set", {}))}
            write(f"akt/{s}/{versions[i]['sha'][:12]}.html",
                  R.page_act_text(site, act, fl, history, versions, pv, planned, is_planned=True, pr_meta=pr_meta))
        write(f"akt/{s}/stan.html", R.page_act_asof(site, act))
        # graf gałęzi: do pamięci trafia tylko lista info i jeden graf dla strony głównej
        g, info = act_graph(a, versions, pos, commits, prs_for, today)
        graph_info[a] = info
        if first_graph is None:
            first_graph = (a, g)
        if hero_eli is None and any(x["state"] != "merged" for x in info):
            hero_eli, hero_graph = a, g
        write(f"akt/{s}/historia.html", R.page_act_graph(site, act, g, info))
        log(f"  strona: {a} – {len(versions)} wersji, {len(g['lanes'])} torów, {g['ncols']} kolumn")
        if act_idx % 10 == 0:
            _trim_memory()
    if hero_eli is None and first_graph is not None:
        hero_eli, hero_graph = first_graph
    del first_graph, prs_for
    log(f"  pamięć po aktach: szczyt {_rss_mb()} MB")

    acts_map = {x["eli"]: x for x in acts_index}
    # ---- strony zmian
    for c in commits:
        secs = sections.get(c["sha"], [])
        if not secs:
            secs = [R.note_section(acts_map[a], res) for a, res in (c["note"].get("acts") or {}).items() if a in acts_map]
        write(f"zmiana/{c['sha'][:12]}.html", R.page_commit(site, c, secs, pr_data.get(c.get("pr"))))
    # sekcje zmian i pełne notatki nie są już dalej potrzebne – zwolnij przed głosowaniami Sejmu
    sections.clear()
    for c in commits:
        c["note"] = {}
    _trim_memory()
    log(f"  pamięć po zmianach: szczyt {_rss_mb()} MB")
    # ---- dane Sejmu do stron procesów: komisje, głosowania imienne (strumieniowo)
    from . import site_sejm
    from . import sejm as sejm_mod
    from . import render_sejm as RS_mod
    if reuse_www:
        sctx = {"cnames": {}, "coms": {}, "votes": {}}
    else:
        sctx = site_sejm.prepare(pr_data, log=log, site=site, write=write)
    # ---- strony procesów
    for key, p in pr_data.items():
        links = []
        for a, info in graph_info.items():
            hit = next((x for x in info if x["key"] == key), None)
            if hit:
                links.append((R.short_name(acts_map[a]["title"]), f"/akt/{slug_of(a)}/historia#g-{hit['first']}"))
        stage_views, merge_views = [], []
        if p.get("branch"):
            bpos = pos.get(p.get("base"))
            for st in p.get("stage_diffs") or []:
                diffs = []
                for a, fb, bo, fn, no, results in stage_flats.get(key, {}).get(st["sha"], []):
                    vers_shas = act_shas.get(a) or []
                    bi = max([i for i, sh in enumerate(vers_shas) if bpos is not None and pos[sh] <= bpos], default=0)
                    diffs.append(R.file_diff(acts_map[a], fb, bo, fn, no, bi) + R.ops_details(results, "jak program odczytał przepisy projektu"))
                stage_views.append((st, diffs))
        else:
            for m in p.get("merge_commits") or []:
                mc = commits_by_sha.get(m["sha"])
                if not mc:
                    continue
                diffs = [fdiffs[(m["sha"], a)] for a in cfg_acts if (m["sha"], a) in fdiffs]
                merge_views.append((mc, diffs))
        write(f"pr/{key}.html", R.page_pr(site, p, key, acts_map, links, stage_views, merge_views, R.entry_info(p, today),
                                          cnames=sctx["cnames"].get(int(p.get("term") or 0), {})))
    fdiffs.clear()
    stage_flats.clear()
    act_shas.clear()
    _trim_memory()
    if reuse_www:
        copy_sejm_pages(reuse_www, out, site, log=log)
    else:
        try:
            site_sejm.write_pages(site, write, pr_data, sctx, today, log=log)
        except Exception as e:  # noqa: BLE001
            import traceback
            log(f"  ! strony Sejmu: {e}\n{traceback.format_exc()}")
    write("pr.html", R.page_prs(site, pr_index))
    write("historia.html", R.page_history(site, commits, acts_map))
    write("jakosc/index.html", R.page_quality(site, acts_index, commits))   # obok katalogu jakosc/
    rule_usage = None
    try:
        from .rules import usage
        rule_usage = usage(repo)
        write("jakosc/reguly.html", R.page_rules(site, rule_usage))
    except Exception as e:  # noqa: BLE001
        log(f"  ! reguły parsera: {e}")
    # ---- zasady techniki prawodawczej zwykłym językiem
    from . import feeds as F
    from .render_ztp import page_ztp
    write("ztp.html", page_ztp(site, rule_usage, [{**a, "short": F.short_title(a["title"])} for a in acts_index]))
    write("404.html", R.page_404(site))
    # ---- posiedzenia Sejmu i stan projektów w toku (działa też bez API: lista posiedzeń z poprzedniego builda)
    pr_acts: dict[str, list] = {}
    for a, info in graph_info.items():
        for x in info:
            pr_acts.setdefault(x["key"], []).append(a)
    terms = sorted({int(p.get("term") or 0) for p in pr_data.values() if p.get("term")})
    # lekki build odświeża dane Sejmu z API (LEWO_SEJM_REFRESH=0 wyłącza – np. przy pracy bez sieci)
    live_sejm = os.environ.get("LEWO_SEJM_REFRESH", "1") != "0"
    sittings = []
    for t in terms:                                        # jedno zapytanie na kadencję, także w lekkim buildzie
        sittings += sejm_mod.sittings(t, log=log, fresh=live_sejm and t == eli.TERM)
    if not sittings and reuse_www:
        prev = reuse_www / "data" / "posiedzenia.json"      # brak sieci: lista z poprzedniego builda
        if prev.is_file():
            sittings = json.loads(prev.read_text(encoding="utf-8")).get("sittings") or []
    # ---- wszystkie projekty ustaw kadencji (nie tylko śledzone): pełny build liczy z API, lekki czyta plik
    ov = None
    if not reuse_www:
        try:
            ov = site_sejm.overview(eli.TERM, today, set(pr_data), log=log)
        except Exception as e:  # noqa: BLE001
            log(f"  ! przegląd projektów Sejmu: {e}")
    if ov is None and reuse_www:
        prev = reuse_www / site_sejm.OVERVIEW_REL
        if not prev.is_file() and live_sejm:
            try:                                           # pierwszy lekki build po wdrożeniu: liczymy przegląd z API
                ov = site_sejm.overview(eli.TERM, today, set(pr_data), log=log)
            except Exception as e:  # noqa: BLE001
                log(f"  ! przegląd projektów Sejmu z API: {e}")
        if ov is None and prev.is_file():
            ov = json.loads(prev.read_text(encoding="utf-8"))
            log(f"  przegląd projektów Sejmu z poprzedniego builda: {len(ov.get('bills') or [])} projektów (stan {ov.get('today')})")
            if live_sejm:
                try:                                       # dociągamy z API tylko procesy zmienione od tamtego builda
                    ov = site_sejm.refresh(ov, int(ov.get("term") or eli.TERM), today, set(pr_data), log=log)
                except Exception as e:  # noqa: BLE001
                    log(f"  ! odświeżenie przeglądu Sejmu: {e} – zostaje stan z poprzedniego builda")
    if ov:
        ov["acts"] = len(acts_index)                       # ile ustaw ma w Lewie pełny tekst – do opisu pokrycia
        f = out / site_sejm.OVERVIEW_REL
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(json.dumps({**ov, "generated": generated}, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
        write("projekty.html", RS_mod.page_bills(site, ov, today))
    now = site_sejm.now_in_sejm(pr_data, pr_index, pr_acts, acts_map, commits, today, log=log)
    events = site_sejm.sitting_events(pr_data)
    last_sitting = None                                    # ostatnie zakończone posiedzenie, na którym coś się działo
    for s in sorted([x for x in sittings if x["to"] <= today], key=lambda x: (x["from"], x["number"]), reverse=True):
        ev = events.get((s["term"], s["number"])) or []
        if ev:
            last_sitting = (s, ev)
            break
    sit_terms = sorted({s["term"] for s in sittings})
    if sittings:
        for t in sit_terms:                                   # osobna strona na kadencję: bieżąca jest też pod /posiedzenia
            html = RS_mod.page_sittings(site, sittings, events, today, t, sit_terms, ov=ov)
            write(f"posiedzenia/{t}.html", html)
            if t == sit_terms[-1]:
                write("posiedzenia/index.html", html)       # bieżąca kadencja pod /posiedzenia
        (out / "data" / "posiedzenia.json").write_text(
            json.dumps({"generated": generated, "sittings": sittings}, ensure_ascii=False), encoding="utf-8")
        log(f"  posiedzenia Sejmu: {len(sittings)} w {len(sit_terms)} kadencjach")

    # ---- strona główna: graf ustawy z najnowszym niescalonym procesem
    hero_act = acts_map[hero_eli]
    ex_commit = next((c for c in reversed(commits) if c["kind"] == "nowelizacja" and hero_eli in c["acts"] and c["date"] <= today), None)
    scores = [a["checkpoints"][-1]["score"] for a in acts_index if a["checkpoints"]]
    lines = tex_sample.splitlines()
    k = next((i for i, l in enumerate(lines) if l.startswith("\\art{27}")), 0)
    tex = "\n".join(l if len(l) <= 92 else l[:91] + "…" for l in lines[k:k + 4])
    ex = {"start": str(cfg.get("start")), "commit": ex_commit, "asof": f"{today[:4]}-01-01", "qmin": min(scores, default=None), "qmax": max(scores, default=None)}
    lg = law_graph(commits, acts_map, pr_index, pr_data, today)
    log(f"  graf prawa na stronę główną: {len(lg['rows'])} wierszy, {len(lg['lanes'])} torów, {lg['ncols']} kolumn")
    write("index.html", R.page_home(site, acts_index, commits, pr_index, lg, hero_act, ex,
                                    now=now, sittings=[s for s in sittings if s["term"] == sit_terms[-1]] if sittings else [],
                                    last_sitting=last_sitting, ov=ov, outlines=outlines))
    write("o-projekcie.html", R.page_about(site, str(cfg.get("start")), tex))
    # całe prawo (obowiązujące i uchylone) z ustawami z pełną historią: dane z gałęzi `obecne` czyta przeglądarka,
    # strona się nie przebudowuje; dawne /ustawy przekierowuje vercel.json (Cloudflare: _redirects)
    write("prawo.html", R.page_prawo(site, acts_index, outlines, now))
    write("prawo/akt.html", R.page_prawo_akt(site, acts_index))

    index = {
        "generated": generated, "today": today, "start": str(cfg.get("start")), "acts": acts_index,
        "commits": [{"sha": c["sha"], "date": c["date"], "subject": c["subject"], "kind": c["kind"], "eli": c["eli"],
                     "acts": c["acts"], "pr": c.get("pr"), "tags": c["tags"], "stats": c["stats"]} for c in commits],
        "prs": pr_index,
    }
    (out / "data" / "index.json").write_text(json.dumps(index, ensure_ascii=False), encoding="utf-8")
    # kanały Atom (zmiany ustaw według ogłoszenia, etapy projektów, weta)
    from . import feeds
    made = feeds.write_all(lambda rel, text: (out / rel).parent.mkdir(parents=True, exist_ok=True) or (out / rel).write_text(text, encoding="utf-8"),
                           commits, pr_data, acts_index, site.base, today)
    log(f"  kanały RSS: {len(made)}")
    write("llms.txt", llms_txt(site.base, acts_index))
    shutil.copytree(assets, out / "assets", dirs_exist_ok=True)
    shutil.copy(ROOT / "www" / "vercel.json", out / "vercel.json")
    # Cloudflare Pages nie czyta vercel.json: te same nagłówki i przekierowania jako _headers i _redirects
    headers, redirects = cloudflare_config(json.loads((ROOT / "www" / "vercel.json").read_text(encoding="utf-8")))
    (out / "_headers").write_text(headers, encoding="utf-8")
    (out / "_redirects").write_text(redirects, encoding="utf-8")
    # aplikacja (PWA) i funkcja formularza uwag
    for f in ("sw.js", "manifest.webmanifest"):
        shutil.copy(ROOT / "www" / f, out / f)
    shutil.copytree(ROOT / "www" / "api", out / "api", dirs_exist_ok=True)
    return index


def _cf_path(source: str) -> str:
    """Wzorzec ścieżki z vercel.json w składni Cloudflare Pages: `(.*)` → `*`, `:nazwa(wzorzec)` → `:nazwa`."""
    p = source.replace("(.*)", "*")
    p = re.sub(r":(\w+)\((?:[^()\\]|\\.)*\)", r":\1", p)
    if "(" in p:
        raise ValueError(f"wzorca {source!r} nie da się zapisać w _headers/_redirects")
    return p


def cloudflare_config(vercel: dict) -> tuple[str, str]:
    """Treść `_headers` i `_redirects` dla Cloudflare Pages z `headers`, `redirects` i `rewrites` vercel.json.

    Cloudflare nie zna wyrażeń regularnych w ścieżkach, więc `:rok(\\d{4})` staje się zwykłym `:rok`;
    strona docelowa (np. /prawo/akt) i tak sama sprawdza, czy adres wskazuje istniejący akt.
    """
    h = []
    for rule in vercel.get("headers", []):
        h.append(_cf_path(rule["source"]))
        h += [f"  {x['key']}: {x['value']}" for x in rule["headers"]]
    r = [f"{_cf_path(x['source'])} {x['destination']} {301 if x.get('permanent', True) else 302}"
         for x in vercel.get("redirects", [])]
    r += [f"{_cf_path(x['source'])} {x['destination']} 200" for x in vercel.get("rewrites", [])]
    return "\n".join(h) + "\n", "\n".join(r) + "\n"


def slug_of(eli_: str) -> str:
    return eli_.replace("/", "-")


def main(argv=None):
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", default="build/prawo")
    ap.add_argument("--out", default="build/www")
    ap.add_argument("--config", default=str(ROOT / "config" / "akty.yaml"))
    ap.add_argument("--no-branch-prs", action="store_true")
    ap.add_argument("--reuse-www", help="poprzednia gałąź www: weź projekty i strony Sejmu, nie odpytuj API")
    a = ap.parse_args(argv)
    cfg = yaml.safe_load(open(a.config, encoding="utf-8"))
    build_site(pathlib.Path(a.repo), pathlib.Path(a.out), cfg, branch_prs=not a.no_branch_prs,
               reuse_www=pathlib.Path(a.reuse_www) if a.reuse_www else None)


if __name__ == "__main__":
    main()


def llms_txt(base: str, acts: list) -> str:
    """Opis danych dla agentów i narzędzi AI (format llms.txt): pliki JSON, kanały i adresy przepisów."""
    rows = "\n".join(f"- [{a['title']}]({base}/akt/{a['slug']}): dane {base}/data/akty/{a['slug']}.json" for a in acts)
    return f"""# Lewo – git dla polskiego prawa

> Teksty polskich ustaw z historią każdej zmiany, odtworzone z Dziennika Ustaw, oraz przebieg prac nad projektami w Sejmie.
> Tekst nieurzędowy: wiążący jest tekst ogłoszony w Dzienniku Ustaw.

Dane są statycznymi plikami JSON. Zmieniają się tylko po buildzie (codziennie).

## Dane

- [{base}/data/index.json]({base}/data/index.json): lista ustaw (`acts`), wszystkie zmiany (`commits`: sha, data wejścia w życie, akt zmieniający ELI, zmieniane ustawy) i projekty (`prs`).
- `{base}/data/akty/<ELI>.json`: historia ustawy. `base` to lista par [klucz, przepis] w wersji 0. `versions[i].delta` ma `del` (usunięte klucze), `ins` (pary [klucz poprzedzający albo null, lista nowych kluczy] – położenie nowych przepisów) i `set` (klucz → nowe brzmienie). Tekst w wersji i = `base` z kolejno nałożonymi deltami 1..i, w każdej najpierw `del`, potem `ins`, potem `set`. `versions[i].date` to dzień wejścia w życie wersji i.
- `{base}/data/pr/<kadencja>-<druk>.json`: projekt ustawy: etapy (`stages`), głosowania (`votings`), komisje, wnioskodawca, commity scalenia.

Przepis: `{{"t": typ, "n": numer, "x": tekst, "c": część wspólna, "r": uchylony, "h": nagłówki}}`. Klucz przepisu: `art-21/ust-1/pkt-148`.

Pobierając pliki programem, ustaw własny nagłówek `User-Agent`: domyślny `Python-urllib` odbija się od ochrony przed botami (HTTP 403). Z przeglądarki działa bez tego (CORS).

## Adresy stron

- Tekst obowiązujący: `{base}/akt/<ELI>`; przepis: `{base}/akt/<ELI>#art-21-ust-1-pkt-148` (klucz z `-` zamiast `/`).
- Tekst na dzień: `{base}/akt/<ELI>/stan?d=RRRR-MM-DD#art-21-ust-1`.
- Zmiana (porównanie przed i po): `{base}/zmiana/<sha 12 znaków>`.
- Projekt: `{base}/pr/<kadencja>-<druk>`; głosowanie: `{base}/glosowanie/<kadencja>/<posiedzenie>/<nr>`; poseł: `{base}/posel/<kadencja>/<id>`.
- Kanały Atom: `{base}/feed.xml`, `{base}/pr/feed.xml`, `{base}/akt/<ELI>/feed.xml`.

## Ustawy

{rows}

## Serwer MCP

- `python -m lewo mcp` (transport stdio) daje narzędzia: `ustawy`, `tekst` (brzmienie na dzień, całość albo jeden przepis), `zmiany`, `roznice` (co zmieniło się między dwoma dniami), `projekt` (etapy i głosowania w Sejmie), `szukaj`. Tylko do odczytu, bez klucza; dane te same co w plikach JSON.
- Instalacja i przykład wywołania: [github.com/yasiupl/lewo/blob/main/docs/mcp.md](https://github.com/yasiupl/lewo/blob/main/docs/mcp.md).

## Całe prawo (obowiązujące i uchylone)

- Wszystkie akty obowiązujące według ELI (Dziennik Ustaw i Monitor Polski, ok. 20 tys.) w gałęzi `obecne`: [github.com/yasiupl/lewo/tree/obecne](https://github.com/yasiupl/lewo/tree/obecne). Jeden plik `<DU|MP>/<rok>/<pozycja>.tex` na akt, jedna jednostka redakcyjna na linię, w komentarzach `%` typ, status, wariant tekstu i źródło (adres, sha256, sposób ekstrakcji). Odświeżane codziennie; commit = stan na dzień.
- Spis: `https://raw.githubusercontent.com/yasiupl/lewo/obecne/indeks.json` (`pola` i `akty`: ELI, tytuł, rodzaj, status, wariant tekstu, data zmiany w ELI, dzień dodania do zbioru). Powiązania: `https://raw.githubusercontent.com/yasiupl/lewo/obecne/powiazania.json` (`podstawa`: akt wykonawczy -> [ELI ustawy, artykuł] z ELI; `dotyczy`: wyrok TK -> [ELI aktu, przepisy z sentencji]; `wzorce`: wyrok TK -> artykuły Konstytucji; `zmienia`: akt -> akty zmienione). Tekst aktu: `https://raw.githubusercontent.com/yasiupl/lewo/obecne/DU/2024/1.tex`.
- Akty uchylone i wygasłe (same metryczki z ELI, bez tekstu): `https://raw.githubusercontent.com/yasiupl/lewo/obecne/uchylone.json` (`pola`: ELI, tytuł, rodzaj, status, data ogłoszenia).
- Strony: `{base}/prawo` (drzewo i spis, filtr obowiązujące / uchylone / wszystkie) i `{base}/prawo/<ELI>`, np. `{base}/prawo/DU/2024/1`.

## Cała historia jako jeden plik

- Wydania `zrzut/<data>` w [github.com/yasiupl/lewo/releases](https://github.com/yasiupl/lewo/releases): `lewo-prawo-<data>.bundle` (`git clone <plik>` odtwarza historię z projektami `druk/*`, tagami i notatkami), `lewo-prawo-<data>.tar.gz` (same pliki `.tex`) i `lewo-prawo-<data>.json` (wersja parsera, commit gałęzi `prawo`, zgodność z tekstami jednolitymi, sumy kontrolne).
- Gałąź `prawo` jest przebudowywana przy każdej poprawce parsera, więc do integracji i cytowania lepiej wskazać zrzut z datą niż bieżący commit.

## Kod

- [github.com/yasiupl/lewo](https://github.com/yasiupl/lewo): kod (gałąź `main`) i historia tekstów jako repozytorium Gita (gałąź `prawo`).
- Licencja: kod Apache-2.0, dane (teksty, wersje, metadane, pliki JSON) CC0 1.0.
"""

