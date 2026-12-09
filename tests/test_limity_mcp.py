"""Wspólne tempo, odświeżanie aktów wg changeDate z listy roku i serwer MCP."""
import json
import subprocess
import sys
import pathlib

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[1]


class FakeAPI:
    """Zastępuje urlopen: zwraca odpowiedzi po adresie i liczy zapytania."""

    def __init__(self, odpowiedzi):
        self.odpowiedzi = odpowiedzi
        self.zapytania = []

    def __call__(self, req, *a, **k):
        url = req.full_url
        self.zapytania.append(url)
        dane = self.odpowiedzi[url.split("api.sejm.gov.pl", 1)[1]]
        return _Resp(dane if isinstance(dane, bytes) else json.dumps(dane).encode())


class _Resp:
    def __init__(self, data):
        self.data = data

    def read(self):
        return self.data

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


@pytest.fixture
def api(tmp_path, monkeypatch):
    from lewo import eli
    monkeypatch.setattr(eli, "CACHE", tmp_path)
    monkeypatch.setattr(eli, "MIN_GAP", 0)       # w testach bez odstępów
    monkeypatch.setattr(eli, "HOT_GAP", 0)
    monkeypatch.setattr(eli, "STALE", set())
    monkeypatch.setattr(eli, "ODMOWY", [0])
    monkeypatch.setattr(eli, "_INDEKS", {})
    monkeypatch.setattr(eli.time, "sleep", lambda *a: None)
    return eli


def test_wspolne_tempo_dla_wszystkich_wywolan(api, monkeypatch):
    czekano = []
    monkeypatch.setattr(api, "MIN_GAP", 0.5)
    monkeypatch.setattr(api, "_PACE_LAST", [0.0])
    monkeypatch.setattr(api.time, "sleep", lambda s: czekano.append(s))
    monkeypatch.setattr(api.time, "monotonic", lambda: 100.0)
    api._pace()                                   # pierwsze zapytanie: bez czekania
    assert czekano == []
    api._pace()                                   # zaraz po nim: pełny odstęp
    assert czekano and abs(czekano[-1] - 0.5) < 1e-9


def test_lista_roku_jest_jednym_zapytaniem_a_akt_bez_zmiany_z_cache(api, monkeypatch):
    meta = {"ELI": "DU/2026/5", "changeDate": "2026-01-01T10:00:00", "title": "stary"}
    (api.CACHE / "eli__acts__DU__2026__5").write_text(json.dumps(meta))
    fake = FakeAPI({"/eli/acts/DU/2026": {"items": [{"ELI": "DU/2026/5", "changeDate": "2026-01-01T10:00:00"}]}})
    monkeypatch.setattr(api.urllib.request, "urlopen", fake)
    assert api.act("DU/2026/5") == meta
    assert api.act("DU/2026/5") == meta
    assert fake.zapytania == ["https://api.sejm.gov.pl/eli/acts/DU/2026"]   # tylko lista, bez aktu


def test_zmieniony_changedate_odswieza_akt(api, monkeypatch):
    (api.CACHE / "eli__acts__DU__2026__5").write_text(json.dumps({"ELI": "DU/2026/5", "changeDate": "stara"}))
    nowy = {"ELI": "DU/2026/5", "changeDate": "nowa", "title": "świeży"}
    fake = FakeAPI({"/eli/acts/DU/2026": {"items": [{"ELI": "DU/2026/5", "changeDate": "nowa"}]},
                    "/eli/acts/DU/2026/5": nowy})
    monkeypatch.setattr(api.urllib.request, "urlopen", fake)
    assert api.act("DU/2026/5") == nowy
    assert fake.zapytania[-1].endswith("/eli/acts/DU/2026/5")


def test_akt_spoza_listy_idzie_zwyklą_drogą(api, monkeypatch):
    meta = {"ELI": "DU/2026/9", "title": "x"}
    fake = FakeAPI({"/eli/acts/DU/2026": {"items": []}, "/eli/acts/DU/2026/9": meta})
    monkeypatch.setattr(api.urllib.request, "urlopen", fake)
    assert api.act("DU/2026/9") == meta


def test_lista_zablokowana_nie_psuje_aktu(api, monkeypatch):
    (api.CACHE / "eli__acts__DU__2026__5").write_text(json.dumps({"ELI": "DU/2026/5", "changeDate": "x"}))
    rejected = b"<html><head><title>Request Rejected</title></head><body>The requested URL was rejected."
    monkeypatch.setattr(api.urllib.request, "urlopen", FakeAPI({"/eli/acts/DU/2026": rejected}))
    assert api.change_date("DU/2026/5") is None
    assert api.act("DU/2026/5")["ELI"] == "DU/2026/5"       # wpis z cache, bez wybuchu


