"""Serwer MCP (stdio) nad danymi ELI Sejmu: lokalny, bez zależności poza biblioteką standardową.

Uruchomienie: `python -m lewo.eli_mcp`. Każdy klient uruchamia go u siebie; nic nie przechodzi przez nasz serwer.
Zapytania do api.sejm.gov.pl idą przez `lewo.eli`, czyli przez to samo wspólne tempo, ten sam cache
i to samo rozpoznawanie zapory co build. Cache: `LEWO_CACHE`, a gdy nieustawiony – `$XDG_CACHE_HOME/lewo`
(domyślnie `~/.cache/lewo`). Pierwszy odczyt aktu i pierwszy odczyt listy roku idą do API, kolejne z dysku.

Narzędzia:
- lewo_rok  – lista aktów wydawnictwa za rok (jedno zapytanie na rok, potem z cache); filtr po tytule.
- lewo_akt  – metadane jednego aktu (ELI, status, data ogłoszenia, changeDate, dostępne teksty).
- lewo_tekst – tekst jednolity aktu jako zwykły tekst (HTML albo PDF), obcięty do zadanej długości.
- lewo_stan – gdzie leży cache, jakie tempo obowiązuje i czy zapora odrzuca zapytania.

Protokół: MCP przez stdio, wiadomości JSON po jednej w wierszu. Stdout należy do protokołu,
więc wszystkie komunikaty ludzkie idą na stderr (także te z `lewo.eli`).
"""
from __future__ import annotations

import html
import json
import os
import re
import sys

if "LEWO_CACHE" not in os.environ:
    os.environ["LEWO_CACHE"] = os.path.join(os.environ.get("XDG_CACHE_HOME") or os.path.expanduser("~/.cache"), "lewo")

from . import eli  # noqa: E402 - po ustawieniu LEWO_CACHE

PROTO = "2024-11-05"
VERSION = "0.3.0"
RX_ELI = re.compile(r"^(?:DU|MP)/\d{4}/\d+$")
LIMIT_AKTOW = 100
LIMIT_ZNAKOW = 50_000
DOMYSLNE_ZNAKI = 20_000

NARZEDZIA = [
    {
        "name": "lewo_rok",
        "description": "Akty wydawnictwa (DU albo MP) za dany rok z listy Sejmu: ELI, adres, tytuł, status, "
                       "changeDate i dostępne teksty. Jedno zapytanie na rok, potem z cache. Opcjonalny filtr po tytule.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "wydawnictwo": {"type": "string", "enum": ["DU", "MP"], "default": "DU"},
                "rok": {"type": "integer", "minimum": 1918, "maximum": 2100},
                "szukaj": {"type": "string", "description": "fragment tytułu albo adresu, bez rozróżniania wielkości liter"},
                "limit": {"type": "integer", "minimum": 1, "maximum": LIMIT_AKTOW, "default": 20},
            },
            "required": ["rok"],
        },
    },
    {
        "name": "lewo_akt",
        "description": "Metadane jednego aktu po ELI (np. DU/1997/724): tytuł, status, daty, changeDate, "
                       "liczba powiązań w każdej kategorii (np. akty zmieniające), dostępność tekstu.",
        "inputSchema": {"type": "object", "properties": {"eli": {"type": "string"}}, "required": ["eli"]},
    },
    {
        "name": "lewo_tekst",
        "description": "Tekst jednolity aktu po ELI jako zwykły tekst (z HTML bez znaczników, z PDF przez pdfplumber). "
                       "Wynik obcięty do `znaki`; w odpowiedzi jest pełna długość.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "eli": {"type": "string"},
                "znaki": {"type": "integer", "minimum": 1000, "maximum": LIMIT_ZNAKOW, "default": DOMYSLNE_ZNAKI},
            },
            "required": ["eli"],
        },
    },
    {
        "name": "lewo_stan",
        "description": "Gdzie leży cache, najkrótszy odstęp między zapytaniami do API, liczba odmów zapory "
                       "i akty, których odświeżenie się nie udało (wtedy podano wpis z cache).",
        "inputSchema": {"type": "object", "properties": {}},
    },
]


def _eli(args: dict) -> str:
    e = str(args.get("eli", "")).strip().strip("/")
    if not RX_ELI.match(e):
        raise ValueError(f"nieprawidłowy ELI {e!r}; oczekiwany format DU/2026/592 albo MP/2023/1261")
    return e


def _podsumowanie(a: dict) -> dict:
    refs = a.get("references") or {}
    return {
        "eli": a.get("ELI") or a.get("address"),
        "tytul": a.get("title"),
        "adres": a.get("displayAddress"),
        "status": a.get("status"),
        "typ": a.get("type"),
        "ogloszenie": a.get("announcementDate"),
        "wejscie_w_zycie_uwagi": a.get("comments") or None,
        "changeDate": a.get("changeDate"),
        "tekst_html": bool(a.get("textHTML")),
        "tekst_pdf": bool(a.get("textPDF")),
        "powiazania": {k: len(v) for k, v in refs.items() if isinstance(v, list)} or None,
    }


