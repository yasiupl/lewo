"""Strony o Sejmie: zamrażarka, marszałkowie, prezydenci, przeglądarka głosowań, przegląd danych."""
from __future__ import annotations

from typing import Optional

from .legis import OUTCOMES, STATE_LABEL, STATES
from . import render as R
from .render import Site, chip, esc, fmt, fmt_long, plural

INIT_ORDER = ["Rada Ministrów", "posłowie", "komisja sejmowa", "Senat", "Prezydent", "obywatele", "inny"]
INIT_SHORT = {"Rada Ministrów": "rząd", "posłowie": "posłowie", "komisja sejmowa": "komisja", "Senat": "Senat",
              "Prezydent": "Prezydent", "obywatele": "obywatele", "inny": "inny"}
SUBNAV = [("/proces", "Przegląd"), ("/projekty", "Wszystkie projekty"), ("/posiedzenia", "Posiedzenia Sejmu"), ("/zamrazarka", "Zamrażarka"),
          ("/glosowania", "Głosowania w Sejmie"), ("/poslowie", "Posłowie"), ("/marszalkowie", "Marszałkowie Sejmu"),
          ("/prezydenci", "Prezydenci")]


def subnav(cur: str) -> str:
    return ('<nav class="subnav" aria-label="Proces ustawodawczy">' + "".join(
        f'<a href="{h}"{" aria-current=page" if h == cur else ""}>{t}</a>' for h, t in SUBNAV) + "</nav>")


def init_key(who: str) -> str:
    return INIT_SHORT.get(who, who).replace(" ", "_")


def init_buttons(target: str, present: set[str]) -> str:
    return (f'<span class="vf" data-for="{target}"><button type="button" data-f="" aria-pressed="true">wszyscy</button>'
            + "".join(f'<button type="button" data-f="{init_key(w)}">{esc(INIT_SHORT[w])}</button>'
                      for w in INIT_ORDER if w in present) + "</span>")


def bill_link(r: dict, site_prs: dict) -> str:
    key = f'{r["term"]}-{r["number"]}'
    href = f"/pr/{key}" if key in site_prs else r["url"]
    t = r.get("titleFinal") or r.get("title") or ""
    return f'<a href="{esc(href)}">{esc(t)}</a>'


def days_txt(n) -> str:
    if n is None:
        return "–"
    if n >= 365:
        return f"{n} <span class=note>({n / 365.25:.1f} r.)</span>"
    return str(n)


WHO = {"sejm": "Sejm", "senat": "Senat", "prezydent": "Prezydent", "tk": "Trybunał Konstytucyjny"}


def pipeline_html(term: int, live: list[dict], tracked: set) -> str:
    """Cały proces legislacyjny kadencji: ile projektów stoi na którym etapie i u kogo."""
    if not live:
        return ""
    by: dict[str, list] = {}
    for r in live:
        by.setdefault(r.get("state") or "", []).append(r)
    cols = []
    for st, (label, who) in STATES.items():
        rs = by.get(st) or []
        if not rs:
            continue
        mine = [r for r in rs if f'{r["term"]}-{r["number"]}' in tracked]
        oldest = sorted(rs, key=lambda r: r.get("days") or 0, reverse=True)[0]
        longest = (f'<div class="note">najdłużej czeka druk {esc(str(oldest["number"]))}: {oldest["days"]} '
                   f'{plural(oldest["days"], "dzień", "dni", "dni")}</div>' if oldest.get("days") else "")
        mine_html = ""
        if mine:
            links = ", ".join(f'<a href="/pr/{r["term"]}-{r["number"]}">{esc(str(r["number"]))}</a>' for r in mine[:6])
            mine_html = (f'<div class="note">śledzone w Lewo: <b>{len(mine)}</b> – '
                         f'{"druk " if len(mine) == 1 else "druki "}{links}{" i dalsze" if len(mine) > 6 else ""}</div>')
        cols.append(f'<li class="step"><div class="th"><b>{esc(label)}</b><span class="n">{len(rs)}</span></div>'
                    f'<div class="note">u kogo: {esc(WHO.get(who, who))}</div>{mine_html}{longest}</li>')
    total = len(live)
    tr = len([r for r in live if f'{r["term"]}-{r["number"]}' in tracked])
    return (f'<h2>Co jest teraz w Sejmie – {term}. kadencja</h2>'
            f'<p class="lead">{total} {plural(total, "projekt ustawy czeka", "projekty ustaw czekają", "projektów ustaw czeka")} '
            f'na kolejny krok procesu – wszystkie wniesione projekty, nie tylko te zmieniające ustawy śledzone w Lewo '
            f'(tych jest {tr}). Etapy w kolejności procesu, liczba to projekty stojące na danym etapie.</p>'
            f'<ol class="track">{"".join(cols)}</ol>')


def page_sejm(site: Site, coverage: list[dict], committees: list[tuple[int, str, str]],
              live: Optional[list] = None, term: int = 0, tracked: Optional[set] = None) -> str:
    rows = "".join(
        f'<tr><td>{c["term"]}.</td><td class="d">{fmt(c["from"])} – {fmt(c["to"]) if c["to"] else "trwa"}</td>'
        f'<td class="num">{c["bills"] if c["bills"] is not None else "–"}</td><td class="num">{c["detail"] if c["detail"] is not None else "–"}</td>'
        f'<td>{"tak" if c["votings"] else "nie"}</td><td>{"tak" if c["prints"] else "nie"}</td></tr>' for c in coverage)
    com = ""
    if committees:
        com = ('<h2>Komisje projektów z Lewo</h2><ul class="cols">' + "".join(
            f'<li><a href="/komisja/{t}/{esc(code)}">{esc(name)}</a> <span class="note">({t}. kadencja)</span></li>'
            for t, code, name in committees) + "</ul>")
    pipe = pipeline_html(term, live or [], tracked or set())
    body = (f'{subnav("/proces")}<h1>Proces ustawodawczy</h1>'
            '<p class="lead">Projekt ustawy wnoszą posłowie, Senat, Prezydent, Rada Ministrów albo obywatele. Ustawę uchwala Sejm. '
            'Senat może ją przyjąć, wnieść poprawki albo ją odrzucić, a Sejm rozpatruje jego stanowisko. Prezydent ustawę podpisuje, '
            'kieruje do Trybunału Konstytucyjnego albo zwraca Sejmowi do ponownego rozpatrzenia (weto). Dane o każdym etapie pochodzą '
            'z oficjalnego API Sejmu (api.sejm.gov.pl), które rejestruje przebieg całego procesu, także etapy w Senacie i u Prezydenta.</p>'
            f'{pipe}'
            '<div class="cards">'
            '<a class="card" href="/zamrazarka"><b>Zamrażarka</b><span>Projekty, które w Sejmie od dawna czekają na kolejny etap.</span></a>'
            '<a class="card" href="/glosowania"><b>Głosowania w Sejmie</b><span>Każde głosowanie od 1997 r.: kto jak głosował.</span></a>'
            '<a class="card" href="/marszalkowie"><b>Marszałkowie Sejmu</b><span>Skierowania do prac i projekty czekające na decyzję marszałka.</span></a>'
            '<a class="card" href="/prezydenci"><b>Prezydenci</b><span>Podpisy, weta i wnioski do Trybunału Konstytucyjnego.</span></a></div>'
            '<h2>Zakres danych</h2><p class="note">API Sejmu podaje przebieg procesów i głosowania od III kadencji (1997 r.), a druki od '
            'VI kadencji (2007 r.). Dla I i II kadencji (1991–1997) API nie ma tych danych; teksty ustaw z tego okresu są w Dzienniku Ustaw (ELI).</p>'
            '<div class="scroll"><table class="ops tstat"><thead><tr><th>Kadencja</th><th>Okres</th><th class="num">Projekty ustaw</th>'
            '<th class="num">z przebiegiem</th><th>Głosowania</th><th>Druki</th></tr></thead>'
            f'<tbody>{rows}</tbody></table></div>{com}')
    return site.page("Proces ustawodawczy – Lewo", body, cur="proces",
                     desc="Zamrażarka, głosowania w Sejmie, marszałkowie Sejmu i prezydenci: dane z API Sejmu od 1997 r.")


