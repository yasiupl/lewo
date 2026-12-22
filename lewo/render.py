"""Strony HTML generowane w buildzie (bez renderowania w przeglądarce).

Każda funkcja `page_*` zwraca gotowy dokument. Wszystkie dane z API i z repozytorium przechodzą
przez `esc` – w tekstach ustaw zdarzają się znaki <, > i &.
"""
from __future__ import annotations

import difflib
import hashlib
import html
import json
import pathlib
import re
from typing import Optional

from . import graph as G

MON = ["sty", "lut", "mar", "kwi", "maj", "cze", "lip", "sie", "wrz", "paź", "lis", "gru"]
MON_NOM = ["styczeń", "luty", "marzec", "kwiecień", "maj", "czerwiec", "lipiec", "sierpień", "wrzesień", "październik",
           "listopad", "grudzień"]
MON_GEN = ["stycznia", "lutego", "marca", "kwietnia", "maja", "czerwca", "lipca", "sierpnia", "września",
           "października", "listopada", "grudnia"]
LBL = {"zal": "Załącznik nr {}", "art": "Art. {}.", "par": "§ {}.", "ust": "{}.", "pkt": "{})", "lit": "{})",
       "tir": "–", "tir2": "– –"}
KEYW = {"zal": "załącznik nr", "art": "art.", "par": "§", "ust": "ust.", "pkt": "pkt", "lit": "lit.",
        "tir": "tiret", "tir2": "tiret"}
ST = {"ok": "zastosowano", "fuzzy": "do przeglądu", "conflict": "konflikt", "skip": "już w tekście"}
PRST = {"merged": "ogłoszona w Dzienniku Ustaw", "changes_requested": "zawetowana przez Prezydenta",
        "approved": "uchwalona, czeka na podpis", "open": "w Sejmie", "closed": "odrzucona",
        "superseded": "zastąpiona innym projektem"}
REV = {"opened": "wniósł projekt", "assign": "skierował", "comment": "rozpatrzył", "review": "zrecenzował",
       "approve": "zatwierdził", "request_changes": "zażądał zmian", "ready": "przekazał do podpisu",
       "check": "sprawdza", "close": "odrzucił", "end": ""}
GITHUB = "https://github.com/yasiupl/lewo"


# ------------------------------------------------------------------ drobne formatery
def esc(s) -> str:
    return html.escape("" if s is None else str(s), quote=True)


def fmt(d: Optional[str]) -> str:
    if not d:
        return ""
    y, m, dd = d[:10].split("-")
    return f"{int(dd)} {MON[int(m) - 1]} {y}"


def fmt_long(d: Optional[str]) -> str:
    if not d:
        return ""
    y, m, dd = d[:10].split("-")
    return f"{int(dd)} {MON_GEN[int(m) - 1]} {y} r."


def sup(s) -> str:
    return re.sub(r"\[([0-9a-z]+)\]", r"<sup>\1</sup>", esc(s))


def dzu(eli: str) -> str:
    p, y, n = eli.split("/")
    return f"{'Dz.U.' if p == 'DU' else 'M.P.'} {y} poz. {n}"


def isap(eli: str) -> str:
    p, y, n = eli.split("/")
    return f"https://isap.sejm.gov.pl/isap.nsf/DocDetails.xsp?id=W{p}{y}{int(n):07d}"


def slug(eli: str) -> str:
    return eli.replace("/", "-")


def short_name(title: str) -> str:
    t = title.lower()
    for k, v in (("o zmianie", None), ("osób fizycznych", "PIT"), ("osób prawnych", "CIT"), ("ordynacja", "Ordynacja"),
                 ("zryczałtowanym", "Ryczałt"), ("towarów i usług", "VAT"), ("krajowej administracji skarbowej", "KAS"),
                 ("postępowaniu egzekucyjnym", "Egzekucja"), ("karny skarbowy", "KKS"), ("opłacie skarbowej", "Opłata skarbowa"),
                 ("podatku akcyzowym", "Akcyza"), ("ewidencji i identyfikacji", "NIP"),
                 ("kodeks wyborczy", "Kodeks wyborczy"), ("kodeks karny", "Kodeks karny"),
                 ("prawo oświatowe", "Prawo oświatowe"), ("rodzinny i opiekuńczy", "Kodeks rodzinny")):
        if v is None:
            if t.startswith(k) or f" {k} " in t[:40]:
                break
            continue
        if k in t:
            return v
    return title[:24]


def key_label(k: str) -> str:
    out = []
    for s in k.split("/"):
        t, _, n = s.partition("-")
        out.append(f"{KEYW.get(t, t)} {n}")
    return re.sub(r"\[([0-9a-z]+)\]", r"^\1", " ".join(out))


def duration(d1: str, d2: str) -> str:
    """Czas między datami po polsku: „4 lata”, „1 rok i 4 miesiące”, „8 miesięcy”."""
    y1, m1, _ = map(int, d1[:10].split("-"))
    y2, m2, _ = map(int, d2[:10].split("-"))
    months = (y2 - y1) * 12 + (m2 - m1)
    y, m = divmod(max(months, 0), 12)
    def pl(n, one, few, many):
        return one if n == 1 else few if 2 <= n % 10 <= 4 and not 12 <= n % 100 <= 14 else many
    parts = []
    if y:
        parts.append(f"{y} {pl(y, 'rok', 'lata', 'lat')}")
    if m:
        parts.append(f"{m} {pl(m, 'miesiąc', 'miesiące', 'miesięcy')}")
    return " i ".join(parts) or "kilka dni"


def chip(cls: str, text: str, href: Optional[str] = None) -> str:
    if href:
        return f'<a class="chip {esc(cls)}" href="{esc(href)}">{esc(text)}</a>'
    return f'<span class="chip {esc(cls)}">{esc(text)}</span>'


def pct(x) -> str:
    return "–" if x is None else f"{x * 100:.1f}%".replace(".", ",")


# ------------------------------------------------------------------ układ strony
SITE_URL = "https://lewo.yasiu.pl"
DEFAULT_DESC = ("Git dla polskiego prawa: każda nowelizacja od 1991 r. jako commit, każdy projekt w Sejmie jak pull request, "
                "głosowania posłów, zamrażarka i weta prezydentów.")

def plausible_tag(script: str, base: str = "") -> str:
    """Skrypt statystyk Plausible (bez ciasteczek) w postaci z panelu Plausible: skrypt strony i plausible.init()."""
    if not script:
        return ""
    return ('\n<!-- Privacy-friendly analytics by Plausible -->'
            f'\n<script async src="{script}"></script>'
            '\n<script>\n  window.plausible=window.plausible||function(){(plausible.q=plausible.q||[]).push(arguments)},'
            'plausible.init=plausible.init||function(i){plausible.o=i||{}};\n  plausible.init()\n</script>')

NAV = [("/prawo", "Prawo", "prawo"), ("/historia", "Historia zmian", "historia"),
       ("/pr", "Projekty w Sejmie", "pr"), ("/proces", "Proces ustawodawczy", "proces"), ("/jakosc", "Jakość", "jakosc"),
       ("/o-projekcie", "O projekcie", "o-projekcie")]

THEME_ICON = ('<svg width="20" height="20" viewBox="0 0 24 24" aria-hidden="true"><path class="sun" d="M12 4V2m0 20v-2m8-8h2M2 12h2'
              'm13.66-5.66 1.41-1.41M4.93 19.07l1.41-1.41m0-11.32L4.93 4.93m14.14 14.14-1.41-1.41M12 7a5 5 0 1 0 0 10a5 5 0 0 0 0-10Z" '
              'fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round"/><path class="moon" '
              'd="M20 14.5A8 8 0 0 1 9.5 4a8 8 0 1 0 10.5 10.5Z" fill="none" stroke="currentColor" stroke-width="1.8" '
              'stroke-linejoin="round"/></svg>')


class Site:
    """Wspólny kontekst stron: wersje zasobów (do cache-bustingu), data builda."""

    def __init__(self, css: str, js: str, today: str, generated: str, start: str = "", base: str = SITE_URL,
                 plausible: str = ""):
        self.start = start
        self.base = base.rstrip("/")
        self.analytics = plausible_tag(plausible, self.base)
        from . import chrome
        k = chrome.contact()
        self.chrome_head, self.chrome_header = chrome.head_tags(), chrome.header_link(k)
        self.chrome_footer, self.chrome_fab = chrome.footer_block(k), chrome.fab()
        self.v_css = hashlib.sha1(css.encode()).hexdigest()[:8]
        self.v_js = hashlib.sha1(js.encode()).hexdigest()[:8]
        og = pathlib.Path(__file__).resolve().parent.parent / "www" / "assets" / "og.png"
        self.v_og = hashlib.sha1(og.read_bytes()).hexdigest()[:8] if og.exists() else "0"
        self.today, self.generated = today, generated

    def page(self, title: str, body: str, cur: str = "", desc: str = "", scripts: tuple = (), wide: bool = False,
             feed: tuple = ()) -> str:
        cur_attr = ' aria-current="page"'
        nav = "".join(f'<a href="{h}"{cur_attr if k == cur else ""}>{t}</a>' for h, t, k in NAV)
        extra = "".join(f'<script src="/assets/{s}?v={self.v_js}" defer></script>' for s in scripts)
        # kanały Atom: strona (zawsze) i kanał tej strony (ustawa, projekty)
        for href, ft in ((feed,) if feed else ()) + (("/feed.xml", "Lewo: zmiany ustaw i projekty w Sejmie"),):
            extra += f'\n<link rel="alternate" type="application/atom+xml" href="{href}" title="{esc(ft)}">'
        d = esc(desc or DEFAULT_DESC)
        og_title = esc(title.removesuffix(" – Lewo") if title != "Lewo" else title)
        img = f"{self.base}/assets/og.png?v={self.v_og}"
        return f"""<!DOCTYPE html>
<html lang="pl">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>{esc(title)}</title>
<meta name="description" content="{d}">
<meta property="og:type" content="website"><meta property="og:site_name" content="Lewo"><meta property="og:locale" content="pl_PL">
<meta property="og:title" content="{og_title}"><meta property="og:description" content="{d}"><meta property="og:url" content="{self.base}__OG_PATH__">
<meta property="og:image" content="{img}"><meta property="og:image:width" content="1200"><meta property="og:image:height" content="630">
<meta property="og:image:alt" content="Lewo – git dla polskiego prawa: historia zmian ustawy jak git log --graph">
<meta name="twitter:card" content="summary_large_image"><meta name="twitter:title" content="{og_title}">
<meta name="twitter:description" content="{d}"><meta name="twitter:image" content="{img}">
<link rel="canonical" href="{self.base}__OG_PATH__">
<script>document.documentElement.dataset.js='1';try{{var t=localStorage.getItem('lewo-theme');if(t)document.documentElement.dataset.theme=t}}catch(e){{}}</script>
<link rel="preconnect" href="https://fonts.googleapis.com"><link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>
<link href="https://fonts.googleapis.com/css2?family=IBM+Plex+Sans:wght@400;500;600;700&family=IBM+Plex+Serif:wght@400;500;600&family=IBM+Plex+Mono:wght@400;500&display=swap" rel="stylesheet">
<link rel="stylesheet" href="/assets/lewo.css?v={self.v_css}">
<link rel="icon" href="/assets/favicon.svg" type="image/svg+xml">
<script src="/assets/lewo.js?v={self.v_js}" defer></script>
<script src="/assets/link.js?v={self.v_js}" defer></script>{extra}{self.chrome_head}{self.analytics}
</head>
<body>
<header class="top"><div class="wrap">
<a class="brand" href="/" aria-label="Lewo – strona główna">Lew<b>o</b></a>
<button class="navbtn" type="button" data-nav aria-expanded="false" aria-controls="mainnav">Menu</button><nav class="main" id="mainnav" aria-label="Główne">{nav}</nav>
{self.chrome_header}<button class="theme" type="button" data-theme-toggle aria-label="Przełącz wersję jasną lub ciemną" title="Wersja jasna / ciemna">{THEME_ICON}</button>
</div></header>
<main class="{'wide' if wide else 'wrap'}">{body}</main>
<footer class="foot"><div class="wrap">{self.chrome_footer}Tekst nieurzędowy, odtworzony automatycznie z Dziennika Ustaw i API Sejmu (api.sejm.gov.pl).
Wiążący jest tekst ogłoszony w Dzienniku Ustaw. Stan danych: {fmt_long(self.today)} · <a href="/o-projekcie">o projekcie</a></div></footer>{self.chrome_fab}
</body>
</html>
"""


# ------------------------------------------------------------------ tekst prawa
def text_html(x: str) -> str:
    out, rows = [], []

    def flush():
        if rows:
            out.append('<div class="scroll"><table>' + "".join(
                "<tr>" + "".join(f"<td>{sup(c)}</td>" for c in r) + "</tr>" for r in rows) + "</table></div>")
            rows.clear()
    for line in (x or "").split("\n"):
        if line.startswith("|"):
            rows.append([c.strip() for c in line.strip("|").split("|")])
        else:
            flush()
            out.append(sup(line))
    flush()
    return " ".join(out)


def _feeds():
    from . import feeds
    return feeds


def anchor_id(k: str) -> str:
    """Stała, czytelna kotwica przepisu: art-21/ust-1/pkt-148 → art-21-ust-1-pkt-148."""
    return k.replace("/", "-")


def unit_html(k: str, r: dict, hist: Optional[list] = None, mark: bool = False) -> str:
    depth = k.count("/") + 1
    h = ""
    for hd in r.get("h") or []:
        a, _, b = hd.partition(" | ")
        h += f'<div class="h">{esc(a)}{f"<small>{esc(b)}</small>" if b else ""}</div>'
    lab = LBL.get(r["t"], "{}").format(r["n"])
    body = '<span class="rep">(uchylony)</span>' if r.get("r") else text_html(r.get("x"))
    cls = "art" if r["t"] == "art" else "zal" if r["t"] == "zal" else ""
    dh = f' data-h="{",".join(map(str, hist))}"' if hist else ""
    a = anchor_id(k)
    s = (f'{h}<div class="u d{depth} {cls}{" chg" if mark else ""}" id="{esc(a)}" data-k="{esc(k)}"{dh}>'
         f'<a class="ulink" href="#{esc(a)}" aria-label="Link do przepisu" title="Link do przepisu (Shift: zakres)">#</a>'
         f'<span class="lab">{sup(lab)}</span> {body}</div>')
    if r.get("c"):
        s += f'<div class="u cw d{depth}" data-k="{esc(k)}">– {text_html(r["c"])}</div>'
    return s


def flat_text(r: Optional[dict]) -> str:
    if not r:
        return ""
    return ("(uchylony)" if r.get("r") else (r.get("x") or "")) + (" – " + r["c"] if r.get("c") else "")


def wdiff(a: str, b: str) -> str:
    A, B = re.split(r"(\s+)", a), re.split(r"(\s+)", b)
    if len(A) * len(B) > 3_000_000:
        return f'<div class="m">{esc(a)}</div><div class="p">{esc(b)}</div>'
    L, R = [], []
    for tag, i1, i2, j1, j2 in difflib.SequenceMatcher(None, A, B, autojunk=False).get_opcodes():
        if tag == "equal":
            L.append(esc("".join(A[i1:i2])))
            R.append(esc("".join(B[j1:j2])))
        else:
            if i2 > i1:
                L.append(f"<em>{esc(''.join(A[i1:i2]))}</em>")
            if j2 > j1:
                R.append(f"<em>{esc(''.join(B[j1:j2]))}</em>")
    return f'<div class="m">{"".join(L)}</div><div class="p">{"".join(R)}</div>'


def change_block(k: str, a: Optional[dict], b: Optional[dict], anchor: bool = True, extra: str = "") -> str:
    if not a:
        body, what = f'<div class="p">{esc(flat_text(b))}</div>', "dodano"
    elif not b:
        body, what = f'<div class="m">{esc(flat_text(a))}</div>', "usunięto"
    else:
        body, what = wdiff(flat_text(a), flat_text(b)), ("uchylono" if b.get("r") and not a.get("r") else "zmieniono")
    idattr = f' id="{esc(anchor_id(k))}"' if anchor else ""
    return (f'<div class="hunk"{idattr}><div class="hd"><b>{esc(key_label(k))}</b><span>{what}{extra}</span></div>'
            f'<div class="dl">{body}</div></div>')


# ------------------------------------------------------------------ diff całej ustawy (jak w GitHubie)
def unified_order(before_order: list, after_order: list) -> list:
    """Kolejność jednostek dla widoku pliku: kolejność po zmianie, a usunięte tuż po ostatniej zachowanej poprzedniczce."""
    aset = set(after_order)
    dels: dict = {}
    last = None
    for k in before_order:
        if k in aset:
            last = k
        else:
            dels.setdefault(last, []).append(k)
    out = list(dels.get(None, []))
    for k in after_order:
        out.append(k)
        out.extend(dels.get(k, []))
    return out


def _fr(cls: str, k: str, body: str, uid: str = "") -> str:
    sign = {"m": "−", "p": "+"}.get(cls, "")
    return (f'<div class="fr {cls}"{uid}><span class="fs" aria-hidden="true">{sign}</span>'
            f'<span class="fk">{esc(key_label(k))}</span><span class="fx">{body}</span></div>')


def plural(n: int, one: str, few: str, many: str) -> str:
    return one if n == 1 else few if 2 <= n % 10 <= 4 and not 12 <= n % 100 <= 14 else many


