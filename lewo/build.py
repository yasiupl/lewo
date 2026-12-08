"""Builder historii prawa: deterministyczne commity w gałęzi `prawo`.

Model zdarzeń (wszystkie akty w jednym repo, jedna oś czasu):
  * baza      – tekst jednolity obowiązujący w dniu startu (np. 13.11.2023) dla każdego aktu,
  * nowelizacja – akt zmieniający w dniu wejścia w życie: JEDEN commit zmienia wszystkie
                  akty, które ta nowelizacja zmienia (jak w Dzienniku Ustaw),
  * punkt kontrolny – kolejny tekst jednolity: commit "rebase" na tekst urzędowy; jego diff
                  to błąd rekonstrukcji (metryka jakości parsera).

Reguła włączenia nowelizacji do t.j. T: ogłoszona przed obwieszczeniem T i weszła w życie
najpóźniej w dniu obwieszczenia. Pozostałe są (ponownie) nakładane po T.

Deterministyczność: data autora/committera = data zdarzenia (północ, Europe/Warsaw),
stały autor/committer, opis bez znaczników czasu builda. Metadane builda -> git notes.
"""
from __future__ import annotations

import copy
import dataclasses
import datetime as dt
import hashlib
import json
import os
import pathlib
import re
import subprocess
import sys
import time
import traceback
from typing import Optional
from zoneinfo import ZoneInfo

from . import eli, latex, nested
from .apply import apply_all
from .model import Unit
from .parser import AmendmentParser
from .textify import text_to_lines
from .tree import parse_units, render as render_txt, render_unit, split_glued
from .textify import html_id_to_address
from .parser import parse_address
from .model import Address, Operation, OpKind, UnitType
from .versions import verify, Version
from .entry import parse_entry

PARSER_VERSION = "0.2.0"
TZ = ZoneInfo("Europe/Warsaw")
# git nie zapisze daty sprzed epoki Uniksa: Kodeks rodzinny i opiekuńczy wszedł w życie 1.01.1965, a jego
# bazą jest tekst ogłoszony. Taki commit dostaje datę 1.01.1970, a prawdziwą – trailer Data-zdarzenia.
GIT_MIN_DATE = dt.datetime(1970, 1, 1, 12, tzinfo=TZ)
DASHES = re.compile(r"[‐‑‒–—-]")


PHASES: dict[str, float] = {}


class phase:
    """Prosty licznik czasu faz builda – pokazuje, co wydłuża nocną przebudowę historii.
    Nazwa z dwóch spacji na początku to rozbicie fazy nadrzędnej (nie wchodzi do sumy)."""

    def __init__(self, name: str):
        self.name = name

    def __enter__(self):
        self.t = time.monotonic()
        return self

    def __exit__(self, *exc):
        PHASES[self.name] = PHASES.get(self.name, 0.0) + time.monotonic() - self.t
        return False


def phases_summary(total: float) -> str:
    """Udział faz w rzeczywistym czasie builda; 'reszta' to czas poza licznikami."""
    total = max(total, 1e-9)
    top = {k: v for k, v in PHASES.items() if not k.startswith("  ")}
    parts = [f"{k} {v / 60:.1f} min ({100 * v / total:.0f}%)"
             for k, v in sorted(top.items(), key=lambda kv: -kv[1])]
    rest = max(total - sum(top.values()), 0.0)
    parts.append(f"reszta {rest / 60:.1f} min ({100 * rest / total:.0f}%)")
    sub = [f"{k.strip()} {v / 60:.1f} min" for k, v in
           sorted(((k, v) for k, v in PHASES.items() if k.startswith("  ")), key=lambda kv: -kv[1])]
    return (f"czas: {total / 60:.1f} min – " + ", ".join(parts)
            + (" | w tym z parsowania: " + ", ".join(sub) if sub else ""))


def norm_title(s: str) -> str:
    s = DASHES.sub(" ", s)
    s = re.sub(r"\s+", " ", s).strip().rstrip(".")
    return s.lower()


def signature(title: str) -> str:
    """'Ustawa z dnia 26 lipca 1991 r. o podatku …' -> 'z dnia 26 lipca 1991 r. o podatku …'."""
    t = norm_title(title)
    m = re.search(r"z dnia .*", t)
    return m.group(0) if m else t


@dataclasses.dataclass
class ActState:
    eli: str
    title: str
    sig: str
    path: str
    root: Unit
    base_tj: str


@dataclasses.dataclass
class Event:
    date: str
    kind: str            # base | amend | checkpoint
    eli: str             # akt zmieniający albo t.j.
    title: str
    acts: list[str]      # ELI aktów pierwotnych, których dotyczy
    announced: str = ""


# ------------------------------------------------------------------ git

class Git:
    def __init__(self, path: pathlib.Path):
        self.path = path

    def run(self, *args, env=None, input=None) -> str:
        e = dict(os.environ)
        if env:
            e.update(env)
        r = subprocess.run(["git", "-C", str(self.path), *args], capture_output=True, text=True, env=e, input=input)
        if r.returncode != 0:
            raise RuntimeError(f"git {' '.join(args)}: {r.stderr.strip()}")
        return r.stdout.strip()

    def commit(self, message: str, date: str, author: str, allow_empty: bool = True) -> str:
        d = dt.datetime.fromisoformat(date).replace(tzinfo=TZ)
        if d < GIT_MIN_DATE:
            message = message.rstrip("\n") + f"\nData-zdarzenia: {d.date().isoformat()}\n"
            d = GIT_MIN_DATE
        stamp = d.strftime("%Y-%m-%dT%H:%M:%S%z")
        env = {
            "GIT_AUTHOR_NAME": author, "GIT_AUTHOR_EMAIL": "akty@lewo.invalid", "GIT_AUTHOR_DATE": stamp,
            "GIT_COMMITTER_NAME": "lewo-bot", "GIT_COMMITTER_EMAIL": "bot@lewo.invalid", "GIT_COMMITTER_DATE": stamp,
        }
        self.run("add", "-A")
        args = ["commit", "-q", "--no-gpg-sign", "-F", "-"]
        if allow_empty:
            args.append("--allow-empty")
        self.run(*args, env=env, input=message)
        return self.run("rev-parse", "HEAD")

    BOT = {"GIT_AUTHOR_NAME": "lewo-bot", "GIT_AUTHOR_EMAIL": "bot@lewo.invalid",
           "GIT_COMMITTER_NAME": "lewo-bot", "GIT_COMMITTER_EMAIL": "bot@lewo.invalid"}

    def note(self, sha: str, data: dict) -> None:
        # Notatka dostaje tożsamość bota i datę commitu, który opisuje: ref notes jest wtedy
        # deterministyczny tak jak historia i nie zależy od konfiguracji git na maszynie.
        stamp = self.run("show", "-s", "--format=%cI", sha)
        env = {**self.BOT, "GIT_AUTHOR_DATE": stamp, "GIT_COMMITTER_DATE": stamp}
        self.run("notes", "--ref=lewo", "add", "-f", "-F", "-", sha, env=env,
                 input=json.dumps(data, ensure_ascii=False, indent=1, sort_keys=True))

    def tag(self, name: str, sha: str) -> None:
        self.run("tag", "-f", name, sha)