def test_polityka_wygasania(api):
    assert api._ttl("/eli/acts/DU/1997/724") == api.TTL_HISTORIA          # historyczny: co najmniej miesiąc
    assert api._ttl("/eli/acts/DU/%d/1" % api._ROK) == api.TTL_OBECNE
    assert api._ttl("/eli/acts/DU/%d" % api._ROK) == api.TTL_INDEKS
    assert api._ttl("/eli/acts/DU/1997/724/text.html") is None           # tekst się nie zmienia
    assert api.TTL_HISTORIA >= 30 * 86400


def test_mcp_protokol_i_narzedzia(api, monkeypatch):
    from lewo import eli_mcp as mcp
    odp = mcp.handle({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}})
    assert odp["result"]["serverInfo"]["name"] == "lewo"
    assert "tools" in odp["result"]["capabilities"]
    assert mcp.handle({"jsonrpc": "2.0", "method": "notifications/initialized"}) is None
    nazwy = {t["name"] for t in mcp.handle({"jsonrpc": "2.0", "id": 2, "method": "tools/list"})["result"]["tools"]}
    assert nazwy == {"lewo_rok", "lewo_akt", "lewo_tekst", "lewo_stan"}


def test_mcp_rok_filtruje_i_limituje(api, monkeypatch):
    from lewo import eli_mcp as mcp
    monkeypatch.setattr(api, "index", lambda pub, rok: {
        "DU/2026/1": {"ELI": "DU/2026/1", "pos": 1, "title": "Ustawa o ochronie zwierząt", "status": "x"},
        "DU/2026/2": {"ELI": "DU/2026/2", "pos": 2, "title": "Kodeks wyborczy", "status": "x", "textHTML": True},
        "DU/2026/3": {"ELI": "DU/2026/3", "pos": 3, "title": "Ustawa o zwierząt domowych", "status": "x"},
    })
    odp = mcp.handle({"jsonrpc": "2.0", "id": 3, "method": "tools/call",
                      "params": {"name": "lewo_rok", "arguments": {"rok": 2026, "szukaj": "zwierząt", "limit": 1}}}
                     )["result"]
    assert "isError" not in odp
    dane = json.loads(odp["content"][0]["text"])
    assert dane["razem"] == 2 and dane["pokazano"] == 1 and dane["akty"][0]["eli"] == "DU/2026/1"


def test_mcp_blad_narzedzia_wraca_jako_tekst(api):
    from lewo import eli_mcp as mcp
    odp = mcp.handle({"jsonrpc": "2.0", "id": 4, "method": "tools/call",
                      "params": {"name": "lewo_akt", "arguments": {"eli": "zle/eli"}}})["result"]
    assert odp["isError"] is True
    assert "nieprawidłowy ELI" in odp["content"][0]["text"]


def test_mcp_tekst_html_bez_znacznikow_i_obciety(api, monkeypatch):
    from lewo import eli_mcp as mcp
    monkeypatch.setattr(api, "act_text", lambda e: ("html", "<html><script>x()</script><p>Art. 1.&nbsp;Treść</p><p>Art. 2.</p>".encode("utf-8")))
    odp = mcp.handle({"jsonrpc": "2.0", "id": 5, "method": "tools/call",
                      "params": {"name": "lewo_tekst", "arguments": {"eli": "DU/1997/724", "znaki": 1000}}})["result"]
    dane = json.loads(odp["content"][0]["text"])
    assert "Art. 1. Treść" in dane["tekst"] and "<p>" not in dane["tekst"] and "x()" not in dane["tekst"]
    assert dane["obciety"] is False


def test_mcp_stdout_zostaje_czysty_protokol(tmp_path):
    """Komunikaty ludzkie (print) idą na stderr; na stdout jest tylko protokół."""
    wejscie = "\n".join([
        json.dumps({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}}),
        json.dumps({"jsonrpc": "2.0", "method": "notifications/initialized"}),
        json.dumps({"jsonrpc": "2.0", "id": 2, "method": "tools/list"}),
    ]) + "\n"
    env = {"PYTHONPATH": str(ROOT), "LEWO_CACHE": str(tmp_path), "PATH": "/usr/bin:/bin"}
    p = subprocess.run([sys.executable, "-m", "lewo.eli_mcp"], input=wejscie, capture_output=True, text=True,
                       timeout=60, env=env, cwd=str(ROOT))
    linie = [l for l in p.stdout.splitlines() if l.strip()]
    assert len(linie) == 2
    for l in linie:
        assert json.loads(l)["jsonrpc"] == "2.0"