def file_diff(act: dict, before: dict, before_order: list, after: dict, after_order: list, v_idx: int,
              title: str = "", ctx: int = 1, cap: int = 600) -> str:
    """Zmienione przepisy + `ctx` sąsiadów; pozostałe zwinięte. Zwinięte przepisy są niezmienione, więc przeglądarka
    dociąga je z /data/akty/<akt>.json w wersji `v_idx` (tam mają to samo brzmienie)."""
    order = unified_order(before_order, after_order)
    changed = [before.get(k) != after.get(k) for k in order]
    n_changed = sum(changed)
    show = [False] * len(order)
    for i, c in enumerate(changed):
        if c:
            for j in range(max(0, i - ctx), min(len(order), i + ctx + 1)):
                show[j] = True
    s = act["slug"]
    rows, i, shown_changed = [], 0, 0
    while i < len(order):
        if not show[i] or (shown_changed >= cap and not changed[i]):
            j = i
            while j < len(order) and not (show[j] and (shown_changed < cap or changed[j])):
                j += 1
            n = j - i
            rows.append(f'<button type="button" class="fold" data-from="{esc(order[i])}" data-to="{esc(order[j - 1])}">'
                        f'⋯ {n} {"przepis" if n == 1 else "przepisy" if 2 <= n % 10 <= 4 and not 12 <= n % 100 <= 14 else "przepisów"} '
                        f'bez zmian <span>pokaż</span></button>')
            i = j
            continue
        k = order[i]
        a, b = before.get(k), after.get(k)
        uid = f' id="{s}-{esc(anchor_id(k))}"'
        if not changed[i]:
            rows.append(_fr("c", k, sup(flat_text(b))))
        elif a and b:
            w = wdiff(flat_text(a), flat_text(b))
            m, p = w.split('</div><div class="p">', 1)
            rows.append(_fr("m", k, m.removeprefix('<div class="m">'), uid))
            rows.append(_fr("p", k, p.removesuffix("</div>")))
            shown_changed += 1
        elif b:
            rows.append(_fr("p", k, esc(flat_text(b)), uid))
            shown_changed += 1
        else:
            rows.append(_fr("m", k, esc(flat_text(a)), uid))
            shown_changed += 1
        i += 1
    # licznik na poziomie artykułu: zmiana wielu punktów jednego artykułu (np. art. 32 – zaliczki) to jedna zmiana
    arts = {k.split("/")[0] for k, c in zip(order, changed) if c}
    na = len(arts)
    units_note = f" ({n_changed} {plural(n_changed, 'przepis', 'przepisy', 'przepisów')}: ustępy, punkty, litery)" if n_changed != na else ""
    head = (f'<div class="fh"><b>{esc(title or act["title"])}</b><span class="note" title="Artykuł liczony raz, '
            f'choćby zmieniło się w nim wiele ustępów i punktów">{na} {plural(na, "zmieniony artykuł", "zmienione artykuły", "zmienionych artykułów")}'
            f'{units_note}'
            f' · {len(order)} przepisów w ustawie</span><button type="button" class="unfold-all">Rozwiń całą ustawę</button></div>')
    return (f'<div class="fd" data-src="/data/akty/{s}.json" data-v="{v_idx}" data-slug="{s}">{head}'
            f'<div class="fb">{"".join(rows)}</div></div>')


# ------------------------------------------------------------------ elementy wspólne
# krótkie „jak się z tego korzysta”, dostępne z każdej zakładki ustawy
HOWTO = ('<details class="howto"><summary>Jak czytać tę stronę</summary>'
         '<ul class="plain">'
         '<li><b>Tekst</b> – obowiązujące brzmienie ustawy. Kliknij przepis: zobaczysz każdą jego zmianę z datą i ustawą, '
         'która ją wprowadziła. Znak <code>#</code> przy przepisie kopiuje stały link do niego.</li>'
         '<li><b>Historia i projekty</b> – pionowa oś czasu ustawy. Każda nowelizacja w dniu wejścia w życie to jeden punkt '
         'na głównej osi, a każdy projekt w Sejmie to osobna gałąź, która odchodzi od tekstu z dnia wniesienia '
         'i wraca do niego dopiero po ogłoszeniu w Dzienniku Ustaw – albo kończy się wetem.</li>'
         '<li><b>Stan na dzień</b> – tekst ustawy w brzmieniu z dowolnego dnia.</li>'
         '<li>Na stronie zmiany tło <b>czerwone</b> oznacza tekst usunięty, <b>zielone</b> – dodany.</li>'
         '<li>Oznaczenia przepisów („art. 21 ust. 1 pkt 148”) i przepisy zmieniające tłumaczy strona '
         '<a href="/ztp">zasad techniki prawodawczej</a>; skąd biorą się dane – <a href="/o-projekcie">o projekcie</a>.</li>'
         '</ul></details>')


def act_head(act: dict, tab: str) -> str:
    s = act["slug"]
    tabs = [("tekst", f"/akt/{s}", "Tekst"), ("historia", f"/akt/{s}/historia", "Historia i projekty"),
            ("stan", f"/akt/{s}/stan", "Stan na dzień"), ("prawo", f"/prawo/{act['eli']}", "Akty wykonawcze i wyroki")]
    cp = act["checkpoints"][-1] if act["checkpoints"] else None
    fut = f' · {act["future"]} zaplanowanych' if act["future"] else ""
    score = pct(cp["score"]) if cp else "–"
    cur_attr = ' aria-current="page"'
    tabs_html = "".join(f'<a href="{h}"{cur_attr if k == tab else ""}>{t}</a>' for k, h, t in tabs)
    cp_date = f' z {fmt(cp["date"])}' if cp else ""
    trust = (f'<p class="trust">Tekst odtwarza parser, stosując <a href="/ztp">zasady techniki prawodawczej</a>: '
             f'nakłada kolejne nowelizacje na tekst ustawy i nie ocenia treści ani skutków przepisów. '
             f'Zgodność z ostatnim tekstem jednolitym{cp_date}: <b>{score}</b> '
             f'<a href="/jakosc">– jak to mierzymy</a>.</p>')
    return (f'<p class="crumb"><a href="/prawo">Prawo</a> / {esc(dzu(act["eli"]))}</p>'
            f'<h1 class="act">{esc(act["title"])}</h1>'
            f'<p class="meta">{esc(short_name(act["title"]))} · {act["versions"]} wersji od {fmt(act["first"])} · '
            f'ostatnia zmiana {fmt(act["last"])}{fut} · '
            f'<a href="{isap(act["eli"])}">ISAP</a></p>{trust}<nav class="tabs" aria-label="Widoki aktu">{tabs_html}</nav>{HOWTO}')


def commit_chips(c: dict, today: str) -> str:
    out = []
    if c["kind"] == "tekst-jednolity":
        out.append(chip("tj", "tekst jednolity"))
    elif c["kind"] == "brzmienie-odroczone":
        out.append(chip("fut", "brzmienia odroczone"))
    if c["date"] > today:
        out.append(chip("fut", "zaplanowana"))
    conf = sum((s or {}).get("conflict") or 0 for s in (c.get("stats") or {}).values())
    if conf:
        out.append(chip("conflict", f"{conf} konfl."))
    return "".join(out)


def log_row(c: dict, today: str, acts: dict) -> str:
    names = " ".join(f'<span class="an">{esc(short_name(acts[a]["title"]))}</span>' for a in c["acts"] if a in acts)
    return (f'<li><span class="d">{fmt(c["date"])}</span><span class="t"><a href="/zmiana/{c["sha"][:12]}">{esc(c["subject"])}</a> {names}</span>'
            f'<span class="cx">{commit_chips(c, today)}</span></li>')


def pr_row(p: dict) -> str:
    num = p["key"].split("-")[1]
    return (f'<li><span class="d">{fmt(p["date"])}</span><span class="t"><a href="/pr/{esc(p["key"])}">Druk {esc(num)}: {esc(p["title"])}</a></span>'
            f'<span class="cx">{chip(p["state"], PRST.get(p["state"], p["state"]))}</span></li>')


def graph_html(g: dict, start: int = 0, end: Optional[int] = None, H: int = 34) -> str:
    W = 14 if g["ncols"] <= 7 else 10
    s, width = G.svg(g, H=H, W=W, start=start, end=end)
    rows = g["rows"][start:end]
    lanes = {ln.key: ln for ln in g["lanes"]}
    lis = []
    for nd in rows:
        if nd.kind == "today":
            lis.append(f'<li class="gr today"><span class="d">{fmt(nd.date)}</span><span class="t">dziś – wyżej zmiany zaplanowane</span></li>')
            continue
        ln = lanes.get(nd.lane)
        cls = f"gr k-{nd.kind}" + (f" s-{ln.state}" if ln else "")
        # obowiązujące prawo (gałąź prawo) czy prace nad projektem w Sejmie – do filtra na stronie historii
        what = "pr" if nd.lane else "law"
        chips = "".join(chip(c, t, h) for c, t, h in nd.chips)
        lis.append(f'<li class="{cls}" data-g="{what}" id="g-{esc(nd.id)}"><span class="d">{fmt(nd.date)}</span>'
                   f'<a class="t" href="{esc(nd.href)}" title="{esc(nd.label)}"><span class="dm">{fmt(nd.date)} · </span>{esc(nd.label)}</a>'
                   f'<span class="cx">{chips}</span></li>')
    return (f'<div class="graph" style="--g:{width}px;--rh:{H}px">{s}<ol class="grows">{"".join(lis)}</ol></div>')


LEGEND = ('<ul class="legend" aria-label="Legenda">'
          '<li><svg width="14" height="14" aria-hidden="true"><circle cx="7" cy="7" r="5.5" fill="var(--ink)"/></svg>zmiana w życie</li>'
          '<li><svg width="14" height="14" aria-hidden="true"><rect x="1.5" y="1.5" width="11" height="11" rx="2" fill="var(--bg)" stroke="var(--ink)" stroke-width="2.5"/></svg>tekst jednolity</li>'
          '<li><svg width="14" height="14" aria-hidden="true"><circle cx="7" cy="7" r="5" fill="var(--bg)" stroke="var(--ink)" stroke-width="2" stroke-dasharray="2.5 2"/></svg>zaplanowana</li>'
          '<li><svg width="14" height="14" aria-hidden="true"><circle cx="7" cy="7" r="4.5" fill="var(--bg)" stroke="var(--lane)" stroke-width="2"/></svg>etap w Sejmie</li>'
          '<li><svg width="14" height="14" aria-hidden="true"><path d="M3 3l8 8M11 3l-8 8" stroke="var(--red)" stroke-width="2.5" stroke-linecap="round"/></svg>weto</li>'
          '<li><svg width="22" height="14" aria-hidden="true"><path d="M1 7h20" stroke="var(--lane)" stroke-width="2" stroke-dasharray="4 3"/></svg>czeka na wejście w życie</li></ul>')


# ------------------------------------------------------------------ strony aktu
def page_act_text(site: Site, act: dict, flat: list, hist: dict, versions: list, v: dict, planned: list,
                  is_planned: bool = False, pr_meta: Optional[dict] = None) -> str:
    changed = set(v.get("changed") or []) if is_planned else set()
    law = "".join(unit_html(k, r, hist.get(k) if hist.get(k) and hist[k] != [0] else None, k in changed) for k, r in flat)
    # dane do „blame” przepisu: skąd pochodzi każde brzmienie (akt zmieniający, druk, wnioskodawca)
    vjson = json.dumps([{"s": x["sha"][:12], "d": x["date"], "t": x["subject"], "e": x.get("eli") or "",
                         "p": x.get("pr") or "", "k": x.get("kind") or ""} for x in versions],
                       ensure_ascii=False).replace("</", "<\\/")
    pjson = json.dumps(pr_meta or {}, ensure_ascii=False).replace("</", "<\\/")
    s = act["slug"]
    recent = [x for x in versions if x["date"] <= site.today][-8:][::-1]
    side = "".join(f'<li><a href="/zmiana/{x["sha"][:12]}"><span class="d">{fmt(x["date"])}</span>{esc(x["subject"])}</a></li>' for x in recent)
    plan = ""
    if planned:
        plan = ('<div class="panel plan"><h3>Zaplanowane zmiany</h3><ul class="plain">' + "".join(
            f'<li><a href="/akt/{s}/{x["sha"][:12]}">od {fmt_long(x["date"])}</a> – {esc(x["subject"])}</li>' for x in planned)
                + '</ul></div>')
    banner = ""
    if is_planned:
        banner = (f'<div class="banner">Tekst, który będzie obowiązywał od {fmt_long(v["date"])}. Ta wersja jeszcze nie obowiązuje. '
                  f'Zmienione jednostki są podświetlone. <a href="/akt/{s}">Tekst obowiązujący →</a></div>')
    lead = (f'Tekst obowiązujący od {fmt_long(v["date"])} – ostatnia zmiana: <a href="/zmiana/{v["sha"][:12]}">{esc(v["subject"])}</a>.'
            if not is_planned else f'Wersja: <a href="/zmiana/{v["sha"][:12]}">{esc(v["subject"])}</a>.')
    # szuflada z metadanymi przepisu: na szerokim ekranie trzecia kolumna przyklejona do góry,
    # na telefonie dolny arkusz. Treść wypełnia lewo.js po kliknięciu w przepis.
    drawer = ('<aside class="drawer" id="unitpanel" aria-live="polite" aria-label="Wybrany przepis">'
              '<div class="drawer-empty"><b>Kliknij przepis</b><p class="note">Zobaczysz, od kiedy obowiązuje jego '
              'obecne brzmienie, która ustawa je wprowadziła, z jakiego druku sejmowego pochodzi i jak Sejm nad nią '
              'głosował – razem z osią wszystkich jego brzmień.</p></div></aside>')
    body = (act_head(act, "tekst" if not is_planned else "") +
            f'<div class="actlay"><aside class="side"><h3>Ostatnie zmiany</h3><ol class="vlist">{side}</ol>'
            f'<p><a href="/akt/{s}/historia">Wszystkie wersje i projekty →</a></p>'
            f'<p><a class="rss" href="/akt/{s}/feed.xml">Obserwuj zmiany tej ustawy (RSS)</a></p>'
            f'<p><a href="/ztp#oznaczenia">Jak czytać oznaczenia przepisów →</a></p>{plan}</aside>'
            f'<div class="actmain"><p class="note">{lead} Kliknij przepis, aby zobaczyć jego historię.</p>{banner}'
            f'<div class="toolbar"><input id="q" type="search" placeholder="Szukaj w tekście ustawy" aria-label="Szukaj w tekście ustawy">'
            f'<form class="asof" action="/akt/{s}/stan" data-asof><label for="asof">Stan na dzień</label><input type="date" id="asof" name="d" '
            f'min="{versions[0]["date"]}"><button type="submit">Pokaż</button></form></div>'
            f'<div class="law" id="law" data-slug="{s}" data-title="{esc(act["title"])}" data-from="{v["date"]}">{law}</div></div>'
            f'{drawer}</div>'
            f'<script type="application/json" id="lv">{vjson}</script>'
            f'<script type="application/json" id="lp">{pjson}</script>')
    title = f"{short_name(act['title'])} – tekst {'od ' + fmt(v['date']) if is_planned else 'obowiązujący'} – Lewo"
    return site.page(title, body, cur="prawo", desc=f"{act['title']} – tekst ustawy z historią każdej zmiany.",
                     feed=(f"/akt/{act['slug']}/feed.xml", f"Lewo: {_feeds().short_title(act['title'])}"))


def page_act_graph(site: Site, act: dict, g: dict, prs: list) -> str:
    open_prs = [p for p in prs if p["state"] != "merged"]
    lanes = len(g["lanes"])
    intro = (f'<p class="lead">Gałąź <code>prawo</code> biegnie pionowo – od najnowszej zmiany u góry do stanu z '
             f'{fmt_long(act["first"])} na dole. Każdy z {lanes} procesów w Sejmie to osobny tor: odchodzi od wersji ustawy '
             f'z dnia wniesienia projektu i wraca do niej w dniu wejścia w życie albo kończy się wetem.</p>')
    op = ""
    if open_prs:
        op = '<div class="panel"><h3>Projekty, które nie weszły w życie</h3><ul class="plain">' + "".join(
            f'<li><a href="#g-{esc(p["first"])}">druk {esc(p["key"].split("-")[1])}</a> – {esc(PRST.get(p["state"], p["state"]))}: '
            f'{esc(p["title"])}</li>' for p in open_prs) + "</ul></div>"
    tools = ('<div class="gtools" data-graph-tools>'
             '<div class="vf gfilt" role="group" aria-label="Co pokazać">'
             '<button type="button" data-g="" aria-pressed="true">Wszystko</button>'
             '<button type="button" data-g="law">Obowiązujące prawo</button>'
             '<button type="button" data-g="pr">Projekty w Sejmie</button></div>'
             '<button type="button" class="gview" data-graph-view aria-pressed="false">Pokaż jako listę</button></div>'
             '<p class="note" data-graph-hint hidden>Filtr pokazuje listę zdarzeń bez grafu: po odfiltrowaniu części '
             'gałęzi linie torów nie odpowiadałyby temu, co widać.</p>')
    body = act_head(act, "historia") + intro + op + tools + LEGEND + graph_html(g)
    return site.page(f"{short_name(act['title'])} – historia i projekty – Lewo", body, cur="prawo",
                     desc=f"Graf zmian: {act['title']} – nowelizacje i projekty ustaw jak branche w Gicie.")


def page_act_asof(site: Site, act: dict) -> str:
    body = (act_head(act, "stan") +
            '<p class="lead">Tekst ustawy na wybrany dzień. Ta strona składa tekst w przeglądarce z pełnej historii ustawy, '
            'więc pierwsze wczytanie trwa chwilę dłużej niż pozostałe widoki.</p>'
            f'<form class="toolbar asof" data-asof-page><label for="d">Stan na dzień</label><input type="date" id="d" name="d" '
            f'min="{esc(act["first"])}" required><button type="submit">Pokaż</button>'
            '<input id="q" type="search" placeholder="Szukaj w tekście" aria-label="Szukaj w tekście"></form>'
            f'<p class="note" id="asinfo"></p><div class="law" id="law" data-src="/data/akty/{act["slug"]}.json" data-slug="{act["slug"]}" data-title="{esc(act["title"])}">'
            '<p class="empty">Wybierz dzień.</p></div>')
    return site.page(f"{short_name(act['title'])} – stan na dzień – Lewo", body, cur="prawo", scripts=("stan.js",))


