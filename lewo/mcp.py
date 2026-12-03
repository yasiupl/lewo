"""Serwer MCP: prawo z Lewo dla narzędzi AI, bez zeskrobywania HTML.

`python -m lewo mcp` czyta i pisze na standardowym wejściu i wyjściu (transport stdio
protokołu MCP). Dane bierze z opublikowanych plików JSON – domyślnie z <https://lewo.yasiu.pl>,
a z `--dane <katalog>` z lokalnego builda (`build/www`). Tylko do odczytu: serwer nigdy
nie zmienia historii prawa ani nie potrzebuje żadnych sekretów.

Narzędzia:

* `ustawy` – lista śledzonych ustaw ze zgodnością z tekstem jednolitym,
* `tekst` – tekst ustawy (albo jednego przepisu) w brzmieniu na wybrany dzień,
* `zmiany` – nowelizacje ustawy: data wejścia w życie, akt zmieniający, druk sejmowy,
* `roznice` – co dokładnie zmieniło się w przepisach między dwoma dniami,
* `projekt` – stan projektu ustawy w Sejmie: etapy, głosowania, wnioskodawca,
* `szukaj` – przepisy ustawy zawierające szukaną frazę.

Każda odpowiedź ma link do strony, żeby dało się sprawdzić źródło. Tekst jest nieurzędowy:
wiążący jest tekst ogłoszony w Dzienniku Ustaw.
"""
from __future__ import annotations

import json
import pathlib
import sys
import urllib.request
from typing import Any, Optional

from .render import ALIAS, short_name as short

NAME, VERSION, PROTOCOL = "lewo", "0.1.0", "2025-06-18"
# domyślny nagłówek Pythona (Python-urllib/*) odbija się od ochrony przed botami na Vercelu
UA = f"lewo-mcp/{VERSION} (+https://github.com/yasiupl/lewo)"
SITE = "https://lewo.yasiu.pl"
KW = {"zal": "załącznik nr", "art": "art.", "par": "§", "ust": "ust.", "pkt": "pkt", "lit": "lit.",
      "tir": "tiret", "tir2": "podwójne tiret"}
DISCLAIMER = "Tekst nieurzędowy, odtworzony automatycznie z Dziennika Ustaw. Wiążący jest tekst ogłoszony w Dz.U."


def norm_key(s: str) -> str:
    """Klucz przepisu: `art-27/ust-1` albo kotwica ze strony `art-27-ust-1`."""
    s = s.strip().lstrip("#")
    if "/" in s or not s:
        return s
    parts = s.split("-")
    return "/".join(f"{parts[i]}-{parts[i + 1]}" for i in range(0, len(parts) - 1, 2))


def key_label(k: str) -> str:
    out = []
    for seg in k.split("/"):
        kind, _, num = seg.partition("-")
        out.append(f"{KW.get(kind, kind)} {num}")
    return " ".join(out)


class Data:
    """Dostęp do danych strony: adres HTTP albo katalog z buildem."""

    def __init__(self, source: str = SITE):
        self.source = source.rstrip("/")
        self.local = not source.startswith(("http://", "https://"))
        self.site = SITE if self.local else self.source
        self._cache: dict[str, Any] = {}

    def get(self, rel: str) -> Any:
        if rel not in self._cache:
            if self.local:
                self._cache[rel] = json.loads((pathlib.Path(self.source) / rel).read_text(encoding="utf-8"))
            else:
                req = urllib.request.Request(f"{self.source}/{rel}", headers={"User-Agent": UA})
                with urllib.request.urlopen(req, timeout=30) as r:
                    self._cache[rel] = json.loads(r.read().decode("utf-8"))
        return self._cache[rel]

    @property
    def index(self) -> dict:
        return self.get("data/index.json")

    @property
    def today(self) -> str:
        """Dzień danych: domyślne brzmienie to obowiązujące dziś, nie najnowsze zaplanowane."""
        return self.index["today"]

    def act(self, name: str) -> dict:
        """Ustawa po ELI (`DU/1991/350`), adresie (`DU-1991-350`), skrócie (`PIT`) albo tytule."""
        n = name.strip().lower().replace("/", "-")
        for a in self.index["acts"]:
            if n in (a["eli"].lower().replace("/", "-"), a["slug"].lower()):
                return a
        for a in self.index["acts"]:
            if n and (n in a["title"].lower() or n in ALIAS.get(a["eli"], "")):
                return a
        znane = ", ".join(f'{a["slug"]} ({short(a["title"])})' for a in self.index["acts"])
        raise Err(f"Nie znam ustawy „{name}”. Śledzone ustawy: {znane}.")

    def history(self, name: str) -> tuple[dict, dict]:
        a = self.act(name)
        return a, self.get(f'data/akty/{a["slug"]}.json')