# ------------------------------------------------------------------ poprzednia historia (build przyrostowy)

@dataclasses.dataclass
class PrevCommit:
    """Jedno zdarzenie z gotowej gałęzi `prawo`: skąd wziąć tekst aktów, bez ponownego parsowania."""
    sha: str
    date: str
    kind: str
    eli: str
    title: str
    acts: list[str]
    announced: str
    msg: str
    note: dict


KIND_OF_TYPE = {"tekst-ogloszony": "base", "tekst-jednolity": "checkpoint",
                "brzmienie-odroczone": "future", "nowelizacja": "amend"}
RX_TRAILER = re.compile(r"^([A-Z][A-Za-z-]*): (.*)$")
RX_TEX_TITLE = re.compile(r"\\akt\{[^}]*\}\{(.*)\}")


def msg_trailers(body: str) -> dict:
    out = {}
    for line in body.splitlines():
        m = RX_TRAILER.match(line.strip())
        if m:
            out[m.group(1)] = m.group(2).strip()
    return out


def read_prev(path: pathlib.Path, acts: set[str], log=print) -> list[PrevCommit]:
    """Zdarzenia z gałęzi `prawo` w podanym repo, razem z notatkami builda (refs/notes/lewo)."""
    g = Git(path)
    try:
        g.run("rev-parse", "--verify", "prawo")
    except RuntimeError as e:
        raise RuntimeError(f"{path}: brak gałęzi prawo do ponownego użycia ({e})") from None
    raw = g.run("log", "--reverse", "--notes=lewo", "--format=%H%x1f%ad%x1f%B%x1f%N%x1e", "--date=short", "prawo")
    out, no_note = [], 0
    for chunk in raw.split("\x1e"):
        if not chunk.strip():
            continue
        sha, date, body, note_raw = chunk.strip("\n").split("\x1f", 3)
        t = msg_trailers(body)
        if not t.get("Typ") or not t.get("Akty"):
            continue
        paras = body.strip().split("\n\n")
        kind = "base" if paras[0].startswith("Baza:") else KIND_OF_TYPE.get(t["Typ"], "amend")
        keep = [a for a in (x.strip() for x in t["Akty"].split(",")) if a in acts]
        if not keep:
            continue
        note_raw = note_raw.strip()
        if not note_raw:
            no_note += 1
        try:
            note = json.loads(note_raw) if note_raw else {}
        except json.JSONDecodeError:
            note = {}
        out.append(PrevCommit(sha=sha, date=t.get("Data-zdarzenia") or date, kind=kind, eli=t.get("ELI", ""),
                              title=paras[1] if len(paras) > 1 else "", acts=keep, announced=t.get("Ogloszono", ""),
                              msg=body.rstrip("\n") + "\n", note=note))
    if no_note:
        log(f"  ! poprzednia historia: {no_note} commitów bez notatki builda "
            f"(czy pobrano refs/notes/lewo?) – zabraknie w nich metryk jakości")
    log(f"  poprzednia historia: {len(out)} zdarzeń dla {len({a for c in out for a in c.acts})} aktów")
    return out


class Blobs:
    """Pliki z poprzedniej historii – jeden proces `git cat-file --batch` na cały build."""

    def __init__(self, path: pathlib.Path):
        self.proc = subprocess.Popen(["git", "-C", str(path), "cat-file", "--batch"],
                                     stdin=subprocess.PIPE, stdout=subprocess.PIPE)

    def text(self, sha: str, path: str) -> str:
        assert self.proc.stdin and self.proc.stdout
        self.proc.stdin.write(f"{sha}:{path}\n".encode())
        self.proc.stdin.flush()
        head = self.proc.stdout.readline().decode().split()
        if len(head) < 3:
            raise KeyError(f"{sha}:{path}: {' '.join(head) or 'brak odpowiedzi git cat-file'}")
        size, buf = int(head[2]), bytearray()
        while len(buf) < size + 1:
            part = self.proc.stdout.read(size + 1 - len(buf))
            if not part:
                break
            buf += part
        return bytes(buf[:size]).decode("utf-8")

    def close(self) -> None:
        if self.proc.stdin:
            self.proc.stdin.close()
        self.proc.wait(timeout=30)


def replay_report(report: dict, a: str, ev: Event, title: str, nentry: dict) -> None:
    """Raport (metryki jakości) dla aktu wziętego z poprzedniej historii – z notatki tamtego commita."""
    r = report["acts"].setdefault(a, {"title": title, "base": "", "checkpoints": [], "amendments": []})
    if ev.kind == "base":
        r["base"] = ev.eli
    elif ev.kind == "checkpoint" and "score" in nentry:
        r["checkpoints"].append({"tj": ev.eli, "date": ev.date, "mismatch": nentry.get("mismatch_units", 0),
                                 "units": nentry.get("units", 0), "score": nentry.get("score")})
    elif ev.kind == "amend":
        r["amendments"].append({"eli": ev.eli, "date": ev.date, "ops": nentry.get("ops", 0),
                                **{k: nentry.get(k, 0) for k in ("ok", "fuzzy", "conflict", "skip")},
                                "source": nentry.get("source", "?"), "unparsed": len(nentry.get("unparsed", [])),
                                "nested": len(nentry.get("nested", []))})


# ------------------------------------------------------------------ dane

def act_file(eli_id: str) -> str:
    return eli_id + ".tex"


def load_tj_tree(tj_eli: str, futures: list | None = None, ref: Unit | None = None) -> Unit:
    meta = eli.act(tj_eli)
    kind, data = eli.act_text(tj_eli, meta)
    original = meta.get("type") != "Obwieszczenie"     # tekst ogłoszony aktu (baza bez t.j.), nie obwieszczenie
    lines = text_to_lines(kind, data, obwieszczenie=not original, futures=futures, asof=meta.get("announcementDate"))
    if kind == "pdf" and not original:
        lines = strip_obwieszczenie(lines)
    root = Unit(seg=None)
    root.children = parse_units(lines)
    split_glued(root)
    if kind == "pdf":
        drop_future_twins(root, ref)
    return root