# ------------------------------------------------------------------ zmiana (commit)
def op_row(r: dict) -> str:
    src = f'<br><span class="note">{esc(r["source_text"])}</span>' if r.get("source_text") else ""
    kind = f'<code>{esc(r["kind"])}</code> → ' if r.get("kind") else ""
    return (f'<tr><td><b>{esc(r["ref"])}</b>{src}</td><td>{kind}{esc(r.get("target"))}</td>'
            f'<td>{chip(r["status"], ST.get(r["status"], r["status"]))}<br><span class="note">{esc(r["message"])}</span></td></tr>')


def commit_section(act: dict, v: dict, fdiff: str, prev: Optional[dict], nxt: Optional[dict]) -> str:
    res = v.get("results") or []
    ops = ""
    if res:
        ops = (f'<details class="ops-d tech"><summary>Szczegóły techniczne: jak program odczytał przepisy zmieniające ({len(res)})</summary>'
               '<div class="scroll"><table class="ops"><thead><tr><th>Przepis zmieniający</th><th>Operacja</th><th>Wynik</th></tr></thead><tbody>'
               + "".join(op_row(r) for r in res)
               + "</tbody></table></div></details>")
    elif v.get("warning"):
        ops = f'<p class="note">{esc(v["warning"])}</p>'
    cp = ""
    if v.get("score") is not None:
        cp = (f'<div class="banner">Punkt kontrolny: zgodność odtworzonego tekstu z tekstem urzędowym <b>{pct(v["score"])}</b> '
              f'({v.get("mismatch")} z {v.get("units")} jednostek różnych). Poniższe zmiany to dokładnie te różnice; od tej wersji bazą jest tekst urzędowy.</div>')
    nested = ""
    if v.get("nested"):
        applied = all(n.get("applied") for n in v["nested"])
        nested = ('<div class="banner' + ('' if applied else ' warn') + '"><b>Nowelizacja nowelizacji.</b> Ta ustawa zmienia też ustawę zmieniającą ten akt, zanim weszła ona w życie: '
                  + "; ".join(f'{esc(", ".join(n["refs"]))} → {esc(n["target"])} ({n["ops"]} zm.)' for n in v["nested"])
                  + ('. Lewo nanosi te zmiany na tekst tamtej ustawy, dlatego jej przepisy wchodzą tu w życie w brzmieniu już zmienionym.</div>'
                     if applied else '. Lewo nie nakłada jeszcze takich zmian.</div>'))
    if v.get("patched_by"):
        pb = [x for x in v["patched_by"] if x.get("eli")]
        if pb:
            nested += ('<div class="banner"><b>Brzmienie zmienione przed wejściem w życie.</b> Tekst tej ustawy uwzględnia zmiany wprowadzone przez: '
                       + ", ".join(f'{esc(dzu(x["eli"]))} ({x.get("ok", 0)}/{x.get("ops", 0)})' for x in pb)
                       + '. Liczby w nawiasach: zmiany naniesione / wszystkie zmiany tej ustawy.</div>')
    unp = ""
    if v.get("unparsed"):
        n = len(v["unparsed"])
        unp = (f'<details class="unp"><summary>{n} {"przepis nierozpoznany" if n == 1 else "przepisy nierozpoznane"} przez parser (nie zmieniają tekstu)</summary>'
               '<table class="ops"><tbody>' + "".join(f'<tr><td><b>{esc(u["ref"])}</b></td><td>{esc(u["text"])}</td></tr>' for u in v["unparsed"])
               + "</tbody></table></details>")
    s = act["slug"]
    pn = ('<nav class="pn" aria-label="Sąsiednie zmiany ustawy">'
          + (f'<a href="/zmiana/{prev["sha"][:12]}">← {fmt(prev["date"])}</a>' if prev else "<span></span>")
          + f'<a href="/akt/{s}/historia#g-m{v["sha"][:12]}">na grafie</a>'
          + (f'<a href="/zmiana/{nxt["sha"][:12]}">{fmt(nxt["date"])} →</a>' if nxt else "<span></span>") + "</nav>")
    return (f'<section class="cs"><h2><a href="/akt/{s}">{esc(act["title"])}</a></h2>{pn}{cp}{nested}{fdiff}{ops}{unp}</section>')


def note_section(act: dict, res: dict) -> str:
    """Commit, który nie zmienił pliku aktu: pokazujemy, jak parser odczytał przepisy (notatka git)."""
    rows = res.get("results") or []
    sk = sum(1 for r in rows if r["status"] == "skip")
    why = (f"Wszystkie {len(rows)} operacje były już w tekście bazowym (zmiana sprzed punktu startowego, ujęta w tekście jednolitym)."
           if rows and sk == len(rows) else res.get("warning") or "Tekst tej ustawy nie zmienił się w tym commicie.")
    ops = ('<div class="scroll"><table class="ops"><thead><tr><th>Przepis zmieniający</th><th>Operacja</th><th>Wynik</th></tr></thead><tbody>'
           + "".join(op_row(r) for r in rows) + "</tbody></table></div>") if rows else ""
    return (f'<section class="cs"><h2><a href="/akt/{act["slug"]}">{esc(act["title"])}</a></h2>'
            f'<p class="banner warn">Bez zmian w tekście. {esc(why)}</p>{ops}</section>')


def page_commit(site: Site, c: dict, sections: list, pr: Optional[dict]) -> str:
    meta = [f'<code>{esc(c["sha"][:12])}</code>',
            ("wchodzi w życie " if c["date"] > site.today else "weszło w życie ") + fmt_long(c["date"])]
    if c.get("eli"):
        meta.append(f'<a href="{isap(c["eli"])}">{esc(dzu(c["eli"]))} w ISAP</a>')
    if c.get("pr"):
        meta.append(f'<a href="/pr/{esc(c["pr"])}">proces w Sejmie: druk {esc(c["pr"].split("-")[1])}</a>')
    if c.get("tags"):
        meta.append(" ".join(f'<span class="tagl">{esc(t)}</span>' for t in c["tags"]))
    branch = (f'<p class="branch">branch <code>prawo</code>{" ← merge projektu: druk " + esc(c["pr"].split("-")[1]) if c.get("pr") else ""}</p>')
    body = (f'<p class="crumb"><a href="/historia">Historia zmian</a> / {fmt(c["date"])}</p>'
            f'<h1 class="long">{esc(c["subject"])}</h1>{branch}<p class="meta">{" · ".join(meta)}</p>' + "".join(sections))
    return site.page(f"{c['subject']} – Lewo", body, cur="historia",
                     desc=f"Co zmieniła {c['subject']}: przepis po przepisie, z datą wejścia w życie.")


# ------------------------------------------------------------------ procesy (PR)
VOTE_PL = {"YES": "za", "NO": "przeciw", "ABSTAIN": "wstrzymał się", "ABSENT": "nie głosował", "PRESENT": "obecny",
           "LIST": "głos na liście", "VOTE_VALID": "głos na liście", "VOTE_INVALID": "głos nieważny"}
VOTE_CLS = {"YES": "vy", "NO": "vn", "ABSTAIN": "va"}
MAJ_PL = {"SIMPLE_MAJORITY": "zwykła większość", "ABSOLUTE_MAJORITY": "bezwzględna większość",
          "STATUTORY_MAJORITY": "większość ustawowa", "MAJORITY_THREE_FIFTHS": "3/5 głosów",
          "MAJORITY_TWO_THIRDS": "2/3 głosów"}


STATIC_VOTES: dict = {}      # (kadencja, posiedzenie, nr) -> wynik imienny; dla nich powstają strony statyczne


def voting_href(term, sitting, num) -> str:
    k = (int(term), int(sitting), int(num))
    if k in STATIC_VOTES:
        return f"/glosowanie/{term}/{sitting}/{num}"
    return f"/glosowania#{term}/{sitting}/{num}"


def voting_result(v: dict) -> str:
    """„przyjęto” / „odrzucono” według liczby głosów i wymaganej większości."""
    yes, no = v.get("yes") or 0, v.get("no") or 0
    if v.get("kind") == "ON_LIST" or v.get("yes") is None:
        return ""
    need = v.get("majorityVotes")
    ok = yes > no if v.get("majorityType") in (None, "SIMPLE_MAJORITY") else (need is not None and yes >= need)
    return "przyjęto" if ok else "odrzucono"


# głosowania merytoryczne: całość, odrzucenie projektu, ponowne uchwalenie po wecie, odrzucenie uchwały Senatu
KEY_VOTE = re.compile(r"całoś|ponown\w* uchwal|odrzuceni\w* (?:projektu|uchwały Senatu|weta|w całości)|pierwszym czytaniu", re.I)
MINOR_VOTE = re.compile(r"^\s*(?:poprawk|wnios\w* mniejszości|wnios\w* o przerwę|wnios\w* formaln)", re.I)


def is_key_vote(v: dict) -> bool:
    t = f'{v.get("topic") or ""} {v.get("description") or ""}'
    return bool(KEY_VOTE.search(t)) and not MINOR_VOTE.search(v.get("topic") or "")


def club_mini(v: dict) -> str:
    """Wynik według klubów dla jednego głosowania (z danych imiennych, gdy są w buildzie)."""
    d = STATIC_VOTES.get((int(v["term"]), int(v["sitting"]), int(v["num"])))
    if not d:
        return ""
    from .sejm import club_table
    # po stronach posłów zostaje sam rozkład klubowy: listy imienne są zwalniane (pamięć buildu)
    table = d.get("clubs") or (club_table(d) if d.get("votes") else [])
    if not table:
        return ""
    rows = []
    for club, c in table:
        tot = sum(c.values()) or 1
        top = sorted(("YES", "NO", "ABSTAIN"), key=lambda k: -c.get(k, 0))
        win = top[0]
        if not c.get(win):
            pos, win = "nie głosowali", ""
        elif c.get(top[1], 0) == c.get(win):
            pos, win = "podzielony", ""
        else:
            pos = {"YES": "za", "NO": "przeciw", "ABSTAIN": "wstrzymali się"}[win]
        rows.append(f'<tr><td>{esc(club)}</td><td><span class="vt {VOTE_CLS.get(win, "")}">{esc(pos)}</span></td>'
                    + "".join(f'<td class="num">{c.get(k, 0) or ""}</td>' for k in ("YES", "NO", "ABSTAIN", "ABSENT"))
                    + f'<td class="num">{tot}</td></tr>')
    return ('<div class="scroll"><table class="ops clubs"><thead><tr><th>Klub</th><th>Większość klubu</th><th class="num">za</th>'
            '<th class="num">przeciw</th><th class="num">wstrz.</th><th class="num">nie głos.</th><th class="num">posłów</th></tr></thead>'
            f'<tbody>{"".join(rows)}</tbody></table></div>')


def _vote_row(v: dict) -> str:
    res = voting_result(v)
    what = v.get("topic") or v.get("description") or v.get("title") or ""
    return (f'<tr><td class="d">{fmt(str(v.get("date") or "")[:10])}</td><td><a href="{voting_href(v["term"], v["sitting"], v["num"])}">'
            f'{esc(what[:160])}</a><div class="note">posiedzenie {v["sitting"]}, głosowanie nr {v["num"]}</div></td>'
            f'<td class="num">{v.get("yes", "–")} / {v.get("no", "–")} / {v.get("abstain", "–")}</td>'
            f'<td>{f"<span class=chip>{res}</span>" if res else ""}</td></tr>')


def votings_list(vs: list[dict]) -> str:
    """Głosowania nad projektem: najpierw merytoryczne (z podziałem na kluby), pozostałe pod „Rozwiń”."""
    if not vs:
        return ""
    key = [v for v in vs if is_key_vote(v)]
    rest = [v for v in vs if not is_key_vote(v)]
    cards = []
    for v in key:
        what = (v.get("topic") or v.get("description") or "").strip().rstrip(".")
        res = voting_result(v)
        maj = MAJ_PL.get(v.get("majorityType"), "") if v.get("majorityType") not in (None, "SIMPLE_MAJORITY") else ""
        need = (f" · {esc(maj)}" + (f" (wymagane {v['majorityVotes']})" if v.get("majorityVotes") else "")) if maj else ""
        cards.append(f'<div class="kv"><h3>{esc(what[:1].upper() + what[1:])}{f" <span class=chip>{res}</span>" if res else ""}</h3>'
                     f'<p class="note">{fmt_long(str(v.get("date") or "")[:10])} · posiedzenie {v["sitting"]}, głosowanie nr {v["num"]}'
                     f'{need}</p>'
                     + vote_html({**v, "votingNumber": v["num"]}) + club_mini(v) + "</div>")
    table = ('<div class="scroll"><table class="ops"><thead><tr><th>Data</th><th>Przedmiot</th><th class="num">za / przeciw / wstrz.</th>'
             f'<th>Wynik</th></tr></thead><tbody>{"".join(map(_vote_row, rest))}</tbody></table></div>')
    out = ('<h2 id="glosowania">Głosowania w Sejmie</h2><p class="note">Najważniejsze głosowania nad projektem i to, jak głosowały kluby. '
           'Kliknij „kto jak głosował”, aby zobaczyć głos każdego posła.</p>' + "".join(cards))
    if rest and cards:
        out += (f'<details class="more-votes"><summary>Rozwiń: pozostałe głosowania ({len(rest)}) – poprawki, wnioski mniejszości, '
                f'wnioski formalne</summary>{table}</details>')
    elif rest:
        out += table
    return out


def mp_link(term, x: dict) -> str:
    name = esc((x.get("lastName") or "") + " " + (x.get("firstName") or ""))
    return f'<a href="/posel/{term}/{x["MP"]}">{name}</a>' if x.get("MP") and term else name


def page_voting(site: "Site", v: dict, procs: list[tuple[str, str]], clubs: list) -> str:
    """Wyniki imienne jednego głosowania: kluby i posłowie (filtr po nazwisku, klubie i głosie)."""
    t, s_, n = v.get("term"), v.get("sitting"), v.get("votingNumber")
    res = voting_result(v)
    topic = (v.get("topic") or v.get("description") or "Głosowanie").strip().rstrip(".")
    sejm_url = (f"https://www.sejm.gov.pl/Sejm{t}.nsf/agent.xsp?symbol=glosowania&amp;NrKadencji={t}"
                f"&amp;NrPosiedzenia={s_}&amp;NrGlosowania={n}")
    head = (f'<p class="crumbs"><a href="/proces">Proces ustawodawczy</a> › <a href="/glosowania#{t}/{s_}">głosowania w Sejmie, posiedzenie {s_}</a> › głosowanie {n}</p>'
            f'<h1 class="long">{esc(topic[:1].upper() + topic[1:])}</h1>'
            f'<p class="lead">{esc(v.get("title") or "")}</p>'
            f'<p class="note">{fmt_long(str(v.get("date") or "")[:10])}, {str(v.get("date") or "")[11:16]} · {t}. kadencja, '
            f'posiedzenie {s_}, głosowanie nr {n} · {esc(MAJ_PL.get(v.get("majorityType"), v.get("majorityType") or ""))}'
            f'{f" (wymagane {v["majorityVotes"]})" if v.get("majorityVotes") and v.get("majorityType") != "SIMPLE_MAJORITY" else ""}'
            f'{f" · <b>{res}</b>" if res else ""} · <a href="{sejm_url}">wynik na sejm.gov.pl</a></p>' + vote_html(v, link=False))
    if procs:
        head += '<p class="note">Projekt: ' + ", ".join(f'<a href="{h}">{esc(tl)}</a>' for h, tl in procs) + "</p>"
    keys = ["YES", "NO", "ABSTAIN", "ABSENT"]
    if any(any(k not in keys for k in c) for _, c in clubs):
        keys += sorted({k for _, c in clubs for k in c if k not in keys})
    ctab = ('<h2>Kluby i koła</h2><div class="scroll"><table class="ops"><thead><tr><th>Klub</th>'
            + "".join(f'<th class="num">{VOTE_PL.get(k, k)}</th>' for k in keys) + '</tr></thead><tbody>'
            + "".join(f'<tr><td>{esc(c)}</td>' + "".join(f'<td class="num">{d.get(k, 0) or ""}</td>' for k in keys) + "</tr>"
                      for c, d in clubs) + "</tbody></table></div>")
    votes = sorted(v.get("votes") or [], key=lambda x: (x.get("lastName") or "", x.get("firstName") or ""))
    rows = "".join(
        f'<tr data-v="{esc(x.get("vote") or "")}"><td>{mp_link(t, x)}</td>'
        f'<td>{esc(x.get("club") or "")}</td><td><span class="vt {VOTE_CLS.get(x.get("vote"), "")}">'
        f'{esc(VOTE_PL.get(x.get("vote"), x.get("vote") or ""))}</span>'
        + (" " + esc(", ".join(f"{k}: {VOTE_PL.get(val, val)}" for k, val in (x.get("listVotes") or {}).items())) if x.get("listVotes") else "")
        + "</td></tr>" for x in votes)
    btns = "".join(f'<button type="button" data-f="{k}">{VOTE_PL[k]}</button>' for k in ("YES", "NO", "ABSTAIN", "ABSENT"))
    mp = ('<h2>Posłowie</h2><div class="filt"><input type="search" placeholder="nazwisko albo klub" data-filter="#mp" aria-label="Szukaj posła">'
          f'<span class="vf" data-for="#mp"><button type="button" data-f="" aria-pressed="true">wszyscy</button>{btns}</span></div>'
          f'<div class="scroll"><table class="ops" id="mp"><thead><tr><th>Poseł</th><th>Klub</th><th>Głos</th></tr></thead>'
          f'<tbody>{rows}</tbody></table></div>' if votes else
          '<p class="note">Brak wyników imiennych w API (głosowanie bez rejestracji imiennej).</p>')
    return site.page(f"Głosowanie {s_}/{n} ({t}. kadencja) – Lewo", head + ctab + mp, cur="proces")