class Err(Exception):
    """Błąd do pokazania modelowi (nie awaria serwera)."""


def state_at(data: dict, idx: int) -> tuple[list[str], dict]:
    """Tekst w wersji idx: baza z nałożonymi deltami 1..idx (najpierw del, potem ins, potem set)."""
    keys = [k for k, _ in data["base"]]
    units = dict(data["base"])
    for v in data["versions"][1:idx + 1]:
        d = v.get("delta") or {"del": [], "ins": [], "set": {}}
        if d["del"]:
            gone = set(d["del"])
            keys = [k for k in keys if k not in gone]
            for k in gone:
                units.pop(k, None)
        for after, new in d["ins"]:
            fresh = set(new)
            keys = [k for k in keys if k not in fresh]
            i = 0 if after is None else (keys.index(after) + 1 if after in keys else len(keys))
            keys[i:i] = new
        units.update(d["set"])
    return keys, units


def version_at(data: dict, day: Optional[str]) -> int:
    idx = [i for i, v in enumerate(data["versions"]) if not day or v["date"] <= day]
    if not idx:
        raise Err(f'Historia tej ustawy zaczyna się {data["versions"][0]["date"]}.')
    return idx[-1]


def flat_text(r: dict) -> str:
    if r.get("r"):
        return "(uchylony)"
    return " ".join(x for x in ((r.get("x") or "").strip(), (r.get("c") or "").strip()) if x)


def unit_lines(keys: list[str], units: dict, limit: int = 400) -> list[str]:
    out = []
    for k in keys[:limit]:
        out.append(f"{key_label(k)}: {flat_text(units.get(k) or {})}".rstrip(": "))
    if len(keys) > limit:
        out.append(f"… ({len(keys) - limit} dalszych jednostek pominięto – podaj `przepis`, aby zawęzić)")
    return out


# ------------------------------------------------------------------ narzędzia
def t_ustawy(d: Data, _: dict) -> str:
    rows = ["| ustawa | skrót | wersji | ostatnia zmiana | zgodność z t.j. | strona |",
            "| --- | --- | --- | --- | --- | --- |"]
    for a in d.index["acts"]:
        cp = a["checkpoints"][-1] if a["checkpoints"] else None
        score = f'{cp["score"] * 100:.1f}%' if cp else "–"
        rows.append(f'| {a["title"]} | {short(a["title"])} | {a["versions"]} | {a["last"] or "–"} | '
                    f'{score} | {d.site}/akt/{a["slug"]} |')
    return (f'Śledzone ustawy (stan danych: {d.index["today"]}, historia od {d.index["start"]}):\n'
            + "\n".join(rows) + f"\n\n{DISCLAIMER}")


def t_tekst(d: Data, args: dict) -> str:
    a, data = d.history(args.get("ustawa", ""))
    day = args.get("dzien")
    i = version_at(data, day or d.today)
    v = data["versions"][i]
    keys, units = state_at(data, i)
    przepis = norm_key(args.get("przepis") or "")
    head = (f'{a["title"]}\nBrzmienie z wersji wprowadzonej {v["date"]} ({v["subject"]}).\n'
            f'Źródło: {d.site}/akt/{a["slug"]}' + (f'/stan?d={day}' if day else ""))
    if przepis:
        sel = [k for k in keys if k == przepis or k.startswith(przepis + "/")]
        if not sel:
            raise Err(f'W tej wersji nie ma przepisu „{przepis}”. Klucz ma postać art-21/ust-1/pkt-148.')
        anchor = przepis.replace("/", "-")
        return (f'{head}#{anchor}\n\n' + "\n".join(unit_lines(sel, units)) + f"\n\n{DISCLAIMER}")
    arts = [k for k in keys if "/" not in k]
    toc = "\n".join(f'{key_label(k)} {" – ".join((units.get(k) or {}).get("h") or []) or flat_text(units.get(k) or {})[:90]}'
                    for k in arts)
    return (f'{head}\n\nJednostek redakcyjnych: {len(keys)}, artykułów i załączników: {len(arts)}.\n'
            f'Spis (podaj `przepis`, np. "art-27/ust-1", aby dostać treść):\n{toc}\n\n{DISCLAIMER}')


