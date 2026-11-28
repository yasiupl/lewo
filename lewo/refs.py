"""Akty zmieniane razem ze śledzonymi ustawami.

Dla każdej ustawy zmieniającej śledzony akt API ELI podaje listę „Akty zmienione”. Akt, który często
występuje na tej liście, jest kandydatem do śledzenia: wtedy ta sama ustawa zmieniająca daje commit
w kilku plikach. Ustawy „o zmianie …” na tej liście to nowelizacje nowelizacji (§ 91 ZTP); nie są
osobnymi aktami do śledzenia.
"""
from __future__ import annotations

import collections

from . import eli


def co_amended(acts: list[str], start: str, until: str) -> list[tuple[str, str, int, list[str]]]:
    """[(eli, tytuł, liczba ustaw zmieniających, przykładowe ustawy zmieniające)] malejąco."""
    tracked = set(acts)
    seen: dict[str, set] = collections.defaultdict(set)
    for a in acts:
        for ref in eli.act(a).get("references", {}).get("Akty zmieniające", []):
            if not (start <= (ref.get("date") or "") <= until):
                continue
            meta = eli.act(ref["id"])
            for t in meta.get("references", {}).get("Akty zmienione", []):
                if t["id"] not in tracked:
                    seen[t["id"]].add(ref["id"])
    out = []
    for e, amending in seen.items():
        title = eli.act(e).get("title", "")
        if "o zmianie" in title.lower():
            continue
        out.append((e, title, len(amending), sorted(amending)[:5]))
    return sorted(out, key=lambda x: -x[2])