def page_committee(site: "Site", term: int, c: dict, sittings: list[dict], procs_by_print: dict) -> str:
    members = sorted(c.get("members") or [], key=lambda m: (0 if m.get("function") else 1, m.get("lastName") or ""))
    rows = "".join(f'<tr><td>{esc(m.get("lastFirstName") or "")}</td><td>{esc(m.get("club") or "")}</td>'
                   f'<td>{esc(m.get("function") or "")}</td></tr>' for m in members)
    sit = []
    for x in sittings:
        agenda = re.sub(r"<[^>]+>", " ", x.get("agenda") or "")
        agenda = re.sub(r"\s+", " ", agenda).strip()
        links = []
        from .sejm import _prints_in
        for pr in sorted(_prints_in(agenda) & set(procs_by_print)):
            links += procs_by_print[pr]
        if not links:
            continue
        vid = next((vv.get("playerLink") for vv in (x.get("video") or []) if vv.get("playerLink")), None)
        sit.append(f'<tr><td class="d">{fmt(x.get("date") or "")}</td><td>{esc(agenda[:400])}'
                   f'<div class="note">{" · ".join(f"<a href={h}>{esc(tl)}</a>" for h, tl in dict.fromkeys(links))}'
                   f'{f" · <a href={esc(vid)}>transmisja</a>" if vid else ""}</div></td></tr>')
    body = (f'<p class="crumbs"><a href="/proces">Proces ustawodawczy</a> › komisja Sejmu</p><h1>{esc(c.get("name") or c.get("code"))}</h1>'
            f'<p class="lead">{esc(c.get("scope") or "")}</p><p class="note">{term}. kadencja · kod {esc(c.get("code"))}'
            f' · skład z dnia {fmt(c.get("compositionDate") or "")} · '
            f'<a href="https://www.sejm.gov.pl/Sejm{term}.nsf/agent.xsp?symbol=KOMISJAST&amp;NrKadencji={term}&amp;KodKom={esc(c.get("code"))}">strona komisji w Sejmie</a></p>'
            '<p class="note">API Sejmu nie podaje imiennych wyników głosowań w komisjach. Zmiany, które komisja wprowadziła do projektu, '
            'widać na stronie procesu jako różnicę między projektem a sprawozdaniem komisji.</p>'
            + (f'<h2>Posiedzenia nad projektami z Lewo</h2><div class="scroll"><table class="ops"><thead><tr><th>Data</th><th>Porządek</th></tr>'
               f'</thead><tbody>{"".join(sit)}</tbody></table></div>' if sit else "")
            + f'<h2>Skład ({len(members)})</h2><div class="scroll"><table class="ops"><thead><tr><th>Poseł</th><th>Klub</th><th>Funkcja</th></tr>'
            f'</thead><tbody>{rows}</tbody></table></div>')
    return site.page(f"{c.get('name') or c.get('code')} – Lewo", body, cur="proces")


def vote_html(v: Optional[dict], link: bool = True) -> str:
    if not v or v.get("yes") is None:
        return ""
    more = ""
    if link and v.get("term") and v.get("sitting") and v.get("votingNumber"):
        more = f'<span><a href="{voting_href(v["term"], v["sitting"], v["votingNumber"])}">kto jak głosował</a></span>'
    T = sum((v.get(k) or 0) for k in ("yes", "no", "abstain", "notParticipating")) or 1
    p = lambda x: f"{100 * (x or 0) / T:.2f}%"  # noqa: E731
    return (f'<div class="vote" role="img" aria-label="Za {v["yes"]}, przeciw {v.get("no")}, wstrzymało się {v.get("abstain")}">'
            f'<i class="vy" style="width:{p(v["yes"])}"></i><i class="vn" style="width:{p(v.get("no"))}"></i><i class="va" style="width:{p(v.get("abstain"))}"></i></div>'
            f'<div class="vl"><span>za <b>{v["yes"]}</b></span><span>przeciw <b>{v.get("no")}</b></span><span>wstrz. <b>{v.get("abstain")}</b></span>'
            f'<span>nie głos. <b>{v.get("notParticipating", "–")}</b></span>{more}</div>')


def ops_details(results: list, title: str) -> str:
    if not results:
        return ""
    bad = sum(1 for r in results if r["status"] not in ("ok", "skip"))
    return (f'<details class="ops-d tech"><summary>Szczegóły techniczne: {esc(title)} ({len(results)})'
            f'{f", {bad} do przeglądu" if bad else ""}</summary><div class="scroll"><table class="ops"><thead><tr><th>Przepis</th>'
            '<th>Operacja</th><th>Wynik</th></tr></thead><tbody>' + "".join(op_row(r) for r in results) + "</tbody></table></div></details>")


def entry_info(p: dict, today: str) -> str:
    """Wejście w życie ustawy ogłoszonej: data(y) i czas od podpisu Prezydenta."""
    merges = sorted({m["date"] for m in p.get("merge_commits") or []})
    sig = next((s["date"] for s in p.get("stages") or [] if s.get("kind") == "PresidentSignature"), None)
    if not merges:
        return ""
    first = merges[0]
    verb = "wchodzi" if first > today else "weszła"
    after = f" – {duration(sig, first)} po podpisaniu przez Prezydenta ({fmt_long(sig)})" if sig else ""
    more = ""
    if len(merges) > 1:
        more = " Kolejne przepisy: " + ", ".join(fmt_long(d) for d in merges[1:]) + "."
    long_wait = sig and (int(first[:4]) * 12 + int(first[5:7])) - (int(sig[:4]) * 12 + int(sig[5:7])) > 12
    cls = "banner" if long_wait else "meta"
    return f'<p class="{cls}"><b>{verb.capitalize()} w życie {fmt_long(first)}</b>{esc(after)}.{esc(more)}</p>'


def committee_links(term, codes, names: dict) -> str:
    return ", ".join(f'<a href="/komisja/{term}/{esc(c)}">{esc(names.get(c) or c)}</a>' for c in codes if c)


INIT_LABEL = {"Rada Ministrów": "projekt rządowy (Rada Ministrów)", "posłowie": "projekt poselski", "komisja sejmowa": "projekt komisji sejmowej",
              "Senat": "projekt Senatu", "Prezydent": "projekt Prezydenta", "obywatele": "projekt obywatelski"}


def page_pr(site: Site, p: dict, key: str, acts: dict, graph_links: list, stage_views: list = (), merge_views: list = (),
            entry: str = "", cnames: Optional[dict] = None) -> str:
    cnames = cnames or {}
    stages = p.get("stages") or []
    tl = "".join(
        f'<div class="ev {esc(s.get("review"))}" id="e-{i}"><span class="dot" aria-hidden="true"></span><div><b>{esc(s.get("actor") or s.get("name"))}</b> '
        f'{esc(REV.get(s.get("review"), ""))} <span class="d">{fmt(s.get("date"))}</span>'
        + (f'<a class="an sit" href="/posiedzenia/{p.get("term")}#p{p.get("term")}-{s.get("sitting")}">{s.get("sitting")}. posiedzenie</a>'
           if s.get("sitting") else "") + '</div>'
        f'<div class="note">{esc(s.get("name"))}{" – " + esc(s["decision"]) if s.get("decision") else ""}'
        f'{" · druk " + esc(s["print"]) if s.get("print") else ""}{" · skierowano do: " + committee_links(p.get("term"), s["referred"], cnames) if s.get("referred") else ""}'
        f'{" · sprawozdawca " + esc(s["rapporteur"]) if s.get("rapporteur") else ""}'
        f'{" · wniosek komisji: " + esc(s["proposal"]) if s.get("proposal") else ""}'
        f'{" · wnioski mniejszości: " + str(s["minority"]) if s.get("minority") else ""}</div>{vote_html(s.get("vote"))}</div>'
        for i, s in enumerate(stages))
    num = p.get("number") or key.split("-")[1]
    changes = ""
    if stage_views:
        parts = []
        for n, (st, diffs) in enumerate(stage_views):
            open_ = " open" if n == len(stage_views) - 1 else ""
            inner = "".join(diffs) or '<p class="empty">Ta wersja nie zmienia ustaw, które śledzimy.</p>'
            parts.append(f'<details class="stage" id="v-{st["sha"][:12]}"{open_}><summary><b>{esc(st["label"])}</b> '
                         f'<span class="note">{fmt(st["date"])}</span></summary>{inner}</details>')
        changes = ('<h2>Co projekt zmienia w ustawach</h2><p class="note">Każda wersja projektu na tle całej ustawy w brzmieniu z dnia '
                   'wniesienia projektu. Przepisy bez zmian są zwinięte – kliknij „pokaż”, aby je rozwinąć. Najnowsza wersja jest otwarta.</p>'
                   + "".join(parts))
    elif merge_views:
        parts = []
        for c, diffs in merge_views:
            parts.append(f'<h3><a href="/zmiana/{c["sha"][:12]}">{esc(c["subject"])}</a> <span class="note">'
                         f'{"wchodzi" if c["date"] > site.today else "weszło"} w życie {fmt_long(c["date"])}</span></h3>' + "".join(diffs))
        changes = ('<h2>Co ustawa zmieniła</h2><p class="note">Zmiany na tle całej ustawy. Przepisy bez zmian są zwinięte – '
                   'kliknij „pokaż”, aby je rozwinąć.</p>' + "".join(parts))
    veto = ""
    if p.get("state") == "changes_requested":
        veto = ('<div class="banner"><b>Ustawa zatrzymana.</b> Prezydent odmówił jej podpisania. Aby weszła w życie, Sejm musi '
                'odrzucić weto większością 3/5 głosów w obecności co najmniej połowy posłów (art. 122 ust. 5 Konstytucji).</div>')
    sup_ = ""
    if p.get("superseded_by"):
        sup_ = (f'<div class="banner">Zastąpiony przez <a href="/pr/10-{esc(p["superseded_by"])}">druk {esc(p["superseded_by"])}</a>. '
                'Poprawek Senatu nie poddano pod głosowanie; ten sam projekt wniesiono ponownie.</div>')
    comm = ""
    if p.get("committees"):
        comm = ('<p class="meta">Komisje: ' + committee_links(p.get("term"), p["committees"], cnames)
                + '. <span class="note">Zmiany, które wprowadziła komisja, widać w wersji „Sprawozdanie komisji” poniżej. '
                'API Sejmu nie podaje imiennych wyników głosowań w komisjach.</span></p>')
    gl = ""
    if graph_links:
        gl = '<p class="meta">Na grafie: ' + ", ".join(f'<a href="{esc(h)}">{esc(t)}</a>' for t, h in graph_links) + "</p>"
    body = (f'<p class="crumb"><a href="/pr">Projekty w Sejmie</a> / druk {esc(num)}</p>'
            f'<h1 class="long">{esc(p.get("titleFinal") or p.get("title"))} <span class="num">#{esc(num)}</span></h1>'
            f'<p>{chip(p.get("state", ""), PRST.get(p.get("state"), p.get("state", "")))} <span class="note">'
            f'{esc(INIT_LABEL.get(p.get("initiator"), "")) + ", " if p.get("initiator") in INIT_LABEL else ""}'
            f'{"tryb pilny, " if p.get("urgent") else ""}wniesiony {fmt(p.get("documentDate"))}'
            f'{" · branch <code>" + esc(p["branch"]) + "</code>" if p.get("branch") else ""} · <a href="{esc(p.get("url"))}">przebieg na sejm.gov.pl</a></span></p>'
            f'{gl}{entry}{veto}{sup_}<h2>Przebieg prac</h2><div class="tl">{tl}</div>{comm}{votings_list(p.get("votings") or [])}{changes}')
    return site.page(f"Druk {num}: {p.get('titleFinal') or p.get('title')} – Lewo", body, cur="pr")


def page_prs(site: Site, prs: list) -> str:
    open_ = [p for p in prs if p["state"] != "merged"]
    merged = [p for p in prs if p["state"] == "merged"]
    body = ('<h1>Projekty w Sejmie</h1><p class="lead">Projekty ustaw, które zmieniają śledzone ustawy: te w toku, zawetowane i zastąpione, '
            'a niżej te, które ogłoszono w Dzienniku Ustaw. Przy każdym widać przebieg prac i to, co zmienia w tekście ustaw. '
            'Wszystkie projekty wniesione w tej kadencji, także te spoza zakresu Lewa, są w <a href="/projekty">pełnym wykazie</a>.</p>'
            f'<h2>W toku, zawetowane i zastąpione ({len(open_)})</h2><ul class="log">{"".join(map(pr_row, open_)) or "<li class=empty>Brak</li>"}</ul>'
            f'<h2>Ogłoszone w Dzienniku Ustaw ({len(merged)})</h2><ul class="log">{"".join(map(pr_row, merged))}</ul>')
    body = body.replace('</p>', ' <a class="rss" href="/pr/feed.xml">Obserwuj projekty (RSS)</a></p>', 1)
    return site.page("Projekty w Sejmie – Lewo", body, cur="pr", feed=("/pr/feed.xml", "Lewo: projekty ustaw w Sejmie"))


# ------------------------------------------------------------------ listy i strony ogólne
def page_history(site: Site, commits: list, acts: dict) -> str:
    rows, month = [], None
    for c in reversed(commits):
        m = c["date"][:7]
        if m != month:
            month = m
            y, mm = m.split("-")
            rows.append(f'<li class="mh">{MON_NOM[int(mm) - 1]} {y}</li>')
        rows.append(log_row(c, site.today, acts).replace("<li>", f'<li data-acts="{esc(" ".join(c["acts"]))}">', 1))
    opts = "".join(f'<option value="{esc(a["eli"])}">{esc(short_name(a["title"]))} – {esc(a["title"])}</option>' for a in acts.values())
    body = ('<h1>Historia zmian</h1><p class="lead">Gałąź <code>prawo</code>: jeden commit na każdą nowelizację w dniu wejścia w życie. '
            'Ustawy z kilkoma terminami wejścia w życie mają kilka commitów. Graf z projektami ustaw jest na stronie każdej ustawy.</p>'
            '<div class="toolbar"><label for="hf">Ustawa</label><select id="hf" data-history-filter><option value="">wszystkie</option>'
            f'{opts}</select><span class="note">Graf: ' + " · ".join(f'<a href="/akt/{a["slug"]}/historia">{esc(short_name(a["title"]))}</a>' for a in acts.values())
            + f'</span></div><ul class="log" id="hl">{"".join(rows)}</ul>')
    return site.page("Historia zmian – Lewo", body, cur="historia")


# nazwy potoczne, po których ludzie szukają ustawy (wyszukiwanie w drzewie ustaw)
ALIAS = {
    "DU/1991/350": "pit podatek dochodowy od osób fizycznych skala podatkowa ulga podatkowa",
    "DU/1992/86": "cit podatek dochodowy od osób prawnych spółki estoński",
    "DU/1998/930": "ryczałt ewidencjonowany karta podatkowa",
    "DU/1997/926": "ordynacja podatkowa przedawnienie interpretacja",
    "DU/2011/112": "kodeks wyborczy wybory kadencja wójt burmistrz prezydent miasta okręg komisja wyborcza",
    "DU/1997/553": "kodeks karny przestępstwo kara grzywna więzienie",
    "DU/2017/59": "prawo oświatowe szkoła uczeń nauczyciel przedszkole",
    "DU/1964/59": "kodeks rodzinny opiekuńczy małżeństwo rozwód alimenty piecza władza rodzicielska",
    "DU/2004/535": "vat podatek od towarów i usług faktura",
    "DU/2016/1947": "kas krajowa administracja skarbowa urząd skarbowy",
    "DU/1966/151": "egzekucja w administracji zajęcie wynagrodzenia",
    "DU/1999/930": "kks kodeks karny skarbowy",
    "DU/2006/1635": "opłata skarbowa",
    "DU/2009/11": "akcyza podatek akcyzowy",
    "DU/1995/702": "nip ewidencja i identyfikacja podatników",
}


def act_rows(site: Site, acts: list, list_id: str = "") -> str:
    out = []
    for a in acts:
        cp = a["checkpoints"][-1] if a["checkpoints"] else None
        fut = f' · {a["future"]} zaplanowanych' if a["future"] else ""
        score = pct(cp["score"]) if cp else "–"
        width = (cp["score"] * 100) if cp else 0
        alias = " ".join((short_name(a["title"]), a["title"], dzu(a["eli"]), a["eli"], a["slug"], ALIAS.get(a["eli"], ""))).lower()
        out.append(f'<li class="actrow" data-find="{esc(alias)}"><div class="an2">{esc(short_name(a["title"]))}</div>'
                   f'<div class="ad"><a class="at" href="/akt/{a["slug"]}">{esc(a["title"])}</a>'
                   f'<div class="note">{esc(dzu(a["eli"]))} · {a["versions"]} wersji · ostatnia zmiana {fmt(a["last"])}{fut}</div></div>'
                   f'<div class="aq"><span class="note">zgodność</span> <b>{score}</b>'
                   f'<div class="meter" aria-hidden="true"><i style="width:{width:.1f}%"></i></div></div>'
                   f'<div class="al"><a href="/akt/{a["slug"]}">Tekst</a><a href="/akt/{a["slug"]}/historia">Historia</a></div></li>')
    ident = f' id="{list_id}"' if list_id else ""
    return f'<ul class="acts"{ident}>{"".join(out)}</ul>'