def t_zmiany(d: Data, args: dict) -> str:
    a, data = d.history(args.get("ustawa", ""))
    od, do = args.get("od"), args.get("do")
    vs = [v for v in data["versions"][1:] if (not od or v["date"] >= od) and (not do or v["date"] <= do)]
    if not vs:
        return f'{a["title"]}: w tym zakresie dat nie ma zmian.'
    rows = ["| wejście w życie | zmiana | akt zmieniający | druk | strona zmiany |", "| --- | --- | --- | --- | --- |"]
    for v in vs[-200:]:
        rows.append(f'| {v["date"]} | {v["subject"]} | {v.get("eli") or "–"} | {v.get("pr") or "–"} | '
                    f'{d.site}/zmiana/{v["sha"][:12]} |')
    return (f'{a["title"]}: {len(vs)} zmian' + (f" od {od}" if od else "") + (f" do {do}" if do else "")
            + ".\n" + "\n".join(rows) + f"\n\n{DISCLAIMER}")


def t_roznice(d: Data, args: dict) -> str:
    a, data = d.history(args.get("ustawa", ""))
    i, j = version_at(data, args.get("od")), version_at(data, args.get("do") or d.today)
    if j <= i:
        return f'{a["title"]}: między {args.get("od")} a {args.get("do")} nic się nie zmieniło.'
    _, before = state_at(data, i)
    keys_after, after = state_at(data, j)
    changed, new, gone = [], [], []
    for v in data["versions"][i + 1:j + 1]:
        dl = v.get("delta") or {"del": [], "ins": [], "set": {}}
        for k in dl["set"]:
            (changed if k in before else new).append(k)
        gone += dl["del"]
    seen: dict[str, None] = {}
    for k in changed + new:
        seen.setdefault(k, None)
    out = [f'{a["title"]}: zmiany między wersją z {data["versions"][i]["date"]} a wersją z {data["versions"][j]["date"]}.',
           f'Nowelizacji w tym okresie: {j - i}. Zmienionych lub dodanych jednostek: {len(seen)}, uchylonych: {len(set(gone) - set(keys_after))}.', ""]
    for k in list(seen)[:40]:
        if k in before and k in after:
            out += [f"{key_label(k)}:", f"  było: {flat_text(before[k])[:400]}", f"  jest: {flat_text(after[k])[:400]}"]
        elif k in after:
            out += [f"{key_label(k)} (dodany):", f"  {flat_text(after[k])[:400]}"]
    for k in sorted(set(gone) - set(keys_after))[:20]:
        out.append(f"{key_label(k)}: uchylony")
    if len(seen) > 40:
        out.append(f"… ({len(seen) - 40} dalszych jednostek – zawęź zakres dat)")
    out += ["", f'Każda nowelizacja osobno: {d.site}/akt/{a["slug"]}/historia', DISCLAIMER]
    return "\n".join(out)


