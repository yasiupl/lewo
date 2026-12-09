"""Klient api.sejm.gov.pl (ELI + Sejm) z lokalnym cache na dysku.

Cache jest źródłem powtarzalności buildów: raz pobrany plik nie jest
pobierany ponownie (chyba że force=True), a katalog cache można trzymać
w artefaktach CI. Klucz cache = ścieżka API.
"""
from __future__ import annotations

import json
import os
import pathlib
import re
import ssl
import threading
import time
import urllib.parse
import urllib.error
import urllib.request

API = "https://api.sejm.gov.pl"
CACHE = pathlib.Path(os.environ.get("LEWO_CACHE", pathlib.Path(__file__).resolve().parents[1] / "data" / "cache"))
UA = os.environ.get("LEWO_UA") or "lewo/0.2 (+https://github.com/yasiupl/lewo)"
# api.sejm.gov.pl stoi za zaporą F5, która czasem odrzuca zapytania bez przeglądarki („Request Rejected”
# z numerem zgłoszenia) albo odpowiada stroną z zagadką JavaScript. Taka odpowiedź ma kod 200, więc bez
# rozpoznania trafiała do cache jako dane i psuła kolejne buildy. Gdy tak się stanie, ciasteczka TS*
# z przeglądarki (razem z jej User-Agentem) przepuszczają zapytania: LEWO_COOKIE i LEWO_UA.
COOKIE = os.environ.get("LEWO_COOKIE", "")
BLOCKED = (b"<html><head><title>Request Rejected", b"<!DOCTYPE html><html><head>\n<meta http-equiv=\"Pragma\"")


def blocked(data: bytes, binary: bool) -> bool:
    """Czy odpowiedź jest stroną zapory, a nie danymi (tekst aktu w HTML wygląda inaczej)."""
    head = data[:200].lstrip()
    if head.startswith(BLOCKED[0]) or b"The requested URL was rejected" in data[:400]:
        return True
    return not binary and not head.startswith((b"{", b"["))


# Ścieżki, na których zapora już zablokowała odświeżenie i build poszedł dalej ze wpisem z cache.
# Drugi raz nie czekamy na te same próby: przy blokadzie całej maszyny kosztowałyby godziny.
STALE: set[str] = set()
# Kolejne ścieżki, które nie dały się pobrać. Po trzeciej zakładamy, że blokada dotyczy całej
# maszyny, i skracamy próby: pełne 7 podejść z odczekiwaniem to ponad półtorej minuty na ścieżkę.
ODMOWY = [0]


# Zapora nakłada mitygację DoS warstwy 7 (F5 DOSL7) na pojedyncze adresy – i trafiła dokładnie w te,
# które build odpytuje najgęściej: listy bieżącej kadencji i roczniki dzienników. Pojedyncze akty
# przechodzą bez przeszkód. Mitygacja zdejmuje się sama, gdy tempo na danym adresie wróci do normy,
# więc do tych adresów chodzimy nie częściej niż raz na LEWO_HOT_GAP sekund (0 wyłącza odstęp).
RX_HOT = re.compile(r"^/sejm/term\d*(/(processes|proceedings|committees|MP|votings|prints|bills|interpellations))?"
                    r"(\?.*)?$"
                    r"|^/eli/acts(/[A-Z]+(/\d{4})?)?(\?.*)?$|^/eli/acts/search")
HOT_GAP = float(os.environ.get("LEWO_HOT_GAP", "1.0"))
_HOT = threading.Lock()
_HOT_LAST = [0.0]


def _hot_wait(api_path: str) -> None:
    """Odstęp między zapytaniami do adresów, na których zapora pilnuje tempa."""
    if HOT_GAP <= 0 or not RX_HOT.match(api_path):
        return
    with _HOT:
        czekaj = HOT_GAP - (time.monotonic() - _HOT_LAST[0])
        if czekaj > 0:
            time.sleep(czekaj)
        _HOT_LAST[0] = time.monotonic()


# Wspólne tempo dla wszystkich wątków i wszystkich adresów: najwyżej jedno zapytanie na LEWO_MIN_GAP sekund
# (domyślnie 2 na sekundę). Publicznego limitu API nie ma; to ostrożna wartość, do zmiany przez zmienną.
MIN_GAP = float(os.environ.get("LEWO_MIN_GAP", "0.5"))
_PACE = threading.Lock()
_PACE_LAST = [0.0]


def _pace() -> None:
    if MIN_GAP <= 0:
        return
    with _PACE:
        czekaj = MIN_GAP - (time.monotonic() - _PACE_LAST[0])
        if czekaj > 0:
            time.sleep(czekaj)
        _PACE_LAST[0] = time.monotonic()


def _stale(api_path: str) -> None:
    if not STALE:
        print("  ! zapora Sejmu nie przepuszcza zapytań – odświeżane dane biorę z cache (pomaga LEWO_COOKIE)",
              flush=True)
    STALE.add(api_path)


