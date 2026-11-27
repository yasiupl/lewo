"""Klient api.sejm.gov.pl (ELI + Sejm) z lokalnym cache na dysku.

Cache jest źródłem powtarzalności buildów: raz pobrany plik nie jest
pobierany ponownie (chyba że force=True), a katalog cache można trzymać
w artefaktach CI. Klucz cache = ścieżka API.
"""
from __future__ import annotations

import json
import os
import pathlib
import time
import urllib.error
import urllib.request

API = "https://api.sejm.gov.pl"
CACHE = pathlib.Path(os.environ.get("LEWO_CACHE", pathlib.Path(__file__).resolve().parents[1] / "data" / "cache"))
UA = "lewo/0.2 (+https://github.com/yasiupl/lewo)"


def _path(api_path: str) -> pathlib.Path:
    safe = api_path.strip("/").replace("/", "__")
    return CACHE / safe


def get(api_path: str, binary: bool = False, force: bool = False, retries: int = 7):
    p = _path(api_path)
    if p.exists() and not force:
        data = p.read_bytes()
    else:
        last = None
        for i in range(retries):
            try:
                req = urllib.request.Request(API + api_path, headers={"User-Agent": UA})
                with urllib.request.urlopen(req, timeout=120) as r:
                    data = r.read()
                break
            except urllib.error.HTTPError as e:
                if e.code == 404:
                    raise
                last = e
                if e.code == 429:
                    ra = e.headers.get("Retry-After")
                    time.sleep(min(int(ra) if ra and ra.isdigit() else 2 ** (i + 2), 120))
                    continue
            except Exception as e:  # noqa: BLE001 - sieć
                last = e
            time.sleep(min(2 ** i, 30))
        else:
            raise RuntimeError(f"GET {api_path}: {last}")
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(data)
    return data if binary else json.loads(data.decode("utf-8"))


def eli_slug(eli: str) -> str:
    """'DU/2026/592' -> 'DU_2026_592'."""
    return eli.replace("/", "_")


def act(eli: str, force: bool = False) -> dict:
    return get(f"/eli/acts/{eli}", force=force)


def act_text(eli: str, meta: dict | None = None) -> tuple[str, bytes]:
    """Zwraca ('html'|'pdf', bajty). HTML preferowany, gdy dostępny."""
    meta = meta or act(eli)
    if meta.get("textHTML"):
        return "html", get(f"/eli/acts/{eli}/text.html", binary=True)
    if meta.get("textPDF"):
        return "pdf", get(f"/eli/acts/{eli}/text.pdf", binary=True)
    raise LookupError(f"{eli}: brak tekstu HTML i PDF")


def refs(meta: dict, key: str) -> list[dict]:
    return meta.get("references", {}).get(key, [])


def process(term: int, number: str, force: bool = False) -> dict:
    return get(f"/sejm/term{term}/processes/{number}", force=force)


def process_attachment(term: int, number: str, name: str) -> bytes:
    return get(f"/sejm/term{term}/processes/{number}/attachment/{name}", binary=True)


def print_attachment(term: int, number: str, name: str) -> bytes:
    return get(f"/sejm/term{term}/prints/{number}/{name}", binary=True)
