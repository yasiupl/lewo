# Prawo – historia tekstów aktów (generowana)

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
