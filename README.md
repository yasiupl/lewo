# Obecnie obowiązujące prawo

Akty z Dziennika Ustaw (`DU/`) i Monitora Polskiego (`MP/`) o statusie „obowiązujący” albo
„akt posiada tekst jednolity” według ELI (api.sejm.gov.pl), w brzmieniu:

- **U** – tekst ujednolicony ISAP (aktualny, nieurzędowy),
- **T** – tekst jednolity (obwieszczenie; urzędowy, może nie obejmować najnowszych zmian),
- **O** – tekst ogłoszony (akty niezmieniane albo bez tekstu U i T).

Jeden plik `.tex` na akt (ścieżka = ELI), klasa `lewo.cls`, jedna jednostka redakcyjna (artykuł, ustęp, punkt…)
na linię. Wariant tekstu, typ i status aktu są w komentarzach `%` na początku pliku.
Każdy commit to stan na dany dzień; `git log -p <plik>` pokazuje zmiany aktu od pierwszego zrzutu.
Teksty aktów normatywnych nie są przedmiotem prawa autorskiego (art. 4 ustawy o prawie autorskim).