def page_freezer(site: Site, rs: list[dict], summary: list[dict], today: str, term: int, site_prs: dict) -> str:
    cur = [r for r in rs if r["term"] == term and not r.get("outcome") and not r.get("partial")]
    sejm_side = [r for r in cur if STATES[r["state"]][1] == "sejm"]
    other = [r for r in cur if STATES[r["state"]][1] != "sejm"]
    # podsumowanie: stan × wnioskodawca
    present = {r["initiator"] for r in sejm_side}
    cols = [w for w in INIT_ORDER if w in present]
    order = [k for k in STATES if STATES[k][1] == "sejm"]
    srows = []
    for k in order:
        xs = [r for r in sejm_side if r["state"] == k]
        if not xs:
            continue
        cells = "".join(f'<td class="num">{sum(1 for r in xs if r["initiator"] == w) or ""}</td>' for w in cols)
        old = sum(1 for r in xs if (r["days"] or 0) > 180)
        srows.append(f'<tr><td>{esc(STATES[k][0])}</td>{cells}<td class="num"><b>{len(xs)}</b></td><td class="num">{old or ""}</td></tr>')
    stab = ('<div class="scroll"><table class="ops tstat"><thead><tr><th>Stan</th>' + "".join(f'<th class="num">{esc(INIT_SHORT[w])}</th>' for w in cols)
            + '<th class="num">razem</th><th class="num">ponad 180 dni</th></tr></thead><tbody>' + "".join(srows) + "</tbody></table></div>")
    # pełna lista
    lst = sorted(sejm_side, key=lambda r: -(r["days"] or 0))
    trs = "".join(
        f'<tr data-v="{init_key(r["initiator"])}" data-d="{r["days"] or 0}"><td class="num">{esc(r["number"])}</td><td>{bill_link(r, site_prs)}'
        f'{" <span class=chip>pilny</span>" if r.get("urgent") else ""}</td><td>{esc(INIT_SHORT.get(r["initiator"], r["initiator"]))}</td>'
        f'<td>{esc(STATES[r["state"]][0])}</td><td class="d">{fmt(r["since"])}</td><td class="num">{days_txt(r["days"])}</td></tr>' for r in lst)
    flt = ('<div class="filt"><input type="search" placeholder="tytuł albo numer druku" data-filter="#zam" aria-label="Szukaj projektu">'
           f'{init_buttons("#zam", present)}<label class="note">czeka co najmniej <select data-min-for="#zam">'
           '<option value="0">0 dni</option><option value="30">30 dni</option><option value="90" selected>90 dni</option>'
           '<option value="180">180 dni</option><option value="365">rok</option><option value="730">2 lata</option></select></label>'
           ' <span class="note">widoczne: <b data-count-for="#zam"></b></span></div>')
    full = (f'{flt}<div class="scroll"><table class="ops" id="zam"><thead><tr><th class="num">Druk</th><th>Projekt</th><th>Wnioskodawca</th>'
            f'<th>Stan</th><th>Od</th><th class="num">Dni</th></tr></thead><tbody>{trs}</tbody></table></div>')
    # terminy z Konstytucji i ustaw
    late = []
    for r in other:
        limit = {"senat": 30, "prezydent": 21}.get(r["state"])
        if limit and (r["days"] or 0) > limit + 3:
            late.append(r)
    late_html = ""
    if late:
        late_html = ('<h2>Etapy z terminem, które w API trwają dłużej</h2><p class="note">Senat ma 30 dni na stanowisko (art. 121 ust. 2 '
                     'Konstytucji), a Prezydent 21 dni na podpis, weto albo wniosek do Trybunału (art. 122 ust. 2). Gdy API pokazuje dłuższy '
                     'czas, zwykle brakuje w nim informacji o kolejnym etapie.</p><div class="scroll"><table class="ops tstat"><thead><tr>'
                     '<th class="num">Druk</th><th>Ustawa</th><th>Stan</th><th>Od</th><th class="num">Dni</th></tr></thead><tbody>'
                     + "".join(f'<tr><td class="num">{esc(r["number"])}</td><td>{bill_link(r, site_prs)}</td><td>{esc(STATES[r["state"]][0])}</td>'
                               f'<td class="d">{fmt(r["since"])}</td><td class="num">{r["days"]}</td></tr>' for r in sorted(late, key=lambda r: -r["days"]))
                     + "</tbody></table></div>")
    # projekty obywatelskie: termin I czytania
    cit = [r for r in rs if r["term"] == term and r.get("deadline")]
    cit_html = ""
    if cit:
        crow = "".join(
            f'<tr><td class="num">{esc(r["number"])}</td><td>{bill_link(r, site_prs)}</td><td class="d">{fmt(r["deadline"])}</td>'
            f'<td class="d">{fmt(r["milestones"].get("czytanie1")) or "–"}</td><td>{"<span class=\"chip warn\">po terminie</span>" if r.get("deadline_missed") else "w terminie"}</td></tr>'
            for r in sorted(cit, key=lambda r: r["deadline"]))
        cit_html = ('<h2>Projekty obywatelskie: termin I czytania</h2><p class="note">I czytanie projektu obywatelskiego odbywa się w ciągu '
                    '3 miesięcy od wniesienia. Projekt z poprzedniej kadencji Sejm rozpatruje dalej, a I czytanie odbywa się w ciągu 6 miesięcy '
                    'od pierwszego posiedzenia Sejmu (art. 4 ust. 3 i art. 13 ustawy z dnia 24 czerwca 1999 r. o wykonywaniu inicjatywy '
                    'ustawodawczej przez obywateli). „Po terminie” oznacza, że I czytanie odbyło się później albo jeszcze się nie odbyło.</p>'
                    '<div class="scroll"><table class="ops tstat"><thead><tr><th class="num">Druk</th><th>Projekt</th><th>Termin</th><th>I czytanie</th>'
                    f'<th></th></tr></thead><tbody>{crow}</tbody></table></div>')
    # poprzednie kadencje
    terms = sorted({x["term"] for x in summary}, reverse=True)
    hist = []
    for t in terms:
        xs = [x for x in summary if x["term"] == t]
        tot = {k: sum(x[k] for x in xs) for k in ("filed", "uchwalona", "odrzucony", "wycofany", "weto_utrzymane", "przepadl",
                                                  "przepadl_zamrazarka", "przeniesiony", "w_toku")}
        cells = []
        for w in INIT_ORDER:
            x = next((x for x in xs if x["initiator"] == w), None)
            cells.append(f'<td class="num">{f"{x["uchwalona"]}/{x["filed"]}" if x else ""}</td>')
        dead = tot["przepadl"]
        hist.append(f'<tr><td>{t}.</td><td class="num">{tot["filed"]}</td><td class="num">{tot["uchwalona"]} '
                    f'<span class="note">({100 * tot["uchwalona"] / max(tot["filed"], 1):.0f}%)</span></td>'
                    f'<td class="num">{tot["odrzucony"] + tot["weto_utrzymane"] or ""}</td><td class="num">{tot["wycofany"] or ""}</td>'
                    f'<td class="num">{dead or ""}</td><td class="num">{tot["przepadl_zamrazarka"] or ""}</td>'
                    f'<td class="num">{tot["w_toku"] or ""}</td>{"".join(cells)}</tr>')
    hist_html = ('<h2>Co stało się z projektami w kolejnych kadencjach</h2><p class="note">Projekt, którego Sejm nie rozpatrzył do końca '
                 'kadencji, przepada (zasada dyskontynuacji). Wyjątkiem są projekty obywatelskie, które Sejm następnej kadencji rozpatruje dalej. '
                 'Kolumna „bez I czytania lub w komisji” liczy projekty, które przepadły, zanim komisja przedstawiła sprawozdanie. Kolumny wnioskodawców: '
                 'uchwalone / wniesione.</p><div class="scroll"><table class="ops tstat"><thead><tr><th>Kadencja</th><th class="num">Wniesione</th>'
                 '<th class="num">Uchwalone</th><th class="num">Odrzucone</th><th class="num">Wycofane</th><th class="num">Przepadły</th>'
                 '<th class="num">w tym bez I czytania lub w komisji</th><th class="num">W toku</th>'
                 + "".join(f'<th class="num">{esc(INIT_SHORT[w])}</th>' for w in INIT_ORDER) + f'</tr></thead><tbody>{"".join(hist)}</tbody></table></div>')
    body = (f'{subnav("/zamrazarka")}<h1>Zamrażarka</h1>'
            '<p class="lead">„Zamrażarka” to potoczna nazwa sytuacji, w której projekt ustawy długo nie przechodzi do kolejnego etapu, '
            'bo nikt nie wyznacza terminu czytania albo komisja nie kończy prac. Prawo nie określa terminów dla większości etapów w Sejmie. '
            'Ta strona pokazuje, ile dni każdy projekt czeka w obecnym stanie.</p>'
            f'<p class="note">{term}. kadencja · stan na {fmt(today)} · {len(cur)} projektów w toku, w tym {len(sejm_side)} na etapie, '
            'o którym decyduje Sejm. Czas liczymy od etapu, który rozpoczął obecny stan (np. od skierowania do I czytania). '
            'Dla projektu obywatelskiego z poprzedniej kadencji liczymy od początku obecnej kadencji.</p>'
            f'<h2>Projekty w toku według stanu i wnioskodawcy</h2>{stab}<h2>Wszystkie projekty czekające w Sejmie</h2>{full}'
            f'{cit_html}{late_html}{hist_html}')
    return site.page("Zamrażarka: projekty ustaw bez postępu – Lewo", body, cur="proces",
                     desc="Które projekty ustaw utknęły w Sejmie i od ilu dni czekają na kolejny etap.")