def drop_future_twins(u: Unit, ref: Unit | None = None) -> int:
    """PDF tekstu jednolitego podaje dwa brzmienia jednostki pod tym samym oznaczeniem: obowiązujące w dniu t.j.
    i przyszłe (§ 106a ZTP). Zostaje jedno: najbliższe rekonstrukcji `ref` (jeśli jest), inaczej pierwsze.
    Zmiany przyszłe przychodzą z ustaw zmieniających."""
    import difflib
    # bliźniaki stoją obok siebie; to samo oznaczenie w innym miejscu (np. art. 110 w dwóch rozdziałach) zostaje
    groups: list[list] = []
    for c in u.children:
        if (c.seg is not None and c.seg.type not in (UnitType.TIR, UnitType.TIR2) and groups
                and groups[-1][0].seg == c.seg and not c.heading):
            groups[-1].append(c)
        else:
            groups.append([c])
    drop: set = set()
    for cs in groups:
        seg = cs[0].seg
        if len(cs) < 2:
            continue
        keep = cs[0]
        r = ref.find(seg) if ref is not None else None
        if r is not None:
            mine = "\n".join(render_unit(r))
            keep = max(cs, key=lambda c: difflib.SequenceMatcher(None, mine, "\n".join(render_unit(c))).ratio())
        drop.update(id(c) for c in cs if c is not keep)
    u.children = [c for c in u.children if id(c) not in drop]
    return len(drop) + sum(drop_future_twins(c, ref.find(c.seg) if ref is not None and c.seg is not None else None)
                           for c in u.children)


def future_ops(futures: list, source: str) -> list[tuple[str, list[Operation]]]:
    """Brzmienia odroczone z t.j. -> operacje 'nadaj brzmienie' w dniu wejścia w życie."""
    out: dict[str, list[Operation]] = {}
    for date, hid, lines, *rest in futures:
        if not date:
            continue
        addr = parse_address(html_id_to_address(hid)).addr
        if not addr.segs:
            continue
        src = rest[1] if len(rest) > 1 else ""
        if rest and rest[0] == "nowa":
            op = Operation(OpKind.INSERT_UNIT, target=addr.parent(), new="\n".join(lines), new_units=[addr.last],
                           source_ref=f"jednostka dodana w t.j. {source} ({hid})",
                           source_text=f"{source}: {addr} – wejdzie w życie z dniem {date}", parser="tj-future")
        else:
            op = Operation(OpKind.REPLACE_UNIT, target=addr, new="\n".join(lines),
                           source_ref=f"brzmienie odroczone w t.j. {source} ({hid})",
                           source_text=f"{source}: {addr} – wejdzie w życie z dniem {date}", parser="tj-future")
        op.rule = "brzmienie_odroczone"
        op.parser = f"tj-future:{src}" if src else "tj-future"
        out.setdefault(date, []).append(op)
    return sorted(out.items())


def graft_current(official: Unit, ours: Unit, futures: list) -> int:
    """Jednostki, które t.j. podaje tylko w brzmieniu przyszłym (§ 106a ZTP), bierzemy z rekonstrukcji:
    w dniu t.j. obowiązuje jeszcze brzmienie dotychczasowe."""
    from .apply import TargetNotFound, locate
    n = 0
    for date, hid, lines, *kind in futures:
        if not kind or kind[0] != "zmieniona":
            continue
        addr = parse_address(html_id_to_address(hid)).addr
        if not addr.segs:
            continue
        try:
            mine = locate(ours, addr)
            parent = locate(official, addr.parent()) if len(addr.segs) > 1 else official
        except TargetNotFound:
            continue
        i = parent.index_of(addr.last)
        if i >= 0:
            heading = parent.children[i].heading
            parent.children[i] = copy.deepcopy(mine)
            parent.children[i].heading = heading
            n += 1
    return n


def mask_pending(official: Unit, ours: Unit, ops: list) -> int:
    """Tekst jednolity zawiera już zmiany, które wejdą w życie po jego dniu (§ 106a ZTP). Dla jednostek, których
    dotyczą takie zmiany z kolejki, porównujemy i przyjmujemy brzmienie obowiązujące: jednostkę dodaną
    usuwamy z t.j., jednostkę zmienioną bierzemy z rekonstrukcji."""
    from .apply import TargetNotFound, locate

    def find(root: Unit, addr: Address):
        try:
            return locate(root, addr)
        except TargetNotFound:
            return None
    n = 0
    for op in ops:
        if op.kind is OpKind.INSERT_UNIT:
            for seg in op.new_units:
                addr = op.target.child(seg)
                parent = find(official, op.target) if op.target.segs else official
                if parent is not None and parent.find(seg) is not None and find(ours, addr) is None:
                    parent.children = [c for c in parent.children if c.seg != seg]
                    n += 1
        elif op.target.segs and op.kind in (OpKind.REPLACE_UNIT, OpKind.REPLACE_TEXT, OpKind.DELETE_TEXT,
                                            OpKind.INSERT_TEXT, OpKind.REPLACE_PUNCT, OpKind.REPEAL_UNIT):
            mine = find(ours, op.target)
            parent = find(official, op.target.parent()) if len(op.target.segs) > 1 else official
            if mine is None or parent is None:
                continue
            i = parent.index_of(op.target.last)
            if i >= 0 and render_unit(parent.children[i]) != render_unit(mine):
                heading = parent.children[i].heading
                parent.children[i] = copy.deepcopy(mine)
                parent.children[i].heading = heading
                n += 1
    return n


def _op_addresses(op: Operation) -> list[Address]:
    """Jednostki, których dotyczy operacja; przy dodaniu – adresy dodawanych jednostek."""
    if op.kind is OpKind.INSERT_UNIT and op.new_units:
        return [op.target.child(s) for s in op.new_units]
    return [op.target]


def _same_article(a: Operation, b: Operation) -> bool:
    arts = lambda op: {x.segs[0] for x in _op_addresses(op) if x.segs}
    return bool(arts(a) & arts(b))