def page_quality(site: Site, acts: list, commits: list) -> str:
    by_eli = {c["eli"]: c for c in commits if c.get("eli")}
    parts = []
    for a in acts:
        rows = "".join(
            f'<tr><td><a href="/zmiana/{by_eli[c["eli"]]["sha"][:12] if c["eli"] in by_eli else ""}">{esc(dzu(c["eli"]))}</a></td><td>{fmt(c["date"])}</td>'
            f'<td><b>{pct(c["score"])}</b><div class="meter"><i style="width:{c["score"] * 100:.1f}%"></i></div></td>'
            f'<td class="num">{c["mismatch"]} / {c["units"]}</td></tr>' for c in a["checkpoints"])
        gaps = [c for c in commits if (c.get("stats") or {}).get(a["eli"]) and any(
            (c["stats"][a["eli"]].get(k) or 0) for k in ("unparsed", "nested", "conflict"))]
        gl = ""
        if gaps:
            gl = (f'<details class="unp"><summary>Nowelizacje z lukami: {len(gaps)}</summary><table class="ops"><tbody>' + "".join(
                f'<tr><td><a href="/zmiana/{c["sha"][:12]}">{esc(c["subject"])}</a></td><td>{fmt(c["date"])}</td><td>'
                + ", ".join(x for x in (f'{c["stats"][a["eli"]]["conflict"]} konfl.' if c["stats"][a["eli"]].get("conflict") else "",
                                         f'{c["stats"][a["eli"]]["unparsed"]} nierozpozn.' if c["stats"][a["eli"]].get("unparsed") else "",
                                         "nowelizacja nowelizacji" if c["stats"][a["eli"]].get("nested") else "") if x)
                + "</td></tr>" for c in gaps) + "</tbody></table></details>")
        parts.append(f'<h2 id="{a["slug"]}">{esc(a["title"])}</h2>' + (
            f'<div class="scroll"><table class="ops"><thead><tr><th>Tekst jednolity</th><th>Data</th><th>Zgodność</th><th class="num">Jednostki różne</th></tr></thead>'
            f'<tbody>{rows}</tbody></table></div>' if rows else '<p class="note">Brak późniejszych tekstów jednolitych do porównania.</p>') + gl)
    body = ('<h1>Jakość rekonstrukcji</h1><p class="note"><a href="/jakosc/reguly">Reguły parsera i ich zastosowania →</a></p>'
            '<p class="lead">Każdy kolejny tekst jednolity to test. Porównujemy z nim tekst odtworzony z nowelizacji, '
            'jednostka po jednostce, z pominięciem różnic czysto redakcyjnych (odesłania do Dz.U., odstępy, myślniki, indeksy górne gubione w PDF) '
            'i bez załączników, których tabele w HTML i PDF mają inny układ. Tekst jednolity pokazuje też zmiany, które wejdą '
            'w życie później (§ 106a „Zasad techniki prawodawczej”) – te jednostki porównujemy w brzmieniu obowiązującym w dniu '
            'obwieszczenia. Potem tekst urzędowy staje się nową bazą.</p>' + "".join(parts))
    return site.page("Jakość rekonstrukcji – Lewo", body, cur="jakosc")


KIND_PL = {"replace_unit": "nowe brzmienie", "replace_text": "zastąpienie", "insert_text": "dodanie wyrazów",
           "delete_text": "skreślenie", "replace_punct": "znak na końcu", "insert_unit": "dodanie jednostki",
           "repeal_unit": "uchylenie", "renumber": "przenumerowanie"}


def page_rules(site: Site, u: dict) -> str:
    """Katalog reguł parsera z liczbą zastosowań w historii (Jakość → Reguły)."""
    fam_rows: dict[str, list[str]] = {}
    for r in u["rules"]:
        st = r.get("statuses") or {}
        ok = st.get("ok", 0) + st.get("fuzzy", 0) + st.get("skip", 0)
        flag = ('<span class="chip warn">brak zastosowań</span>' if r["acts"] == 0 else
                '<span class="chip warn">jedno zastosowanie</span>' if r["acts"] == 1 else "")
        ex = r.get("example")
        exh = (f'<details><summary>przykład</summary><p class="note">{esc(dzu(ex["eli"]))}, {esc(ex["ref"])}</p>'
               f'<blockquote>{esc(ex["text"][:300])}</blockquote></details>') if ex else ""
        kinds = ", ".join(f'{KIND_PL.get(k, k)} {n}' for k, n in sorted((r.get("kinds") or {}).items(), key=lambda x: -x[1]))
        fam_rows.setdefault(r.get("family", "inne"), []).append(
            f'<tr><td><code>{esc(r["name"])}</code> {flag}<div class="note">{esc(r.get("effect", ""))}</div>'
            f'<div class="note"><i>{esc(r.get("pattern", ""))}</i></div>{exh}</td>'
            f'<td>{esc(r.get("ztp", ""))}</td><td class="num">{r["ops"]}<div class="note">{esc(kinds)}</div></td>'
            f'<td class="num">{r["acts"]}</td><td class="num">{pct(ok / r["ops"]) if r["ops"] else "–"}</td></tr>')
    fam_title = {"adres": "Adres zmiany", "brzmienie": "Nowe brzmienie", "fragment": "Zmiana fragmentu tekstu",
                 "wiele miejsc": "To samo określenie w wielu przepisach", "dodanie": "Dodanie jednostek", "uchylenie": "Uchylenie"}
    parts = "".join(
        f'<h2>{esc(fam_title.get(f, f))}</h2><div class="scroll"><table class="ops rules"><colgroup><col class="c-rule"><col class="c-ztp">'
        f'<col class="c-n"><col class="c-a"><col class="c-ok"></colgroup><thead><tr><th>Reguła</th><th>Podstawa (ZTP)</th>'
        f'<th class="num">Operacje</th><th class="num">Ustawy zmieniające</th><th class="num">Bez konfliktu</th></tr></thead>'
        f'<tbody>{"".join(rows)}</tbody></table></div>' for f, rows in fam_rows.items())
    merged = ('<h2>Reguły połączone</h2><p class="note">Wcześniej osobne reguły z jednym zastosowaniem albo bez zastosowań, '
              'teraz warianty reguł ogólnych: <code>dodanie_na_koncu</code>, <code>skreslenie_po_wyrazach</code>, '
              '<code>dodanie_wyrazow_przed</code>, <code>koniec_interpunkcja</code>, <code>zmiana_interpunkcji</code>, '
              '<code>zastapienie_wyrazow</code>, <code>skreslenie_wyrazow</code>, <code>dodanie_wyrazow_po</code> → '
              '<code>zmiana_fragmentu</code> (§ 87 ust. 3); <code>zastapienie_wszystkie_formy</code> → '
              '<code>zmiana_wielu_miejsc</code> (§ 88); <code>dodanie_zdania</code>, <code>skreslenie_zdania</code> → '
              '<code>zmiana_zdania</code>; <code>dodanie_czesci_wspolnej</code> → <code>dodanie_jednostki</code>; '
              '<code>tytul_rozdzialu</code> → zakres „tytuł rozdziału” w każdej regule; <code>uchylenie_postpos</code> '
              '(zasłonięta przez <code>uchylenie</code>) – usunięta.</p>')
    single = ", ".join(f"<code>{esc(x)}</code>" for x in u["single"]) or "brak"
    unused = ", ".join(f"<code>{esc(x)}</code>" for x in u["unused"]) or "brak"
    body = ('<h1>Reguły parsera</h1><p class="note"><a href="/ztp#nowelizacja">Jak zmienia się ustawę – wyjaśnienie zwykłym językiem →</a></p>'
            '<p class="lead">Ustawy zmieniające pisze się według <a href="https://api.sejm.gov.pl/eli/acts/DU/2002/908">'
            '„Zasad techniki prawodawczej”</a> (rozporządzenie Prezesa Rady Ministrów z 20 czerwca 2002 r.). Dział II tego rozporządzenia '
            'podaje gotowe zwroty: „otrzymuje brzmienie”, „wyrazy „…” zastępuje się wyrazami „…””, „po art. X dodaje się art. Xa”. '
            'Lewo ma jedną regułę na każdy taki zwrot i liczy, ile razy każda reguła zadziałała w historii zmian.</p>'
            f'<div class="banner"><b>Jedno zastosowanie</b> (jedna ustawa zmieniająca): {single}. <b>Brak zastosowań</b>: {unused}. '
            'Takie reguły to kandydaci do uogólnienia albo usunięcia.</div>'
            f'<p class="note">Operacje razem: {u["total_ops"]}. Nowelizacja nowelizacji (§ 91 ZTP) nie ma osobnych reguł: '
            'zmiany ustawy zmieniającej nanosimy na jej tekst tymi samymi regułami, a potem czytamy ten tekst jak każdą inną nowelizację.</p>'
            + parts + merged)
    return site.page("Reguły parsera – Lewo", body, cur="jakosc")


def page_404(site: Site) -> str:
    return site.page("Nie ma takiej strony – Lewo", '<h1>Nie ma takiej strony</h1><p class="lead">Adres mógł się zmienić po przebudowie. '
                     'Zacznij od <a href="/prawo">spisu prawa</a> albo <a href="/historia">historii zmian</a>.</p>')


# ------------------------------------------------------------------ strona główna i „O projekcie”
STEPS = [
    ("Projekt", "Rząd, posłowie, Senat, Prezydent albo obywatele składają projekt ustawy. Lewo pokazuje go na tle prawa, "
                "które obowiązuje w tym dniu."),
    ("Sejm", "Komisje i trzy czytania. Każda poprawka zmienia tekst projektu – widać, co dokładnie zmieniło się między wersjami."),
    ("Senat", "Senat przyjmuje ustawę bez poprawek, wprowadza poprawki albo ją odrzuca. O poprawkach decyduje potem Sejm."),
    ("Prezydent", "Podpisuje ustawę albo ją wetuje. Weto zatrzymuje ustawę, chyba że Sejm odrzuci je większością 3/5 głosów."),
    ("Wejście w życie", "Ustawa ogłoszona w Dzienniku Ustaw zaczyna obowiązywać w wyznaczonym dniu – czasem dopiero po kilku latach. "
                        "Wtedy zmienia się tekst ustaw, które poprawia."),
]

HERO_LEGEND = ('<ul class="legend mini" aria-label="Legenda">'
               '<li><svg width="14" height="14" aria-hidden="true"><circle cx="7" cy="7" r="5.5" fill="var(--ink)"/></svg>zmiana weszła w życie</li>'
               '<li><svg width="14" height="14" aria-hidden="true"><circle cx="7" cy="7" r="5" fill="var(--bg)" stroke="var(--ink)" stroke-width="2" stroke-dasharray="2.5 2"/></svg>wejdzie w życie</li>'
               '<li><svg width="14" height="14" aria-hidden="true"><circle cx="7" cy="7" r="4.5" fill="var(--bg)" stroke="var(--lane)" stroke-width="2"/></svg>etap prac nad projektem</li>'
               '<li><svg width="14" height="14" aria-hidden="true"><path d="M3 3l8 8M11 3l-8 8" stroke="var(--red)" stroke-width="2.5" stroke-linecap="round"/></svg>weto</li></ul>')


def _last_sitting(ov: dict, sittings: list, today: str):
    """Ostatnie posiedzenie, na którym Sejm pracował nad ustawami: (posiedzenie, projekty)."""
    from .render_sejm import sitting_rows_for
    for s in sorted([x for x in sittings if x["from"] <= today], key=lambda x: (x["from"], x["number"]), reverse=True):
        rows = sitting_rows_for(ov, s["term"], s["number"])
        if rows:
            return s, rows
    return None, []


def sitting_days_txt(s: dict) -> str:
    a, b = s["from"], s["to"]
    if a == b:
        return fmt_long(a)
    if a[:7] == b[:7]:
        return f'{int(a[8:10])}–{fmt_long(b)}'
    return f"{fmt(a)} – {fmt_long(b)}"


def cut(t: str, n: int) -> str:
    """Skrót tytułu do granicy słowa – bez ucinania w środku wyrazu."""
    t = " ".join((t or "").split())
    return t if len(t) <= n else t[:n].rsplit(" ", 1)[0] + "…"


def _panel_bills(rows: list, term: int, limit: int = 6) -> str:
    """Projekty z ostatniego posiedzenia: co się z nimi stało i jak wypadło głosowanie nad całością."""
    from .render_sejm import _bill_summary
    out = []
    rank = {"uchwalono": 0, "odrzucono": 1}
    def key(r):
        dec = " ".join(e.get("dec", "") for e in r[1] if e["k"] == "etap").lower()
        return (min((v for k, v in rank.items() if k in dec), default=2), 0 if r[0].get("lewo") else 1)
    for b, ev in sorted(rows, key=key)[:limit]:
        num = str(b["n"])
        href = f'/pr/{term}-{num}' if b.get("lewo") else (b.get("url") or "#")
        what, (votes, _) = _bill_summary(ev)
        res = ""
        for v in votes:
            if (v.get("y") or 0) + (v.get("n") or 0):
                res = f'<span class="res">{v.get("y")}:{v.get("n")}</span>'
        mark = '<span class="chip merged">w Lewie</span>' if b.get("lewo") else ""
        out.append(f'<li><a href="{esc(href)}">druk {esc(num)}</a><span class="what">{esc(what)}</span>{res}{mark}'
                   f'<div class="t">{esc(cut(b.get("title"), 130))}</div>{_why(b)}</li>')
    return "".join(out)


def _why(b: dict) -> str:
    """Czego projekt dotyczy – z opisu w API Sejmu; bez tego sam tytuł druku niewiele mówi."""
    return f'<div class="why">{esc(b["why"])}</div>' if b.get("why") else ""     # CSS przycina do dwóch wierszy


def _recent_passed(ov: dict, index: dict, term: int, skip: set, limit: int = 5) -> str:
    """Ustawy ostatnio uchwalone przez Sejm – niezależnie od tego, czy Lewo ma ich tekst."""
    best: dict[str, tuple] = {}
    for sit, rows in (ov.get("events") or {}).items():
        for x in rows:
            for e in x["ev"]:
                if e["k"] == "etap" and (e.get("dec") or "").lower().startswith("uchwalono"):
                    cur = best.get(x["n"])
                    if not cur or e["d"] > cur[0]:
                        best[x["n"]] = (e["d"], int(sit), x["ev"])
    out = []
    for num, (date, sit, ev) in sorted(best.items(), key=lambda kv: kv[1][0], reverse=True):
        if num in skip:
            continue
        b = index.get(num)
        if not b:
            continue
        href = f'/pr/{term}-{num}' if b.get("lewo") else (b.get("url") or "#")
        res = ""
        for v in ev:
            if v["k"] == "glos" and "całość" in (v.get("desc") or ""):
                res = f'<span class="res">{v.get("y")}:{v.get("n")}</span>'
        mark = '<span class="chip merged">w Lewie</span>' if b.get("lewo") else ""
        out.append(f'<li><a href="{esc(href)}">druk {esc(num)}</a>'
                   f'<span class="what">uchwalona {fmt(date)} · <a href="/posiedzenia/{term}#p{term}-{sit}">{sit}. posiedzenie</a></span>'
                   f'{res}{mark}<div class="t">{esc(cut(b.get("title"), 130))}</div>{_why(b)}</li>')
        if len(out) >= limit:
            break
    return "".join(out)


def kanban(cols: list[dict], label: str = "") -> str:
    """Tablica kanban: kolumna = etap, karta = projekt albo zmiana w prawie."""
    out = []
    for c in cols:
        if not c.get("cards") and not c.get("keep"):
            continue
        n = c.get("n")
        head = (f'<div class="ch"><b>{esc(c["label"])}'
                + (f'<span class="sub">{esc(c["sub"])}</span>' if c.get("sub") else "") + "</b>"
                + (f'<span class="n">{n}</span>' if n is not None else "") + "</div>")
        more = ""
        if c.get("more"):
            href, text = c["more"]
            more = f'<p class="more"><a href="{esc(href)}">{esc(text)}</a></p>'
        out.append(f'<li id="{esc(c.get("id") or "")}">{head}<ul class="cl">{"".join(c["cards"])}</ul>{more}</li>')
    if not out:
        return ""
    lab = f' aria-label="{esc(label)}"' if label else ""
    return f'<ol class="board"{lab}>{"".join(out)}</ol>'


def kan_card(head: str, title: str, notes: str = "", lewo: bool = False, why: str = "", data: str = "") -> str:
    return (f'<li class="card-k{" lewo" if lewo else ""}"{data}><div class="kh">{head}</div>'
            f'<div class="kt">{esc(title)}</div>'
            + (f'<div class="kn">{notes}</div>' if notes else "")
            + (f'<div class="why">{esc(why)}</div>' if why else "") + "</li>")


def _ord(d) -> int:
    return int(str(d or "").replace("-", "") or 0)


def bill_card(b: dict, term: int, acts: Optional[list] = None, note: str = "", why: bool = True) -> str:
    """Karta projektu ustawy: druk, tytuł, czas na etapie i to, czy Lewo ma tekst zmienianych ustaw."""
    num = str(b["n"])
    href = f'/pr/{b["key"]}' if b.get("key") else (f"/pr/{term}-{num}" if b.get("lewo") else (b.get("url") or "#"))
    head = f'<a href="{esc(href)}">druk {esc(num)}</a>'
    if b.get("lewo"):
        head += '<span class="chip merged">w Lewie</span>'
    if b.get("urgent"):
        head += '<span class="chip warn">pilny</span>'
    notes = []
    if note:
        notes.append(note)
    elif b.get("days") is not None:
        notes.append(f'{b["days"]} {plural(b["days"], "dzień", "dni", "dni")} na tym etapie')
    if b.get("ini"):
        notes.append(esc(b["ini"]))
    for a in acts or []:
        notes.append(f'<span class="an">{esc(a)}</span>')
    data = f' data-v="{esc(b.get("lane") or "")}{" lewo" if b.get("lewo") else ""}"'
    return kan_card(head, cut(b.get("title"), 150), " · ".join(notes), bool(b.get("lewo")),
                    (b.get("why") or "") if why else "", data=data)