def page_marshals(site: Site, ms: list[dict], site_prs: dict) -> str:
    rows, det = [], []
    for i, m in enumerate(ms):
        period = f'{fmt(m["od"])} –<br>{fmt(m["do"]) if m["do"] else "obecnie"}'
        if not m["data"]:
            why = "brak danych o procesach w API (przed 1997 r.)" if m["od"] < "1997-10-20" else "dane z API jeszcze niepełne"
            rows.append(f'<tr><td>{esc(m["who"])}</td><td class="d">{period}</td><td colspan="6" class="note">{why}</td></tr>')
            continue
        bs = m["by_state"]
        rows.append(f'<tr><td><a href="#m{i}">{esc(m["who"])}</a></td><td class="d">{period}</td><td class="num">{m["filed"]}</td>'
                    f'<td class="num">{m["referred"]}</td><td class="num">{m["median_days"] if m["median_days"] is not None else "–"}</td>'
                    f'<td class="num">{m["slow"] or ""}</td><td class="num">{len(m["queue"])}</td><td class="num"><b>{m["queue90"] or ""}</b></td></tr>')
        q = [r for r in m["queue"] if (r["waited"] or 0) > 90]
        if q:
            states = ", ".join(f'{esc(STATE_LABEL[k])}: {n}' for k, n in sorted(bs.items(), key=lambda kv: -kv[1]))
            inits = ", ".join(f'{esc(INIT_SHORT.get(k, k))}: {n}' for k, n in m["by_init"].items())
            det.append(f'<details id="m{i}"><summary><b>{esc(m["who"])}</b> · {len(q)} projektów czekało ponad 90 dni '
                       f'<span class="note">(stan na {fmt(m["at"])})</span></summary><p class="note">Wszystkie czekające: {states}. '
                       f'Ponad 90 dni według wnioskodawcy: {inits}.</p><div class="scroll"><table class="ops tstat"><thead><tr><th class="num">Druk</th>'
                       '<th>Projekt</th><th>Wnioskodawca</th><th>Stan</th><th class="num">Dni</th></tr></thead><tbody>'
                       + "".join(f'<tr><td class="num">{r["term"]}/{esc(r["number"])}</td><td>{bill_link(r, site_prs)}</td>'
                                 f'<td>{esc(INIT_SHORT.get(r["initiator"], r["initiator"]))}</td><td>{esc(STATE_LABEL[r["q_state"]])}</td>'
                                 f'<td class="num">{days_txt(r["waited"])}</td></tr>' for r in q[:200])
                       + "</tbody></table></div></details>")
    body = (f'{subnav("/marszalkowie")}<h1>Marszałkowie Sejmu</h1>'
            '<p class="lead">Marszałek Sejmu kieruje projekty ustaw do I czytania i wraz z Prezydium ustala porządek posiedzeń. '
            'Od tych decyzji zależy, czy projekt trafi pod obrady. Tabela pokazuje, jak szybko marszałkowie kierowali projekty do prac '
            'i ile projektów czekało na ich decyzję, gdy kończyli urzędowanie.</p>'
            '<div class="scroll"><table class="ops tstat"><thead><tr><th>Marszałek</th><th>Urzędowanie</th><th class="num">Projekty wniesione</th>'
            '<th class="num">Skierowania do I czytania</th><th class="num">Mediana dni do skierowania</th><th class="num">skierowane po ponad 90 dniach</th>'
            '<th class="num">Czekające na koniec urzędowania</th><th class="num">w tym ponad 90 dni</th></tr></thead>'
            f'<tbody>{"".join(rows)}</tbody></table></div>'
            '<p class="note">„Czekające” to projekty, które w ostatnim dniu urzędowania (albo dziś, albo w ostatnim dniu kadencji) czekały na '
            'skierowanie do I czytania, na I czytanie na posiedzeniu Sejmu, na II czytanie po sprawozdaniu komisji, na rozpatrzenie stanowiska '
            'Senatu albo na rozpatrzenie weta. Projekty w komisjach pomijamy, bo terminy ich prac ustalają przewodniczący komisji. '
            'Czas od wniesienia liczymy od daty wpływu projektu do Sejmu, a dla projektu z poprzedniej kadencji od początku kadencji. '
            'Etap API „skierowano do I czytania” nie obejmuje kierowania projektu do opinii przed skierowaniem do czytania.</p>'
            + "".join(det))
    return site.page("Marszałkowie Sejmu: skierowania i projekty czekające – Lewo", body, cur="proces",
                     desc="Jak szybko marszałkowie Sejmu kierowali projekty ustaw do prac i ile projektów czekało na ich decyzję.")


