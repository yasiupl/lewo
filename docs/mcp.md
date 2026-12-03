# Serwer MCP: prawo z Lewo dla narzędzi AI

Model Context Protocol (MCP) to sposób, w jaki modele i edytory sięgają po dane z zewnątrz.
Serwer Lewo daje im teksty ustaw z historią zmian i przebieg prac w Sejmie – bez zeskrobywania HTML
i bez zgadywania, co dzisiaj obowiązuje.

Serwer jest **tylko do odczytu**: czyta opublikowane pliki JSON (`/data/*.json`), nie ma dostępu
do zapisu, nie potrzebuje żadnego klucza ani konta. Dane zmieniają się tylko po buildzie.

## Uruchomienie

```
pip install -r requirements.txt
python -m lewo mcp                         # dane z https://lewo.yasiu.pl
python -m lewo mcp --dane build/www        # dane z lokalnego builda
```

Serwer rozmawia po stdio (standardowe wejście i wyjście), więc klient uruchamia go sam.

W Claude Code:

```
claude mcp add lewo -- python -m lewo mcp
```

W Claude Desktop, Cursorze i innych klientach z plikiem konfiguracyjnym:

```json
{
  "mcpServers": {
    "lewo": {
      "command": "python",
      "args": ["-m", "lewo", "mcp"],
      "cwd": "/ścieżka/do/lewo"
    }
  }
}
```

## Narzędzia

| Narzędzie | Co robi | Argumenty |
| --- | --- | --- |
| `ustawy` | lista śledzonych ustaw: wersje, ostatnia zmiana, zgodność z tekstem jednolitym | – |
| `tekst` | tekst ustawy albo jednego przepisu w brzmieniu na wybrany dzień | `ustawa`, `dzien`, `przepis` |
| `zmiany` | nowelizacje ustawy: wejście w życie, akt zmieniający, druk sejmowy | `ustawa`, `od`, `do` |
| `roznice` | co zmieniło się w przepisach między dwoma dniami (brzmienie przed i po) | `ustawa`, `od`, `do` |
| `projekt` | stan projektu w Sejmie: wnioskodawca, etapy, głosowania, weto | `druk` |
| `szukaj` | przepisy zawierające frazę, z linkiem do każdego | `ustawa`, `fraza`, `dzien`, `max` |

`ustawa` przyjmuje ELI (`DU/1991/350`), adres strony (`DU-1991-350`), skrót (`PIT`, `VAT`, `akcyza`)
albo fragment tytułu. `przepis` to klucz jednostki (`art-27/ust-1`) albo kotwica ze strony
(`art-27-ust-1`). Brak `dzien` oznacza brzmienie obowiązujące dziś – nie najnowszą wersję,
bo część zmian ma datę wejścia w życie w przyszłości.

Każda odpowiedź kończy się linkiem do strony, żeby dało się sprawdzić źródło, i zastrzeżeniem,
że tekst jest nieurzędowy.

## Przykład

Wywołanie narzędzia `tekst` dla art. 30h ustawy o PIT:

```json
{"jsonrpc": "2.0", "id": 1, "method": "tools/call",
 "params": {"name": "tekst", "arguments": {"ustawa": "PIT", "przepis": "art-30h"}}}
```

Odpowiedź (skrócona):

```
Ustawa z dnia 26 lipca 1991 r. o podatku dochodowym od osób fizycznych
Brzmienie z wersji wprowadzonej 2026-12-01 (Dz.U. 2026 poz. 1347: …).
Źródło: https://lewo.yasiu.pl/akt/DU-1991-350#art-30h

art. 30h ust. 1: Osoby fizyczne są obowiązane do zapłaty daniny solidarnościowej
w wysokości 4 % podstawy obliczenia tej daniny.
…
```

Szukanie uwzględnia polską odmianę: gdy dokładnej frazy nie ma w tekście, serwer szuka
wyrazów o tych samych rdzeniach i pisze, że tak zrobił („danina solidarnościowa” znajduje
przepisy o „daninie solidarnościowej”).

## Bez MCP

Te same dane są zwykłymi plikami JSON z CORS – opis w [`/llms.txt`](https://lewo.yasiu.pl/llms.txt)
i w sekcji „Dane” w [README](../README.md). Całą historię prawa jako jedno repozytorium Gita
daje zrzut do pobrania (wydania `zrzut/<data>` na GitHubie, `python -m lewo zrzut`).