def _tekst_z_html(raw: bytes) -> str:
    s = raw.decode("utf-8", errors="replace")
    s = re.sub(r"(?is)<(script|style)[^>]*>.*?</\1>", " ", s)
    s = re.sub(r"(?i)<br\s*/?>|</(p|div|li|h[1-6]|tr)>", "\n", s)
    s = re.sub(r"<[^>]+>", " ", s)
    s = html.unescape(s)
    s = re.sub(r"[ \t\xa0]+", " ", s)
    return re.sub(r"\n\s*\n+", "\n\n", s).strip()


def _run(name: str, args: dict):
    if name == "lewo_rok":
        pub = args.get("wydawnictwo", "DU")
        if pub not in ("DU", "MP"):
            raise ValueError("wydawnictwo: DU albo MP")
        rok = int(args["rok"])
        limit = min(max(int(args.get("limit", 20)), 1), LIMIT_AKTOW)
        szukaj = str(args.get("szukaj", "")).casefold().strip()
        akty = list(eli.index(pub, rok).values())
        if szukaj:
            akty = [a for a in akty if szukaj in (a.get("title") or "").casefold()
                    or szukaj in (a.get("displayAddress") or "").casefold()]
        wynik = [{"eli": a["ELI"], "adres": a.get("displayAddress"), "tytul": a.get("title"),
                  "status": a.get("status"), "changeDate": a.get("changeDate"),
                  "tekst": "html" if a.get("textHTML") else ("pdf" if a.get("textPDF") else None)}
                 for a in sorted(akty, key=lambda a: a.get("pos") or 0)[:limit]]
        return {"wydawnictwo": pub, "rok": rok, "razem": len(akty), "pokazano": len(wynik), "akty": wynik}

    if name == "lewo_akt":
        return _podsumowanie(eli.act(_eli(args)))

    if name == "lewo_tekst":
        e = _eli(args)
        znaki = min(max(int(args.get("znaki", DOMYSLNE_ZNAKI)), 1000), LIMIT_ZNAKOW)
        rodzaj, raw = eli.act_text(e)
        if rodzaj == "html":
            tekst = _tekst_z_html(raw)
        else:
            from . import textify  # ciężki import (pdfplumber) tylko gdy potrzebny
            tekst = "\n".join(textify.pdf_to_lines(raw))
        return {"eli": e, "zrodlo": rodzaj, "dlugosc": len(tekst), "obciety": len(tekst) > znaki,
                "tekst": tekst[:znaki]}

    if name == "lewo_stan":
        pliki = sum(len(f) for _, _, f in os.walk(eli.CACHE)) if eli.CACHE.exists() else 0
        return {"cache": str(eli.CACHE), "pliki": pliki, "min_odstep_s": eli.MIN_GAP,
                "odmowy_zapory_z_rzedu": eli.ODMOWY[0],
                "akty_z_wpisu_w_cache": sorted(eli.STALE)[:50]}

    raise ValueError(f"nieznane narzędzie {name!r}")


def handle(msg: dict) -> dict | None:
    """Jedna wiadomość JSON-RPC -> odpowiedź (albo None dla powiadomienia)."""
    mid = msg.get("id")
    method = msg.get("method")
    if mid is None:
        return None
    if method == "initialize":
        result = {"protocolVersion": PROTO, "capabilities": {"tools": {}},
                  "serverInfo": {"name": "lewo", "version": VERSION}}
    elif method == "ping":
        result = {}
    elif method == "tools/list":
        result = {"tools": NARZEDZIA}
    elif method == "tools/call":
        params = msg.get("params") or {}
        try:
            wynik = _run(params.get("name", ""), params.get("arguments") or {})
            result = {"content": [{"type": "text", "text": json.dumps(wynik, ensure_ascii=False, indent=1)}]}
        except Exception as e:  # noqa: BLE001 - błąd narzędzia wraca do klienta jako tekst, nie jako awaria serwera
            result = {"content": [{"type": "text", "text": f"{type(e).__name__}: {e}"}], "isError": True}
    else:
        return {"jsonrpc": "2.0", "id": mid, "error": {"code": -32601, "message": f"nieznana metoda: {method}"}}
    return {"jsonrpc": "2.0", "id": mid, "result": result}


def main() -> None:
    proto = sys.stdout
    sys.stdout = sys.stderr          # print() z lewo.eli nie może zepsuć protokołu
    for linia in sys.stdin:
        linia = linia.strip()
        if not linia:
            continue
        try:
            msg = json.loads(linia)
        except ValueError:
            resp = {"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": "zły JSON"}}
        else:
            resp = handle(msg)
        if resp is not None:
            proto.write(json.dumps(resp, ensure_ascii=False) + "\n")
            proto.flush()


if __name__ == "__main__":
    main()