def t_projekt(d: Data, args: dict) -> str:
    key = str(args.get("druk", "")).strip()
    if key.isdigit():
        key = f"10-{key}"
    try:
        p = d.get(f"data/pr/{key}.json")
    except Exception as e:  # noqa: BLE001
        raise Err(f'Nie mam danych projektu „{key}”. Klucz ma postać <kadencja>-<druk>, np. 10-3293. ({e})') from e
    st = {"merged": "ogłoszona w Dzienniku Ustaw", "changes_requested": "zawetowana przez Prezydenta",
          "superseded": "zastąpiona innym projektem", "approved": "uchwalona, czeka na podpis", "open": "w Sejmie"}
    out = [f'Druk {p["number"]} (kadencja {p["term"]}): {p.get("titleFinal") or p["title"]}',
           f'Stan: {st.get(p.get("state"), p.get("state") or "–")}. Wnioskodawca: {p.get("initiator") or "nieustalony"}.'
           + (f' Dz.U.: {p["eli"]}' if p.get("eli") else ""),
           f'Strona: {d.site}/pr/{key}', "", "Etapy:"]
    for s in p.get("stages") or []:
        out.append(f'- {s.get("date") or "?"} {s.get("name") or s.get("kind")}'
                   + (f' – {s["decision"]}' if s.get("decision") else ""))
    vs = p.get("votings") or []
    if vs:
        out += ["", "Głosowania:"]
        for v in vs[:20]:
            out.append(f'- {v.get("date") or "?"} {v.get("title") or v.get("topic") or ""}: '
                       f'za {v.get("yes")}, przeciw {v.get("no")}, wstrzymało się {v.get("abstain")}')
    out += ["", "Imiennych wyników głosowań w komisjach Sejm nie publikuje – w etapach widać decyzję komisji, nie posłów.",
            DISCLAIMER]
    return "\n".join(out)


def t_szukaj(d: Data, args: dict) -> str:
    a, data = d.history(args.get("ustawa", ""))
    fraza = (args.get("fraza") or "").strip().lower()
    if not fraza:
        raise Err("Podaj `fraza` – czego szukać w tekście ustawy.")
    i = version_at(data, args.get("dzien") or d.today)
    keys, units = state_at(data, i)
    limit = int(args.get("max") or 20)
    # polskie wyrazy się odmieniają: zapasowe szukanie po rdzeniach (bez dwóch ostatnich liter)
    stems = [w[:-2] if len(w) > 6 else w[:-1] if len(w) > 4 else w for w in fraza.split() if len(w) > 2]

    def find(match) -> list[str]:
        out = []
        for k in keys:
            t = flat_text(units.get(k) or {})
            low = t.lower()
            pos = match(low)
            if pos is None:
                continue
            frag = t[max(0, pos - 80):pos + len(fraza) + 120].strip()
            out.append(f'{key_label(k)}: …{frag}…\n  {d.site}/akt/{a["slug"]}#{k.replace("/", "-")}')
            if len(out) >= limit:
                break
        return out

    hits = find(lambda low: low.index(fraza) if fraza in low else None)
    how = f'„{fraza}”'
    if not hits and stems:
        hits = find(lambda low: min((low.index(w) for w in stems), default=None) if all(w in low for w in stems) else None)
        how = "wyrazów o rdzeniach: " + ", ".join(stems)
    if not hits:
        return (f'{a["title"]}: nie znalazłem {how} w brzmieniu z {data["versions"][i]["date"]}. '
                "Polskie wyrazy się odmieniają – spróbuj krótszego fragmentu, np. rdzenia wyrazu.")
    return (f'{a["title"]} – {how} w brzmieniu z {data["versions"][i]["date"]} ({len(hits)}'
            + (" lub więcej" if len(hits) >= limit else "") + " trafień):\n\n" + "\n".join(hits) + f"\n\n{DISCLAIMER}")


A_ACT = {"type": "string", "description": "Ustawa: ELI (DU/1991/350), adres (DU-1991-350), skrót (PIT) albo fragment tytułu"}
A_DAY = {"type": "string", "description": "Dzień w formacie RRRR-MM-DD (domyślnie brzmienie obowiązujące dziś)"}