FATE = {"odrzucone": "Sejm odrzucił weto (ustawa ponownie uchwalona)", "utrzymane": "Sejm nie odrzucił weta (ustawa nie weszła w życie)",
        "nierozpatrzone": "Sejm nie głosował nad wetem"}


def page_presidents(site: Site, ps: list[dict], data_from: str, site_prs: dict) -> str:
    rows, det = [], []
    for i, p in enumerate(ps):
        period = f'{fmt(p["od"])} –<br>{fmt(p["do"]) if p["do"] else "obecnie"}'
        who = esc(p["who"]) + (' <span class="note">(pełniący obowiązki)</span>' if p["acting"] else "")
        if p["do"] and p["do"] < data_from:
            rows.append(f'<tr><td>{who}</td><td class="d">{period}</td><td colspan="9" class="note">brak danych o procesach w API (przed 1997 r.)</td>'
                        f'<td class="num">{p["ref_vetoes"] if p.get("ref_vetoes") is not None else ""}</td></tr>')
            continue
        v, un = p["vetoes"], p["unsigned"]
        fate = {k: sum(1 for x in v if x["fate"] == k) for k in FATE}
        part = " <span class=note>*</span>" if p["od"] < data_from else ""
        rows.append(f'<tr><td><a href="#p{i}">{who}</a>{part}</td><td class="d">{period}</td><td class="num">{p["received"]}</td>'
                    f'<td class="num">{p["signed"]}</td><td class="num"><b>{len(v)}</b></td><td class="num">{fate["odrzucone"] or ""}</td>'
                    f'<td class="num">{fate["utrzymane"] or ""}</td><td class="num">{fate["nierozpatrzone"] or ""}</td>'
                    f'<td class="num">{len(p["tk"]) or ""}</td><td class="num">{len(un) or ""}</td>'
                    f'<td class="num">{p["ref_vetoes"] if p.get("ref_vetoes") is not None else ""}</td>'
                    f'<td class="num">{len(p["own"])}{f" / {p["own_passed"]}" if p["own"] else ""}</td></tr>')
        parts = []
        if v:
            parts.append('<h3>Weta</h3><div class="scroll"><table class="ops tstat"><thead><tr><th>Data</th><th>Ustawa</th><th>Co dalej</th></tr></thead><tbody>'
                         + "".join(f'<tr><td class="d">{fmt(x["date"])}</td><td>{bill_link(x, site_prs)} <span class="note">druk {x["term"]}/{esc(x["number"])}</span></td>'
                                   f'<td>{esc(FATE[x["fate"]])}{vote_link(x)}</td></tr>' for x in sorted(v, key=lambda x: x["date"]))
                         + "</tbody></table></div>")
        if p["tk"]:
            parts.append('<h3>Wnioski do Trybunału Konstytucyjnego przed podpisaniem ustawy</h3><ul>'
                         + "".join(f'<li>{fmt(x["date"])}: {bill_link(x, site_prs)}</li>' for x in sorted(p["tk"], key=lambda x: x["date"])) + "</ul>")
        if un:
            parts.append('<h3>Ustawy niepodpisane bez etapu w API</h3><p class="note">Ustawę przekazano Prezydentowi, ale nie ma podpisu ani '
                         'ogłoszenia w Dzienniku Ustaw. Zwykle oznacza to weto albo wniosek do Trybunału Konstytucyjnego, których API nie podaje.</p><ul>'
                         + "".join(f'<li>{fmt(x["date"])}: {bill_link(x, site_prs)} <span class="note">druk {x["term"]}/{esc(x["number"])}</span></li>'
                                   for x in sorted(un, key=lambda x: x["date"])) + "</ul>")
        if p["own"]:
            parts.append('<h3>Projekty ustaw Prezydenta</h3><ul>'
                         + "".join(f'<li>{fmt(x["date"])}: {bill_link(x, site_prs)} <span class="note">'
                                   f'{esc(OUTCOMES.get(x["outcome"], "w toku") if x["outcome"] else "w toku")}</span></li>'
                                   for x in sorted(p["own"], key=lambda x: x["date"])) + "</ul>")
        if parts:
            det.append(f'<details id="p{i}"><summary><b>{who}</b> · {len(v)} wet, {len(p["tk"])} wniosków do TK, {len(un)} niepodpisanych bez etapu w API, '
                       f'{len(p["own"])} własnych projektów</summary>{"".join(parts)}</details>')
    body = (f'{subnav("/prezydenci")}<h1>Prezydenci</h1>'
            '<p class="lead">Prezydent w ciągu 21 dni podpisuje ustawę, kieruje ją do Trybunału Konstytucyjnego albo przekazuje ją Sejmowi '
            'do ponownego rozpatrzenia (weto). Sejm odrzuca weto większością 3/5 głosów w obecności co najmniej połowy posłów '
            '(art. 122 Konstytucji). Prezydent ma też prawo inicjatywy ustawodawczej (art. 118).</p>'
            '<div class="scroll"><table class="ops tstat"><thead><tr><th>Prezydent</th><th>Urzędowanie</th><th class="num">Ustawy otrzymane</th>'
            '<th class="num">Podpisane</th><th class="num">Weta</th><th class="num">weto odrzucone</th><th class="num">weto utrzymane</th>'
            '<th class="num">bez głosowania</th><th class="num">Wnioski do TK</th><th class="num">Niepodpisane bez etapu w API</th>'
            '<th class="num">Weta łącznie według PAP</th>'
            '<th class="num">Własne projekty / uchwalone</th></tr></thead>'
            f'<tbody>{"".join(rows)}</tbody></table></div>'
            f'<p class="note">Prezydent nie jest częścią Sejmu, ale API Sejmu rejestruje jego decyzje w przebiegu każdej ustawy '
            f'(przekazanie do podpisu, podpis, weto, wniosek do TK). Dane zaczynają się {fmt(data_from)} (III kadencja Sejmu). '
            '* Okres urzędowania jest objęty danymi tylko w części. Etap przypisujemy osobie, która urzędowała w dniu etapu. '
            '„Ustawy otrzymane” liczy przekazania do podpisu, także ponowne po odrzuceniu weta. „Weto” to wniosek o ponowne rozpatrzenie ustawy; '
            '„bez głosowania” oznacza, że API nie podaje głosowania nad wetem. W danych IX kadencji Sejmu (2019–2023) API nie ma etapów '
            '„weto” i „wniosek do TK”; kolumna „niepodpisane bez etapu w API” liczy ustawy, które przekazano Prezydentowi, '
            'a których nie podpisano ani nie ogłoszono: to weta albo wnioski do TK. Kolumna „według PAP” podaje łączną liczbę wet w całym '
            'urzędowaniu z zestawień PAP i Kancelarii Prezydenta, także sprzed 1997 r.; służy do porównania z danymi API.</p>'
            + "".join(det))
    return site.page("Prezydenci: podpisy, weta, Trybunał – Lewo", body, cur="proces",
                     desc="Ile ustaw podpisał i zawetował każdy prezydent od 1997 r. i co Sejm zrobił z wetem.")


