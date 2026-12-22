# Lewo – git dla polskiego prawa

Lewo traktuje prawo jak kod źródłowy:

| Prawo | Git |
| --- | --- |
| obowiązujący tekst ustawy | plik w gałęzi `prawo` (LaTeX, jedna jednostka redakcyjna na linię) |
| nowelizacja w dniu wejścia w życie | commit (data commita = data wejścia w życie) |
| ustawa z kilkoma terminami wejścia w życie | kilka commitów („część 1/3”, „część 2/3”…) |
| tekst jednolity (obwieszczenie Marszałka) | commit kontrolny „rebase” na tekst urzędowy; jego diff = błąd rekonstrukcji |
| projekt ustawy w Sejmie | pull request (`druk/<kadencja>/<nr>` dla projektów nieogłoszonych) |
| komisja, czytania, Senat | recenzje (review), głosowania jako wymagane checki |
| weto Prezydenta | „changes requested” blokujące scalenie |
| ogłoszenie w Dzienniku Ustaw | merge |

Strona: <https://lewo.yasiu.pl>. Kod i wygenerowana historia prawa są publiczne:

* kod, konfiguracja i interfejs: gałąź [`main`](https://github.com/yasiupl/lewo/tree/main),
* tekst ustaw z historią każdej zmiany: gałąź [`prawo`](https://github.com/yasiupl/lewo/tree/prawo)
  (jeden plik `.tex` na ustawę; `git log -p` pokazuje kolejne nowelizacje),
* projekty ustaw: gałęzie `druk/<kadencja>/<nr>`,
* wygenerowana strona: gałąź [`www`](https://github.com/yasiupl/lewo/tree/www).

## Jak korzystać ze strony

1. Wybierz ustawę na stronie głównej albo w zakładce „Ustawy”. Zobaczysz obowiązujący tekst.
2. Kliknij przepis. Panel z boku pokazuje każdą zmianę tego przepisu, z datą i aktem, który ją wprowadził.
3. Otwórz „Wszystkie wersje i gałęzie”. Oś czasu pokazuje nowelizacje, teksty jednolite i projekty ustaw.
4. Otwórz zmianę albo projekt. Zobaczysz porównanie tekstu przed zmianą i po niej, przebieg prac w Sejmie,
   głosowania i decyzję Prezydenta.
5. Wybierz „Stan na dzień”, aby zobaczyć tekst ustawy obowiązujący w wybranym dniu.

Link do przepisu: najedź na przepis i kliknij znak `#` z lewej strony. Adres ma postać
`/akt/<ELI>#art-21-ust-1-pkt-148` i nie zmienia się między buildami, dopóki przepis ma to samo oznaczenie.
Shift+kliknięcie zaznacza zakres (`#art-21-ust-1..art-21-ust-3`). Ten sam fragment adresu działa na stronie
„Stan na dzień” (`/akt/<ELI>/stan?d=2020-01-01#art-21-ust-1`).

Jak czytać oznaczenia przepisów i przepisy zmieniające: strona `/ztp` („Zasady techniki prawodawczej” zwykłym językiem).

Kanały RSS (Atom): wszystkie zmiany i projekty – `/feed.xml`, projekty ustaw – `/pr/feed.xml`,
jedna ustawa – `/akt/<ELI>/feed.xml`.

Historia zaczyna się 25.11.1991 r., w dniu pierwszego posiedzenia Sejmu I kadencji: bazą jest tekst jednolity
obowiązujący tego dnia, a dla ustawy późniejszej jej tekst ogłoszony. Tagi `kadencja/N` wskazują stan prawa
w dniu pierwszego posiedzenia każdej kadencji. Przebieg procesów w Sejmie jest dostępny od III kadencji (1997 r.).

## Repozytorium

Jedno repozytorium, trzy rodzaje gałęzi:

* `main` – kod (`lewo/`), konfiguracja (`config/`), interfejs (`www/`), testy, workflow,
* `prawo` – **generowana** historia tekstów (gałąź-sierota, przebudowywana od zera); obok niej
  `druk/*` (projekty), tagi `tj/*` (punkty kontrolne), `kadencja/N`, `weto/*` i notatki `refs/notes/lewo`,
* `www` – wygenerowana strona (Cloudflare Pages wdraża tę gałąź).

`prawo` nie jest edytowana ręcznie. Lepszy parser = nowy build; commity, których zmiana parsera
nie dotyczy, zachowują SHA (deterministyczne daty, autor i opisy), więc
`git range-diff stara...nowa` pokazuje dokładnie, które nowelizacje wyszły inaczej.
Metadane builda (wersja parsera, wynik każdej operacji) są w `git notes --ref=lewo`, żeby
nie zmieniały SHA.

Lokalnie: `git worktree add ../prawo prawo` daje gałąź `prawo` jako katalog obok kodu.

## Jak to działa

```
api.sejm.gov.pl (ELI) ──► textify (HTML z ELI / PDF Dz.U.) ──► wspólny format linii
                                                                 │
          tekst jednolity ──► tree (drzewo jednostek) ◄──────────┤
          nowelizacja     ──► parser (formuły ZTP) ──► operacje ──► apply ──► LaTeX ──► commit
                              entry (przepis o wejściu w życie) ──► data każdej operacji
```

* `lewo/eli.py` – klient API z cache na dysku (`data/cache`),
* `lewo/textify.py` – HTML (cytaty `cite-box`, tirety `ul.enum`, części wspólne, indeks górny `[1]`,
  brzmienia odroczone z odnośników) i PDF (filtr przypisów po rozmiarze czcionki, części wspólne po wcięciu),
* `lewo/tree.py` – drzewo jednostek (art., §, ust., pkt, lit., tiret), rozdzielanie jednostek sklejonych w źródle,
* `lewo/parser.py` – reguły z „Zasad techniki prawodawczej” (Dz. U. z 2026 r. poz. 300), jedna na każdy zwrot
  z Działu II: nadanie brzmienia, zmiana fragmentu (§ 87 ust. 3), to samo określenie w wielu miejscach (§ 88),
  dodanie i uchylenie jednostek, zdania; zakresy: zdanie, wprowadzenie do wyliczenia, część wspólna, tytuł
  rozdziału. Opis: [docs/reguly.md](docs/reguly.md), zastosowania: `python -m lewo reguly` i strona `/jakosc/reguly`,
* `lewo/nested.py` – nowelizacja nowelizacji (§ 91 ZTP): zmiany ustawy zmieniającej nanoszone na jej tekst
  przed parsowaniem (termin wejścia w życie, uchylone i zmienione punkty, zmieniony tekst wprowadzany do ustawy),
* `lewo/refs.py` – akty zmieniane razem ze śledzonymi (`python -m lewo odwolania`): kandydaci do `config/akty.yaml`,
* `lewo/apply.py` – nakładanie operacji z raportem `ok / fuzzy / conflict / skip` (zmiana już w tekście),
* `lewo/entry.py` – częściowe daty wejścia w życie („z wyjątkiem art. 1 pkt 39 lit. b, który wchodzi…”),
* `lewo/latex.py` – zapis źródłowy (makra `\art`, `\ust`, `\pkt`, `\lit`, `\tir`, `\cw`, `\tabela`; klasa `lewo.cls`),
* `lewo/build.py` – oś zdarzeń, deterministyczne commity, punkty kontrolne, metryka zgodności,
* `lewo/pr.py` – procesy z API Sejmu jako PR-y; gałęzie `druk/*` z każdą wersją tekstu projektu,
* `lewo/site.py`, `lewo/render.py`, `lewo/graph.py` – strona prerenderowana w buildzie: jeden plik HTML na ustawę, zmianę
  i proces (`/akt/<ELI>`, `/akt/<ELI>/historia`, `/zmiana/<sha>`, `/pr/<kadencja>-<druk>`), graf gałęzi każdej ustawy
  jak `git log --graph`. Tylko widok „stan na dzień” składa tekst w przeglądarce z `data/akty/*.json`.
  Style i skrypty: `www/assets/`.
* `lewo/sejm.py`, `lewo/legis.py`, `lewo/site_sejm.py`, `lewo/render_sejm.py` – dane Sejmu: wnioskodawca projektu
  (z początku tytułu druku), komisje i ich skład, wyniki imienne głosowań, stan każdego projektu ustawy od III kadencji
  (strony `/proces`, `/zamrazarka`, `/glosowania`, `/marszalkowie`, `/prezydenci`, `/glosowanie/<kadencja>/<posiedzenie>/<nr>`,
  `/komisja/<kadencja>/<kod>`). Osoby na urzędach i ich daty: `config/urzednicy.yaml`. Dane zamkniętych kadencji
  są w `data/sejm/kadencja-N.json.gz` (zwięzła kopia przebiegów; dane się nie zmieniają). `LEWO_SEJM_BUDGET` ogranicza
  liczbę nowych zapytań do API Sejmu w jednym buildzie; kolejne buildy uzupełniają resztę.

## Dane

Strona publikuje dane w formacie JSON. Te same pliki czyta interfejs:

| Plik | Zawartość |
| --- | --- |
| `/data/index.json` | ustawy (`acts`), wszystkie commity z wynikiem nakładania (`commits`), projekty (`prs`) |
| `/data/akty/<ELI>.json` | pełna historia ustawy: tekst bazowy (`base`), wersje z deltami (`versions[].delta`: `del`, `ins`, `set`), historia każdego przepisu (`history`) |
| `/data/pr/<kadencja>-<druk>.json` | przebieg prac nad projektem: etapy, głosowania, komisje, wnioskodawca, commity scalenia |

Klucz przepisu ma postać `art-21/ust-1/pkt-148`. Kotwica w adresie strony to ten sam klucz z `-` zamiast `/`.
Tekst w wersji `i` to `base` z kolejno nałożonymi deltami `1..i` (w każdej: `del`, potem `ins`, potem `set`).
Dane są statyczne i zmieniają się tylko po buildzie. Opis dla agentów i narzędzi AI: `/llms.txt`.
Pliki są tylko do odczytu i można je pobierać z innej domeny (CORS).

Przykład: tekst ustawy o PIT (`DU-1991-350`) w brzmieniu z wybranego dnia.

```python
import json, urllib.request

def tekst_na_dzien(eli: str, dzien: str, adres="https://lewo.yasiu.pl") -> dict:
    # własny User-Agent: domyślny „Python-urllib” odbija się od ochrony przed botami
    req = urllib.request.Request(f"{adres}/data/akty/{eli}.json", headers={"User-Agent": "moj-projekt/1.0"})
    d = json.load(urllib.request.urlopen(req))
    klucze, przepisy = [k for k, _ in d["base"]], dict(d["base"])
    for v in d["versions"][1:]:
        if v["date"] > dzien:
            break
        z = v["delta"] or {"del": [], "ins": [], "set": {}}
        usuniete = set(z["del"])
        klucze = [k for k in klucze if k not in usuniete]
        for k in usuniete:
            przepisy.pop(k, None)
        for po, nowe in z["ins"]:
            klucze = [k for k in klucze if k not in set(nowe)]
            i = 0 if po is None else (klucze.index(po) + 1 if po in klucze else len(klucze))
            klucze[i:i] = nowe
        przepisy.update(z["set"])
    return {k: przepisy[k] for k in klucze}

pit = tekst_na_dzien("DU-1991-350", "2020-01-01")
print(pit["art-27/ust-1"]["x"])
```

Lista zmian ustawy: `versions` w tym samym pliku (data wejścia w życie, akt zmieniający, `sha` strony zmiany).
Porównanie dwóch wersji: delty między nimi albo strona `/zmiana/<sha>`. Stan projektu: `/data/pr/<kadencja>-<druk>.json`
(`state`, `stages`, `votings`).

### Serwer MCP (dla modeli i edytorów)

```
python -m lewo mcp                 # transport stdio, dane z https://lewo.yasiu.pl
claude mcp add lewo -- python -m lewo mcp
```

Narzędzia: `ustawy`, `tekst` (brzmienie na dzień, całość albo jeden przepis), `zmiany`,
`roznice` (co zmieniło się między dwoma dniami), `projekt` (etapy i głosowania w Sejmie),
`szukaj`. Tylko do odczytu, bez klucza; każda odpowiedź ma link do strony.
Opis i przykład wywołania: [docs/mcp.md](docs/mcp.md).

### Dane ELI bez własnego scrapowania (lokalny serwer MCP)

`python -m lewo.eli_mcp` – narzędzia `lewo_rok` (akty wydawnictwa za rok), `lewo_akt` (metadane po ELI),
`lewo_tekst` (tekst jednolity jako zwykły tekst) i `lewo_stan`. Działa u użytkownika, na jego komputerze;
nic nie przechodzi przez serwer projektu. Zapytania do API Sejmu idą wspólnym tempem (`LEWO_MIN_GAP`,
domyślnie 0,5 s między zapytaniami), a wpisy trafiają do cache (`LEWO_CACHE`, domyślnie `~/.cache/lewo`).
Lista roku to jedno zapytanie; akt pobierany ponownie tylko wtedy, gdy jego `changeDate` się zmienił.
Akty starsze niż dwa lata: wpis w cache ważny co najmniej 30 dni (`LEWO_HIST_DAYS`); teksty raz na zawsze.

### Zrzut całej historii do pobrania

Gałąź `prawo` jest przebudowywana od zera przy każdej poprawce parsera, więc SHA części commitów
może się zmienić. Dlatego każdy pełny build publikuje **zrzut z datą** jako wydanie `zrzut/<data>`:

* `lewo-prawo-<data>.bundle` – `git clone <plik>` odtwarza całą historię razem z projektami
  `druk/*`, tagami i notatkami, bez dostępu do GitHuba,
* `lewo-prawo-<data>.tar.gz` – same pliki `.tex` w stanie bieżącym,
* `lewo-prawo-<data>.json` – wersja parsera, commit gałęzi `prawo`, ustawy ze zgodnością z t.j., sumy kontrolne.

Najnowszy zrzut: <https://github.com/yasiupl/lewo/releases/latest>; wszystkie:
<https://github.com/yasiupl/lewo/releases>. Stare zostają dostępne, więc jest co zacytować
w pracy i czym przypiąć zależność. Lokalnie: `python -m lewo zrzut --repo build/prawo`.

## Uruchomienie

```
pip install -r requirements.txt
python -m pytest -q tests
python -m lewo all --config config/akty.yaml     # build/prawo + build/www
python -m http.server -d build/www               # podgląd strony
python -m lewo build --acts DU/1997/555          # jedna ustawa: pomiar zgodności przed dopisaniem do konfiguracji
```

Zakres (akty, data startu, horyzont, projekty) jest w `config/akty.yaml`.
Zdarzenia, których API jeszcze nie pokazuje (np. weto ogłoszone tego samego dnia), dopisuje się
w `config/zdarzenia.yaml` – zawsze ze źródłem.

## Wdrożenie

`.github/workflows/build.yml` codziennie oraz po zmianie parsera, danych lub konfiguracji aktów
pobiera dane, uruchamia testy, buduje historię i stronę, wypycha `prawo`, `druk/*`, tagi, notatki i `www`,
a w podsumowaniu joba zapisuje zgodność z tekstami jednolitymi i `range-diff` względem poprzedniego builda.
Zmiana samej strony (katalog `www/`, generator HTML, style, dokumentacja) przebudowuje i wypycha tylko `www`,
bez ponownego odtwarzania historii prawa (`python -m lewo site --reuse-www` korzysta z istniejącej gałęzi `www` i `prawo`, bez odpytywania API). Kolejne wypchnięcia tego samego rodzaju zderzają się w grupie
`concurrency` i anulują poprzednie niedokończone uruchomienie (`cancel-in-progress`).

**Build przyrostowy.** Dopisanie ustaw do `config/akty.yaml` (i nic więcej) nie przelicza historii od nowa:
`python -m lewo build --reuse-prawo <repo z gałęzią prawo>` bierze teksty i metryki aktów już zbudowanych
z gotowych commitów – jeden do jednego, bez pobierania i bez parsera – i liczy tylko nowe ustawy.
Odtworzenie całych 41 ustaw (2357 commitów) zajmuje tak ~3 minuty zamiast ~1 godz. 40 min, a wynik jest
identyczny co do SHA. `--dodaj <ELI>` przelicza wskazany akt, choć jest już w tamtej historii.
Nocna pełna przebudowa liczy wszystko od zera i scala z powrotem commity, które build przyrostowy
rozdzielił (nowelizacja zmieniająca akt stary i nowy daje w nim dwa commity tego samego dnia).

Build kończy log rozbiciem czasu na fazy (pobieranie, zdarzenia aktów, parsowanie nowelizacji,
stosowanie zmian, punkty kontrolne, commity git, odtworzone teksty; „reszta” to czas poza licznikami).
To samo rozbicie trafia do raportu jako `phases`, więc widać, co wydłużyło daną przebudowę.

Nowe dane w codziennym buildzie:

* Teksty aktów i druków się nie zmieniają, więc cache API (`data/cache`) jest trwały. Metadane aktów
  (lista aktów zmieniających, teksty jednolite) i przebiegi procesów zmieniają się; build w CI
  pobiera je ponownie, gdy są starsze niż `LEWO_TTL_HOURS` godzin.
* Wydobycie tekstu z PDF-a (akty z 2025–26 i starsze bez wersji HTML) to najdroższy krok builda –
  jeden numer Dziennika Ustaw zajmuje `pdfplumberowi` kilka sekund. Wynik zależy wyłącznie od bajtów
  pliku, więc leży w cache (`data/cache/pdftext`; klucz = SHA-1 pliku, próg czcionki i `PDF_TEXT_VERSION`).
  Zmieniasz reguły ekstrakcji w `lewo/textify.py` – podbij `PDF_TEXT_VERSION`, żeby stary wynik nie przeżył poprawki.
* Projekty ustaw: oprócz listy `projekty` w `config/akty.yaml` build wyszukuje w API Sejmu projekty
  bieżącej kadencji, które zmieniają śledzone akty i nie są jeszcze ogłoszone (`projekty_auto`,
  `projekty_aktywne_dni`).

Hosting: Cloudflare Pages, projekt z tego repozytorium, gałąź produkcyjna `www`, bez komendy builda,
katalog wyjściowy `.`, bez wdrożeń podglądowych. Cloudflare nie czyta `vercel.json`, więc generator zapisuje
te same nagłówki i przekierowania w `_headers` i `_redirects`. Darmowy plan ma limit 20 000 plików
na stronę i 25 MiB na plik. Reguły można sprawdzić lokalnie: `npx wrangler pages dev build/www`.

Build działa na własnym serwerze jako self-hosted runner GitHub Actions z etykietą `blade`
(`runs-on: [self-hosted, blade]`). Wymagania serwera: Linux x64, git, ok. 4 GB RAM, kilka GB miejsca na dysku
i dostęp HTTPS do api.sejm.gov.pl i github.com. Python 3.12 instaluje `uv` w kroku workflow. Cache odpowiedzi API
jest w katalogu `../lewo-cache` obok katalogu roboczego (`LEWO_CACHE`) i zostaje między uruchomieniami.
Repozytorium jest publiczne, więc w ustawieniach Actions włącz zatwierdzanie workflow z forków
(„Require approval for all external contributors”): workflow z cudzego PR nie może uruchomić się na serwerze bez zgody.

## Stan i ograniczenia

* Tekst nieurzędowy. Wiążący jest tekst ogłoszony w Dzienniku Ustaw.
* Metryka jakości: zgodność z kolejnymi tekstami jednolitymi (strona „Jakość” i podsumowanie CI).
* Dziennik Ustaw do 2011 r. był składany w dwóch łamach, a PDF ma kodowanie znaków Mac CE. Tekst jednolity
  dostępny tylko w takim PDF nie jest ani bazą, ani punktem kontrolnym. Zgodność z tekstami jednolitymi sprzed 2012 r.
  jest niższa niż z nowszymi.
* PDF: indeks górny (art. 300³⁰ k.s.h.) i odnośnik do przypisu mają tę samą małą czcionkę, więc
  ekstrakcja usuwa oba. Dlatego kodeksy (art. 22¹ k.p.) nie są jeszcze w zakresie, a metryka zgodności
  pomija znaczniki indeksu górnego. Do zrobienia: rozróżnienie po położeniu znaku i nawiasie „)”.
* Załączniki (wykazy, tabele) są osobnymi jednostkami (`\zalacznik`), ale ich tabele w HTML i PDF mają
  inny układ, więc metryka zgodności je pomija; zmiany załączników („załącznik nr 3 otrzymuje brzmienie
  określone w załączniku do niniejszej ustawy”) nie są jeszcze nakładane.
* Data wejścia w życie „określona w komunikacie” nie jest znana z tekstu – używana jest data z ELI.
* Nowelizacja nowelizacji jest nakładana na tekst ustawy zmieniającej. Zmiana, której adresu w tekście
  ustawy zmieniającej nie da się znaleźć, jest pomijana i wymieniona na stronie zmiany.
* Rozdziały nie są jednostkami drzewa: nagłówek trafia do pierwszego artykułu rozdziału. Dodanie
  rozdziału, zmiana jego tytułu i uchylenie rozdziału są obsługiwane.
* Nie są jeszcze uwzględniane wyroki TK, sprostowania i wzory w tabelach.
* Formuły nierozpoznane przez reguły trafiają do raportu (`unparsed`), nie do tekstu; interfejs
  `lewo/llm_fallback.py` (schemat JSON + bramki walidacji) jest przygotowany, ale nie podłączony.
* Dane Sejmu: API podaje przebiegi procesów i głosowania od III kadencji (1997 r.), druki od VI kadencji (2007 r.).
  W danych IX kadencji (2019–2023) API nie ma etapów „weto” i „wniosek Prezydenta do TK”; strona `/prezydenci`
  liczy wtedy ustawy przekazane Prezydentowi bez podpisu i bez ogłoszenia. API nie podaje imiennych wyników głosowań w komisjach.

## Pokrewne projekty

* [sejmdiff.pl](https://sejmdiff.pl/) – śledzenie zmian w ustawach i rozporządzeniach: oś czasu i porównania wersji.
* M. Nerć, *[GIT as a tool to ultimate democracy](https://medium.com/@derodu/git-as-a-tool-to-ultimate-democracy-26c0af319dce)*
  (2019) – propozycja, aby prace nad prawem prowadzić w Gicie.
* [ProjektyUstaw/Ustawy-o-PIT](https://github.com/ProjektyUstaw/Ustawy-o-PIT) – projekty zmian ustawy o PIT
  opublikowane jako repozytorium na GitHubie.
* [jakglosuja.pl](https://jakglosuja.pl/) – głosowania Sejmu X kadencji: jak głosują poszczególni
  posłowie i kluby.
* [sejmpoludzku.pl](https://sejmpoludzku.pl/) – podsumowania ustaw i głosowań bez prawniczego żargonu,
  z własnym głosowaniem i komentarzami czytelników.
* [Atlas Polityczny](https://atlaspolityczny.pl/glosowania) – harmonogram posiedzeń Sejmu i archiwum
  wyników głosowań.
* [Legislo](https://legislo.pl/) – monitoring projektów ustaw, głosowań i interpelacji z powiadomieniami
  o zmianach dotyczących wybranej branży.

Te serwisy pokazują przebieg prac i głosowania. Lewo dodaje do tego sam tekst prawa jako repozytorium
Gita: gałąź `prawo` z commitem dla każdej zmiany w dniu jej wejścia w życie, procesy w Sejmie jako pull
requesty i zgodność rekonstrukcji mierzoną tekstami jednolitymi.

## Licencja

* Kod (wszystko poza danymi): [Apache License 2.0](LICENSE).
* Dane – teksty aktów w gałęzi `prawo`, gałęzie `druk/*`, tagi, katalog `data/` i dane strony: [CC0 1.0](LICENSE-DATA).
  Teksty aktów normatywnych i urzędowe materiały nie są przedmiotem prawa autorskiego (art. 4 ustawy o prawie autorskim
  i prawach pokrewnych); CC0 obejmuje wkład Lewo (struktura, odtworzone wersje, metadane).

Wkład w projekt (pull requesty) przyjmujemy na tych samych licencjach. Jak zacząć: [CONTRIBUTING.md](CONTRIBUTING.md).
