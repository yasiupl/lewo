# Reguły parsera przepisów zmieniających

Ten dokument opisuje, jak Lewo czyta ustawy zmieniające. Źródłem reguł są „Zasady techniki prawodawczej”
(ZTP): rozporządzenie Prezesa Rady Ministrów z dnia 20 czerwca 2002 r., ELI `DU/2002/908`, wraz ze
zmianami. Wyciąg z potrzebnych przepisów jest w pliku [zasady-techniki-prawodawczej.md](zasady-techniki-prawodawczej.md).

## Zasada

ZTP podaje gotowe zwroty dla każdej zmiany ustawy (Dział II, § 82–97). Parser nie zgaduje znaczenia tekstu.
Każdy przepis zmieniający dzieli na trzy części:

1. **adres** – jednostka, której dotyczy zmiana: `w art. 5 w ust. 2 w pkt 3` (§ 59 ZTP, kolejność jednostek);
2. **zakres** (opcjonalnie) – część jednostki: `zdanie drugie`, `wprowadzenie do wyliczenia`, `część wspólna`,
   `tytuł rozdziału 4`;
3. **zwrot** – jedna z reguł z tabeli poniżej.

Reguła daje operację (`Operation`): nadanie brzmienia, zmiana tekstu, dodanie jednostki, uchylenie.
Silnik zmian (`apply.py`) wykonuje operacje na drzewie jednostek aktu. Każda operacja zapisuje nazwę
reguły, która ją utworzyła (pole `rule`), dlatego dla każdej reguły można policzyć zastosowania.

## Reguły

| Reguła | Podstawa w ZTP | Zwrot | Działanie |
|---|---|---|---|
| `kontekst` | § 85 ust. 2 i 5 | `W ustawie … wprowadza się następujące zmiany:`, `w art. …:` | Ustala adres dla kolejnych punktów, liter i tiret. |
| `nadanie_brzmienia` | § 85 ust. 4, § 87 ust. 1–2, § 94 ust. 3 | `art. … otrzymuje brzmienie: „…”` | Zastępuje jednostkę, kilka kolejnych jednostek albo wskazany zakres. |
| `zmiana_fragmentu` | § 87 ust. 3 pkt 1–3 | `wyrazy „…” zastępuje się wyrazami „…”`, `po wyrazach „…” dodaje się wyrazy „…”`, `skreśla się wyrazy „…”` | Zastępuje, wstawia albo usuwa wyrazy, liczby lub znaki w jednostce. |
| `zmiana_wielu_miejsc` | § 88 ust. 1 | `użyte w art. …, w różnej liczbie i różnym przypadku, wyrazy „…” zastępuje się …`, `skreśla się użyte w art. … wyrazy „…”` | To samo w każdym wymienionym przepisie; bez listy przepisów – w całej ustawie. |
| `zmiana_zdania` | § 87 ust. 2 | `dodaje się zdanie drugie w brzmieniu: „…”`, `skreśla się zdanie pierwsze i drugie` | Dopisuje zdanie albo usuwa wskazane zdania. |
| `dodanie_jednostki` | § 56 ust. 1, § 85 ust. 3, § 89, § 89a, § 94 ust. 3 | `po art. X dodaje się art. Xa w brzmieniu:`, `w ust. … dodaje się pkt …`, `dodaje się część wspólną w brzmieniu:` | Wstawia jednostki po wskazanej jednostce albo na końcu jednostki nadrzędnej. |
| `dodanie_rozdzialu` | § 89 ust. 1, § 89a | `po rozdziale … dodaje się rozdział …a w brzmieniu:` | Wstawia jednostkę systematyzacyjną z artykułami. |
| `uchylenie` | § 85 ust. 3, § 94 ust. 3 | `uchyla się art. …`, `art. … uchyla się`, `w dziale II uchyla się rozdział 3a` | Oznacza jednostkę jako uchyloną. Numeracja zostaje (§ 89). Uchylenie rozdziału, oddziału albo działu uchyla jego artykuły. |
| `przenumerowanie` | brak (praktyka) | `dotychczasową treść oznacza się jako ust. 1` | Zmienia jednostkę bez podziału w jednostkę podzieloną. |
| `brzmienie_odroczone` | § 106a | odnośnik „wejdzie w życie z dniem …” w tekście jednolitym | Brzmienie przyszłe z tekstu jednolitego, gdy zmiana wchodzi w życie później. |

### Reguła `zmiana_fragmentu`

ZTP § 87 ust. 3 ma trzy zwroty: zastąpienie, dodanie i skreślenie. W każdym z nich obiektem mogą być
wyrazy, liczba albo „nazwa znaku interpunkcyjnego lub innego znaku”. Dlatego jedna reguła obsługuje
wszystkie połączenia:

| Postać | Przykład | Operacja |
|---|---|---|
| wyrazy → wyrazy | `wyrazy „A” zastępuje się wyrazami „B”` | zastąpienie tekstu |
| znak → znak | `kropkę zastępuje się średnikiem` | zmiana znaku na końcu jednostki |
| znaki → znaki | `średniki zastępuje się przecinkami` | zmiana znaku na końcu każdej podjednostki |
| po / przed + wyrazy | `po wyrazach „A” dodaje się wyrazy „B”` | wstawienie po (przed) kotwicą |
| po + znak | `po wyrazach „A” dodaje się przecinek` | wstawienie znaku po kotwicy |
| na końcu + wyrazy | `na końcu dodaje się wyrazy „, z zastrzeżeniem ust. 2”` | dopisanie na końcu jednostki |
| na końcu + znak i wyrazy | `na końcu dodaje się przecinek i wyraz „lub”` | dopisanie na końcu jednostki |
| skreślenie wyrazów | `skreśla się wyrazy „A”`, `wyrazy „A” skreśla się` | usunięcie tekstu |
| skreślenie znaku | `skreśla się kropkę` | usunięcie znaku na końcu jednostki |
| po + skreślenie | `po wyrazach „A” skreśla się wyrazy „B”` | usunięcie tekstu po kotwicy |

Nazwa znaku bez wyrazów dotyczy końca jednostki. Dopisanie „na końcu” stawia nowy tekst przed kropką,
średnikiem albo dwukropkiem, chyba że nowy tekst sam kończy się znakiem.

### Zakresy

Zakres to część jednostki wskazana po adresie. Każda reguła, która zmienia tekst, przyjmuje zakres:

| Zakres | Przykład |
|---|---|
| zdanie | `w art. 5 w ust. 1 w zdaniu drugim wyrazy „…” zastępuje się …` |
| wprowadzenie do wyliczenia | `w art. 5 wprowadzenie do wyliczenia otrzymuje brzmienie:` |
| część wspólna | `w art. 5 część wspólna otrzymuje brzmienie:` |
| tytuł jednostki systematyzacyjnej | `tytuł rozdziału 4 otrzymuje brzmienie:`, `w tytule rozdziału 4 wyrazy „…” zastępuje się …` |

### Przepisy bez wpływu na tekst

Zmiany odnośników (przypisów) do tytułu ustawy (`odnośnik nr 1 do tytułu ustawy otrzymuje brzmienie`,
`do tytułu ustawy dodaje się odnośnik nr 1`) parser rozpoznaje i pomija. Lewo nie przechowuje przypisów.

### Kilka zmian w jednej pozycji

ZTP § 94 ust. 2 i 3 pozwala połączyć zmiany kolejnych jednostek w jednej pozycji. Parser dzieli pozycję na
klauzule:

- przed spójnikiem „i” albo „oraz”, po którym jest nowe orzeczenie: `kropkę zastępuje się średnikiem i dodaje się pkt 6`;
- przed przecinkiem, po którym jest nowy adres i nowe orzeczenie: `…, w pkt 2 skreśla się kropkę`.

Klauzula po przecinku ma adres względny: `w pkt 2` oznacza punkt 2 w jednostce z poprzedniej klauzuli.

## Nowelizacja nowelizacji (§ 91 ZTP)

Ustawa B może zmienić ustawę zmieniającą A przed jej wejściem w życie (§ 91 ust. 2). B zmienia wtedy:

- termin wejścia w życie A (artykuł o wejściu w życie);
- punkty A (`uchyla się pkt 35`, `pkt 4 otrzymuje brzmienie`);
- tekst, który punkt A wprowadza do ustawy zmienianej:
  `w art. 1 w pkt 34, w art. 145l ust. 1 otrzymuje brzmienie: „…”`.

Lewo nie ma osobnych reguł dla tych przypadków. Moduł `nested.py`:

1. bierze listę „Akty zmieniające” ustawy A z API ELI;
2. parsuje każdą ustawę B tymi samymi regułami, w trybie adresu zagnieżdżonego;
3. stosuje zmiany B do tekstu A w kolejności ogłoszenia;
4. przekazuje zmieniony tekst A do parsera, jak każdą inną ustawę zmieniającą.

Adres zagnieżdżony ma dwie części. Granica jest w jednym z tych miejsc:

- przed art. albo § po punkcie, literze albo tiret ustawy A (`w pkt 34 w art. 145l`);
- przed jednostką nie głębszą niż ostatni punkt ustawy A (`w lit. e: – ust. 5a otrzymuje brzmienie`);
- po przecinku po adresie w ustawie A (`w pkt 5, w art. 106l ust. 1`).

Część przed granicą wskazuje jednostkę ustawy A. Część po granicy wskazuje jednostkę w tekście, który ta
jednostka wprowadza („…”). Silnik zmian wykonuje operację na tym tekście tak samo jak na ustawie.

## Wejście w życie (§ 43–51 ZTP)