def vote_link(x: dict) -> str:
    v = x.get("voting")
    if not v or not v.get("sitting"):
        return ""
    return (f' · <a href="/glosowania#{x["term"]}/{v["sitting"]}/{v["votingNumber"]}">głosowanie: za {v.get("yes")}, '
            f'przeciw {v.get("no")}</a>')


def page_votings(site: Site, terms: list[int], current: int) -> str:
    opts = "".join(f'<option value="{t}"{" selected" if t == current else ""}>{t}. kadencja</option>' for t in sorted(terms, reverse=True))
    body = (f'{subnav("/glosowania")}<h1>Głosowania w Sejmie</h1>'
            '<p class="lead">Każde głosowanie na posiedzeniach Sejmu od III kadencji (1997 r.): wynik, podział na kluby i głos każdego posła. '
            'Wybierz kadencję, posiedzenie i głosowanie. Dane pobieramy na bieżąco z API Sejmu.</p>'
            f'<div id="gl"><label>Kadencja <select id="gl-t">{opts}</select></label><div id="gl-out"><noscript><p class="banner">'
            'Ta przeglądarka wymaga JavaScriptu. Głosowania nad projektami z Lewo mają też statyczne strony, dostępne ze stron projektów.</p>'
            '</noscript></div></div><p class="note">API Sejmu nie podaje imiennych wyników głosowań w komisjach.</p>')
    return site.page("Głosowania w Sejmie: kto jak głosował – Lewo", body, cur="proces", scripts=("glosowania.js",),
                     desc="Wyniki imienne każdego głosowania w Sejmie od 1997 r.")


def page_mp(site: Site, term: int, mp: dict, rows: list[tuple], vmeta: dict, pv: dict) -> str:
    """Głosy jednego posła nad projektami z Lewo: najpierw merytoryczne, potem pozostałe.

    `rows` to krotki (posiedzenie, nr, głos, klub); data, temat, waga i wynik głosowania są wspólne
    dla wszystkich posłów i leżą w `vmeta`, a projekty, których dotyczy głosowanie, w `pv`."""
    name = f'{mp.get("firstName", "")} {mp.get("lastName", "")}'.strip()
    clubs = sorted({r[3] for r in rows if r[3]})
    cnt: dict[str, int] = {}
    for r in rows:
        cnt[r[2]] = cnt.get(r[2], 0) + 1

    def tr(r):
        s, n, vote, _club = r
        date, topic, _key, res = vmeta[(term, s, n)]
        procs = " · ".join(f'<a href="{h}">{esc(tl)}</a>' for h, tl in pv.get((term, s, n)) or [])
        return (f'<tr data-v="{esc(vote)}"><td class="d">{fmt(date[:10])}</td>'
                f'<td><a href="{R.voting_href(term, s, n)}">{esc(topic[:140])}</a>'
                f'<div class="note">{procs}</div></td><td><span class="vt {R.VOTE_CLS.get(vote, "")}">'
                f'{esc(R.VOTE_PL.get(vote, vote))}</span></td><td>{esc(res or "")}</td></tr>')
    head = '<thead><tr><th>Data</th><th>Głosowanie</th><th>Głos</th><th>Wynik</th></tr></thead>'
    key = [r for r in rows if vmeta[(term, r[0], r[1])][2]]
    rest = [r for r in rows if not vmeta[(term, r[0], r[1])][2]]
    btns = "".join(f'<button type="button" data-f="{k}">{R.VOTE_PL[k]}</button>' for k in ("YES", "NO", "ABSTAIN", "ABSENT"))
    body = (f'{subnav("/poslowie")}<p class="crumbs"><a href="/poslowie#k{term}">Posłowie {term}. kadencji</a></p>'
            f'<h1>{esc(name)}</h1><p class="lead">Sejm {term}. kadencji · {esc(", ".join(clubs))}. Głosy w sprawie projektów, '
            'które zmieniają ustawy śledzone w Lewo.</p>'
            '<p class="note">' + " · ".join(f'{R.VOTE_PL.get(k, k)}: <b>{n}</b>' for k, n in sorted(cnt.items(), key=lambda kv: -kv[1]))
            + f' · <a href="https://www.sejm.gov.pl/Sejm{term}.nsf/posel.xsp?id={int(mp.get("MP") or 0):03d}&amp;type=A">strona posła na sejm.gov.pl</a></p>'
            f'<h2>Najważniejsze głosowania ({len(key)})</h2>'
            + (f'<div class="scroll"><table class="ops" id="mpk">{head}<tbody>{"".join(map(tr, key))}</tbody></table></div>' if key
               else '<p class="empty">Brak głosowań nad całością projektu, wetem albo odrzuceniem projektu.</p>')
            + (f'<details class="more-votes"><summary>Rozwiń: pozostałe głosowania ({len(rest)}) – poprawki, wnioski mniejszości, '
               f'wnioski formalne</summary><div class="filt"><span class="vf" data-for="#mpr"><button type="button" data-f="" aria-pressed="true">wszystkie</button>{btns}</span></div>'
               f'<div class="scroll"><table class="ops" id="mpr">{head}<tbody>{"".join(map(tr, rest))}</tbody></table></div></details>' if rest else "")
            + '<p class="note">Dane: API Sejmu, tylko głosowania na posiedzeniach Sejmu nad projektami z Lewo. API nie podaje imiennych wyników '
            'głosowań w komisjach.</p>')
    return site.page(f"{name} ({term}. kadencja) – głosowania – Lewo", body, cur="proces",
                     desc=f"Jak {name} głosował(a) w sprawie projektów ustaw śledzonych w Lewo.")


