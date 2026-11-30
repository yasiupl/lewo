"""Strona /ztp: zasady techniki prawodawczej zwykłym językiem – budowa ustawy, oznaczenia, nowelizacja,
wejście w życie, tekst jednolity. Liczby zastosowań zwrotów pochodzą z danych builda (lewo.rules.usage)."""
from __future__ import annotations

from typing import Optional

from .render import GITHUB, Site, esc

ZTP_TJ = "https://isap.sejm.gov.pl/isap.nsf/DocDetails.xsp?id=WDU20260000300"
ZTP_ELI = "https://api.sejm.gov.pl/eli/acts/DU/2026/300/text.pdf"

TOC = [("czym-sa", "Czym są zasady techniki prawodawczej"), ("budowa", "Budowa ustawy"),
       ("oznaczenia", "Jak czytać oznaczenie przepisu"), ("numery", "Skąd się biorą „art. 22a” i „(uchylony)”"),
       ("nowelizacja", "Jak zmienia się ustawę"), ("nowelizacja-nowelizacji", "Nowelizacja nowelizacji"),
       ("wejscie-w-zycie", "Wejście w życie"), ("tekst-jednolity", "Tekst jednolity"),
       ("sprostowanie", "Sprostowanie błędu"), ("slowniczek", "Słowniczek")]


def ztp(par: str, text: str) -> str:
    """Cytat z rozporządzenia z numerem paragrafu."""
    return (f'<blockquote class="ztpq"><p>{text}</p><footer>{esc(par)} „Zasad techniki prawodawczej” '
            f'(<a href="{ZTP_TJ}">Dz.U. 2026 poz. 300</a>)</footer></blockquote>')


def lewo(text: str) -> str:
    return f'<p class="inlewo"><b>W Lewo:</b> {text}</p>'


def change(before: str, rule: str, after: str) -> str:
    """Przykład zmiany: tekst przed, przepis zmieniający, tekst po (uproszczony, nie z prawdziwej ustawy)."""
    return ('<div class="zx"><div class="zx-r"><span>przed</span><div class="fr m"><span class="fs">−</span><span class="fx">'
            f'{before}</span></div></div><div class="zx-r"><span>przepis zmieniający</span><div class="zx-rule">{rule}</div></div>'
            f'<div class="zx-r"><span>po</span><div class="fr p"><span class="fs">+</span><span class="fx">{after}</span></div></div></div>')


def _family(u: Optional[dict], fam: str) -> tuple[int, int, Optional[dict]]:
    """Liczba operacji i ustaw zmieniających dla rodziny zwrotów oraz przykład z najczęstszej reguły."""
    if not u:
        return 0, 0, None
    rs = [r for r in u.get("rules") or [] if r.get("family") == fam]
    if not rs:
        return 0, 0, None
    top = max(rs, key=lambda r: r["ops"])
    return sum(r["ops"] for r in rs), max(r["acts"] for r in rs), top.get("example")


def phrase(u: Optional[dict], fam: str, title: str, pattern: str, par: str, what: str, example: str) -> str:
    ops, acts, ex = _family(u, fam)
    n = (f'<p class="note">W historii ustaw śledzonych w Lewo: <b>{ops}</b> takich zmian, w co najmniej {acts} ustawach zmieniających.</p>'
         if ops else "")
    real = ""
    if ex and ex.get("text"):
        real = (f'<details><summary>Prawdziwy przykład</summary><blockquote class="real">{esc(ex["text"][:400])}</blockquote>'
                f'<p class="note">{esc(ex.get("ref") or "")} – Dz.U. {esc(str(ex.get("eli") or "").replace("DU/", "").replace("/", " poz. "))}</p></details>')
    return (f'<div class="phr"><h3>{title}</h3><p class="pat">{pattern}</p><p>{what}</p>{example}'
            f'<p class="note">Podstawa: {esc(par)}.</p>{n}{real}</div>')