# Teksty aktów i druków się nie zmieniają, więc cache jest trwały. Zmieniają się metadane aktów (lista aktów
# zmieniających, teksty jednolite) i przebiegi procesów; w CI odświeżamy je co LEWO_TTL_HOURS godzin.
_TTL_H = float(os.environ.get("LEWO_TTL_HOURS", "0"))
TTL = _TTL_H * 3600                                    # wspólny czas dla dynamicznych ścieżek Sejmu
TTL_OBECNE = (_TTL_H or 24.0) * 3600                   # metadane aktów z ostatnich dwóch lat
TTL_INDEKS = float(os.environ.get("LEWO_INDEX_HOURS", "12")) * 3600   # listy roczników
TTL_HISTORIA = float(os.environ.get("LEWO_HIST_DAYS", "30")) * 86400  # akty starsze: co najmniej miesiąc
_ROK = time.gmtime().tm_year
TERM = int(os.environ.get("LEWO_TERM", "10"))
TRACKED: set[str] = set()          # akty śledzone (rejestruje build)
RX_META = re.compile(r"^/eli/acts/(?P<eli>(?:DU|MP)/(?P<y>\d{4})/\d+)$")
RX_PROC = re.compile(r"^/sejm/term(?P<t>\d+)/processes(?:/[\w-]+|\?.*)?$")


RX_SEJM = re.compile(r"^/sejm/term(?P<t>\d+)/(?:votings/\d+|committees(?:/\w+/sittings)?|MP)$")


def _ssl_context() -> ssl.SSLContext:
    """Domyślne zaufane CA oraz pakiety CA wskazane w środowisku i systemowe. Python spoza dystrybucji (np. z uv)
    nie zna systemowego pakietu NixOS (NIX_SSL_CERT_FILE) ani CA serwera proxy; weryfikacja TLS zostaje włączona."""
    ctx = ssl.create_default_context()
    seen = set()
    for f in [os.environ.get(v) for v in ("SSL_CERT_FILE", "NIX_SSL_CERT_FILE", "REQUESTS_CA_BUNDLE", "CURL_CA_BUNDLE")] + [
            "/etc/ssl/certs/ca-certificates.crt", "/etc/pki/tls/certs/ca-bundle.crt", "/etc/ssl/cert.pem"]:
        if f and f not in seen and os.path.isfile(f):
            seen.add(f)
            try:
                ctx.load_verify_locations(cafile=f)
            except (ssl.SSLError, OSError):
                pass
    return ctx


SSL_CTX = _ssl_context()


def volatile(api_path: str) -> bool:
    if api_path == "/sejm/term":
        return True
    m = RX_SEJM.match(api_path)
    if m:
        return int(m.group("t")) >= TERM
    m = RX_META.match(api_path)
    if m:
        return m.group("eli") in TRACKED or int(m.group("y")) >= time.gmtime().tm_year - 3
    m = RX_PROC.match(api_path)
    return bool(m) and int(m.group("t")) >= TERM


def _path(api_path: str) -> pathlib.Path:
    safe = api_path.strip("/").replace("/", "__")
    return CACHE / safe


RX_INDEKS = re.compile(r"^/eli/acts/(?:DU|MP)/(?P<y>\d{4})$")


def _ttl(api_path: str) -> float | None:
    """Po ilu sekundach wpis z cache trzeba pobrać ponownie. None: nigdy (teksty aktów się nie zmieniają)."""
    m = RX_META.match(api_path)
    if m:
        return TTL_OBECNE if int(m.group("y")) >= _ROK - 1 else TTL_HISTORIA
    m = RX_INDEKS.match(api_path)
    if m:
        return TTL_INDEKS if int(m.group("y")) >= _ROK - 1 else TTL_HISTORIA
    if TTL > 0 and volatile(api_path):
        return TTL
    return None