def sejm_lanes(now: list, ov: Optional[dict]) -> list[dict]:
    """Projekty w toku rozłożone na tory tablicy: wszystkie z API, śledzone w Lewie na początku kolumny."""
    from .site_sejm import LANES, LANE_OF
    by: dict[str, list] = {}
    for b in (ov or {}).get("bills") or []:
        if b.get("outcome") or not b.get("state"):
            continue
        lane = LANE_OF.get(b["state"])
        if lane:
            by.setdefault(lane, []).append({**b, "lane": lane})
    mine = {g["state"]: g for g in now or []}
    acts_of = {str(it["number"]): it.get("acts") or [] for g in (now or []) for it in g["items"]}
    lanes = []
    for key, label, _states in LANES:
        if key == "ogloszona":                       # „ogłoszona, czeka na wejście w życie” zna tylko Lewo
            g = mine.get("ogloszona")
            items = [{"n": str(it["number"]), "title": it["title"], "lewo": True, "ini": it.get("initiator"),
                      "entry": it.get("entry"), "lane": key, "key": it.get("key"), "acts": it.get("acts") or []}
                     for it in (g["items"] if g else [])]
            items.sort(key=lambda x: str(x.get("entry") or ""))
        else:
            items = list(by.get(key) or [])
            have = {str(b["n"]) for b in items}
            for st in _states:                       # projekty z Lewa spoza przeglądu (inna kadencja, starszy plik)
                for it in (mine.get(st) or {}).get("items") or []:
                    if str(it["number"]) not in have:
                        items.append({"n": str(it["number"]), "title": it["title"], "lewo": True, "lane": key,
                                      "key": it.get("key"), "ini": it.get("initiator"), "days": it.get("days"),
                                      "since": it.get("since"), "acts": it.get("acts") or []})
            items.sort(key=lambda x: (0 if x.get("lewo") else 1, -_ord(x.get("since"))))
        lanes.append({"id": f"etap-{key}", "label": label, "n": len(items), "items": items, "acts": acts_of})
    return lanes


def sejm_board(now: list, ov: Optional[dict], limit: int = 4) -> str:
    """Tablica „Teraz w Sejmie”: po kilka projektów na torze, reszta w pełnym wykazie."""
    term = int((ov or {}).get("term") or 0)
    cols = []
    for lane in sejm_lanes(now, ov):
        cards = []
        for b in lane["items"][:limit]:
            acts = b.get("acts") or lane["acts"].get(str(b["n"]), [])
            note = f'wejdzie w życie {fmt(b["entry"])}' if b.get("entry") else ""
            cards.append(bill_card(b, term, acts, note, why=not b.get("entry")))
        rest = lane["n"] - len(cards)
        mine = sum(1 for b in lane["items"] if b.get("lewo"))
        cols.append({"id": lane["id"], "label": lane["label"], "n": lane["n"], "cards": cards,
                     "sub": f"w Lewie: {mine}" if mine else "",
                     "more": (f'/projekty#{lane["id"]}',
                              f'i {rest} {plural(rest, "dalszy", "dalsze", "dalszych")} →') if rest > 0 else None})
    return kanban(cols, "Projekty ustaw w Sejmie według etapu")


def days_between(a: str, b: str) -> int:
    from .legis import days
    return days(a, b) or 0


def law_board(commits: list, acts_map: dict, today: str, limit: int = 4) -> str:
    """Tablica zmian w tekstach ustaw: co czeka na wejście w życie, co weszło ostatnio, co wcześniej."""
    real = [c for c in commits if c["kind"] in ("nowelizacja", "tekst-ogloszony")]
    future = sorted([c for c in real if c["date"] > today], key=lambda c: c["date"])
    past = sorted([c for c in real if c["date"] <= today], key=lambda c: c["date"], reverse=True)
    month = [c for c in past if days_between(c["date"], today) <= 30]
    older = [c for c in past if days_between(c["date"], today) > 30]

    def card(c, note):
        chips = "".join(f'<span class="an">{esc(short_name(acts_map[a]["title"]))}</span>' for a in c["acts"] if a in acts_map)
        head = f'<a href="/zmiana/{c["sha"][:12]}">{fmt(c["date"])}</a>'
        return kan_card(head, cut(c["subject"], 150), f'{note} · {chips}' if chips else note)

    def more(xs, word):
        n = len(xs) - limit
        return ("/historia", f'i {n} {plural(n, "dalsza", "dalsze", "dalszych")} →') if n > 0 else ("/historia", word)
    cols = [
        {"id": "zmiany-czekaja", "label": "Wejdzie w życie", "n": len(future), "keep": True,
         "cards": [card(c, f'za {days_between(today, c["date"])} {plural(days_between(today, c["date"]), "dzień", "dni", "dni")}')
                   for c in future[:limit]], "more": more(future, "wszystkie zaplanowane →")},
        {"id": "zmiany-weszly", "label": "Weszło w życie w ostatnim miesiącu", "n": len(month), "keep": True,
         "cards": [card(c, "obowiązuje") for c in month[:limit]], "more": more(month, "cała historia →")},
        {"id": "zmiany-wczesniej", "label": "Wcześniejsze zmiany", "n": len(older), "keep": True,
         "cards": [card(c, fmt_long(c["date"])) for c in older[:limit]], "more": ("/historia", "cała historia zmian →")},
    ]
    return kanban(cols, "Zmiany w tekstach ustaw")


def sejm_now_html(now: list, sittings: list, today: str, ov: Optional[dict] = None,
                  last_sitting: Optional[tuple] = None, acts: int = 0) -> str:
    """Panel „Teraz w Sejmie”: posiedzenie, co Sejm na nim zrobił i tor etapów wszystkich projektów."""
    from .render_sejm import is_now
    if not now and not ov:
        return ""
    cur = next((s for s in sittings or [] if is_now(s, today)), None)
    nxt = next((s for s in sorted(sittings or [], key=lambda v: v["from"]) if s["from"] > today), None)
    if cur:
        when = (f'<span class="live" aria-hidden="true"></span><b>Trwa {cur["number"]}. posiedzenie Sejmu</b>'
                f' · {sitting_days_txt(cur)}')
    elif nxt:
        num = f'{nxt["number"]}. posiedzenie' if nxt["number"] else "Kolejne posiedzenie"
        when = f'<b>Najbliższe: {num} Sejmu</b> · {sitting_days_txt(nxt)}'
    else:
        when = "<b>Sejm</b>"
    term = int((ov or {}).get("term") or 0) or (sittings[0]["term"] if sittings else 0)
    sit, rows = _last_sitting(ov, sittings or [], today) if ov else (None, [])
    live = sum(1 for b in (ov or {}).get("bills") or [] if not b.get("outcome"))
    tracked_live = sum(len(g["items"]) for g in now if g["state"] != "ogloszona")
    passed = sum(1 for _, ev in rows for e in ev if e["k"] == "etap" and (e.get("dec") or "").lower().startswith("uchwalono"))
    nums = []
    if live:
        nums.append((live, f'{plural(live, "projekt ustawy czeka", "projekty ustaw czekają", "projektów ustaw czeka")} '
                           "w Sejmie na kolejny krok", "/projekty"))
    if rows:
        nums.append((len(rows), f'{plural(len(rows), "projekt", "projekty", "projektów")} na {sit["number"]}. posiedzeniu',
                     f'/posiedzenia/{term}#p{term}-{sit["number"]}'))
        if passed:
            nums.append((passed, f'{plural(passed, "ustawa uchwalona", "ustawy uchwalone", "ustaw uchwalonych")} na nim',
                         f'/posiedzenia/{term}#p{term}-{sit["number"]}'))
    if acts:
        nums.append((acts, f'{plural(acts, "ustawa", "ustawy", "ustaw")} z pełną historią tekstu w Lewie', "/prawo#ob-hist"))
    nums_html = "".join(f'<li><a href="{esc(h)}"><b>{n}</b><span>{t}</span></a></li>' for n, t, h in nums)
    body = ""
    if rows:
        from .site_sejm import overview_index
        head = ("Co Sejm robi na" if cur and sit["number"] == cur["number"] else "Co Sejm zrobił na")
        body = (f'<h3>{head} {sit["number"]}. posiedzeniu <span class="d">({sitting_days_txt(sit)})</span></h3>'
                f'<ul class="sn-bills">{_panel_bills(rows, term)}</ul>')
        recent = _recent_passed(ov, overview_index(ov), term, {str(b["n"]) for b, _ in rows})
        if recent:
            body += f'<h3>Ostatnio uchwalone przez Sejm</h3><ul class="sn-bills">{recent}</ul>'
        body += (f'<p class="sn-more"><a href="/posiedzenia/{term}#p{term}-{sit["number"]}">Całe posiedzenie →</a>'
                 f' <a href="/posiedzenia">Wszystkie posiedzenia →</a>'
                 f' <a href="/projekty">Wszystkie projekty w Sejmie →</a></p>')
    elif last_sitting:
        body = sitting_summary(*last_sitting)
    note = (f'Lewo ma pełny tekst i historię zmian {acts} '
            f'{plural(acts, "ustawy", "ustaw", "ustaw")} – zmienia je {tracked_live} '
            f'{plural(tracked_live, "projekt", "projekty", "projektów")} z tych, które są teraz w Sejmie. Przebieg prac '
            'pokazujemy dla wszystkich projektów ustaw; te z pełnym tekstem w Lewie są oznaczone.' if ov else
            'Projekty zmieniające ustawy, których pełny tekst ma Lewo.')
    return (f'<div class="sejm-now"><p class="sn-when">{when}</p><ul class="sn-nums">{nums_html}</ul>{body}</div>'
            f'<p class="lead">{note}</p>'
            f'{sejm_board(now, ov)}')


def law_day_rows(acts: list, commits: list, today: str, back: int = 5, fwd: int = 5) -> list:
    """Zmiany pogrupowane po dniu wejścia w życie: dzień → {ustawa: zmiany}.

    Nazwa aktu zmieniającego nic nie mówi czytelnikowi, więc w nagłówku liczy się
    tylko to, która ustawa się zmienia i ile jej zmian wchodzi danego dnia."""
    info = {a["eli"]: a for a in acts}
    real = [c for c in commits if c["kind"] in ("nowelizacja", "tekst-ogloszony")]
    days: dict = {}
    for c in real:
        for e in c["acts"]:
            if e in info:
                days.setdefault(c["date"], {}).setdefault(e, []).append(c)
    dates = sorted(days)
    past = [(d, days[d]) for d in dates if d <= today][-back:]
    future = [(d, days[d]) for d in dates if d > today][:fwd]
    return ([(d, per, "fut") for d, per in reversed(future)] + [(None, None, "today")]
            + [(d, per, "past") for d, per in reversed(past)])


def law_day_cells(per: dict, info: dict, limit: int = 3) -> str:
    """Ustawy zmieniane danego dnia, z liczbą zmian; link prowadzi do samej zmiany."""
    items = sorted(per.items(), key=lambda kv: (-len(kv[1]), short_name(info[kv[0]]["title"])))
    out = []
    for eli, cs in items[:limit]:
        a, n = info[eli], len(cs)
        href = (f'/zmiana/{cs[0]["sha"][:12]}' if n == 1
                else (f'/akt/{a["slug"]}/historia' if a.get("slug") else "/historia"))
        cnt = f'{n} {plural(n, "zmiana", "zmiany", "zmian")}'
        out.append(f'<a class="lw" href="{esc(href)}" title="{esc(a["title"])}">'
                   f'<b>{esc(short_name(a["title"]))}</b> <span class="n">{cnt}</span></a>')
    rest = len(items) - limit
    if rest > 0:
        out.append(f'<a class="lw rest" href="/historia">i {rest} '
                   f'{plural(rest, "inna ustawa", "inne ustawy", "innych ustaw")}</a>')
    return "".join(out)


def whole_law_card(acts: list, commits: list, today: str, now: Optional[list] = None) -> str:
    """Nagłówek strony: stan całego prawa, a nie jednej ustawy.

    Jeden wiersz na dzień: data, zmieniane ustawy i ile zmian każdej z nich wtedy
    wchodzi w życie – bez nazw aktów zmieniających. Dzień dzisiejszy pośrodku."""
    info = {a["eli"]: a for a in acts}
    real = [c for c in commits if c["kind"] in ("nowelizacja", "tekst-ogloszony")]
    rows = law_day_rows(acts, commits, today)
    lis = []
    shown = {d for d, _, k in rows if k == "fut"}
    later = sorted({c["date"] for c in real if c["date"] > today
                    and any(a in info for a in c["acts"])} - shown)
    if later:
        lis.append(f'<li class="gr k-planned later"><span class="d">później</span>'
                   f'<a class="t" href="/historia">i {len(later)} '
                   f'{plural(len(later), "dalszy termin", "dalsze terminy", "dalszych terminów")} '
                   f'– do {fmt(later[-1])} →</a></li>')
    for d, per, kind in rows:
        if kind == "today":
            lis.append(f'<li class="gr today"><span class="d">{fmt(today)}</span>'
                       '<span class="t">dziś – wyżej zmiany zaplanowane</span></li>')
            continue
        left = days_between(today, d)
        when = (f'<span class="cx"><span class="an">za {left} '
                f'{plural(left, "dzień", "dni", "dni")}</span></span>' if kind == "fut" else "")
        lis.append(f'<li class="gr k-{"planned" if kind == "fut" else "commit"}">'
                   f'<span class="d">{fmt(d)}</span>'
                   f'<span class="t"><span class="dm">{fmt(d)} · </span>{law_day_cells(per, info)}</span>'
                   f'{when}</li>')
    waiting = len([c for c in real if c["date"] > today])
    in_sejm = sum(len(g["items"]) for g in (now or []) if g["state"] != "ogloszona")
    note = f'{len(acts)} ustaw · {waiting} {plural(waiting, "zmiana czeka", "zmiany czekają", "zmian czeka")} na wejście w życie'
    if in_sejm:
        note += (f' · {in_sejm} {plural(in_sejm, "projekt w Sejmie zmienia", "projekty w Sejmie zmieniają", "projektów w Sejmie zmienia")} '
                 'te ustawy')
    return (f'<figure class="hero-graph whole"><figcaption><a href="/historia">Stan całego prawa</a>'
            f'<span class="note">{note}</span></figcaption>'
            f'<div class="graph plain days"><ol class="grows">{"".join(lis)}</ol></div>'
            f'<a class="more" href="/historia">Wszystkie zmiany →</a></figure>')


def sitting_summary(sit: dict, ev: list) -> str:
    """Jedno zdanie o tym, co Sejm zrobił na ostatnim posiedzeniu ze śledzonymi ustawami."""
    if not sit or not ev:
        return ""
    low = lambda e: (e.get("name") or "").lower()                              # noqa: E731
    readings = sum(1 for e in ev if e["kind"] == "etap" and "czytanie" in low(e))
    passed = sum(1 for e in ev if e["kind"] == "etap" and (e.get("decision") or "").startswith("uchwalono"))
    vetoes = sum(1 for e in ev if e["kind"] == "etap" and "weto" in low(e))
    reports = sum(1 for e in ev if e["kind"] == "etap" and "sprawozdanie" in low(e))
    votes = sum(1 for e in ev if e["kind"] == "glosowanie")
    bills = len({e["number"] for e in ev})
    parts = []
    if readings:
        parts.append(f'{readings} {plural(readings, "czytanie", "czytania", "czytań")}')
    if reports:
        parts.append(f'{reports} {plural(reports, "sprawozdanie komisji", "sprawozdania komisji", "sprawozdań komisji")}')
    if passed:
        parts.append(f'{passed} {plural(passed, "ustawa uchwalona", "ustawy uchwalone", "ustaw uchwalonych")}')
    if vetoes:
        parts.append(f'{vetoes} {plural(vetoes, "wniosek o ponowne rozpatrzenie", "wnioski o ponowne rozpatrzenie", "wniosków o ponowne rozpatrzenie")}')
    if votes:
        parts.append(f'{votes} {plural(votes, "głosowanie", "głosowania", "głosowań")}')
    what = ", ".join(parts) if parts else "bez zmian w śledzonych ustawach"
    days = fmt(sit["from"]) if sit["to"] == sit["from"] else (
        f'{int(sit["from"][8:10])}–{fmt(sit["to"])}' if sit["from"][:7] == sit["to"][:7]
        else f'{fmt(sit["from"])} – {fmt(sit["to"])}')
    return (f'<p class="last-sit"><b>Ostatnie posiedzenie ({sit["number"]}., {days})</b>: {what} '
            f'– {bills} {plural(bills, "projekt", "projekty", "projektów")} '
            f'{plural(bills, "dotyczący", "dotyczące", "dotyczących")} śledzonych ustaw. '
            f'<a href="/posiedzenia/{sit["term"]}#p{sit["term"]}-{sit["number"]}">Co dokładnie →</a></p>')


HEAD_RANK = {"CZĘŚĆ": 0, "Część": 0, "KSIĘGA": 1, "Księga": 1, "TYTUŁ": 2, "Tytuł": 2,
             "DZIAŁ": 3, "Dział": 3, "Rozdział": 4, "Oddział": 5}


RX_HEAD_TAIL = re.compile(r"\s+(?:Art\.\s*\d|§\s*\d|(?:CZĘŚĆ|KSIĘGA|TYTUŁ|DZIAŁ|Dział|Rozdział|Oddział)\s+[IVXLCDM\d]+\b)")


def _head_title(title: str) -> str:
    """Sam tytuł jednostki: bez doklejonego nagłówka niższego rzędu ani tekstu artykułu."""
    t = RX_HEAD_TAIL.split(" ".join(title.split()), 1)[0]
    return t if len(t) <= 110 else t[:108].rstrip() + "…"