Moduł `entry.py` czyta artykuł o wejściu w życie (`Ustawa wchodzi w życie …, z wyjątkiem: 1) art. 1 pkt 3, który
wchodzi w życie z dniem …`). Każda operacja dostaje datę wejścia w życie swojego przepisu. Ustawa
z kilkoma terminami daje kilka commitów („część 1/3”, „część 2/3”…).

Wyjątek może być zawężony: `art. 1 pkt 13 w zakresie art. 106h ust. 2 i 4`. Wtedy obejmuje tylko te
operacje przepisu, które dotyczą wskazanych jednostek ustawy zmienianej. Odesłania po „w zakresie” do
artykułów, których nie ma w ustawie zmieniającej, należą do zawężenia (`w zakresie art. 20zu § 4, art. 20zw § 2`).

## Tekst jednolity (Dział III ZTP)

Tekst jednolity to punkt kontrolny. Lewo porównuje z nim tekst odtworzony, jednostka po jednostce, i potem
przyjmuje tekst urzędowy jako nową bazę.

Tekst jednolity zawiera też zmiany, które wejdą w życie po dniu obwieszczenia (§ 106a). W dniu obwieszczenia
obowiązuje jeszcze brzmienie dotychczasowe, dlatego przed porównaniem i przed przyjęciem nowej bazy Lewo:

| Przypadek | Rozpoznanie | Działanie |
|---|---|---|
| jednostka w dwóch brzmieniach (obecnym i przyszłym) | dwie jednostki o tym samym oznaczeniu; w HTML odnośnik „wejdzie w życie z dniem …” | zostaje brzmienie obecne; przyszłe – zmiana odroczona |
| jednostka dodana z późniejszą datą | odnośnik „Dodany przez …” z datą po dniu obwieszczenia (także przez „o której mowa w odnośniku N”) | jednostka nie wchodzi do bazy; dodaje ją ustawa zmieniająca |
| jednostka tylko w brzmieniu przyszłym | odnośnik z datą po dniu obwieszczenia, bez brzmienia obecnego | jednostka z rekonstrukcji |
| zmiana bez odnośnika (PDF) | w kolejce jest ustawa ogłoszona przed obwieszczeniem, która zmienia tę jednostkę później | jednostka z rekonstrukcji albo bez jednostki dodanej |

Zmiany odroczone z tekstu jednolitego (reguła `brzmienie_odroczone`) mają datę z odnośnika. Ta data bywa
nieaktualna, gdy późniejsza ustawa przesunęła termin. Dlatego gdy w kolejce jest ustawa zmieniająca tę samą
jednostkę, zmiana odroczona dostaje datę tej ustawy.

## Reguły ekstrakcji tekstu

Te reguły nie należą do ZTP. Usuwają różnice między HTML, PDF i drukami sejmowymi:

| Reguła | Moduł | Zakres |
|---|---|---|
| nagłówek załącznika (`Załącznik nr N`, `Załącznik do ustawy z dnia …`) → `@zal` | `textify.py` | PDF Dziennika Ustaw |
| koniec obwieszczenia: podpis „Marszałek Sejmu: …” | `build.py` | PDF tekstu jednolitego |
| znak minus (U+2212) jako myślnik | `parser.py` | PDF ustaw zmieniających |
| treść zaczęta w linii polecenia (`… brzmienie: „ Niniejsza ustawa wdraża:`) | `parser.py` | ustawy zmieniające |
| liczba z kropką i mała litera na początku linii (`25. roku życia`) to kontynuacja, nie ustęp | `textify.py` | PDF Dziennika Ustaw |
| dwa brzmienia jednostki obok siebie: zostaje bliższe rekonstrukcji | `build.py` | PDF tekstu jednolitego |
| część wspólna bez punktu w stosie (tabela w załączniku) to kontynuacja tekstu | `tree.py` | PDF Dziennika Ustaw |
| część wspólna rozpoznana po wcięciu | `textify.py` | PDF Dziennika Ustaw |
| przypis o zmianach tekstu jednolitego i numer strony w druku | `pr.py` | druki sejmowe |
| artykuł sklejony z poprzednim ustępem (`… ustawy. Art. 26. 1. …`) | `tree.py` | PDF Dziennika Ustaw |
| literówka `dodaje sią` | `parser.py` | jeden znany przypadek |

## Jak dodać albo zmienić regułę

1. Znajdź zwrot w ZTP. Jeśli zwrot ma tam wzór, reguła odpowiada temu wzorowi, a nie jednemu przykładowi.
2. Sprawdź, czy istniejąca reguła nie obejmuje zwrotu po dodaniu wariantu (nowy obiekt, nowa pozycja, nowy
   zakres). Wariant istniejącej reguły jest lepszy niż nowa reguła.
3. Dopisz opis do `RULE_DOCS` w `parser.py` i test do `tests/test_lewo.py`.
4. Przebuduj historię i sprawdź liczbę zastosowań: `python -m lewo reguly` albo strona `/jakosc/reguly`.
   Reguła z jednym zastosowaniem (jedna ustawa zmieniająca) to kandydat do uogólnienia albo usunięcia.
