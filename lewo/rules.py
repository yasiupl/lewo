"""Statystyka reguł parsera: ile operacji i ile różnych ustaw zmieniających korzysta z każdej reguły.

Źródło: notatki builda (`git notes --ref=lewo`) w repozytorium `prawo`. Reguła o jednym zastosowaniu
(jedna ustawa zmieniająca) jest kandydatem do uogólnienia albo do usunięcia; reguła bez zastosowań –
do usunięcia lub do sprawdzenia, czy nie zasłania jej inna reguła.
"""
from __future__ import annotations

import collections
import json
import pathlib
import subprocess

from .parser import FORMULAS, RULE_DOCS

FAMILIES = ["adres", "brzmienie", "fragment", "wiele miejsc", "dodanie", "uchylenie"]


def _notes(repo: pathlib.Path, branch: str = "prawo") -> list[dict]:
    """Notatki commitów gałęzi `branch` (bez wersji roboczych projektów z gałęzi druk/*)."""
    out = subprocess.run(["git", "-C", str(repo), "notes", "--ref=lewo", "list"], capture_output=True, text=True)
    on_branch = set(subprocess.run(["git", "-C", str(repo), "rev-list", branch], capture_output=True,
                                   text=True).stdout.split())
    notes = []
    for line in out.stdout.splitlines():
        blob, sha = line.split()
        if on_branch and sha not in on_branch:
            continue
        raw = subprocess.run(["git", "-C", str(repo), "cat-file", "-p", blob], capture_output=True, text=True).stdout
        try:
            notes.append(json.loads(raw))
        except json.JSONDecodeError:
            continue
    return notes


def usage(repo: pathlib.Path, report: dict | None = None) -> dict:
    """{'rules': [{name, family, ztp, pattern, effect, ops, acts, statuses, example}], 'single': [...], 'unused': [...]}"""
    ops = collections.Counter()
    acts: dict[str, set] = collections.defaultdict(set)
    statuses: dict[str, collections.Counter] = collections.defaultdict(collections.Counter)
    kinds: dict[str, collections.Counter] = collections.defaultdict(collections.Counter)
    example: dict[str, dict] = {}
    for n in _notes(repo):
        n_acts = n.get("acts")
        if not isinstance(n_acts, dict):
            continue
        for a, d in n_acts.items():
            for r in d.get("results") or []:
                name = r.get("rule") or "?"
                ops[name] += 1
                acts[name].add(n.get("eli"))
                statuses[name][r.get("status", "?")] += 1
                kinds[name][r.get("kind", "?")] += 1
                if name not in example and r.get("status") == "ok" and r.get("source_text"):
                    example[name] = {"eli": n.get("eli"), "act": a, "ref": r.get("ref"), "text": r["source_text"]}
    names = [n for n, _ in FORMULAS if n != "kontekst"] + ["brzmienie_odroczone"]
    rows = []
    for name in names:
        d = RULE_DOCS.get(name, {})
        rows.append({"name": name, **d, "ops": ops.get(name, 0), "acts": len(acts.get(name, ())),
                     "amending": sorted(a for a in acts.get(name, ()) if a)[:5],
                     "statuses": dict(statuses.get(name, {})), "kinds": dict(kinds.get(name, {})),
                     "example": example.get(name)})
    rows.sort(key=lambda r: (FAMILIES.index(r.get("family", "adres")) if r.get("family") in FAMILIES else 99, -r["ops"]))
    return {"rules": rows,
            "single": [r["name"] for r in rows if r["acts"] == 1],
            "unused": [r["name"] for r in rows if r["acts"] == 0],
            "untagged": ops.get("", 0) + ops.get("?", 0),
            "total_ops": sum(ops.values())}


def markdown(u: dict) -> str:
    lines = ["| Reguła | Rodzina | ZTP | Operacje | Ustawy zmieniające | Konflikty |", "|---|---|---|---:|---:|---:|"]
    for r in u["rules"]:
        lines.append(f"| `{r['name']}` | {r.get('family', '')} | {r.get('ztp', '')} | {r['ops']} | {r['acts']} | "
                     f"{r['statuses'].get('conflict', 0)} |")
    lines += ["", "Jedno zastosowanie: " + (", ".join(f"`{x}`" for x in u["single"]) or "brak"),
              "Brak zastosowań: " + (", ".join(f"`{x}`" for x in u["unused"]) or "brak")]
    return "\n".join(lines)