def page_ztp(site: Site, u: Optional[dict] = None, acts: Optional[list] = None) -> str:
    acts = acts or []
    opts = "".join(f'<option value="{esc(a["slug"])}">{esc(a.get("short") or a["title"])}</option>' for a in acts)
    toc = "".join(f'<li><a href="#{k}">{esc(t)}</a></li>' for k, t in TOC)
    total = f' Do tej pory Lewo odczytało w ten sposób <b>{u["total_ops"]}</b> zmian.' if u and u.get("total_ops") else ""
    body = f"""<p class="crumb"><a href="/o-projekcie">O projekcie</a> / zasady techniki prawodawczej</p>
<h1>Jak się pisze i zmienia ustawy</h1>
<p class="lead">Ustawy w Polsce pisze się według jednego zestawu reguł: „Zasad techniki prawodawczej”. Mówią one, jak dzielić
ustawę na artykuły i punkty, jak je oznaczać i jakimi zwrotami ją zmieniać. Kto zna te reguły, przeczyta każdą nowelizację.</p>
<p class="note">Wersja wstępna. Uwagi i poprawki: przycisk „Uwagi” albo <a href="{GITHUB}/issues/15">zgłoszenie na GitHubie</a>.</p>
<div class="ztp-lay"><nav class="ztp-toc" aria-label="Spis treści"><b>Na tej stronie</b><ol>{toc}</ol></nav><div class="prose ztp">

<h2 id="czym-sa">Czym są zasady techniki prawodawczej</h2>
<p>To rozporządzenie Prezesa Rady Ministrów z 20 czerwca 2002 r. (ZTP). Według niego przygotowuje się projekty ustaw w rządzie,
a w praktyce w ten sam sposób pisze się prawie wszystkie ustawy, także projekty poselskie. Obowiązujący tekst to tekst jednolity
<a href="{ZTP_TJ}">Dz.U. 2026 poz. 300</a>.</p>
<p>Rozporządzenie ma kilka działów. Dla czytelnika ustaw najważniejsze są trzy: budowa i oznaczanie przepisów (Dział I),
zmiana ustawy, czyli nowelizacja (Dział II), i tekst jednolity (Dział III).</p>
{lewo('parser czyta ustawy zmieniające według Działu II: ma jedną regułę na każdy zwrot z tego działu. '
      f'Lista reguł i liczba ich zastosowań jest na stronie <a href="/jakosc/reguly">Reguły parsera</a>.{total}')}

<h2 id="budowa">Budowa ustawy</h2>
<p>Podstawowa część ustawy to <b>artykuł</b>. Artykuł dzieli się na <b>ustępy</b>, ustęp na <b>punkty</b>, punkt na <b>litery</b>,
a litera na <b>tiret</b> (myślniki). W kodeksach zamiast ustępów są <b>paragrafy</b> (§). Te części nazywa się jednostkami redakcyjnymi.</p>
<p>Wyliczenie ma <b>wprowadzenie</b> (zdanie zakończone dwukropkiem) i może kończyć się <b>częścią wspólną</b> – tekstem po ostatnim
punkcie, który dotyczy wszystkich punktów.</p>
<div class="anat law" aria-label="Przykład budowy artykułu">
<div class="u d1 art"><span class="lab">Art. 5.</span> <span class="lab">1.</span> Wprowadzenie do wyliczenia: <span class="zt">artykuł, ustęp 1</span></div>
<div class="u d3"><span class="lab">1)</span> pierwszy punkt; <span class="zt">punkt</span></div>
<div class="u d3"><span class="lab">2)</span> drugi punkt, który ma litery: <span class="zt">punkt z wyliczeniem</span></div>
<div class="u d4"><span class="lab">a)</span> pierwsza litera, <span class="zt">litera</span></div>
<div class="u d4"><span class="lab">b)</span> druga litera</div>
<div class="u d2 cw">– część wspólna, która dotyczy obu punktów. <span class="zt">część wspólna</span></div>
<div class="u d2"><span class="lab">2.</span> Drugi ustęp. <span class="zt">ustęp 2</span></div>
</div>
<p class="note">Przykład uproszczony, nie pochodzi z prawdziwej ustawy.</p>
{ztp("§ 55 ust. 1–3", "1. Każdą samodzielną myśl ujmuje się w odrębny artykuł. 2. Artykuł powinien być w miarę możliwości jednozdaniowy. "
     "3. Jeżeli samodzielną myśl wyraża zespół zdań, dokonuje się podziału artykułu na ustępy. W ustawie określanej jako „kodeks” "
     "ustępy oznacza się paragrafami (§).")}
<p>Artykuły grupuje się w <b>rozdziały</b>, rozdziały w <b>działy</b>, a działy w <b>tytuły</b> (§ 60). To jednostki systematyzacyjne:
porządkują ustawę, ale nie zmieniają numeracji artykułów – numeracja artykułów jest ciągła w całej ustawie.</p>

<h2 id="oznaczenia">Jak czytać oznaczenie przepisu</h2>
<p>Przepis powołuje się od największej jednostki do najmniejszej, bez przecinków: „art. 21 ust. 1 pkt 148 lit. a”. To znaczy:
artykuł 21, w nim ustęp 1, w nim punkt 148, w nim litera a.</p>
{ztp("§ 59 ust. 1", "Przepisy artykułu podzielonego na ustępy, punkty, litery, tiret i podwójne tiret powołuje się w następującej kolejności: "
     "„art. … ust. … pkt … lit. … tiret … podwójne tiret …”, bez przecinków po kolejnych jednostkach redakcyjnych.")}
<table class="ops ztab"><thead><tr><th>Jednostka</th><th>W tekście</th><th>Przy powołaniu</th><th>W adresie Lewo</th></tr></thead><tbody>
<tr><td>artykuł</td><td>Art. 21.</td><td>art. 21</td><td><code>art-21</code></td></tr>
<tr><td>ustęp</td><td>1.</td><td>ust. 1</td><td><code>ust-1</code></td></tr>
<tr><td>paragraf (w kodeksie)</td><td>§ 1.</td><td>§ 1</td><td><code>par-1</code></td></tr>
<tr><td>punkt</td><td>148)</td><td>pkt 148</td><td><code>pkt-148</code></td></tr>
<tr><td>litera</td><td>a)</td><td>lit. a</td><td><code>lit-a</code></td></tr>
<tr><td>tiret</td><td>–</td><td>tiret pierwsze</td><td><code>tir-1</code></td></tr>
</tbody></table>
{lewo('link do przepisu to adres ustawy i oznaczenie przepisu połączone myślnikami, np. '
      '<code>/akt/DU-1991-350#art-21-ust-1-pkt-148</code>. Link skopiujesz znakiem <code>#</code> obok przepisu.')}
<div class="ztp-try"><label>Wpisz oznaczenie przepisu <input id="ztp-q" type="text" value="art. 21 ust. 1 pkt 148 lit. a" autocomplete="off"></label>
<label>Ustawa <select id="ztp-a">{opts}</select></label><div id="ztp-out" aria-live="polite"></div></div>

<h2 id="numery">Skąd się biorą „art. 22a” i „(uchylony)”</h2>
<p>Gdy do ustawy dodaje się nowy artykuł, nie zmienia się numerów pozostałych. Nowy artykuł między art. 22 a art. 23 dostaje numer
<b>22a</b>, następny <b>22b</b>. Gdy zabraknie liter, pojawiają się numery w rodzaju <b>22za</b>, a artykuł wstawiony między 22a i 22b
to <b>22aa</b>. Dzięki temu „art. 23” po każdej nowelizacji wskazuje ten sam przepis.</p>
{ztp("§ 89 ust. 1", "Jeżeli do tekstu ustawy dodaje się nowe artykuły, zachowuje się dotychczasową numerację, dodając do numeru nowego artykułu "
     "małą literę alfabetu łacińskiego, z wyłączeniem liter właściwych tylko językowi polskiemu, z zachowaniem ciągłości alfabetycznej, "
     "co wyraża się zwrotem: „po art. X dodaje się art. Xa w brzmieniu …”.")}
<p>Z tego samego powodu przepis uchylony nie znika z numeracji. W tekście jednolitym zostaje jego numer i słowo „(uchylony)”.</p>
{ztp("§ 106 pkt 1–2", "zachowuje się numerację pierwotnego tekstu ustawy i uwzględnia numerację dodaną przez ustawy zmieniające; nie wprowadza się "
     "ciągłości numeracji; w miejscu uchylonej jednostki redakcyjnej lub systematyzacyjnej wpisuje się oznaczenie uchylonej jednostki oraz "
     "określenie „(uchylony)” użyte w odpowiednim rodzaju […]")}
<p>W starszych ustawach, zwłaszcza w kodeksach, dodane artykuły mają indeks górny, np. art. 22¹ (§ 89 ust. 5).</p>

<h2 id="nowelizacja">Jak zmienia się ustawę</h2>
<p>Zmiana ustawy to <b>nowelizacja</b>. Ustawa zmieniająca nie zawiera całego nowego tekstu. Zawiera polecenia, co w starym tekście
zmienić: który przepis dostaje nowe brzmienie, który się dodaje, który się uchyla. Każda zmiana musi być nazwana wprost –
nie wolno zmienić prawa „po cichu”, przez nowy przepis sprzeczny ze starym.</p>
{ztp("§ 86", "Zmiana ustawy nie może polegać na tym, że dawny przepis zastępuje się nowym, nie wskazując jednocześnie dokonywania tej zmiany (nowelizacja dorozumiana).")}
<p>Typowa ustawa zmieniająca zaczyna się od zdania „W ustawie z dnia … (tytuł) wprowadza się następujące zmiany:”, a potem wylicza
zmiany w punktach, po kolei według artykułów zmienianej ustawy (§ 85 ust. 2, § 94). Do opisu zmian służy kilka stałych zwrotów:</p>
{phrase(u, "brzmienie", "Nowe brzmienie", "„art. 5 otrzymuje brzmienie: …”",
        "§ 85 ust. 4 i § 87 ust. 1–2",
        "Cały przepis zastępuje się nowym tekstem. To najczęstsza zmiana: tekst po zmianie jest podany w całości.",
        change("Art. 5. Podatek płaci się do 20 dnia miesiąca.", "art. 5 otrzymuje brzmienie: „Art. 5. Podatek płaci się do 25 dnia miesiąca.”",
               "Art. 5. Podatek płaci się do 25 dnia miesiąca."))}
{phrase(u, "fragment", "Zmiana kilku wyrazów", "„w art. 5 wyrazy „20 dnia” zastępuje się wyrazami „25 dnia””",
        "§ 87 ust. 3",
        "Gdy zmienia się tylko kilka słów, liczba albo znak, ustawa nie podaje całego przepisu. Wskazuje, co zastąpić, co dodać po jakich wyrazach albo jakie wyrazy skreślić.",
        change("Art. 5. Podatek płaci się do <em>20</em> dnia miesiąca.", "w art. 5 wyrazy „20 dnia” zastępuje się wyrazami „25 dnia”",
               "Art. 5. Podatek płaci się do <em>25</em> dnia miesiąca."))}
{phrase(u, "wiele miejsc", "To samo określenie w wielu przepisach", "„użyte w art. 3, art. 7 i art. 9, w różnej liczbie i różnym przypadku, wyrazy „urząd skarbowy” zastępuje się …”",
        "§ 88",
        "Gdy zmienia się nazwa (np. urzędu), jeden przepis zmieniający wymienia wszystkie miejsca. Zmiana obejmuje każdą formę odmiany: „urząd skarbowy”, „urzędu skarbowego”, „urzędem skarbowym”.",
        "")}
{phrase(u, "dodanie", "Dodanie przepisu", "„po art. 5 dodaje się art. 5a w brzmieniu: …”, „w art. 5 dodaje się ust. 3 w brzmieniu: …”",
        "§ 85 ust. 3 i § 89",
        "Nowy przepis dostaje numer z literą (art. 5a), a dodany na końcu wyliczenia – kolejny numer (ust. 3).",
        change("Art. 5. 1. … 2. …", "w art. 5 dodaje się ust. 3 w brzmieniu: „3. Termin przedłuża się w razie choroby.”",
               "Art. 5. 1. … 2. … <em>3. Termin przedłuża się w razie choroby.</em>"))}
{phrase(u, "uchylenie", "Uchylenie przepisu", "„uchyla się art. 6”, „w art. 5 uchyla się ust. 2”",
        "§ 85 ust. 3",
        "Przepis przestaje obowiązywać. Jego numer zostaje w tekście z dopiskiem „(uchylony)”. Słowo „uchyla się” dotyczy całych przepisów; pojedyncze wyrazy się „skreśla”.",
        change("Art. 6. Zwolnienie przysługuje rolnikom.", "uchyla się art. 6", "Art. 6. (uchylony)"))}
{lewo('każdy taki zwrot to operacja na drzewie przepisów. Na stronie zmiany (np. z <a href="/historia">historii zmian</a>) '
      'pod porównaniem tekstu są „Szczegóły techniczne”: który przepis ustawy zmieniającej dał którą operację i czy się udała.')}

<h2 id="nowelizacja-nowelizacji">Nowelizacja nowelizacji</h2>
<p>Zasadą jest, że nie zmienia się ustawy zmieniającej. Wyjątek: gdy ustawa zmieniająca jest już ogłoszona, ale jeszcze nie weszła
w życie, i trzeba ją poprawić. Wtedy nowa ustawa zmienia przepisy ustawy zmieniającej, a skutek widać dopiero w ustawie,
którą ta pierwsza zmienia.</p>
{ztp("§ 91 ust. 1–2", "1. Nie nowelizuje się przepisów zmieniających inną ustawę. 2. Odstąpienie od zasady wyrażonej w ust. 1 jest dopuszczalne "
     "tylko w szczególnie uzasadnionych przypadkach, jeżeli nowelizacja przepisów zmieniających ogłoszonej ustawy jest dokonywana w okresie ich vacatio legis.")}
{lewo('zmiany ustawy zmieniającej są nanoszone na jej tekst, zanim parser odczyta ją jako nowelizację. Strona zmiany pokazuje, '
      'które przepisy zostały w ten sposób poprawione.')}

<h2 id="wejscie-w-zycie">Wejście w życie</h2>
<p>Ustawa zaczyna obowiązywać w dniu, który wskazuje jej ostatni przepis. Czas między ogłoszeniem a wejściem w życie to
<b>vacatio legis</b> – najczęściej 14 dni. Ustawa powinna wejść w życie w całości jednego dnia, ale często poszczególne przepisy
mają różne terminy.</p>
{ztp("§ 45 ust. 1 pkt 1 i 6", "Przepisowi o wejściu w życie ustawy można nadać brzmienie: 1) „Ustawa wchodzi w życie po upływie 14 dni od dnia ogłoszenia”; […] "
     "6) „Ustawa wchodzi w życie … , z wyjątkiem art. … , który wchodzi w życie …”.")}
<p>Przepis może też działać wstecz („z mocą od dnia …”, § 51) albo obowiązywać tylko przez określony czas (§ 52).</p>
{lewo('commit ma datę wejścia w życie zmiany, a nie datę ogłoszenia. Jeśli przepisy jednej ustawy wchodzą w życie w różnych dniach, '
      'jedna nowelizacja daje kilka commitów: „część 1/3”, „część 2/3”, „część 3/3”. Zmiany ogłoszone, które jeszcze nie weszły '
      'w życie, są na stronie ustawy w ramce „Zaplanowane zmiany”.')}

<h2 id="tekst-jednolity">Tekst jednolity</h2>
<p>Po wielu nowelizacjach trudno złożyć obowiązujący tekst samemu. Dlatego co jakiś czas ogłasza się <b>tekst jednolity</b>:
całą ustawę ze wszystkimi zmianami w jednym dokumencie. Tekst jednolity ustawy ogłasza Marszałek Sejmu w formie obwieszczenia.
Tekst jednolity nie zmienia prawa – tylko zbiera zmiany, które już wprowadziły ustawy zmieniające.</p>
{ztp("§ 107 ust. 1", "Do tekstu jednolitego wprowadza się wyłącznie zmiany, które zostały wyraźnie sformułowane w ustawie zmieniającej. "
     "Do tekstu jednolitego można wprowadzić również zmiany o charakterze formalnym.")}
<p>Przy każdym zmienionym przepisie tekst jednolity ma odnośnik: „W brzmieniu ustalonym przez art. … ustawy z dnia …” albo
„Dodany przez art. …” (§ 106). Zmiany, które wejdą w życie później, są w nim pogrubione (§ 106a).</p>
{lewo('każdy tekst jednolity to punkt kontrolny. Lewo porównuje z nim tekst złożony z nowelizacji i pokazuje zgodność '
      '(strona <a href="/jakosc">Jakość</a>). Od punktu kontrolnego bazą historii jest tekst urzędowy.')}

<h2 id="sprostowanie">Sprostowanie błędu</h2>
<p>Gdy w ogłoszonej ustawie jest błąd (np. literówka albo pominięty przepis), właściwy organ ogłasza <b>obwieszczenie o sprostowaniu
błędu</b>: „w art. … zamiast wyrazu „…” powinien być wyraz „…””. Sprostowanie nie zmienia treści prawa, tylko poprawia
błąd w ogłoszonym tekście (§ 112).</p>
{lewo('sprostowania nie są jeszcze nanoszone na tekst; różnicę widać przy następnym tekście jednolitym.')}

<h2 id="slowniczek">Słowniczek</h2>
<dl class="gloss">
<dt>Dziennik Ustaw (Dz.U.)</dt><dd>Urzędowy dziennik, w którym ogłasza się ustawy. Pozycja Dz.U. (np. Dz.U. 2026 poz. 300) wskazuje akt jednoznacznie.</dd>
<dt>Jednostka redakcyjna</dt><dd>Artykuł, ustęp (paragraf), punkt, litera, tiret.</dd>
<dt>Jednostka systematyzacyjna</dt><dd>Rozdział, dział, tytuł, księga – grupują artykuły.</dd>
<dt>Nowelizacja</dt><dd>Zmiana ustawy, zwykle odrębną ustawą zmieniającą.</dd>
<dt>Brzmienie</dt><dd>Treść przepisu w określonej wersji: „otrzymuje brzmienie” – dostaje nową treść.</dd>
<dt>Uchylenie</dt><dd>Usunięcie całego przepisu; numer zostaje z dopiskiem „(uchylony)”.</dd>
<dt>Vacatio legis</dt><dd>Czas między ogłoszeniem ustawy a jej wejściem w życie.</dd>
<dt>Tekst jednolity</dt><dd>Cała ustawa ze wszystkimi zmianami, ogłoszona obwieszczeniem.</dd>
<dt>Przepisy przejściowe</dt><dd>Przepisy o tym, jak stosować nowe prawo do spraw rozpoczętych przed zmianą.</dd>
<dt>Przepisy epizodyczne</dt><dd>Przepisy, które obowiązują tylko przez określony czas.</dd>
<dt>Odesłanie</dt><dd>Wskazanie innego przepisu, np. „o której mowa w art. 21 ust. 1”. W Lewo odesłania do przepisów tej samej ustawy są linkami.</dd>
</dl>
<p>Pełny tekst: <a href="{ZTP_TJ}">„Zasady techniki prawodawczej” w ISAP</a> · <a href="{ZTP_ELI}">PDF z Dziennika Ustaw</a> ·
<a href="{GITHUB}/blob/main/docs/zasady-techniki-prawodawczej.md">wyciąg w repozytorium</a>.</p>
</div></div>"""
    return site.page("Jak się pisze i zmienia ustawy – zasady techniki prawodawczej – Lewo", body, cur="o-projekcie",
                     desc="Zasady techniki prawodawczej zwykłym językiem: budowa ustawy, oznaczenia przepisów, nowelizacja, "
                          "wejście w życie i tekst jednolity.", scripts=("ztp.js",))
