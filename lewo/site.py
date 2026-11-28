"""Generator strony (statyczny) z repo `prawo`: www/index.html + www/data/*.json.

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
import pathlib
import re
import shutil
import subprocess
from typing import Optional

import yaml

from . import eli, latex
from .build import TZ
from .model import Unit
from .pr import build_pr_branch, merged_pr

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


def build_site(repo: pathlib.Path, out: pathlib.Path, cfg: dict, log=print, branch_prs: bool = True) -> dict:
    out.mkdir(parents=True, exist_ok=True)
    (out / "data" / "akty").mkdir(parents=True, exist_ok=True)
    (out / "data" / "pr").mkdir(parents=True, exist_ok=True)
    today = dt.datetime.now(TZ).date().isoformat()

    # ---- commity gałęzi prawo
    raw = git(repo, "log", "--reverse", "--format=%H%x1f%ad%x1f%B%x1e", "--date=short", "prawo")
    commits = []
    for chunk in raw.split("\x1e"):
        chunk = chunk.strip()
        if not chunk:
            continue
        sha, date, body = chunk.split("\x1f", 2)
        t = trailers(body)
        n = notes(repo, sha)
        commits.append({"sha": sha, "date": date, "subject": body.splitlines()[0], "body": body,
                        "eli": t.get("ELI"), "kind": t.get("Typ", ""), "acts": [a.strip() for a in t.get("Akty", "").split(",") if a.strip()],
                        "note": n})
    tags = {}
    for line in git(repo, "show-ref", "--tags", "-d").splitlines():
        sha, ref = line.split()
        name = ref.replace("refs/tags/", "").replace("^{}", "")
        tags.setdefault(sha, []).append(name)
    for c in commits:
        c["tags"] = sorted(set(tags.get(c["sha"], [])))

    # ---- PR scalone (proces z ELI 'prints')
    pr_index = []
    seen_pr = set()
    for c in commits:
        if c["kind"] != "nowelizacja" or not c["eli"]:
            continue
        pr = None
        try:
            prints = eli.act(c["eli"]).get("prints") or []
        except Exception:  # noqa: BLE001
            prints = []
        if prints:
            key = f"{prints[0]['term']}-{prints[0]['number']}"
            c["pr"] = key
            if key not in seen_pr:
                seen_pr.add(key)
                pr = merged_pr(c["eli"])
                if pr:
                    pr["merge_commits"] = []
                    (out / "data" / "pr" / f"{key}.json").write_text(json.dumps(pr, ensure_ascii=False), encoding="utf-8")
                    pr_index.append({"key": key, "title": pr.get("titleFinal") or pr.get("title"), "state": "merged",
                                     "eli": c["eli"], "date": c["date"], "documentDate": pr.get("documentDate")})
    merge_map: dict[str, list] = {}
    for c in commits:
        if c.get("pr"):
            merge_map.setdefault(c["pr"], []).append({"sha": c["sha"], "date": c["date"], "subject": c["subject"]})
    for key, mcs in merge_map.items():
        p = out / "data" / "pr" / f"{key}.json"
        if p.exists():
            d = json.loads(p.read_text(encoding="utf-8"))
            d["merge_commits"] = mcs
            p.write_text(json.dumps(d, ensure_ascii=False), encoding="utf-8")

    # ---- akty: wersje i delty
    acts_index = []
    for a in [x["eli"] for x in cfg["akty"]]:
        path = f"{a}.tex"
        shas = git(repo, "log", "--reverse", "--format=%H", "prawo", "--", path).split()
        if not shas:
            continue
        versions = []
        prev = None
        history: dict[str, list[int]] = {}
        base = None
        title = ""
        for i, sha in enumerate(shas):
            root, meta = latex.parse(git(repo, "show", f"{sha}:{path}"))
            title = meta.get("title", title)
            flat = flatten(root)
            c = next(x for x in commits if x["sha"] == sha)
            if prev is None:
                base = flat
                d = None
                for k, _ in flat:
                    history[k] = [0]
            else:
                d = delta(prev, flat)
                for k in list(d["set"]) + d["del"]:
                    history.setdefault(k, []).append(i)
            res = (c["note"].get("acts") or {}).get(a, {})
            versions.append({"sha": c["sha"], "date": c["date"], "subject": c["subject"], "kind": c["kind"],
                             "eli": c["eli"], "pr": c.get("pr"), "tags": c["tags"], "delta": d,
                             "results": res.get("results"), "score": res.get("score"),
                             "mismatch": res.get("mismatch_units"), "units": res.get("units"),
                             "warning": res.get("warning"), "unparsed": res.get("unparsed"),
                             "nested": res.get("nested")})
            prev = flat
        slug = a.replace("/", "-")
        data = {"eli": a, "title": title, "base": base, "versions": versions, "history": history}
        (out / "data" / "akty" / f"{slug}.json").write_text(json.dumps(data, ensure_ascii=False, separators=(",", ":")),
                                                         encoding="utf-8")
        current = [v for v in versions if v["date"] <= today]
        checkpoints = [{"date": v["date"], "eli": v["eli"], "score": v["score"], "mismatch": v["mismatch"], "units": v["units"]}
                       for v in versions if v["kind"] == "tekst-jednolity" and v["score"] is not None]
        acts_index.append({"eli": a, "slug": slug, "title": title, "versions": len(versions),
                           "last": current[-1]["date"] if current else None,
                           "future": len(versions) - len(current), "checkpoints": checkpoints,
                           "units": len(prev or [])})
        log(f"  strona: {a} – {len(versions)} wersji")

    # ---- PR-y otwarte / zamknięte (gałęzie druk/*)
    for pcfg in cfg.get("projekty", []) if branch_prs else []:
        term, num = int(pcfg["kadencja"]), str(pcfg["druk"])
        try:
            view = build_pr_branch(repo, term, num, [x["eli"] for x in cfg["akty"]], log=log)
        except Exception as e:  # noqa: BLE001
            log(f"  ! PR {num}: {e}")
            continue
        if not view:
            continue
        # diff każdego etapu względem bazy, per akt
        stage_diffs = []
        for c in view["commits"]:
            per_act = []
            for t in c["acts"]:
                path = f"{t['act']}.tex"
                b, _ = latex.parse(git(repo, "show", f"{view['base']}:{path}"))
                n, _ = latex.parse(git(repo, "show", f"{c['sha']}:{path}"))
                fb, fn = dict(flatten(b)), dict(flatten(n))
                changes = []
                for k in [k for k, _ in flatten(n)] + [k for k in fb if k not in fn]:
                    if fb.get(k) != fn.get(k):
                        changes.append({"k": k, "a": fb.get(k), "b": fn.get(k)})
                per_act.append({"act": t["act"], "changes": changes, "results": t["results"]})
            stage_diffs.append({"sha": c["sha"], "date": c["date"], "label": c["label"], "acts": per_act})
        view["stage_diffs"] = stage_diffs
        key = f"{term}-{num}"
        (out / "data" / "pr" / f"{key}.json").write_text(json.dumps(view, ensure_ascii=False), encoding="utf-8")
        pr_index.append({"key": key, "title": view.get("titleFinal") or view.get("title"), "state": view["state"],
                         "date": view["stages"][-1]["date"] if view["stages"] else view["documentDate"],
                         "documentDate": view["documentDate"], "branch": view["branch"]})
        log(f"  PR {key}: {view['state']}, {len(view['commits'])} wersji tekstu")

    index = {
        "generated": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
        "today": today, "start": str(cfg.get("start")), "acts": acts_index,
        "commits": [{"sha": c["sha"], "date": c["date"], "subject": c["subject"], "kind": c["kind"], "eli": c["eli"],
                     "acts": c["acts"], "pr": c.get("pr"), "tags": c["tags"],
                     "stats": {a: {**{k: v.get(k) for k in ("ops", "ok", "fuzzy", "conflict", "skip", "score")},
                                   "unparsed": len(v.get("unparsed") or []), "nested": len(v.get("nested") or [])}
                               for a, v in (c["note"].get("acts") or {}).items()}} for c in commits],
        "prs": sorted(pr_index, key=lambda p: p["date"] or "", reverse=True),
    }
    (out / "data" / "index.json").write_text(json.dumps(index, ensure_ascii=False), encoding="utf-8")
    for f in ("index.html", "vercel.json"):
        shutil.copy(ROOT / "www" / f, out / f)
    return index


def main(argv=None):
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", default="build/prawo")
    ap.add_argument("--out", default="build/www")
    ap.add_argument("--config", default=str(ROOT / "config" / "akty.yaml"))
    ap.add_argument("--no-branch-prs", action="store_true")
    a = ap.parse_args(argv)
    cfg = yaml.safe_load(open(a.config, encoding="utf-8"))
    build_site(pathlib.Path(a.repo), pathlib.Path(a.out), cfg, branch_prs=not a.no_branch_prs)


if __name__ == "__main__":
    main()
