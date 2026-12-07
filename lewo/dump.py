"""Zrzut historii prawa do pobrania: jeden plik, z którego odtwarza się całe repozytorium.

`python -m lewo zrzut --repo build/prawo --out build/zrzut`

Powstają cztery pliki (nazwy z datą zrzutu, więc stare zostają dostępne):

* `lewo-prawo-<data>.bundle` – `git bundle` z gałęzią `prawo`, projektami `druk/*`, tagami
  (`tj/*`, `weto/*`, `kadencja/N`) i notatkami `refs/notes/lewo`. `git clone <plik>` odtwarza
  repozytorium bez dostępu do GitHuba.
* `lewo-prawo-<data>.tar.gz` – same pliki `.tex` w stanie bieżącym, dla kogoś, kto chce tekst, a nie historię.
* `lewo-prawo-<data>.json` – metadane: data, wersja parsera, commit gałęzi `prawo`, ustawy
  z liczbą wersji i zgodnością z ostatnim tekstem jednolitym, rozmiary i sumy kontrolne.
* `SHA256SUMS` – sumy kontrolne wszystkich plików zrzutu.

Gałąź `prawo` jest przebudowywana od zera przy każdej poprawce parsera, więc commit, którego
poprawka dotyczy, może zmienić SHA. Zrzut jest punktem odniesienia, który się nie przebuduje.
"""
from __future__ import annotations

import datetime as dt
import hashlib
import json
import pathlib
import shutil
import subprocess

from .build import PARSER_VERSION, TZ


def git(repo: pathlib.Path, *args: str) -> str:
    return subprocess.run(["git", "-C", str(repo), *args], check=True, capture_output=True, text=True).stdout.strip()


def _dates(repo: pathlib.Path, cmd: str, *args: str) -> list[str]:
    """Daty commitów (RRRR-MM-DD); commit sprzed 1970 r. ma prawdziwą datę w trailerze Data-zdarzenia."""
    raw = git(repo, cmd, "--format=%(trailers:key=Data-zdarzenia,valueonly,separator=)%x1f%ad",
              "--date=short", *args)
    out = []
    for line in raw.splitlines():
        real, _, date = line.partition("\x1f")
        out.append(real.strip() or date)
    return out


def _note(repo: pathlib.Path, rev: str) -> dict:
    try:
        return json.loads(git(repo, "notes", "--ref=lewo", "show", rev))
    except (subprocess.CalledProcessError, json.JSONDecodeError):
        return {}


def acts_info(repo: pathlib.Path) -> list[dict]:
    """Ustawy w gałęzi `prawo`: liczba wersji i zgodność z najnowszym tekstem jednolitym."""
    files = [f for f in git(repo, "ls-tree", "-r", "--name-only", "prawo").splitlines() if f.endswith(".tex")]
    # zgodność: z noty najnowszego commitu z tagiem tj/* , osobno dla każdej ustawy
    best: dict[str, tuple[str, float]] = {}
    for tag in git(repo, "tag", "--list", "tj/*").splitlines():
        if not tag:
            continue
        rev = git(repo, "rev-list", "-1", tag)
        date = _dates(repo, "show", "-s", rev)[0]
        for eli, res in (_note(repo, rev).get("acts") or {}).items():
            score = res.get("score")
            if score is None:
                continue
            if eli not in best or best[eli][0] < date:
                best[eli] = (date, float(score))
    out = []
    for f in sorted(files):
        eli = f.removesuffix(".tex")                      # DU/1991/350.tex → DU/1991/350
        log = _dates(repo, "log", "prawo", "--", f)
        tj = best.get(eli)
        out.append({"eli": eli, "plik": f, "wersje": len(log),
                    "pierwsza": log[-1] if log else None, "ostatnia": log[0] if log else None,
                    "zgodnosc": tj[1] if tj else None, "tekst_jednolity": tj[0] if tj else None})
    return out