def act_outline(flat: list) -> list:
    """Systematyka ustawy z nagłówków przy artykułach: zagnieżdżone węzły
    {"k": rodzaj, "n": numer, "t": tytuł, "a": pierwszy art., "z": ostatni art., "c": dzieci}."""
    roots: list = []
    stack: list = []
    for k, r in flat:
        if "/" in k or r.get("t") not in ("art", "par"):
            continue
        num = r.get("n") or ""
        for h in r.get("h") or []:
            head, _, title = h.partition(" | ")
            kind, _, n = head.partition(" ")
            if kind not in HEAD_RANK:
                continue
            rank = HEAD_RANK[kind]
            while stack and stack[-1]["r"] >= rank:
                stack.pop()
            node = {"k": kind, "n": n, "t": _head_title(title), "a": num, "z": num, "r": rank, "c": [], "u": r["t"]}
            (stack[-1]["c"] if stack else roots).append(node)
            stack.append(node)
        for node in stack:
            node["z"] = num
    return roots


def act_label(title: str) -> tuple[str, str]:
    """(krótka nazwa, przedmiot): „PIT”, „o podatku dochodowym…”; „Kodeks karny”, „”."""
    t = " ".join(title.split())
    rest = re.sub(r"^(?:Ustawa|Ustawa Konstytucyjna|Kodeks)\s+z\s+dnia\s+\d{1,2}\s+\S+\s+\d{4}\s+r\.\s*(?:[-–]\s*)?", "", t)
    short = short_name(t)
    if short == t[:24]:                       # bez skrótu: nazwa to przedmiot ustawy
        short, rest = (rest[:1].upper() + rest[1:], "") if not rest.startswith("o ") else (rest, "")
    elif rest.lower().startswith(short.lower()):
        short, rest = rest, ""                # „Kodeks rodzinny” -> „Kodeks rodzinny i opiekuńczy”
    return short, rest


def _sup(num: str) -> str:
    return re.sub(r"\[([0-9a-z]+)\]", r"<sup>\1</sup>", esc(num))


def _outline_html(slug: str, nodes: list) -> str:
    out = []
    for n in nodes:
        unit = "§" if n["u"] == "par" else "art."
        rng = f'{unit} {_sup(n["a"])}' + (f'–{_sup(n["z"])}' if n["z"] != n["a"] else "")
        href = f'/akt/{slug}#{esc(anchor_id(n["u"] + "-" + n["a"]))}'
        head = (f'<span class="hk">{esc(n["k"])} {esc(n["n"])}</span> <span class="ht">{esc(n["t"])}</span>'
                f' <a class="hr" href="{href}">{rng}</a>')
        if n["c"]:
            out.append(f'<li><details><summary>{head}</summary><ul>{_outline_html(slug, n["c"])}</ul></details></li>')
        else:
            out.append(f'<li class="leaf">{head}</li>')
    return "".join(out)


def act_quality(a: dict) -> tuple[str, str]:
    """(odznaka zgodności do wiersza drzewa, zdanie do rozwinięcia ustawy)."""
    cp = a["checkpoints"][-1] if a["checkpoints"] else None
    if not cp:
        return ('<span class="tq q-na" title="brak późniejszego tekstu jednolitego do porównania">–</span>',
                '<p class="t-q">Zgodność: brak późniejszego tekstu jednolitego do porównania.</p>')
    sc = cp["score"]
    cls = "q-hi" if sc >= 0.99 else "q-mid" if sc >= 0.95 else "q-lo"
    src = f'{fmt_long(cp["date"])}' + (f', {dzu(cp["eli"])}' if cp.get("eli") else "")
    tip = f'zgodność z tekstem jednolitym ({src}): różni się {cp["mismatch"]} z {cp["units"]} przepisów'
    badge = f'<span class="tq {cls}" title="{esc(tip)}"><b>{pct(sc)}</b></span>'
    line = (f'<p class="t-q">Zgodność z ostatnim tekstem jednolitym ({esc(src)}): <b>{pct(sc)}</b> – '
            f'różni się {cp["mismatch"]} z {cp["units"]} przepisów. <a href="/jakosc#{a["slug"]}">Wszystkie porównania →</a></p>')
    return badge, line


def law_tree(acts: list, outlines: dict, now: Optional[list], today: str, find: bool = True) -> str:
    """Drzewo prawa jak drzewo repozytorium: DU / rok / pozycja.tex, pod ustawą jej systematyka.
    `find=False`: bez własnej wyszukiwarki (na /prawo szuka pole całego zbioru)."""
    in_sejm: dict = {}
    for g in now or []:
        if g["state"] == "ogloszona":
            continue
        for it in g["items"]:
            for a in it.get("acts") or []:
                in_sejm[a] = in_sejm.get(a, 0) + 1
    by_pub: dict = {}
    for a in acts:
        pub, year, pos = a["eli"].split("/")
        by_pub.setdefault(pub, {}).setdefault(year, []).append((int(pos) if pos.isdigit() else 0, pos, a))
    pub_names = {"DU": "Dziennik Ustaw", "MP": "Monitor Polski"}
    dirs = []
    for pub in sorted(by_pub):
        years = by_pub[pub]
        ylis = []
        for year in sorted(years):
            files = []
            for _, pos, a in sorted(years[year]):
                short, rest = act_label(a["title"])
                nodes = outlines.get(a["eli"]) or []
                badges = ""
                if a["future"]:
                    badges += (f'<span class="tb fut" title="zmiany, które czekają na wejście w życie">'
                               f'+{a["future"]} {plural(a["future"], "czeka", "czekają", "czeka")}</span>')
                if in_sejm.get(a["eli"]):
                    n = in_sejm[a["eli"]]
                    badges += f'<span class="tb sejm" title="projekty w Sejmie, które zmieniają tę ustawę">{n} w Sejmie</span>'
                last = f'zmiana {fmt(a["last"])}' if a["last"] else ""
                meta = f'{a["versions"]} {plural(a["versions"], "wersja", "wersje", "wersji")}' + (f' · {last}' if last else "")
                q = " ".join((short, a["title"], a["eli"], f"dz.u. {year} poz. {pos}", ALIAS.get(a["eli"], ""))).lower()
                qbadge, qline = act_quality(a)
                body = (f'<ul class="t-out">{_outline_html(a["slug"], nodes)}</ul>' if nodes else
                        f'<p class="t-none">Ustawa bez podziału na rozdziały · {a["units"]} '
                        f'{plural(a["units"], "przepis", "przepisy", "przepisów")}</p>')
                files.append(
                    f'<li class="t-act" data-q="{esc(q)}"><details><summary>'
                    f'<span class="ic f" aria-hidden="true"></span>'
                    f'<span class="nm"><a href="/akt/{a["slug"]}">{esc(short)}</a>'
                    f'{f" <span class=ti>{esc(rest)}</span>" if rest else ""}</span>'
                    f'<span class="pt">{esc(pos)}.tex</span>{qbadge}'
                    f'<span class="mt">{esc(meta)}{badges}</span></summary>'
                    f'<div class="t-body">{qline}{body}<p class="t-links"><a href="/akt/{a["slug"]}">Tekst</a>'
                    f'<a href="/akt/{a["slug"]}/historia">Historia zmian</a>'
                    f'<a href="/akt/{a["slug"]}/stan">Stan na dzień</a></p></div></details></li>')
            n = len(years[year])
            ylis.append(f'<li class="t-dir"><details open><summary><span class="ic d" aria-hidden="true"></span>'
                        f'<b>{esc(year)}</b><span class="mt">{n} {plural(n, "ustawa", "ustawy", "ustaw")}</span></summary>'
                        f'<ul>{"".join(files)}</ul></details></li>')
        total = sum(len(v) for v in years.values())
        dirs.append(f'<li class="t-dir"><details open><summary><span class="ic d" aria-hidden="true"></span>'
                    f'<b>{esc(pub)}</b><span class="mt">{esc(pub_names.get(pub, pub))} · {total} '
                    f'{plural(total, "ustawa", "ustawy", "ustaw")}</span></summary><ul>{"".join(ylis)}</ul></details></li>')
    return (f'<div class="tree" id="drzewo"><div class="t-bar"><span class="t-root">prawo/</span>'
            + (f'<input type="search" id="tq" data-tree-find placeholder="Szukaj: PIT, kodeks, ordynacja, 2004/535…" '
               f'aria-label="Szukaj ustawy w drzewie">' if find else '<span class="t-sp"></span>') +
            f'<button type="button" class="t-tog" data-tree-toggle>Rozwiń wszystko</button></div>'
            f'<p class="t-legend"><span>Zgodność z tekstem jednolitym:</span><span class="tq q-hi"><b>≥ 99%</b></span>'
            f'<span class="tq q-mid"><b>95–99%</b></span><span class="tq q-lo"><b>&lt; 95%</b></span>'
            f'<a href="/jakosc">jak liczymy →</a></p>'
            f'<ul class="t-top">{"".join(dirs)}</ul>'
            f'<p class="empty" data-tree-empty hidden>Żadna ze śledzonych ustaw nie pasuje do tej nazwy.</p></div>')


def home_side(acts: list, commits: list, today: str, now: Optional[list], sittings: Optional[list],
              ov: Optional[dict], fill: bool = False) -> str:
    """Panel obok drzewa: Sejm teraz, co wchodzi w życie, ostatnie zmiany.

    fill=True: dłuższe listy, które CSS przycina do wysokości drzewa obok."""
    from .render_sejm import is_now
    acts_map = {a["eli"]: a for a in acts}
    real = [c for c in commits if c["kind"] in ("nowelizacja", "tekst-ogloszony") and any(a in acts_map for a in c["acts"])]
    future = sorted((c for c in real if c["date"] > today), key=lambda c: c["date"])
    past = sorted((c for c in real if c["date"] <= today), key=lambda c: c["date"], reverse=True)

    def row(c, note):
        names = ", ".join(act_label(acts_map[a]["title"])[0] for a in c["acts"] if a in acts_map)
        return (f'<li><a href="/zmiana/{c["sha"][:12]}"><span class="d">{fmt(c["date"])}</span>'
                f'<b>{esc(cut(names, 60))}</b><span class="s">{esc(cut(c["subject"], 110))}</span></a>'
                f'{f"<span class=an>{note}</span>" if note else ""}</li>')
    cur = next((s for s in sittings or [] if is_now(s, today)), None)
    nxt = next((s for s in sorted(sittings or [], key=lambda v: v["from"]) if s["from"] > today), None)
    if cur:
        sit = (f'<p class="sit"><span class="live" aria-hidden="true"></span><b>Trwa {cur["number"]}. posiedzenie Sejmu</b>'
               f'<br>{sitting_days_txt(cur)}</p>')
    elif nxt:
        sit = (f'<p class="sit"><b>Najbliższe posiedzenie Sejmu: {nxt["number"]}.</b><br>{sitting_days_txt(nxt)}</p>'
               if nxt["number"] else f'<p class="sit"><b>Kolejne posiedzenie Sejmu</b><br>{sitting_days_txt(nxt)}</p>')
    else:
        sit = ""
    live = sum(1 for b in (ov or {}).get("bills") or [] if not b.get("outcome"))
    tracked = sum(len(g["items"]) for g in now or [] if g["state"] != "ogloszona")
    nums = []
    if live:
        nums.append(f'<li><a href="/projekty"><b>{live}</b> {plural(live, "projekt ustawy", "projekty ustaw", "projektów ustaw")} w Sejmie</a></li>')
    if tracked:
        nums.append(f'<li><a href="/projekty"><b>{tracked}</b> z nich zmienia ustawy z drzewa</a></li>')
    fut = "".join(row(c, f'za {days_between(today, c["date"])} {plural(days_between(today, c["date"]), "dzień", "dni", "dni")}')
                  for c in future[:30 if fill else 4])
    rec = "".join(row(c, "") for c in past[:40 if fill else 6])
    return (f'<aside class="hside{" fill" if fill else ""}">'
            f'<section><h2>Sejm</h2>{sit}<ul class="nums">{"".join(nums)}</ul>'
            f'<p class="more"><a href="/posiedzenia">Posiedzenia →</a> <a href="/projekty">Projekty →</a></p></section>'
            + (f'<section class="grow"><h2>Wejdzie w życie <span class="an">{len(future)}</span></h2><ul class="ch">{fut}</ul></section>' if future else "")
            + f'<section class="grow"><h2>Ostatnie zmiany</h2><ul class="ch">{rec}</ul>'
            f'<p class="more"><a href="/historia">Cała historia →</a></p></section></aside>')


def repo_card(acts: list) -> str:
    """Wycinek drzewa na stronę główną: najczęściej zmieniane ustawy jako pliki repozytorium."""
    top = sorted(acts, key=lambda a: -a["versions"])[:7]
    rows = "".join(
        f'<li><a href="/akt/{a["slug"]}"><span class="ic f" aria-hidden="true"></span>'
        f'<span class="pt">{esc(a["eli"].split("/", 1)[1])}.tex</span><b>{esc(act_label(a["title"])[0])}</b>'
        f'<span class="mt">{a["versions"]} {plural(a["versions"], "wersja", "wersje", "wersji")}</span>{act_quality(a)[0]}</a></li>'
        for a in top)
    ex = top[0]["eli"] if top else "DU/1991/350"
    return (f'<figure class="repo"><figcaption><span class="t-root">prawo/DU/</span>'
            f'<span class="note">najczęściej zmieniane</span></figcaption><ul>{rows}</ul>'
            f'<p class="repo-f"><a href="/prawo#ob-hist">Wszystkie {len(acts)} {plural(len(acts), "ustawa", "ustawy", "ustaw")} w drzewie →</a>'
            f'<code>git log prawo -- {esc(ex)}.tex</code></p></figure>')


def page_home(site: Site, acts: list, commits: list, prs: list, hero: dict, hero_act: dict, ex: dict, now: Optional[list] = None, sittings: Optional[list] = None,
              last_sitting: Optional[tuple] = None, ov: Optional[dict] = None, outlines: Optional[dict] = None) -> str:
    n_ver = sum(a["versions"] for a in acts)
    open_prs = [p for p in prs if p["state"] != "merged"]
    stats = (f'<ul class="stats"><li><b>{len(acts)}</b> {plural(len(acts), "ustawa", "ustawy", "ustaw")} z pełnym tekstem</li>'
             f'<li><b>{n_ver}</b> wersji tekstu</li><li><b>{len(prs)}</b> projektów ustaw</li>'
             f'<li>od <b>{fmt_long(ex.get("start"))}</b></li></ul>')
    qa = [("Gdzie jest ustawa, której szukam?", "/prawo",
           "Całe prawo w jednym drzewie: Konstytucja, ustawy, a pod nimi rozporządzenia i wyroki TK. Obowiązujące i uchylone.")]
    if ex.get("commit"):
        c = ex["commit"]
        qa.append(("Co dokładnie zmieniła nowa ustawa?", f"/zmiana/{c['sha'][:12]}",
                   f"Przepis po przepisie, słowo po słowie – na przykład {c['subject']}."))
    qa.append(("Jak brzmiał przepis w wybranym dniu?", f"/akt/{hero_act['slug']}/stan?d={ex.get('asof', '')}",
               f"Tekst ustawy na dowolny dzień od {fmt_long(hero_act['first'])}, z historią każdego przepisu – "
               f"na przykład {act_label(hero_act['title'])[0]}."))
    if open_prs:
        n_open = len(open_prs)
        qa.append(("Na jakim etapie jest projekt?", "/pr",
                   f"{n_open} {plural(n_open, 'projekt zmienia', 'projekty zmieniają', 'projektów zmienia')} ustawy z drzewa. "
                   "Przy każdym: etap w Sejmie, głosowania, poprawki i to, co zmieniłby w tekście ustawy."))
    if ex.get("qmin") is not None:
        rng = pct(ex["qmin"]) if ex["qmin"] == ex["qmax"] else f'{pct(ex["qmin"]).rstrip("%")}–{pct(ex["qmax"])}'
        qa.append(("Czy można temu ufać?", "/jakosc",
                   f"Lewo porównuje swoje teksty z każdym oficjalnym tekstem jednolitym. W ostatnich porównaniach zgadza się w {rng} przepisów."))
    qa_html = "".join(f'<li><a href="{esc(h)}"><b>{esc(q)}</b><span>{esc(t)}</span></a></li>' for q, h, t in qa[:4])
    body = f"""
<section class="hero band"><div class="wrap hero-in">
  <div class="hero-t">
    <p class="kicker">Lewo · polskie prawo w Gicie</p>
    <h1 class="big">Każda ustawa ma swoją historię. Zobacz, kto, kiedy i co w niej zmienił.</h1>
    <p class="lead">Ustawa zmienia się kilka razy w roku, a czasem kilkanaście. Lewo zbiera w jednym miejscu zmiany z Dziennika Ustaw
    i prace Sejmu: pokazuje, co dokładnie się zmieniło, od kiedy obowiązuje i jaką drogę przeszedł każdy projekt – także ten,
    który nie wszedł w życie.</p>
    <p class="lead small">Dla programistów: każda ustawa to plik, każda nowelizacja to commit, każdy projekt w Sejmie to pull request.</p>
    <p class="cta"><a class="btn" href="/prawo">Przeglądaj prawo</a><a class="btn ghost" href="/o-projekcie">Jak to działa</a></p>
    {stats}
  </div>
  {repo_card(acts)}
</div></section>

<section class="band" id="galaz"><div class="wrap">
  <div class="board-h"><h2 class="sec">Gałąź <code>prawo</code> – tak wygląda prawo w Gicie</h2>
  <p class="note"><a href="/historia">Cała historia zmian →</a></p></div>
  <p class="lead lg-lead">Pionowa linia to obowiązujące prawo: każdy punkt to nowelizacja w dniu wejścia w życie,
  nad kreską „dziś” – zmiany, które już czekają. Tory obok to projekty w Sejmie: odchodzą od tekstu z dnia wniesienia
  i wracają do niego w dniu wejścia w życie – albo kończą się wetem. Kliknij punkt, żeby zobaczyć, co się zmieniło.</p>
  {LEGEND}
  <div class="home-grid eq">
    <div class="lgraph">{graph_html(hero) if hero and hero.get("rows") else ""}</div>
    {home_side(acts, commits, site.today, now, sittings, ov)}
  </div>
</div></section>

<section class="band soft"><div class="wrap">
  <h2 class="sec">Od czego zacząć</h2>
  <ul class="qa">{qa_html}</ul>
</div></section>

<section class="band ink"><div class="wrap civic">
  <h2 class="sec">Skąd pochodzą te informacje</h2>
  <p>Wszystko pochodzi z oficjalnych źródeł: Dziennika Ustaw i serwisu Sejmu. Lewo nie zmienia prawa ani go nie interpretuje –
  układa zmiany w czasie, żeby było widać, co, kiedy i dlaczego się zmieniło. To tekst nieurzędowy, odtwarzany automatycznie;
  w razie wątpliwości wiążący jest tekst ogłoszony w Dzienniku Ustaw.</p>
  <p><a href="/jakosc">Jak sprawdzamy poprawność →</a> · <a href="/o-projekcie">Jak to działa →</a>
  · <a href="{GITHUB}" rel="noopener">Kod (Apache 2.0) i dane (CC0) na GitHubie →</a>
  · <button type="button" class="linkbtn" data-feedback>Zgłoś błąd w tekście</button></p>
</div></section>
"""
    return site.page("Lewo – git dla polskiego prawa", body, cur="", wide=True,
                     desc="Każda nowelizacja śledzonych ustaw od 1991 r. jako commit, każdy projekt w Sejmie jak pull request. "
                          "Do tego głosowania posłów, zamrażarka, marszałkowie i weta prezydentów.")