def _related(a: Operation, b: Operation) -> bool:
    for x in _op_addresses(a):
        for y in _op_addresses(b):
            n = min(len(x.segs), len(y.segs))
            if n > 0 and x.segs[:n] == y.segs[:n]:
                return True
    return False


def strip_obwieszczenie(lines: list[str]) -> list[str]:
    """W PDF t.j. treść ustawy zaczyna się po obwieszczeniu (§ 1 i § 2 z cytatami przepisów).
    Początek = pierwszy 'Art. 1.' / 'DZIAŁ I' / 'Rozdział 1' po 'nie obejmuje', przed którym
    wszystkie cytaty „…” obwieszczenia są zamknięte."""
    # podpis obwieszczenia („Marszałek Sejmu: …”) kończy obwieszczenie także wtedy, gdy cudzysłowy cytowanych
    # przepisów w PDF są przestawione i bilans „…” zawodzi
    sig = next((i for i, l in enumerate(lines[: max(len(lines) // 2, 1)]) if "Marszałek Sejmu" in l), None)
    if sig is not None:
        return lines[sig + 1:]
    rx = re.compile(r"^(Art\.\s*1\.|DZIAŁ\s+I\b|Dział\s+I\b|Rozdział\s+1\b|KSIĘGA\s+PIERWSZA|TYTUŁ\s+I\b)")
    k = next((i for i, l in enumerate(lines) if "nie obejmuje" in l), 0)
    bal = 0
    for i, l in enumerate(lines):
        if i >= k and bal <= 0 and rx.match(l):
            return lines[i:]
        if i >= k:
            bal += l.count("„") - l.count("”")
    for i, l in enumerate(lines):
        if "Załącznik do obwieszczenia" in l:
            return lines[i + 1:]
    return lines


PDF_SINGLE_COLUMN_FROM = "2012-01-01"   # od 2012 r. Dziennik Ustaw jest wydawany w postaci elektronicznej, jednołamowo
LOOKBACK_DAYS = 730   # nowelizacje ogłoszone do 2 lat przed bazą mogą mieć późniejsze daty częściowe


def collect_events(act_eli: str, start: str, until: str) -> tuple[dict, list[Event]]:
    meta = eli.act(act_eli)
    tjs = []
    for r in eli.refs(meta, "Inf. o tekście jednolitym"):
        m = eli.act(r["id"])
        if not m.get("textHTML") and m["announcementDate"] < PDF_SINGLE_COLUMN_FROM:
            # Dziennik Ustaw do 2011 r. był składany w dwóch łamach, a jego PDF ma kodowanie znaków Mac CE;
            # tekst z takiego PDF jest nieczytelny, więc nie jest ani bazą, ani punktem kontrolnym
            print(f"  pomijam t.j. {r['id']}: tylko PDF w układzie dwułamowym")
            continue
        tjs.append((m["announcementDate"], r["id"], m))
    tjs.sort()
    base = [t for t in tjs if t[0] <= start]
    base = base[-1] if base else None
    events: list[Event] = []
    if base is None:
        # brak tekstu jednolitego przed startem: bazą jest tekst ogłoszony aktu w dniu wejścia w życie
        d0 = meta.get("entryIntoForce") or meta.get("announcementDate")
        if not d0:
            raise LookupError(f"{act_eli}: brak tekstu jednolitego przed {start} i daty wejścia w życie")
        base = (d0, act_eli, meta)
    events.append(Event(base[0], "base", base[1], base[2]["title"], [act_eli], base[0]))
    for d, tid, m in tjs:
        if d > base[0] and d <= until:
            events.append(Event(d, "checkpoint", tid, m["title"], [act_eli], d))
    horizon = (dt.date.fromisoformat(base[0]) - dt.timedelta(days=LOOKBACK_DAYS)).isoformat()
    for r in eli.refs(meta, "Akty zmieniające"):
        d = r.get("date") or ""
        if not r["id"].startswith("DU/") or not d or d > until:
            continue
        try:
            m = eli.act(r["id"])
        except Exception as e:  # noqa: BLE001
            print(f"  ! {r['id']}: nie pobrano metadanych ({e}) – pomijam")
            continue
        prom = m.get("promulgation") or m.get("announcementDate") or ""
        if d > base[0] or (prom and prom >= horizon):
            ev = Event(d, "amend-candidate", r["id"], m["title"], [act_eli], m.get("announcementDate", ""))
            ev.promulgation = prom  # type: ignore[attr-defined]
            events.append(ev)
    return meta, events


# ------------------------------------------------------------------ build

def _trim_memory() -> None:
    """Oddaj systemowi zwolnioną pamięć (glibc trzyma ją po dużych PDF-ach i drzewach)."""
    import gc
    gc.collect()
    try:
        import ctypes
        ctypes.CDLL("libc.so.6").malloc_trim(0)
    except Exception:  # noqa: BLE001
        pass


def _rss_mb() -> int:
    try:
        import resource
        return resource.getrusage(resource.RUSAGE_SELF).ru_maxrss // 1024
    except Exception:  # noqa: BLE001
        return 0


def amend_ops(amend_eli: str, parser_cache: dict):
    if amend_eli in parser_cache:
        return parser_cache[amend_eli]
    meta = eli.act(amend_eli)
    with phase("  tekst nowelizacji"):
        kind, data = eli.act_text(amend_eli, meta)
        lines = text_to_lines(kind, data)
    try:
        # nowelizacja nowelizacji (§ 91 ZTP): tekst ustawy zmieniającej w brzmieniu nadanym późniejszymi ustawami
        with phase("  nowelizacje nowelizacji"):
            lines, patched_by = nested.patch(amend_eli, lines)
    except Exception as e:  # noqa: BLE001
        patched_by = [{"error": f"{type(e).__name__}: {e}"}]
    with phase("  parser zmian"):
        p = AmendmentParser()
        act = p.parse("\n".join(lines), meta["title"])
        act.patched_by = patched_by
        rules = parse_entry(lines, meta.get("promulgation") or meta.get("announcementDate"))
    parser_cache[amend_eli] = (act, p.unparsed, kind, rules)
    return parser_cache[amend_eli]


def ops_for(act, sig: str):
    out = []
    keys = []
    for key, ops in act.targets.items():
        if sig in norm_title(key):
            out += ops
            keys.append(key)
    return out, keys


def subject(title: str) -> str:
    """Przedmiot ustawy bez daty: 'o podatku od towarów i usług'."""
    t = re.sub(r"\(.*", "", signature(title))
    m = re.search(r"\br\.\s+(.*)$", t)
    return (m.group(1) if m else t).strip()


def act_findings(act, unparsed, sig: str, subj: str) -> dict:
    """Dla jednego zmienianego aktu: przepisy nierozpoznane przez parser oraz zmiany ustaw zmieniających
    ten akt, które jeszcze nie weszły w życie (nowelizacja nowelizacji) – tych build nie nakłada."""
    refs = [r for k, rs in act.target_refs.items() if sig in norm_title(k) for r in rs]
    own = [u.__dict__ for u in unparsed if any(u.ref == r or u.ref.startswith(r + " ") for r in refs)]
    nested = []
    for k, ops in act.targets.items():
        t = norm_title(k)
        if sig not in t and "o zmianie ustaw" in t and subj and subj in t:
            nested.append({"target": k, "refs": act.target_refs.get(k, []), "ops": len(ops), "applied": True})
    out = {}
    if own:
        out["unparsed"] = own[:30]
    if nested:
        out["nested"] = nested
    return out


def unit_errors(ours: Unit, official: Unit) -> tuple[int, int, list]:
    a = Version("x", None, ours, "reconstructed")
    b = Version("x", None, official, "consolidated")
    mm = verify(a, b)
    total = len({k for k in set(_keys(ours)) | set(_keys(official)) if not k.startswith("/zal-")})
    return len(mm), total, mm


def _keys(u: Unit, prefix=""):
    for c in u.children:
        k = f"{prefix}/{c.seg.type.value}-{c.seg.num}"
        yield k
        yield from _keys(c, k)


def build(acts: list[str], start: str, until: str, repo: pathlib.Path, report_path: Optional[pathlib.Path] = None,
          log=print, reuse: Optional[pathlib.Path] = None, add: Optional[list[str]] = None) -> dict:
    repo.mkdir(parents=True, exist_ok=True)
    PHASES.clear()                  # licznik faz liczy ten build, nie sumę buildów w procesie
    t_build = time.monotonic()
    eli.TRACKED.update(acts)        # metadane śledzonych aktów odświeżane w CI (lista aktów zmieniających)
    git = Git(repo)
    if not (repo / ".git").exists():
        git.run("init", "-q", "-b", "prawo")
    # Bez automatycznego gc/maintenance: git od 2.54 uruchamia je w tle po commitach, a przy tysiącach
    # commitów w jednym buildzie potrafi usunąć świeże obiekty („invalid object … Error building trees”).
    for k, v in (("gc.auto", "0"), ("maintenance.auto", "false"), ("core.logAllRefUpdates", "false")):
        git.run("config", k, v)
    (repo / "lewo.cls").write_text(latex.LEWO_CLS, encoding="utf-8")
    (repo / "README.md").write_text(README, encoding="utf-8")

    # ---- build przyrostowy: akty już zbudowane wracają z gotowych commitów, bez pobierania i parsowania
    prev_commits: list[PrevCommit] = []
    replay_set: set[str] = set()
    blobs: Optional[Blobs] = None
    if reuse:
        with phase("odczyt poprzedniej historii"):
            prev_commits = read_prev(reuse, set(acts), log=log)
        in_prev = {a for c in prev_commits for a in c.acts}
        again = {a for a in (add or []) if a in in_prev}
        replay_set = in_prev - set(add or [])
        blobs = Blobs(reuse)
        new = [a for a in acts if a not in in_prev]
        log(f"  przeliczane od nowa: {len(acts) - len(replay_set)} aktów"
            + (f" (nowe: {', '.join(new)})" if new else "")
            + (f" (na żądanie: {', '.join(sorted(again))})" if again else "")
            + f"; z poprzedniej historii: {len(replay_set)}")
    fresh_acts = [a for a in acts if a not in replay_set]

    states: dict[str, ActState] = {}
    all_events: list[Event] = []
    metas = {}
    states_sig = {}
    subjects = {}
    # równoległe pobranie aktów zmieniających, tekstów jednolitych i nowelizacji nowelizacji (zimny cache)
    level1 = []
    for a in fresh_acts:
        m = eli.act(a)
        level1 += [r["id"] for k in ("Akty zmieniające", "Inf. o tekście jednolitym") for r in eli.refs(m, k)
                   if (r.get("date") or "9999") >= str(int(start[:4]) - 2)]
    with phase("pobieranie"):
        eli.prefetch(level1, log=log)
    level2 = []
    for i in dict.fromkeys(level1):
        try:
            level2 += [r["id"] for r in eli.refs(eli.act(i), "Akty zmieniające")]
        except Exception:  # noqa: BLE001
            pass
    with phase("pobieranie"):
        eli.prefetch(level2, text=False, log=log)
    for a in fresh_acts:
        with phase("zdarzenia aktów"):
            meta, evs = collect_events(a, start, until)
        metas[a] = meta
        states_sig[a] = signature(meta["title"])
        subjects[a] = subject(meta["title"])
        all_events += evs
    # scalanie: jedna nowelizacja = jedno zdarzenie dla wielu aktów
    merged: dict[tuple, Event] = {}
    for e in all_events:
        k = (e.date, e.kind, e.eli)
        if k in merged:
            merged[k].acts = sorted(set(merged[k].acts + e.acts))
        else:
            merged[k] = copy.deepcopy(e)
    base_date = {a: next(e.date for e in all_events if e.kind == "base" and a in e.acts) for a in fresh_acts}
    parser_cache: dict = {}
    events = [e for e in merged.values() if e.kind != "amend-candidate"]
    for cand in [e for e in merged.values() if e.kind == "amend-candidate"]:
        try:
            with phase("parsowanie nowelizacji"):
                act_obj, unparsed, kind, rules = amend_ops(cand.eli, parser_cache)
        except Exception as ex:  # noqa: BLE001
            log(f"  ! {cand.eli}: {ex}")
            if cand.date > min(base_date[a] for a in cand.acts):
                ev = copy.deepcopy(cand); ev.kind = "amend"; ev.ops_by_act = {}  # type: ignore[attr-defined]
                ev.error = f"{type(ex).__name__}: {ex}"  # type: ignore[attr-defined]
                events.append(ev)
            continue
        groups: dict[str, dict[str, list]] = {}
        for a in cand.acts:
            ops, _ = ops_for(act_obj, states_sig[a])
            for op in ops:
                d, why = rules.date_for(op.source_ref, op.target)
                if d is None:
                    d, why = cand.date, "data z ELI (brak daty w przepisie o wejściu w życie)"
                op.effective_from = d
                if d <= base_date[a] or d > until:
                    continue
                groups.setdefault(d, {}).setdefault(a, []).append(op)
            if not ops and cand.date > base_date[a]:
                groups.setdefault(cand.date, {}).setdefault(a, [])
        dates = sorted(groups)
        for d in dates:
            ev = copy.deepcopy(cand)
            ev.kind, ev.date = "amend", d
            ev.ops_by_act = groups[d]  # type: ignore[attr-defined]
            ev.acts = sorted(groups[d])
            ev.part = (len(dates) > 1, dates.index(d) + 1, len(dates))  # type: ignore[attr-defined]
            ev.rules_main = rules.main  # type: ignore[attr-defined]
            events.append(ev)
    events = sorted(events, key=lambda e: (e.date, {"base": 0, "checkpoint": 1, "amend": 3}[e.kind], e.eli))
    # Zdarzenia aktów branych z poprzedniej historii wracają jako osobne commity – jeden do jednego z tamtymi,
    # żeby część historii, której nie przeliczamy, wyszła identyczna (pusty diff wobec poprzedniej gałęzi).
    # Nowelizacja, która zmienia i akt stary, i nowo dodany, daje wtedy dwa commity tego samego dnia; pełna
    # nocna przebudowa scala je z powrotem w jeden.
    for c in prev_commits:
        keep = [a for a in c.acts if a in replay_set]
        if not keep:
            continue
        ev = Event(c.date, c.kind, c.eli, c.title, keep, c.announced)
        ev.replay = {a: c.note.get("acts", {}).get(a, {}) for a in keep}   # type: ignore[attr-defined]
        ev.replay_sha = c.sha                                   # type: ignore[attr-defined]
        ev.msg_prev = c.msg                                     # type: ignore[attr-defined]
        ev.note_prev = c.note                                   # type: ignore[attr-defined]
        events.append(ev)
    del prev_commits

    applied_log: dict[str, list[tuple[str, str]]] = {a: [] for a in fresh_acts}   # (eli, announced)
    applied_ops: dict[str, dict[str, list]] = {a: {} for a in fresh_acts}
    report = {"parser": PARSER_VERSION, "start": start, "until": until, "acts": {}, "commits": []}
    kad_sha = None
    order = {"base": 0, "checkpoint": 1, "future": 2, "amend": 3}
    queue = sorted(events, key=lambda e: (e.date, order[e.kind], e.eli))
    n_done = 0
    _trim_memory()

    raw_cache: dict = {}

    def stale_future(src: str, op: Operation, sig: str) -> bool:
        """Zmiana przyszła z t.j. pochodzi z ustawy `src`, którą później zmieniono (nowelizacja nowelizacji):
        przed zmianą `src` dotyczyła tej jednostki, po zmianie już nie."""
        if src not in parser_cache:
            try:
                amend_ops(src, parser_cache)      # wpis mógł zostać usunięty z pamięci po ostatnim użyciu
            except Exception:  # noqa: BLE001
                return False
        if not parser_cache[src][0].patched_by:
            return False
        if not any(x.get("ok") for x in parser_cache[src][0].patched_by):
            return False
        patched, _ = ops_for(parser_cache[src][0], sig)
        if any(_related(op, o) for o in patched):
            return False
        if src not in raw_cache:
            try:
                m = eli.act(src)
                k, data = eli.act_text(src, m)
                raw_cache[src] = AmendmentParser().parse("\n".join(text_to_lines(k, data)), m["title"])
            except Exception:  # noqa: BLE001
                raw_cache[src] = None
        if raw_cache[src] is None:
            return False
        raw, _ = ops_for(raw_cache[src], sig)
        return any(_related(op, o) for o in raw)

    def schedule_futures(a: str, futures: list, source: str, after: str):
        """Brzmienia odroczone z t.j. w dniu wejścia w życie. Data z odnośnika t.j. bywa nieaktualna (termin
        przesunięty później ustawą zmieniającą ustawę zmieniającą), więc gdy w kolejce jest nowelizacja ogłoszona
        przed t.j., która zmienia tę samą jednostkę, bierzemy jej datę."""
        nonlocal queue
        queue = [e for e in queue if not (e.kind == "future" and a in e.acts)]
        pending = [e for e in queue if e.kind == "amend" and a in e.acts and e.date > after
                   and (e.announced or "") <= after]
        by_date: dict[str, list] = {}
        for date, ops in future_ops(futures, source):
            for op in ops:
                src = op.parser.split(":", 1)[1] if ":" in op.parser else ""
                cands = [e.date for e in pending if any(_related(op, o) for o in getattr(e, "ops_by_act", {}).get(a, []))]
                if not cands and src and stale_future(src, op, states_sig[a]):
                    continue   # ustawę źródłową zmieniono przed wejściem w życie i ta zmiana z niej wypadła (§ 91 ZTP)
                d = min(cands, key=lambda x: abs(dt.date.fromisoformat(x) - dt.date.fromisoformat(date))) if cands else date
                if d != date:
                    op.source_text += f" (termin wg nowelizacji: {d})"
                by_date.setdefault(d, []).append(op)
        for date, ops in sorted(by_date.items()):
            if after < date <= until:
                ev = Event(date, "future", source, f"Brzmienia odroczone z tekstu jednolitego {display(source)}",
                           [a], "")
                ev.ops = ops  # type: ignore[attr-defined]
                queue.append(ev)
        queue.sort(key=lambda e: (e.date, order[e.kind], e.eli))

    while queue:
        ev = queue.pop(0)
        note = {"parser": PARSER_VERSION, "kind": ev.kind, "eli": ev.eli, "acts": {}}
        # akty z poprzedniej historii: tekst wprost z tamtego commita, metryki z tamtej notatki
        rep: dict = getattr(ev, "replay", {})
        for a, nentry in rep.items():
            with phase("odtworzone teksty"):
                text = blobs.text(ev.replay_sha, act_file(a))  # type: ignore[union-attr]
                p = repo / act_file(a)
                p.parent.mkdir(parents=True, exist_ok=True)
                p.write_text(text, encoding="utf-8")
            note["acts"][a] = nentry
            m = RX_TEX_TITLE.search(text)
            replay_report(report, a, ev, latex.unesc(m.group(1)) if m else a, nentry)
        if rep and getattr(ev, "msg_prev", "") and not any(a in states for a in ev.acts):
            # całe zdarzenie wraca z poprzedniej historii: nic nie parsujemy, opis bierzemy tamten
            msg = re.sub(r"(?m)^Akty: .*$", "Akty: " + ", ".join(ev.acts), ev.msg_prev)
            msg = re.sub(r"(?m)^Data-zdarzenia: .*\n?", "", msg)   # dopisze ją z powrotem Git.commit
            note = {**{k: v for k, v in getattr(ev, "note_prev", {}).items() if k != "acts"},
                    "acts": note["acts"]}
        elif ev.kind == "base":
            for a in ev.acts:
                if a in rep:
                    continue
                futures: list = []
                root = load_tj_tree(ev.eli, futures)
                m = metas[a]
                states[a] = ActState(a, m["title"].rstrip("."), signature(m["title"]), act_file(a), root, ev.eli)
                _write(repo, states[a])
                note["acts"][a] = {"units": sum(1 for _ in _keys(root)), "deferred_versions": len(futures)}
                report["acts"].setdefault(a, {"title": m["title"], "base": ev.eli, "checkpoints": [], "amendments": []})
                schedule_futures(a, futures, ev.eli, ev.date)
            orig = ev.eli in ev.acts
            msg = (f"Baza: {'tekst ogłoszony' if orig else 'tekst jednolity'} {display(ev.eli)}\n\n{ev.title}\n\n"
                   f"ELI: {ev.eli}\nTyp: {'tekst-ogloszony' if orig else 'tekst-jednolity'}\nAkty: {', '.join(ev.acts)}\n")
        elif ev.kind == "checkpoint":
            for a in ev.acts:
                if a not in states:
                    continue
                futures = []
                try:
                    with phase("punkty kontrolne"):
                        official = load_tj_tree(ev.eli, futures, states[a].root)
                    if sum(1 for _ in _keys(official)) < 0.5 * sum(1 for _ in _keys(states[a].root)):
                        raise ValueError("tekst jednolity wczytany niekompletnie (za mało jednostek)")
                except Exception as e:  # noqa: BLE001
                    log(f"  ! checkpoint {ev.eli} {a}: {e}")
                    note["acts"][a] = {"error": f"{type(e).__name__}: {e}"}
                    continue
                with phase("punkty kontrolne"):
                    grafted = graft_current(official, states[a].root, futures)
                # § 106a ZTP także bez odnośników (PDF): zmiany ogłoszone przed t.j., które wejdą w życie później
                pend = [o for e in queue if e.kind == "amend" and a in e.acts and e.date > ev.date
                        and (e.announced or "") <= ev.date for o in getattr(e, "ops_by_act", {}).get(a, [])]
                grafted += mask_pending(official, states[a].root, pend)
                with phase("punkty kontrolne"):
                    n_bad, n_all, mm = unit_errors(states[a].root, official)
                score = 1 - n_bad / max(n_all, 1)
                log(f"  checkpoint {ev.eli} {a}: zgodność {score:.1%} ({n_bad}/{n_all} jednostek różnych)")
                note["acts"][a] = {"mismatch_units": n_bad, "units": n_all, "score": round(score, 4),
                                   "sample": [dataclasses.asdict(x) for x in mm[:40]],
                                   "future_units": sum(1 for f in futures if f[3:] and f[3] != "brzmienie"),
                                   "grafted": grafted}
                report["acts"][a]["checkpoints"].append({"tj": ev.eli, "date": ev.date, "mismatch": n_bad,
                                                         "units": n_all, "score": round(score, 4)})
                states[a].root = official
                redo = [x for x, ann in applied_log[a] if ann and ann >= ev.date]
                for x in redo:
                    for ops in applied_ops[a].get(x, []):
                        states[a].root, _ = apply_all(states[a].root, ops)
                note["acts"][a]["reapplied"] = redo
                # zmiany ogłoszone przed tym t.j. nie będą już ponawiane (kolejne t.j. mają późniejsze daty)
                applied_log[a] = [(x, ann) for x, ann in applied_log[a] if ann and ann >= ev.date]
                keep = {x for x, _ in applied_log[a]}
                applied_ops[a] = {x: v for x, v in applied_ops[a].items() if x in keep}
                _write(repo, states[a])
                schedule_futures(a, futures, ev.eli, ev.date)
            msg = (f"Tekst jednolity: {display(ev.eli)} (punkt kontrolny)\n\n{ev.title}\n\n"
                   f"Diff tego commita = różnica między rekonstrukcją Lewo a tekstem urzędowym.\n\n"
                   f"ELI: {ev.eli}\nTyp: tekst-jednolity\nAkty: {', '.join(ev.acts)}\n")
        elif ev.kind == "future":
            for a in ev.acts:
                if a not in states:
                    continue
                st = states[a]
                st.root, results = apply_all(st.root, ev.ops)  # type: ignore[attr-defined]
                summ = {"ok": 0, "fuzzy": 0, "conflict": 0, "skip": 0}
                for r in results:
                    summ[r.status] += 1
                note["acts"][a] = {"source": "tj-future", "ops": len(results), **summ,
                                   "results": [{"ref": r.op.source_ref, "kind": r.op.kind.value, "rule": "brzmienie_odroczone",
                                                "target": str(r.op.target), "status": r.status,
                                                "message": r.message} for r in results]}
                _write(repo, st)
                log(f"  {ev.date} odroczone z {ev.eli} -> {a}: {summ}")
            msg = (f"Wejście w życie brzmień odroczonych z t.j. {display(ev.eli)}\n\n"
                   f"Jednostki, które tekst jednolity {display(ev.eli)} podaje w dwóch brzmieniach;\n"
                   f"brzmienie nowe obowiązuje od {ev.date}.\n\n"
                   f"ELI: {ev.eli}\nTyp: brzmienie-odroczone\nWchodzi-w-zycie: {ev.date}\nAkty: {', '.join(ev.acts)}\n")
        else:
            act_obj, unparsed, kind, rules = (None, [], "?", None)
            if getattr(ev, "error", None):
                note["error"] = ev.error
            else:
                act_obj, unparsed, kind, rules = amend_ops(ev.eli, parser_cache)
            for a in ev.acts:
                if a not in states:
                    continue
                st = states[a]
                res_summary = {"ok": 0, "fuzzy": 0, "conflict": 0, "skip": 0}
                ops = ev.ops_by_act.get(a, [])
                first_part = getattr(ev, "part", (False, 1, 1))[1] == 1
                found = act_findings(act_obj, unparsed, states_sig[a], subjects[a]) if act_obj and first_part else {}
                if ops:
                    with phase("stosowanie zmian"):
                        st.root, results = apply_all(st.root, ops)
                    for r in results:
                        res_summary[r.status] += 1
                    note["acts"][a] = {"source": kind, "ops": len(ops), **res_summary,
                                       "results": [{"ref": r.op.source_ref, "kind": r.op.kind.value, "rule": r.op.rule,
                                                    "target": str(r.op.target), "status": r.status,
                                                    "message": r.message, "effective": r.op.effective_from,
                                                    "source_text": (r.op.source_text or "")[:400]}
                                                   for r in results], **found}
                    if act_obj is not None and act_obj.patched_by:
                        note["acts"][a]["patched_by"] = act_obj.patched_by
                else:
                    note["acts"][a] = {"source": kind, "ops": 0, "unparsed": [u.__dict__ for u in unparsed][:20],
                                       **{k: v for k, v in found.items() if k != "unparsed"},
                                       "warning": None if found.get("nested") else "nie znaleziono przepisów zmieniających ten akt"}
                applied_log[a].append((ev.eli, ev.announced))
                applied_ops[a].setdefault(ev.eli, []).append(ops)
                report["acts"][a]["amendments"].append({"eli": ev.eli, "date": ev.date, "ops": len(ops),
                                                        **res_summary, "source": kind,
                                                        "unparsed": len(found.get("unparsed", [])),
                                                        "nested": len(found.get("nested", []))})
                _write(repo, st)
                log(f"  {ev.date} {ev.eli} -> {a}: {len(ops)} op. {res_summary}")
            part = getattr(ev, "part", (False, 1, 1))
            part_txt = f" (część {part[1]}/{part[2]})" if part[0] else ""
            msg = (f"{display(ev.eli)}{part_txt}: {short_title(ev.title)}\n\n{ev.title}\n\n"
                   + (f"Ta część obejmuje przepisy wchodzące w życie {ev.date}; ustawa ma {part[2]} terminy wejścia w życie.\n\n"
                      if part[0] else "")
                   + f"ELI: {ev.eli}\nTyp: nowelizacja\nWchodzi-w-zycie: {ev.date}\n"
                   f"Ogloszono: {ev.announced}\nAkty: {', '.join(ev.acts)}\n")
        with phase("commity git"):
            sha = git.commit(msg, ev.date, "Dziennik Ustaw RP")
            git.note(sha, note)
        if ev.kind == "checkpoint":
            git.tag("tj/" + ev.eli, sha)
        if ev.date <= start:
            kad_sha = sha
        report["commits"].append({"sha": sha, "date": ev.date, "kind": ev.kind, "eli": ev.eli,
                                  "title": ev.title, "acts": ev.acts})
        # ustawa zmieniająca bez kolejnych części w kolejce: zwolnij jej sparsowany tekst (w razie potrzeby
        # stale_future sparsuje go ponownie)
        if ev.kind == "amend" and ev.eli in parser_cache and not any(e.eli == ev.eli for e in queue):
            del parser_cache[ev.eli]
        n_done += 1
        if ev.kind == "checkpoint" or n_done % 100 == 0:
            _trim_memory()
            if ev.kind == "checkpoint":
                log(f"  pamięć: szczyt {_rss_mb()} MB")
    if blobs:
        blobs.close()
    # tagi kadencja/N: stan prawa w dniu pierwszego posiedzenia Sejmu N-tej kadencji
    try:
        from .sejm import terms as sejm_terms
        cs = [c for c in report["commits"] if c.get("sha")]
        for t in sejm_terms():
            d0 = str(t.get("from") or "")[:10]
            prev = [c for c in cs if c["date"] <= d0]
            if d0 and prev:
                git.tag(f"kadencja/{int(t['num'])}", prev[-1]["sha"])
                if int(t["num"]) == 10:
                    git.tag("x-kadencja", prev[-1]["sha"])
    except Exception as e:  # noqa: BLE001
        log(f"  ! tagi kadencji: {e}")
        if kad_sha:
            git.tag("x-kadencja", kad_sha)
    elapsed = time.monotonic() - t_build
    log("  " + phases_summary(elapsed))
    report["phases"] = {"razem": round(elapsed, 1), **{k.strip(): round(v, 1) for k, v in PHASES.items()}}
    if report_path:
        report_path.write_text(json.dumps(report, ensure_ascii=False, indent=1), encoding="utf-8")
    return report


def _write(repo: pathlib.Path, st: ActState) -> None:
    p = repo / st.path
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(latex.render(st.root, st.eli, st.title), encoding="utf-8")


def display(e: str) -> str:
    pub, y, p = e.split("/")
    return f"{'Dz.U.' if pub == 'DU' else 'M.P.'} {y} poz. {p}"


def short_title(t: str) -> str:
    t = re.sub(r"^Ustawa z dnia [^o]*?r\. ", "", t).rstrip(".")
    return t if len(t) <= 90 else t[:87] + "…"


README = """# Prawo – historia tekstów aktów (generowana)

Ta gałąź jest WYNIKIEM builda (`lewo build`) i jest przebudowywana od zera.
Nie edytuj jej ręcznie – zmiany w gałęzi `main` (parser, konfiguracja, poprawki).

* jeden plik `.tex` na akt, ścieżka = ELI aktu pierwotnego (np. `DU/1991/350.tex`),
* jeden commit = jedna nowelizacja w dniu wejścia w życie (data commita),
* commity „Tekst jednolity … (punkt kontrolny)” podmieniają tekst na urzędowy;
  ich diff pokazuje błąd rekonstrukcji,
* tagi `kadencja/N` – stan prawa w dniu pierwszego posiedzenia Sejmu N-tej kadencji
  (`x-kadencja` = `kadencja/10`),
* metadane builda w `git notes --ref=lewo` (`git log --notes=lewo`).

Tekst nieurzędowy. Urzędowy tekst aktów publikuje Dziennik Ustaw (dziennikustaw.gov.pl).
"""


def main(argv=None):
    import argparse
    ap = argparse.ArgumentParser(description="Lewo: budowa historii prawa")
    ap.add_argument("--acts", nargs="+", required=True)
    ap.add_argument("--start", default="2023-11-13")
    ap.add_argument("--until", default=dt.datetime.now(TZ).date().isoformat())
    ap.add_argument("--repo", default="build/prawo")
    ap.add_argument("--report", default="build/report.json")
    a = ap.parse_args(argv)
    build(a.acts, a.start, a.until, pathlib.Path(a.repo), pathlib.Path(a.report))


if __name__ == "__main__":
    main()
