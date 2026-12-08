"""python -m lewo {build,site,all,reguly} --config config/akty.yaml"""
import argparse
import datetime as dt
import os
import pathlib
import sys

import yaml

from .build import TZ, build
from .site import build_site


def _load_json(src: str) -> dict:
    """Poprzedni przegląd Sejmu: ścieżka albo adres (gałąź www jest publiczna)."""
    if src and src.startswith(("http://", "https://")):
        import json
        import urllib.request
        with urllib.request.urlopen(src, timeout=60) as r:
            return json.loads(r.read().decode("utf-8"))
    import json
    return json.loads(pathlib.Path(src).read_text(encoding="utf-8"))


def main(argv=None):
    ap = argparse.ArgumentParser(prog="lewo", description="Lewo – git dla prawa")
    ap.add_argument("cmd", choices=["build", "site", "all", "reguly", "odwolania", "pokrycie", "sejm-dane", "sejm-zmiany", "zrzut", "mcp"])
    ap.add_argument("--config", default="config/akty.yaml")
    ap.add_argument("--repo", default="build/prawo")
    ap.add_argument("--www", default="build/www")
    ap.add_argument("--report", default="build/report.json")
    ap.add_argument("--dane", default="https://lewo.yasiu.pl", help="serwer MCP: adres strony albo katalog builda")
    ap.add_argument("--zrzut", default="build/zrzut", help="katalog na zrzut historii prawa (git bundle, archiwum, metadane)")
    ap.add_argument("--reuse-www", help="poprzednia gałąź www: weź projekty i strony Sejmu, nie odpytuj API")
    ap.add_argument("--reuse-prawo", help="build przyrostowy: repo z gotową gałęzią prawo; akty już w niej "
                                          "zbudowane wracają z gotowych commitów, bez pobierania i parsowania")
    ap.add_argument("--dodaj", nargs="*", help="z --reuse-prawo: akty (ELI) liczone od nowa, choć są w tamtej "
                                               "historii; nowe akty z konfiguracji i tak są liczone")
    ap.add_argument("--acts", nargs="*", help="nadpisuje listę aktów z konfiguracji")
    ap.add_argument("--prev", help="sejm-zmiany: plik albo adres poprzedniego data/sejm-projekty.json")
    ap.add_argument("--start", help="nadpisuje datę startu z konfiguracji (RRRR-MM-DD)")
    a = ap.parse_args(argv)
    cfg = yaml.safe_load(open(a.config, encoding="utf-8"))
    if a.acts:
        cfg["akty"] = [{"eli": x} for x in a.acts]
    acts = [x["eli"] for x in cfg["akty"]]
    until = str(cfg.get("until") or dt.datetime.now(TZ).date().isoformat())
    if a.cmd in ("build", "all"):
        build(acts, str(a.start or cfg["start"]), until, pathlib.Path(a.repo), pathlib.Path(a.report),
              reuse=pathlib.Path(a.reuse_prawo) if a.reuse_prawo else None, add=a.dodaj)
    if a.cmd == "reguly":
        from .rules import markdown, usage
        print(markdown(usage(pathlib.Path(a.repo))))
        return 0
    if a.cmd == "mcp":
        from .mcp import serve
        return serve(a.dane)
    if a.cmd == "zrzut":
        from .dump import dump
        dump(pathlib.Path(a.repo), pathlib.Path(a.zrzut), str(cfg.get("adres") or "https://lewo.yasiu.pl"))
        return 0
    if a.cmd == "sejm-zmiany":
        # czy od poprzedniego builda coś w Sejmie drgnęło; wynik w postaci dla GITHUB_OUTPUT
        from .site_sejm import changed_since
        from . import eli as _eli
        today = dt.datetime.now(TZ).date().isoformat()
        try:
            prev = _load_json(a.prev)
            go, why = changed_since(prev, int(prev.get("term") or _eli.TERM))
            if not go and str(prev.get("today") or "") != today:
                go, why = True, f"nowy dzień ({prev.get('today')} → {today})"
        except Exception as e:  # noqa: BLE001
            go, why = True, f"nie udało się porównać z poprzednim przeglądem ({e})"
        print(f"go={'true' if go else 'false'}")
        print(f"powod={why}")
        print(("budujemy stronę: " if go else "nic nowego: ") + why, file=sys.stderr)
        return 0
    if a.cmd == "sejm-dane":
        from .site_sejm import snapshot_closed_terms
        snapshot_closed_terms()
        return 0
    if a.cmd == "pokrycie":
        # ile z tego, nad czym pracuje Sejm, ma w Lewie pełny tekst – i co dołożyć, żeby było więcej
        from . import sejm as _sejm
        from .pokrycie import coverage
        term = int(os.environ.get("LEWO_TERM", "10"))
        bills = [{"n": str(b.get("number") or ""), "title": b.get("title") or ""}
                 for b in _sejm.process_list(term) if b.get("documentType") == "projekt ustawy"]
        rows = coverage(bills, set(acts), str(a.start or cfg["start"]), until, only_live=False,
                        log=lambda m: print(m, file=sys.stderr))
        have = sum(r["bills"] for r in rows if r["covered"])
        allp = sum(r["bills"] for r in rows)
        print(f"# pokrycie {term}. kadencji: {have}/{allp} par ustawa×projekt "
              f"({100 * have / max(allp, 1):.0f}%), ustaw w Lewie "
              f"{len({r['eli'] for r in rows if r['covered']})} z {len({r['eli'] for r in rows if r['eli']})}")
        print("# projekty  nowelizacje  ELI            ustawa")
        for r in rows:
            mark = "+" if r["covered"] else " "
            print(f'{mark} {r["bills"]:8d}  {r["amending"]:11d}  {r["eli"] or "—":13s}  {r["name"][:70]}')
        return 0
    if a.cmd == "odwolania":
        from .refs import co_amended
        for eli, title, n, amending in co_amended(acts, str(a.start or cfg["start"]), until):
            print(f"{n:4d}  {eli:14s} {title[:100]}")
        return 0
    if a.cmd in ("site", "all"):
        build_site(pathlib.Path(a.repo), pathlib.Path(a.www), cfg,
                   reuse_www=pathlib.Path(a.reuse_www) if a.reuse_www else None)


if __name__ == "__main__":
    sys.exit(main())