TOOLS = [
    {"name": "ustawy", "title": "Śledzone ustawy",
     "description": "Lista ustaw w Lewo: tytuł, skrót, liczba wersji, ostatnia zmiana, zgodność z tekstem jednolitym.",
     "inputSchema": {"type": "object", "properties": {}}, "fn": t_ustawy},
    {"name": "tekst", "title": "Tekst ustawy na dzień",
     "description": "Tekst ustawy (albo jednego przepisu i jego podjednostek) w brzmieniu obowiązującym w danym dniu. "
                    "Bez `przepis` zwraca spis artykułów.",
     "inputSchema": {"type": "object", "properties": {
         "ustawa": A_ACT, "dzien": A_DAY,
         "przepis": {"type": "string", "description": "Klucz przepisu, np. art-27/ust-1 albo art-21/ust-1/pkt-148"}},
         "required": ["ustawa"]}, "fn": t_tekst},
    {"name": "zmiany", "title": "Nowelizacje ustawy",
     "description": "Nowelizacje ustawy: dzień wejścia w życie, akt zmieniający (ELI), druk sejmowy i link do porównania tekstu.",
     "inputSchema": {"type": "object", "properties": {"ustawa": A_ACT, "od": A_DAY, "do": A_DAY},
                     "required": ["ustawa"]}, "fn": t_zmiany},
    {"name": "roznice", "title": "Różnice między dwoma dniami",
     "description": "Co zmieniło się w przepisach ustawy między dwoma dniami: brzmienie przed i po, dodane i uchylone jednostki.",
     "inputSchema": {"type": "object", "properties": {"ustawa": A_ACT, "od": A_DAY, "do": A_DAY},
                     "required": ["ustawa", "od"]}, "fn": t_roznice},
    {"name": "projekt", "title": "Projekt ustawy w Sejmie",
     "description": "Stan projektu ustawy: wnioskodawca, etapy prac, głosowania, weto, Dz.U. po ogłoszeniu.",
     "inputSchema": {"type": "object", "properties": {
         "druk": {"type": "string", "description": "Klucz <kadencja>-<druk>, np. 10-3293 (sam numer = bieżąca kadencja)"}},
         "required": ["druk"]}, "fn": t_projekt},
    {"name": "szukaj", "title": "Szukaj w tekście ustawy",
     "description": "Przepisy ustawy zawierające szukaną frazę, z linkiem do każdego przepisu.",
     "inputSchema": {"type": "object", "properties": {
         "ustawa": A_ACT, "fraza": {"type": "string", "description": "Szukana fraza"}, "dzien": A_DAY,
         "max": {"type": "integer", "description": "Ile trafień najwyżej (domyślnie 20)"}},
         "required": ["ustawa", "fraza"]}, "fn": t_szukaj},
]


def call(d: Data, name: str, args: dict) -> dict:
    tool = next((t for t in TOOLS if t["name"] == name), None)
    if not tool:
        return {"content": [{"type": "text", "text": f"Nie ma narzędzia „{name}”."}], "isError": True}
    try:
        return {"content": [{"type": "text", "text": tool["fn"](d, args or {})}]}
    except Err as e:
        return {"content": [{"type": "text", "text": str(e)}], "isError": True}
    except Exception as e:  # noqa: BLE001
        return {"content": [{"type": "text", "text": f"Nie udało się odczytać danych: {e}"}], "isError": True}


def handle(d: Data, msg: dict) -> Optional[dict]:
    """Jedna wiadomość JSON-RPC. None = powiadomienie, na które się nie odpowiada."""
    method, mid = msg.get("method"), msg.get("id")
    if method == "initialize":
        res = {"protocolVersion": PROTOCOL, "capabilities": {"tools": {}},
               "serverInfo": {"name": NAME, "version": VERSION},
               "instructions": "Prawo polskie z Lewo: teksty ustaw z historią zmian i przebieg prac w Sejmie. "
                               "Każda odpowiedź ma link do strony; tekst jest nieurzędowy."}
    elif method in ("notifications/initialized", "notifications/cancelled"):
        return None
    elif method == "ping":
        res = {}
    elif method == "tools/list":
        res = {"tools": [{k: v for k, v in t.items() if k != "fn"} for t in TOOLS]}
    elif method == "tools/call":
        p = msg.get("params") or {}
        res = call(d, p.get("name") or "", p.get("arguments") or {})
    else:
        return {"jsonrpc": "2.0", "id": mid, "error": {"code": -32601, "message": f"Nieznana metoda: {method}"}}
    if mid is None:
        return None
    return {"jsonrpc": "2.0", "id": mid, "result": res}


def serve(source: str = SITE, stdin=None, stdout=None) -> int:
    d = Data(source)
    stdin, stdout = stdin or sys.stdin, stdout or sys.stdout
    for line in stdin:
        line = line.strip()
        if not line:
            continue
        try:
            msg = json.loads(line)
        except json.JSONDecodeError:
            out = {"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": "Nie JSON"}}
            stdout.write(json.dumps(out, ensure_ascii=False) + "\n")
            stdout.flush()
            continue
        res = handle(d, msg)
        if res is not None:
            stdout.write(json.dumps(res, ensure_ascii=False) + "\n")
            stdout.flush()
    return 0