def page_about(site: Site, start: str, tex: str = "") -> str:
    texblock = f'<h2>Fragment źródła ustawy (LaTeX)</h2><pre class="code">{esc(tex)}</pre>' if tex else ""
    body = f"""<h1>O projekcie</h1>
<div class="prose">
<p class="lead">Lewo traktuje polskie prawo jak kod źródłowy. Teksty ustaw są przechowywane w Gicie jako LaTeX, po jednej jednostce redakcyjnej
na linię. Gałąź <code>prawo</code> jest generowana automatycznie z Dziennika Ustaw i API Sejmu i budowana od zera przy każdej poprawie parsera.</p>
<h2>Repozytorium</h2>
<ul>
<li><code>main</code> – kod: parser przepisów zmieniających, generator historii i tej strony.</li>
<li><code>prawo</code> – teksty ustaw (<code>DU/1991/350.tex</code> itd.). Jeden commit na każdą nowelizację w dniu wejścia w życie; data commita to ta data o północy czasu warszawskiego.</li>
<li><code>druk/&lt;kadencja&gt;/&lt;nr&gt;</code> – projekt ustawy jako branch: każda wersja tekstu (projekt, sprawozdanie komisji, tekst po III czytaniu) to commit.</li>
<li>Tagi <code>tj/*</code> (teksty jednolite – punkty kontrolne), <code>weto/*</code>, <code>kadencja/N</code> (stan prawa na początku kadencji Sejmu); notatki <code>refs/notes/lewo</code> z wynikiem każdej operacji parsera.</li>
<li><code>www</code> – ta strona, prerenderowana w CI.</li>
</ul>
<pre class="code"><span class="c">github.com/yasiupl/lewo</span>
├─ <b>main</b>          kod parsera i strony
├─ <b>prawo</b>         teksty ustaw; commit = wejście w życie zmiany
├─ <b>druk/10/3293</b>  projekt w Sejmie jako branch
├─ <b>www</b>           ta strona, budowana w CI
└─ tagi         tj/* teksty jednolite · weto/* · kadencja/N</pre>
<p>Prace nad ustawą przypominają pracę nad kodem w Gicie: projekt to pull request, prace w Sejmie i Senacie to code review,
podpis Prezydenta to approve, weto to „changes requested”, ogłoszenie w Dzienniku Ustaw to merge, a wejście w życie to commit
z datą w branchu <code>prawo</code>.</p>
<pre class="code">git clone https://github.com/yasiupl/lewo && cd lewo
git log --graph --oneline prawo -- DU/1991/350.tex      # historia ustawy o PIT
git log --oneline prawo..druk/10/3293                     # co wnosi zawetowany projekt
git notes --ref=lewo show prawo                           # jak parser odczytał ostatnią zmianę</pre>
<h2>Jak powstaje historia</h2>
<ol>
<li>Baza: tekst jednolity obowiązujący w dniu {fmt_long(start)}. Gdy ustawa jest późniejsza, bazą jest jej tekst ogłoszony w dniu wejścia w życie.</li>
<li>Każda nowelizacja jest parsowana. Przepisy w rodzaju „w art. 27 ust. 1 otrzymuje brzmienie” stają się operacjami na drzewie jednostek;
każda operacja dostaje datę wejścia w życie z przepisu końcowego ustawy.</li>
<li>Brzmienia odroczone, które tekst jednolity podaje w dwóch wersjach, wchodzą w życie w swojej dacie.</li>
<li>Każdy kolejny tekst jednolity jest punktem kontrolnym: mierzymy zgodność i przyjmujemy tekst urzędowy jako nową bazę.</li>
<li>Procesy w Sejmie przychodzą z API Sejmu. Projekty, które nie stały się prawem (weto, zastąpienie), mają własne branche.</li>
</ol>
<h2>Zakres danych</h2>
<ul>
<li>Dziennik Ustaw (ELI): akty od 1918 r., teksty HTML dla prawie wszystkich ustaw od lat 90., dla starszych skany PDF.
Dlatego historia tekstu ustaw może sięgać I kadencji Sejmu (1991 r.).</li>
<li>API Sejmu: przebiegi procesów i głosowania imienne od III kadencji (1997 r.), teksty druków od VI kadencji (2007 r.).
Dla I i II kadencji nie ma danych o procesach. W danych IX kadencji (2019–2023) brakuje etapów „weto” i „wniosek Prezydenta do TK”.</li>
<li>Teksty jednolite starszych lat są w PDF ze składem dwułamowym, więc zgodność z nimi jest mierzona mniej dokładnie.</li>
</ul>
<h2>Ograniczenia</h2>
<ul>
<li>To tekst nieurzędowy. Wiążący jest tekst ogłoszony w Dzienniku Ustaw.</li>
<li>Nowelizacja nowelizacji (zmiana ustawy zmieniającej, zanim weszła w życie) jest nakładana na tekst ustawy zmieniającej (§ 91 ZTP).
Zmiana, której adresu nie da się znaleźć, jest pomijana i wymieniona na stronie zmiany.</li>
<li>Nie są jeszcze uwzględniane wyroki Trybunału Konstytucyjnego, obwieszczenia o sprostowaniu błędów ani zmiany treści załączników.</li>
<li>Przepisy, których parser nie rozpoznał, trafiają do raportu przy zmianie, a nie do tekstu.</li>
</ul>
<h2 id="ztp">Jak czytać ustawy</h2>
<p>Ustawy pisze się i zmienia według „Zasad techniki prawodawczej”. Według nich działa też parser Lewo.
<a href="/ztp">Zasady techniki prawodawczej zwykłym językiem →</a></p>
<h2 id="dane">Dane dla programów i modeli</h2>
<ul>
<li><b>Pliki JSON</b> – te same, które czyta ta strona: <code>/data/index.json</code>, <code>/data/akty/&lt;ELI&gt;.json</code>
(tekst bazowy i delty kolejnych wersji), <code>/data/pr/&lt;kadencja&gt;-&lt;druk&gt;.json</code>. Tylko do odczytu, z CORS.
Opis dla narzędzi AI: <a href="/llms.txt">/llms.txt</a>.</li>
<li><b>Serwer MCP</b> – <code>python -m lewo mcp</code>: narzędzia <code>ustawy</code>, <code>tekst</code> (brzmienie na dzień),
<code>zmiany</code>, <code>roznice</code>, <code>projekt</code>, <code>szukaj</code>. Model dostaje tekst z linkiem do źródła,
zamiast zgadywać, co dziś obowiązuje. Opis: <a href="{GITHUB}/blob/main/docs/mcp.md">docs/mcp.md</a>.</li>
<li><b>Cała historia jednym plikiem</b> – wydania <code>zrzut/&lt;data&gt;</code> w
<a href="{GITHUB}/releases">releases</a>: <code>git clone lewo-prawo-&lt;data&gt;.bundle</code> odtwarza historię razem
z projektami <code>druk/*</code>, tagami i notatkami. Gałąź <code>prawo</code> jest przebudowywana przy każdej poprawce
parsera, więc w integracji i w cytowaniu lepiej wskazać zrzut z datą niż bieżący commit.</li>
<li><b>Kanały Atom</b> – <code>/feed.xml</code>, <code>/pr/feed.xml</code>, <code>/akt/&lt;ELI&gt;/feed.xml</code>.</li>
</ul>
<h2 id="licencja">Licencja</h2>
<ul>
<li>Kod (parser, generator historii, strona): <a href="{GITHUB}/blob/main/LICENSE" rel="license">Apache License 2.0</a>.</li>
<li>Dane: teksty ustaw w gałęzi <code>prawo</code>, gałęzie <code>druk/*</code>, tagi, pliki JSON i kanały RSS: <a href="{GITHUB}/blob/main/LICENSE-DATA" rel="license">CC0 1.0</a>.
Możesz je kopiować, zmieniać i wykorzystywać bez ograniczeń, także komercyjnie, bez pytania o zgodę.</li>
<li>Teksty aktów normatywnych nie są przedmiotem prawa autorskiego (art. 4 ustawy o prawie autorskim i prawach pokrewnych).
CC0 obejmuje wkład Lewo: strukturę, odtworzone wersje i metadane.</li>
</ul>
<h2 id="dolacz">Dołącz do projektu</h2>
<p>Lewo jest otwartym projektem. Każda pomoc się przyda, także bez programowania.</p>
<ul>
<li><b>Zgłoś błąd w tekście ustawy.</b> Gdy przepis różni się od tekstu w Dzienniku Ustaw, kliknij „Uwagi”, wklej fragment i podaj pozycję Dz.U.
Link do przepisu skopiujesz znakiem <code>#</code> przy przepisie.</li>
<li><b>Zgłoś pomysł albo błąd strony</b> – tym samym formularzem albo w <a href="{GITHUB}/issues">zgłoszeniach na GitHubie</a>.</li>
<li><b>Popraw tekst strony.</b> Opisy i komunikaty mogą być prostsze; to dobre zadanie na początek.</li>
<li><b>Napisz kod.</b> Parser przepisów zmieniających, nowe ustawy w zakresie, wykresy, serwer MCP.
<a href="{GITHUB}/issues?q=is%3Aopen+label%3A%22good+first+issue%22%2C%22help+wanted%22">Zadania, w których szczególnie przyda się pomoc →</a></li>
<li><b>Wykorzystaj dane</b> w swoim projekcie: <a href="/llms.txt">opis danych</a>, pliki JSON w <code>/data</code>, kanały RSS, <code>git clone</code>.</li>
</ul>
<p>Jak przygotować pull request: <a href="{GITHUB}/blob/main/CONTRIBUTING.md">CONTRIBUTING.md</a>. Wkład przyjmujemy na tych samych licencjach
(kod – Apache 2.0, dane – CC0).</p>
<p><button type="button" class="btn" data-feedback>Zgłoś uwagę</button> <a class="btn ghost" href="{GITHUB}" rel="noopener">Kod na GitHubie</a></p>
{texblock}
</div>"""
    return site.page("O projekcie – Lewo", body, cur="o-projekcie")


# ------------------------------------------------------------------ prawo: cały zbiór (gałąź `obecne`)
# Cały zbiór aktów obowiązujących (Dz.U. i M.P.) leży w gałęzi danych `obecne`: jeden plik .tex na akt
# oraz indeks.json, powiazania.json i uchylone.json (metryczki aktów uchylonych i wygasłych, bez tekstu).
# Gałąź aktualizuje się codziennie bez przebudowy strony; strony /prawo czytają ją w przeglądarce.
# Ustawy z pełną historią (gałąź `prawo`, strony /akt/…) są na /prawo osobną sekcją i plakietką przy akcie.
OBECNE_DANE = "https://raw.githubusercontent.com/yasiupl/lewo/obecne"
OBECNE_GIT = f"{GITHUB}/tree/obecne"


def _obecne_hist(acts: list) -> str:
    """ELI → ustawa z pełną historią (slug strony /akt/…, liczba wersji, data pierwszego brzmienia),
    do odsyłaczy i plakietek w widoku całego zbioru."""
    hist = {a["eli"]: {"s": a["slug"], "v": a.get("versions") or 0, "od": a.get("first") or ""} for a in acts}
    return json.dumps(hist, ensure_ascii=False).replace("</", "<\\/")


def page_prawo(site: Site, acts: list, outlines: Optional[dict] = None, now: Optional[list] = None) -> str:
    n = len(acts)
    hist = (f'<details class="obsec" id="ob-hist" open><summary><h2 class="sec">Z pełną historią zmian '
            f'<span class="note">{n}</span></h2></summary>'
            f'<p class="note">Te ustawy mają w Lewie całą historię: każda nowelizacja od {fmt_long(site.start)} to osobny commit z datą '
            'wejścia w życie i różnicą tekstu, a projekty w Sejmie to pull requesty. Procent to zgodność z ostatnim tekstem jednolitym. '
            f'Zakres rośnie: <a href="{GITHUB}/issues/9">zgłoszenie #9</a>.</p>'
            f'{law_tree(acts, outlines or {}, now, site.today, find=False)}</details>') if acts else ""
    body = ('<h1>Prawo</h1>'
            '<p class="lead">Całe prawo z Dziennika Ustaw i Monitora Polskiego w jednym miejscu, ułożone w drzewo: Konstytucja, pod nią ustawy, '
            'pod ustawami akty wydane na ich podstawie i wyroki Trybunału Konstytucyjnego. Domyślnie akty obowiązujące; filtr pokazuje też '
            'uchylone i wygasłe. Jeden akt to jeden plik tekstowy, jedna jednostka redakcyjna to jedna linia. Zbiór odświeża się codziennie.</p>'
            f'<p class="note">Dwa poziomy szczegółu: {n} {plural(n, "ustawa ma", "ustawy mają", "ustaw ma")} pełną historię każdej zmiany '
            '(plakietka „historia zmian”). Pozostałe akty mają obecny tekst i zmiany od pierwszego codziennego zrzutu, a uchylone na razie '
            'samą metryczkę z ELI, bez tekstu; historię dokładamy etapami. Cały zbiór pobierzesz jako repozytorium Gita: '
            f'<code>git clone -b obecne --single-branch {GITHUB}.git</code> (<a href="{OBECNE_GIT}">gałąź <code>obecne</code></a>).</p>'
            '<div class="toolbar ob-tools" id="ob" data-src="' + esc(OBECNE_DANE) + '">'
            '<input id="obq" type="search" placeholder="Szukaj: tytuł, Dz.U. 2024 poz. 1, DU/2024/1…" aria-label="Szukaj aktu">'
            '<select id="obstan" aria-label="Stan aktu"><option value="">Obowiązujące</option>'
            '<option value="uchylone">Uchylone i wygasłe</option><option value="wszystkie">Wszystkie</option></select>'
            '<select id="obtyp" aria-label="Rodzaj aktu"><option value="">Wszystkie rodzaje</option></select>'
            '<select id="obwyd" aria-label="Dziennik"><option value="">Dz.U. i M.P.</option>'
            '<option value="DU">Dziennik Ustaw</option><option value="MP">Monitor Polski</option></select>'
            '<span class="note"><b data-ob-count>…</b></span></div>'
            '<div id="obnowe"></div>' + hist +
            '<div id="obtree" aria-live="polite"><p class="empty">Wczytuję spis aktów…</p></div>'
            '<ul class="oblist" id="oblist" aria-live="polite" hidden></ul>'
            '<p><button type="button" id="obmore" hidden>Pokaż więcej</button></p>'
            f'<noscript><p>Spis całego zbioru wymaga JavaScriptu. Pliki aktów są w <a href="{OBECNE_GIT}">gałęzi <code>obecne</code></a>.</p></noscript>'
            f'<script type="application/json" id="obhist">{_obecne_hist(acts)}</script>')
    return site.page("Prawo – Lewo", body, cur="prawo", scripts=("prawo.js",),
                     desc="Całe prawo z Dziennika Ustaw i Monitora Polskiego jako tekst: obowiązujące i uchylone akty, "
                          "drzewo od Konstytucji, pełna historia zmian ustaw.")


def page_prawo_akt(site: Site, acts: list) -> str:
    """Jedna strona dla każdego aktu: /prawo/DU/2024/1 (rewrite w vercel.json). Tekst z .tex, miejsce w drzewie
    i powiązania przy artykułach wczytuje prawo.js; akt uchylony pokazuje metryczkę z uchylone.json."""
    body = (f'<p class="crumbs note"><a href="/prawo">Prawo</a><span id="obup"></span></p>'
            '<div id="oba" data-src="' + esc(OBECNE_DANE) + f'" data-git="{GITHUB}">'
            '<h1 id="obtitle">Wczytuję akt…</h1><p class="note" id="obmeta"></p><nav class="tabs" id="obtabs" aria-label="Widoki aktu" hidden></nav></div>'
            '<div class="actlay ob2"><aside class="side" id="obside"></aside>'
            '<div class="actmain"><div class="toolbar" id="obqbar"><input id="q" type="search" placeholder="Szukaj w tekście aktu" '
            'aria-label="Szukaj w tekście aktu"></div>'
            '<div class="law" id="law"></div></div></div>'
            f'<noscript><p>Tekst wymaga JavaScriptu. Pliki aktów są w <a href="{OBECNE_GIT}">gałęzi <code>obecne</code></a>.</p></noscript>'
            f'<script type="application/json" id="obhist">{_obecne_hist(acts)}</script>')
    return site.page("Akt – Prawo – Lewo", body, cur="prawo", scripts=("prawo.js",),
                     desc="Tekst aktu z Dziennika Ustaw albo Monitora Polskiego: przepisy, akty wykonawcze i wyroki TK przy artykułach.")
