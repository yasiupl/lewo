# Jak pomóc w projekcie Lewo

Lewo jest otwartym projektem. Każda pomoc się przyda, także bez programowania.

## Zgłoszenia

Zgłoszenie dodasz przyciskiem „Uwagi” na stronie albo w [zgłoszeniach na GitHubie](https://github.com/yasiupl/lewo/issues).
Zgłoszenia są publiczne. Nie wpisuj w nich danych osobowych.

Błąd w tekście ustawy zgłoś tak:

1. Skopiuj link do przepisu (znak `#` z lewej strony przepisu).
2. Wklej fragment, który różni się od tekstu urzędowego.
3. Podaj źródło: pozycję Dziennika Ustaw (np. Dz.U. 2026 poz. 300) albo link do ISAP.

Zadania, w których pomoc szczególnie się przyda, mają etykiety
[`good first issue` i `help wanted`](https://github.com/yasiupl/lewo/issues?q=is%3Aopen+label%3A%22good+first+issue%22%2C%22help+wanted%22).
Przed większą zmianą napisz w zgłoszeniu, co chcesz zrobić. Tak unikniemy podwójnej pracy.

## Uruchomienie

```
pip install -r requirements.txt
python -m pytest -q tests
python -m lewo all --acts DU/1991/350 --start 2020-01-01   # mały zakres: jedna ustawa od 2020 r.
python dev-serve.py build/www 8777                          # podgląd strony
```

Inne polecenia: `python -m lewo mcp --dane build/www` (serwer MCP na lokalnych danych),
`python -m lewo zrzut --repo build/prawo` (zrzut historii do pobrania).

`dev-serve.py` otwiera adresy bez `.html` (`/akt/DU-1991-350`), tak jak robi to Vercel;
`python -m http.server` tych adresów nie znajduje. Serwer nasłuchuje na `0.0.0.0`, więc stronę
można otworzyć też z innego urządzenia w tej samej sieci.

Samą stronę, bez odtwarzania historii prawa, składa `python -m lewo site --reuse-www <poprzednia www>`.
Zmiany w `www/assets/*.css` i `*.js` wystarczy skopiować do `build/www/assets/` – bez przebudowy.

Pierwszy build pobiera dane z API Sejmu i zapisuje je w `data/cache`. Kolejne buildy używają cache.

## Zasady

* Gałąź `prawo` jest generowana. Nie zmieniaj jej ręcznie. Błąd w tekście ustawy poprawiaj w parserze albo w danych wejściowych.
* Nowa reguła parsera ma test w `tests/test_lewo.py` i opis w `docs/reguly.md`.
* Zdarzenie, którego nie ma w API (np. weto ogłoszone tego samego dnia), dopisz w `config/zdarzenia.yaml` zawsze ze źródłem.
* Nie dodawaj do repozytorium cache API (`data/cache`) ani wyników builda (`build/`).
* Teksty na stronie pisz prostym językiem polskim. Terminy Gita (`branch`, `merge`, `pull request`) stosuj tylko tam,
  gdzie strona wprost pokazuje analogię do Gita.
* Opis commita: krótko, po polsku, co i dlaczego.

## Pull request

1. Zrób fork i osobny branch.
2. Uruchom testy: `python -m pytest -q tests`.
3. Opisz w pull requeście, co zmienia się w tekście ustaw albo na stronie, i dołącz przykład (link do przepisu, zrzut ekranu).

Build historii działa na serwerze projektu. Workflow z pull requestu z forka uruchamia się dopiero po zatwierdzeniu
przez opiekuna repozytorium.

## Licencja

Wkład przyjmujemy na licencjach projektu: kod – [Apache License 2.0](LICENSE), dane – [CC0 1.0](LICENSE-DATA).
Wysyłając pull request, zgadzasz się na udostępnienie zmian na tych licencjach.