def page_mps(site: Site, by_term: dict) -> str:
    """Lista posłów, którzy głosowali nad projektami z Lewo, według kadencji."""
    secs = []
    for n, t in enumerate(sorted(by_term, reverse=True)):
        mps = sorted(by_term[t], key=lambda m: (m["lastName"], m["firstName"]))
        rows = "".join(f'<tr><td><a href="/posel/{t}/{m["MP"]}">{esc(m["lastName"])} {esc(m["firstName"])}</a></td>'
                       f'<td>{esc(m["club"])}</td><td class="num">{m["n"]}</td><td class="num">{m["k"]}</td></tr>' for m in mps)
        secs.append(f'<details id="k{t}"{" open" if n == 0 else ""}><summary><b>{t}. kadencja</b> <span class="note">{len(mps)} posłów</span></summary>'
                    f'<div class="scroll"><table class="ops"><thead><tr><th>Poseł</th><th>Klub</th><th class="num">głosowania</th>'
                    f'<th class="num">w tym najważniejsze</th></tr></thead><tbody>{rows}</tbody></table></div></details>')
    body = (f'{subnav("/poslowie")}<h1>Posłowie</h1><p class="lead">Jak każdy poseł głosował nad projektami, które zmieniają ustawy śledzone '
            'w Lewo. Najważniejsze głosowania to głosowanie nad całością projektu, nad wetem Prezydenta i nad odrzuceniem projektu.</p>'
            '<div class="filt"><input type="search" placeholder="nazwisko albo klub" data-filter="#mps" aria-label="Szukaj posła"></div>'
            f'<div id="mps">{"".join(secs)}</div>')
    return site.page("Posłowie – głosowania nad projektami – Lewo", body, cur="proces")


def _sitting_days(s: dict) -> str:
    """„1–3 grudnia 2026” albo „4 grudnia 2026”."""
    a, b = s["from"], s["to"]
    if a == b:
        return fmt_long(a)
    if a[:7] == b[:7]:
        return f"{int(a[8:10])}–{fmt_long(b)}"
    return f"{fmt(a)} – {fmt_long(b)}"


def sitting_rows(events: list, term: int) -> str:
    """Zdarzenia jednego posiedzenia: etapy czytań i głosowania nad projektami z Lewo."""
    out = []
    for e in events:
        if e["kind"] == "etap":
            what = esc(e["name"]) + (f' – {esc(e["decision"])}' if e.get("decision") else "")
            out.append(f'<li class="ev-stage"><span class="d">{fmt(e["date"])}</span>'
                       f'<a href="/pr/{esc(f"{term}-{e["number"]}")}">druk {esc(e["number"])}</a> {what}'
                       f'<div class="note">{esc(e["title"][:110])}</div></li>')
        else:
            tot = (e.get("yes") or 0) + (e.get("no") or 0) + (e.get("abstain") or 0)
            bar = ""
            if tot:
                bar = (f'<span class="vote" aria-hidden="true"><i class="vy" style="width:{(e["yes"] or 0) / tot * 100:.1f}%"></i>'
                       f'<i class="vn" style="width:{(e["no"] or 0) / tot * 100:.1f}%"></i>'
                       f'<i class="va" style="width:{(e["abstain"] or 0) / tot * 100:.1f}%"></i></span>')
            res = f' – <b>{esc(e["result"])}</b>' if e.get("result") else ""
            out.append(f'<li class="ev-vote{" key" if e.get("key_vote") else ""}"><span class="d">{fmt(e["date"])}</span>'
                       f'<a href="/pr/{esc(f"{term}-{e["number"]}")}">druk {esc(e["number"])}</a> '
                       f'{esc((e.get("topic") or "głosowanie")[:120])}{res}<br>'
                       f'<span class="note">{e.get("yes")} za · {e.get("no")} przeciw · {e.get("abstain")} wstrzym.</span>{bar}</li>')
    return "".join(out)


def is_now(s: dict, today: str) -> bool:
    """API oznacza jako „bieżące” także ostatnie posiedzenie zamkniętej kadencji – sprawdzamy daty."""
    return bool(s.get("current")) and s["from"] <= today <= s["to"]


SITTING_LIMIT = 10          # projektów na posiedzeniu przed „Rozwiń”; reszta pod rozwinięciem


def _bill_summary(ev: list) -> tuple[str, tuple[list, int]]:
    """Z zdarzeń jednego projektu na posiedzeniu: co się z nim stało i które głosowania pokazać."""
    steps, votes = [], []
    for e in ev:
        if e["k"] == "etap":
            what = e.get("name") or ""
            if e.get("dec"):
                what += f' – {e["dec"]}'
            if what and what not in steps:
                steps.append(what)
        else:
            votes.append(e)
    main = [v for v in votes if "całość" in (v.get("desc") or "")] or votes[-1:]
    return " · ".join(steps), (main, len(votes) - len(main))


def vote_bar(y, n, a) -> str:
    tot = (y or 0) + (n or 0) + (a or 0)
    if not tot:
        return ""
    return (f'<span class="vote" aria-hidden="true"><i class="vy" style="width:{(y or 0) / tot * 100:.1f}%"></i>'
            f'<i class="vn" style="width:{(n or 0) / tot * 100:.1f}%"></i>'
            f'<i class="va" style="width:{(a or 0) / tot * 100:.1f}%"></i></span>')