def sha256(path: pathlib.Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def opis(meta: dict, base: str) -> str:
    """Opis zrzutu (treść wydania na GitHubie)."""
    rows = "\n".join(
        f'| {a["eli"]} | {a["wersje"]} | '
        + (f'{a["zgodnosc"] * 100:.1f}%' if a["zgodnosc"] is not None else "–")
        + f' | {a["ostatnia"] or "–"} |' for a in meta["prawo"]["ustawy"])
    files = "\n".join(f'| `{f["nazwa"]}` | {f["bajty"] / 1e6:.1f} MB | `{f["sha256"][:16]}…` |' for f in meta["pliki"])
    return f"""Stan historii polskiego prawa z {meta["data"]} r., jako jeden plik do pobrania.

Gałąź `prawo` jest generowana od zera przy każdej poprawce parsera, więc SHA części commitów
może się zmienić. Ten zrzut jest punktem odniesienia, który już się nie przebuduje – do cytowania
w pracy, do przypięcia zależności i do integracji, która ma działać także za rok.

* wersja parsera: `{meta["parser"]}`
* commit gałęzi `prawo`: `{meta["prawo"]["sha"]}`
* commitów w historii: {meta["prawo"]["commity"]}
* projektów ustaw (`druk/*`): {meta["projekty"]["galezie"]}
* tagi: {meta["tagi"]["tj"]} tekstów jednolitych, {meta["tagi"]["weto"]} wet, {meta["tagi"]["kadencja"]} kadencji

### Jak użyć

```
git clone {meta["pliki"][0]["nazwa"]} lewo-prawo
cd lewo-prawo
git log --graph --oneline prawo -- DU/1991/350.tex    # historia ustawy o PIT
git notes --ref=lewo show prawo                        # jak parser odczytał ostatnią zmianę
```

Sam tekst, bez historii: `{meta["pliki"][1]["nazwa"]}`.
Opis danych i adresy stron: <{base}/llms.txt>.

### Ustawy w zrzucie

| Ustawa (ELI) | Wersji | Zgodność z t.j. | Ostatnia zmiana |
| --- | --- | --- | --- |
{rows}

### Pliki

| Plik | Rozmiar | SHA-256 |
| --- | --- | --- |
{files}

Dane: CC0 1.0 (teksty aktów normatywnych nie są przedmiotem prawa autorskiego – art. 4 PrAut).
Tekst nieurzędowy, odtworzony automatycznie; wiążący jest tekst ogłoszony w Dzienniku Ustaw.
"""


# refy zrzutu: (cel, źródła w kolejności pierwszeństwa). Wersje `refs/remotes/*` działają
# w zwykłym klonie repozytorium Lewo, gdzie `prawo` i `druk/*` są tylko gałęziami zdalnymi.
PAIRS = [
    ("refs/heads/prawo", ("refs/heads/prawo", "refs/remotes/origin/prawo")),
    ("refs/heads/druk/*", ("refs/heads/druk/*", "refs/remotes/origin/druk/*")),
    ("refs/tags/*", ("refs/tags/*",)),
    ("refs/notes/lewo", ("refs/notes/lewo",)),
]


def _has(have: set[str], pat: str) -> bool:
    return any(r.startswith(pat[:-1]) for r in have) if pat.endswith("*") else pat in have


def collect(repo: pathlib.Path, tmp: pathlib.Path, log=print) -> pathlib.Path:
    """Zbiera gałąź `prawo`, projekty `druk/*`, tagi i notatki w osobnym repozytorium (same te refy)."""
    if tmp.exists():
        shutil.rmtree(tmp)
    tmp.mkdir(parents=True)
    git(tmp, "init", "--bare", "-q")
    have = {r for r in git(repo, "for-each-ref", "--format=%(refname)").splitlines() if r}
    specs = []
    for dst, srcs in PAIRS:
        src = next((x for x in srcs if _has(have, x)), None)
        if src:
            specs.append(f"{src}:{dst}")
    git(tmp, "fetch", "-q", "--no-tags", str(repo.resolve()), *specs)
    refs = [r for r in git(tmp, "for-each-ref", "--format=%(refname)").splitlines() if r]
    log(f"  refy w zrzucie: {len(refs)} "
        f"({len([r for r in refs if r.startswith('refs/heads/druk/')])} projektów, "
        f"{len([r for r in refs if r.startswith('refs/tags/')])} tagów)")
    if "refs/heads/prawo" not in refs:
        raise SystemExit("zrzut: w repozytorium nie ma gałęzi prawo (ani lokalnie, ani jako origin/prawo)")
    return tmp


def dump(repo: pathlib.Path, out: pathlib.Path, base: str = "https://lewo.yasiu.pl", log=print) -> dict:
    date = dt.datetime.now(TZ).date().isoformat()
    out.mkdir(parents=True, exist_ok=True)
    name = f"lewo-prawo-{date}"
    bundle, tar = out / f"{name}.bundle", out / f"{name}.tar.gz"
    for f in (bundle, tar):
        f.unlink(missing_ok=True)

    src = collect(repo, out / ".repo", log=log)
    log("  bundle: prawo, druk/*, tagi i notatki")
    git(src, "bundle", "create", str(bundle.resolve()), "--all")
    log("  archiwum tekstów (.tex)")
    git(src, "archive", "--format=tar.gz", f"--prefix={name}/", "-o", str(tar.resolve()), "prawo")

    tags = git(src, "tag").splitlines()
    acts = acts_info(src)
    repo = src
    meta = {
        "data": date,
        "parser": PARSER_VERSION,
        "zrodlo": "https://github.com/yasiupl/lewo",
        "strona": base,
        "prawo": {
            "sha": git(repo, "rev-parse", "prawo"),
            "commity": int(git(repo, "rev-list", "--count", "prawo")),
            "ustawy": acts,
        },
        # wzorzec bez gwiazdki: w `for-each-ref` gwiazdka nie przechodzi przez „/”, prefiks tak
        "projekty": {"galezie": len([r for r in git(repo, "for-each-ref", "--format=%(refname:short)",
                                                    "refs/heads/druk").splitlines() if r])},
        "tagi": {"tj": len([t for t in tags if t.startswith("tj/")]),
                 "weto": len([t for t in tags if t.startswith("weto/")]),
                 "kadencja": len([t for t in tags if t.startswith("kadencja/")])},
        "licencja": {"kod": "Apache-2.0", "dane": "CC0-1.0"},
        "pliki": [{"nazwa": f.name, "bajty": f.stat().st_size, "sha256": sha256(f)} for f in (bundle, tar)],
    }
    (out / f"{name}.json").write_text(json.dumps(meta, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    (out / "opis.md").write_text(opis(meta, base), encoding="utf-8")
    shutil.rmtree(out / ".repo", ignore_errors=True)
    sums = [f for f in sorted(out.iterdir()) if f.name != "SHA256SUMS" and f.is_file()]
    (out / "SHA256SUMS").write_text("".join(f"{sha256(f)}  {f.name}\n" for f in sums), encoding="utf-8")
    log(f"  zrzut: {name} – {meta['prawo']['commity']} commitów, "
        f"{sum(f['bajty'] for f in meta['pliki']) / 1e6:.1f} MB w dwóch plikach")
    return meta