def get(api_path: str, binary: bool = False, force: bool = False, retries: int = 7):
    p = _path(api_path)
    if STALE or ODMOWY[0] >= 3:
        retries = min(retries, 2)   # zapora blokuje tę maszynę: nie czekamy po 90 s na każdą ścieżkę
    ttl = _ttl(api_path)
    stale = ttl is not None and p.exists() and time.time() - p.stat().st_mtime > ttl
    # wpis z cache wystarcza, gdy jest świeży – albo gdy zapora już raz zablokowała jego odświeżenie
    use_cache = p.exists() and (api_path in STALE or (not force and not stale))
    cached = p.read_bytes() if use_cache else None
    if cached is not None and not blocked(cached, binary):
        data = cached
    else:
        headers = {"User-Agent": UA, "Accept": "*/*", "Accept-Language": "pl-PL,pl;q=0.9,en;q=0.8"}
        if COOKIE:
            headers["Cookie"] = COOKIE
        last = None
        for i in range(retries):
            try:
                _pace()
                _hot_wait(api_path)
                req = urllib.request.Request(API + api_path, headers=headers)
                with urllib.request.urlopen(req, timeout=120, context=SSL_CTX) as r:
                    data = r.read()
                if blocked(data, binary):
                    last = RuntimeError("zapora odrzuciła zapytanie (nie zapisuję odpowiedzi w cache)")
                    time.sleep(min(2 ** i, 30))
                    continue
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
            ODMOWY[0] += 1
            # Zapora potrafi blokować maszynę godzinami. Dane, które już raz się pobrały, zostają
            # w cache: lepiej dokończyć build na nieświeżym wpisie niż stracić całą przebudowę.
            if cached is None and p.exists():
                cached = p.read_bytes()
            if cached is not None and not blocked(cached, binary):
                _stale(api_path)
                return cached if binary else json.loads(cached.decode("utf-8"))
            hint = "" if COOKIE else " – pomaga LEWO_COOKIE z ciasteczkami TS* przeglądarki i LEWO_UA"
            raise RuntimeError(f"GET {api_path}: {last}{hint}")
        ODMOWY[0] = 0
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(data)
    return data if binary else json.loads(data.decode("utf-8"))


def eli_slug(eli: str) -> str:
    """'DU/2026/592' -> 'DU_2026_592'."""
    return eli.replace("/", "_")


_INDEKS: dict[tuple[str, int], dict] = {}
_INDEKS_LOCK = threading.Lock()


def index(publisher: str, year: int) -> dict[str, dict]:
    """Lista aktów wydawnictwa za rok: ELI -> pozycja z listy (z changeDate, tytułem, statusem).
    Jedno zapytanie na rok zamiast jednego na akt; zostaje w cache jak każda ścieżka API."""
    klucz = (publisher, year)
    with _INDEKS_LOCK:
        if klucz not in _INDEKS:
            items = get(f"/eli/acts/{publisher}/{year}").get("items", [])
            _INDEKS[klucz] = {i["ELI"]: i for i in items if i.get("ELI")}
        return _INDEKS[klucz]


def change_date(eli: str) -> str | None:
    """changeDate aktu według listy jego roku; None, gdy listy nie da się pobrać albo aktu na niej nie ma."""
    try:
        pub, rok, _ = eli.split("/")
        poz = index(pub, int(rok)).get(eli)
    except Exception:  # noqa: BLE001 - brak listy nie może zatrzymać builda
        return None
    return poz.get("changeDate") if poz else None


def act(eli: str, force: bool = False) -> dict:
    """Metadane aktu. Gdy lista roku podaje ten sam changeDate co wpis w cache, akt się nie zmienił
    i nie pytamy o niego ponownie (zero zapytań dla aktów z niezmienioną datą)."""
    p = _path(f"/eli/acts/{eli}")
    if not force and p.exists():
        ch = change_date(eli)
        if ch is not None:
            try:
                wpis = json.loads(p.read_bytes())
            except (ValueError, OSError):
                wpis = None
            if isinstance(wpis, dict) and wpis.get("changeDate") == ch:
                return wpis
            force = True            # lista mówi o zmianie: omijamy wpis z cache, pobieramy świeży akt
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


def prefetch(ids: list[str], text: bool = True, workers: int = 8, log=print) -> int:
    """Pobierz równolegle metadane (i teksty) aktów, których nie ma w cache. Build czyta je potem po kolei z dysku.
    Zwraca liczbę aktów, dla których wysłano zapytania."""
    import concurrent.futures as cf
    todo = [i for i in dict.fromkeys(ids) if i.startswith("DU/") and (
        not _path(f"/eli/acts/{i}").exists() or (text and not (_path(f"/eli/acts/{i}/text.html").exists()
                                                              or _path(f"/eli/acts/{i}/text.pdf").exists())))]

    def one(i):
        try:
            m = act(i)
            if text:
                act_text(i, m)
        except Exception as e:  # noqa: BLE001
            log(f"  ! prefetch {i}: {e}")
    if todo:
        log(f"  pobieram {len(todo)} aktów ({workers} wątków)…")
        with cf.ThreadPoolExecutor(workers) as ex:
            list(ex.map(one, todo))
    return len(todo)


def process(term: int, number: str, force: bool = False) -> dict:
    return get(f"/sejm/term{term}/processes/{number}", force=force)


def process_attachment(term: int, number: str, name: str) -> bytes:
    return get(f"/sejm/term{term}/processes/{number}/attachment/{name}", binary=True)


def print_attachment(term: int, number: str, name: str) -> bytes:
    return get(f"/sejm/term{term}/prints/{number}/{name}", binary=True)


def processes(term: int, title: str, limit: int = 500) -> list:
    """Procesy legislacyjne kadencji, których tytuł zawiera `title` (lista z API Sejmu)."""
    q = urllib.parse.urlencode({"title": title, "limit": limit})
    return get(f"/sejm/term{term}/processes?{q}")