def sitting_bills(rows: list, term: int) -> str:
    """Projekty ustaw rozpatrywane na posiedzeniu: co się z nimi stało i jak wypadło głosowanie."""
    out = []
    for b, ev in rows:
        num = str(b["n"])
        href = f'/pr/{term}-{num}' if b.get("lewo") else (
            b.get("url") or f"https://www.sejm.gov.pl/Sejm{term}.nsf/PrzebiegProc.xsp?nr={num}")
        badge = chip("merged", "pełny tekst w Lewie") if b.get("lewo") else ""
        what, (votes, more) = _bill_summary(ev)
        vhtml = ""
        for v in votes:
            if not ((v.get("y") or 0) + (v.get("n") or 0) + (v.get("a") or 0)):
                continue
            vhtml += (f'<div class="vres">{esc(v.get("desc") or "głosowanie")}: <b>{v.get("y")}</b> za · '
                      f'{v.get("n")} przeciw · {v.get("a")} wstrzym.{vote_bar(v.get("y"), v.get("n"), v.get("a"))}</div>')
        if more > 0:
            vhtml += (f'<div class="note">i {more} {plural(more, "dalsze głosowanie", "dalsze głosowania", "dalszych głosowań")} '
                      'nad poprawkami i wnioskami</div>')
        out.append(f'<li class="bill{" lewo" if b.get("lewo") else ""}">'
                   f'<div class="bl"><a href="{esc(href)}">druk {esc(num)}</a>'
                   f'<span class="what">{esc(what) or "prace nad projektem"}</span>{badge}</div>'
                   f'<div class="t">{esc(R.cut(b.get("title"), 170))}</div>'
                   + (f'<div class="why">{esc(R.cut(b.get("why"), 220))}</div>' if b.get("why") else "")
                   + f'{vhtml}</li>')
    return "".join(out)


def sitting_stats(rows: list) -> str:
    """Jedno zdanie o posiedzeniu: ile ustaw uchwalono, ile czytań i głosowań, ile projektów zna Lewo."""
    passed = readings = votes = 0
    for _, ev in rows:
        for e in ev:
            if e["k"] == "etap":
                readings += 1 if "czytanie" in (e.get("name") or "").lower() else 0
                passed += 1 if (e.get("dec") or "").lower().startswith("uchwalono") else 0
            else:
                votes += 1
    mine = sum(1 for b, _ in rows if b.get("lewo"))
    parts = [f'<b>{len(rows)}</b> {plural(len(rows), "projekt ustawy", "projekty ustaw", "projektów ustaw")}']
    if readings:
        parts.append(f'{readings} {plural(readings, "czytanie", "czytania", "czytań")}')
    if passed:
        parts.append(f'<b>{passed}</b> {plural(passed, "ustawa uchwalona", "ustawy uchwalone", "ustaw uchwalonych")}')
    if votes:
        parts.append(f'{votes} {plural(votes, "głosowanie", "głosowania", "głosowań")}')
    parts.append(f'{mine} {plural(mine, "zmienia", "zmieniają", "zmienia")} ustawy z pełnym tekstem w Lewie'
                 if mine else "żaden nie zmienia ustaw z pełnym tekstem w Lewie")
    return f'<p class="sit-sum">{" · ".join(parts)}</p>'


def sitting_rows_for(ov: dict, term: int, number: int) -> list:
    """Projekty rozpatrywane na posiedzeniu: (projekt, zdarzenia), śledzone w Lewie na początku."""
    from . import site_sejm
    index = site_sejm.overview_index(ov)
    rows = []
    for x in (ov.get("events") or {}).get(str(number)) or []:
        b = index.get(str(x["n"]))
        if b:
            rows.append((b, x["ev"]))
    rows.sort(key=lambda r: (not r[0].get("lewo"), int(r[0]["n"]) if str(r[0]["n"]).isdigit() else 0))
    return rows


def page_sittings(site: Site, sittings: list, events: dict, today: str, term: int, terms: list,
                  ov: Optional[dict] = None) -> str:
    """Posiedzenia jednej kadencji i to, co Sejm na nich zrobił – ze wszystkimi projektami ustaw.

    Bieżąca kadencja w całości (widać rytm obrad i terminy zaplanowane), wcześniejsze kadencje
    tylko z posiedzeniami, na których coś się działo."""
    newest = max(terms) if terms else term
    full = bool(ov) and int(ov.get("term") or 0) == term          # pełny obraz: wszystkie projekty kadencji
    mine = sorted([s for s in sittings if s["term"] == term], key=lambda s: (s["from"], s["number"]), reverse=True)
    cur = next((s for s in mine if is_now(s, today)), None)
    nxt = next((s for s in reversed(mine) if s["from"] > today), None)
    lead_now = ""
    if cur:
        lead_now = (f'<p class="banner"><b>Trwa {cur["number"]}. posiedzenie Sejmu</b> – {_sitting_days(cur)}. '
                    f'<a href="#p{cur["term"]}-{cur["number"]}">Co na nim zrobiono →</a></p>')
    elif nxt:
        label = f'{nxt["number"]}. posiedzenie' if nxt["number"] else "Planowane posiedzenie"
        lead_now = f'<p class="banner">Najbliższe: <b>{label}</b> – {_sitting_days(nxt)}.</p>'
    items, skipped = [], 0
    for s in mine:
        rows = sitting_rows_for(ov, term, s["number"]) if full else []
        ev = events.get((s["term"], s["number"])) or []
        if not rows and not ev and term != newest:    # starsze kadencje: tylko posiedzenia ze zdarzeniami
            skipped += 1
            continue
        if s["from"] > today:
            badge = chip("fut", "zaplanowane")
        elif is_now(s, today):
            badge = chip("open", "trwa")
        elif rows:
            badge = chip("merged", f'{len(rows)} {plural(len(rows), "projekt", "projekty", "projektów")}')
        elif ev:
            badge = chip("merged", f'{len(ev)} {plural(len(ev), "zdarzenie", "zdarzenia", "zdarzeń")}')
        else:
            badge = '<span class="note">bez prac nad ustawami</span>'
        num = f'{s["number"]}. posiedzenie' if s["number"] else "Posiedzenie (planowane)"
        if rows:
            body = sitting_stats(rows) + f'<ul class="sit-bills">{sitting_bills(rows[:SITTING_LIMIT], term)}</ul>'
            if len(rows) > SITTING_LIMIT:
                body += (f'<details class="more-votes"><summary>Rozwiń pozostałe projekty ({len(rows) - SITTING_LIMIT})</summary>'
                         f'<ul class="sit-bills">{sitting_bills(rows[SITTING_LIMIT:], term)}</ul></details>')
        elif ev:
            body = (f'<ul class="sit-ev">{sitting_rows(ev[:8], s["term"])}</ul>'
                    + (f'<details class="more-votes"><summary>Rozwiń pozostałe zdarzenia ({len(ev) - 8})</summary>'
                       f'<ul class="sit-ev">{sitting_rows(ev[8:], s["term"])}</ul></details>' if len(ev) > 8 else ""))
        else:
            body = ""
        items.append(f'<li class="sit" id="p{s["term"]}-{s["number"]}"><div class="sit-h"><b>{esc(num)}</b>'
                     f'<span class="d">{_sitting_days(s)}</span>{badge}</div>{body}</li>')
    skip_note = (f'<p class="note">Pominięto {skipped} {plural(skipped, "posiedzenie", "posiedzenia", "posiedzeń")} '
                 'bez prac nad projektami ustaw.</p>' if skipped else "")
    others = " · ".join(f'<a href="/posiedzenia/{t}">{t}. kadencja</a>' if t != term else f'<b>{t}. kadencja</b>'
                        for t in sorted(terms, reverse=True))
    lead = ('Kiedy Sejm obraduje i co na posiedzeniu zrobił z projektami ustaw: czytania, sprawozdania komisji, '
            'uchwalenie, rozpatrzenie weta i głosowania z wynikiem. '
            + ('Pokazujemy <b>wszystkie projekty ustaw</b>, nie tylko te, których pełny tekst ma Lewo – te drugie są oznaczone.'
               if full else 'Dla wcześniejszych kadencji pokazujemy projekty zmieniające ustawy śledzone w Lewie; '
                            'pełny wykaz prowadzimy dla bieżącej kadencji.'))
    src = ('<p class="note">Dane: API Sejmu – lista posiedzeń razem z terminami dopiero zaplanowanymi oraz przebieg każdego '
           'procesu legislacyjnego. Porządku obrad API nie podaje w postaci danych, tylko jako stronę HTML, więc nie rozpisujemy '
           'go na punkty – projekt pojawia się na posiedzeniu dopiero wtedy, gdy ma czytanie albo głosowanie. '
           + (f'Lewo ma pełny tekst i historię {(ov or {}).get("acts") or 11} ustaw podatkowych; przebieg prac w Sejmie '
               'pokazujemy dla wszystkich projektów.'
              if full else 'Pełny wykaz wszystkich projektów prowadzimy dla bieżącej kadencji.') + '</p>')
    body = (f'{subnav("/posiedzenia")}<h1>Posiedzenia Sejmu – {term}. kadencja</h1>'
            f'<p class="lead">{lead}</p>'
            f'<p class="crumbs">{others}</p>{lead_now}{skip_note}'
            f'<ol class="sits">{"".join(items)}</ol>{src}')
    return site.page(f"Posiedzenia Sejmu {term}. kadencji – Lewo", body, cur="proces",
                     desc=f"Posiedzenia Sejmu {term}. kadencji: wszystkie projekty ustaw, czytania i głosowania.")


def page_bills(site: Site, ov: dict, today: str) -> str:
    """Wszystkie projekty ustaw w Sejmie bieżącej kadencji, z oznaczeniem tych, których pełny tekst ma Lewo."""
    from .site_sejm import TRACK
    term = int(ov.get("term") or 0)
    bills = ov.get("bills") or []
    live = [b for b in bills if not b.get("outcome")]
    order = {st: i for i, (st, _) in enumerate(TRACK)}
    labels = dict(TRACK)
    live.sort(key=lambda b: (order.get(b.get("state"), 99), -(b.get("days") or 0)))
    by: dict[str, int] = {}
    for b in live:
        by[b.get("state") or ""] = by.get(b.get("state") or "", 0) + 1
    mine = sum(1 for b in live if b.get("lewo"))
    done: dict[str, int] = {}
    for b in bills:
        if b.get("outcome"):
            done[b["outcome"]] = done.get(b["outcome"], 0) + 1
    rows = []
    for b in live:
        num = str(b["n"])
        href = f"/pr/{term}-{num}" if b.get("lewo") else (b.get("url") or "#")
        st = b.get("state") or ""
        mark = chip("merged", "pełny tekst") if b.get("lewo") else '<span class="note">–</span>'
        rows.append(f'<tr data-v="{esc(st)}{" lewo" if b.get("lewo") else ""}" data-d="{b.get("days") or 0}">'
                    f'<td class="num"><a href="{esc(href)}">{esc(num)}</a></td>'
                    f'<td>{esc(R.cut(b.get("title"), 200))}'
                    + (f'<div class="why">{esc(b.get("why"))}</div>' if b.get("why") else "") + '</td>'
                    f'<td>{esc(b.get("ini") or "")}</td>'
                    f'<td>{esc(labels.get(st, STATE_LABEL.get(st, st)))}</td>'
                    f'<td class="num">{days_txt(b.get("days"))}</td><td>{mark}</td></tr>')
    btns = "".join(f'<button type="button" data-f="{esc(st)}">{esc(label)} ({by[st]})</button>'
                   for st, label in TRACK if by.get(st))
    flt = ('<div class="filt"><input type="search" placeholder="tytuł albo numer druku" data-filter="#bills" aria-label="Szukaj projektu">'
           f'<span class="vf" data-for="#bills"><button type="button" data-f="" aria-pressed="true">wszystkie</button>'
           f'<button type="button" data-f="lewo">w Lewie ({mine})</button>{btns}</span>'
           f'<span class="note"><b data-count-for="#bills">{len(live)}</b> z {len(live)}</span></div>')
    fin = " · ".join(f'{OUTCOMES.get(k, k)}: <b>{v}</b>' for k, v in sorted(done.items(), key=lambda kv: -kv[1]))
    body = (f'{subnav("/projekty")}<h1>Wszystkie projekty ustaw w Sejmie – {term}. kadencja</h1>'
            f'<p class="lead">Wszystkie projekty ustaw wniesione w tej kadencji: <b>{len(bills)}</b>, z tego '
            f'<b>{len(live)}</b> {plural(len(live), "czeka", "czekają", "czeka")} na kolejny krok procesu. '
            f'Pełny tekst i historię zmian Lewo ma dla {ov.get("acts") or 11} ustaw podatkowych – zmienia je <b>{mine}</b> '
            f'{plural(mine, "z tych projektów", "z tych projektów", "z tych projektów")}. Pozostałe pokazujemy z przebiegu '
            'prac w Sejmie, bez tekstu ustawy; prowadzą do opisu procesu na stronie Sejmu.</p>'
            f'<p class="note">Zakończone w tej kadencji – {fin}.</p>{flt}'
            '<div class="scroll"><table class="ops" id="bills"><thead><tr><th class="num">Druk</th><th>Tytuł</th>'
            '<th>Wnioskodawca</th><th>Etap</th><th class="num">Dni na etapie</th><th>Lewo</th></tr></thead>'
            f'<tbody>{"".join(rows)}</tbody></table></div>'
            f'<p class="note">Dane: API Sejmu (api.sejm.gov.pl), stan na {fmt_long(ov.get("today") or today)}. Etap wyznaczamy '
            'z najdalszego kroku, do którego projekt doszedł; „dni na etapie” liczymy od daty tego kroku.</p>')
    return site.page(f"Wszystkie projekty ustaw w Sejmie – {term}. kadencja – Lewo", body, cur="proces",
                     desc=f"Wszystkie projekty ustaw w Sejmie {term}. kadencji: etap, wnioskodawca i czas oczekiwania.")
