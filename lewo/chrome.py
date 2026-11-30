"""Wspólne elementy każdej strony: kontakt, link do GitHuba, przycisk uwag i instalacja aplikacji (PWA).

Tylko biblioteka standardowa Pythona: z tego modułu korzystają szablon strony (render.py) i narzędzie
tools/og_patch.py, które uzupełnia gotową stronę bez przebudowy danych.
"""
from __future__ import annotations

import hashlib
import html
import pathlib

ROOT = pathlib.Path(__file__).resolve().parent.parent
ASSETS = ROOT / "www" / "assets"

DEFAULT_CONTACT = {
    "autor": "Marcin Jasiukowicz",
    "strona": "https://yasiu.pl",
    "github": "https://github.com/yasiupl/lewo",
    "x": "https://x.com/yasiupl",
    "linkedin": "https://www.linkedin.com/in/yasiu",
    "email": "",
}

GH_ICON = ('<svg viewBox="0 0 16 16" width="20" height="20" aria-hidden="true"><path fill="currentColor" d="M8 0C3.58 0 0 3.58 0 8c0 '
           '3.54 2.29 6.53 5.47 7.59.4.07.55-.17.55-.38 0-.19-.01-.82-.01-1.49-2.01.37-2.53-.49-2.69-.94-.09-.23-.48-.94-.82-1.13-.28-.15-.68-.52'
           '-.01-.53.63-.01 1.08.58 1.23.82.72 1.21 1.87.87 2.33.66.07-.52.28-.87.51-1.07-1.78-.2-3.64-.89-3.64-3.95 0-.87.31-1.59.82-2.15-.08-.2'
           '-.36-1.02.08-2.12 0 0 .67-.21 2.2.82.64-.18 1.32-.27 2-.27.68 0 1.36.09 2 .27 1.53-1.04 2.2-.82 2.2-.82.44 1.1.16 1.92.08 2.12.51.56.82'
           ' 1.27.82 2.15 0 3.07-1.87 3.75-3.65 3.95.29.25.54.73.54 1.48 0 1.07-.01 1.93-.01 2.2 0 .21.15.46.55.38A8.013 8.013 0 0016 8c0-4.42-3.58-8-8-8z"/></svg>')


def contact() -> dict:
    """Dane kontaktowe z config/kontakt.json (puste pole: element się nie pokazuje)."""
    import json
    k = dict(DEFAULT_CONTACT)
    f = ROOT / "config" / "kontakt.json"
    if f.exists():
        for key, val in json.loads(f.read_text(encoding="utf-8")).items():
            k[key] = "" if val is None else str(val)
    return k


def _v(name: str) -> str:
    f = ASSETS / name
    return hashlib.sha1(f.read_bytes()).hexdigest()[:8] if f.exists() else "0"


def head_tags() -> str:
    """Manifest aplikacji, kolor paska i skrypty kontaktu oraz instalacji."""
    return ('\n<link rel="manifest" href="/manifest.webmanifest"><meta name="theme-color" content="#15171a">'
            '<link rel="apple-touch-icon" href="/assets/icon-180.png">'
            f'\n<script src="/assets/kontakt.js?v={_v("kontakt.js")}" defer></script>'
            f'<script src="/assets/pwa.js?v={_v("pwa.js")}" defer></script>')


def header_link(k: dict) -> str:
    gh = html.escape(k["github"], quote=True)
    return (f'<a class="gh" href="{gh}" title="Kod i dane na GitHubie" aria-label="Lewo na GitHubie" '
            f'rel="noopener">{GH_ICON}<span>GitHub</span></a>\n')


def footer_block(k: dict) -> str:
    e = {key: html.escape(val, quote=True) for key, val in k.items()}
    links = [f'<a href="{e["github"]}" rel="noopener">GitHub: kod i dane</a>']
    if e["x"]:
        links.append(f'<a href="{e["x"]}" rel="noopener">X @{e["x"].rstrip("/").rsplit("/", 1)[-1]}</a>')
    if e["linkedin"]:
        links.append(f'<a href="{e["linkedin"]}" rel="noopener">LinkedIn</a>')
    if e["strona"]:
        links.append(f'<a href="{e["strona"]}" rel="noopener">{e["strona"].split("://", 1)[-1].rstrip("/")}</a>')
    if e["email"]:
        links.append(f'<a href="mailto:{e["email"]}">{e["email"]}</a>')
    links.append('<a class="rss" href="/feed.xml">RSS: zmiany ustaw i projekty</a>')
    return (f'<div class="kontakt" data-github="{e["github"]}" data-email="{e["email"]}">'
            f'<div class="kt-who"><b>Lewo</b> to otwarty projekt, który tworzy {e["autor"]}. '
            'Napisz, co poprawić albo czego brakuje – każda uwaga trafia do publicznej listy zgłoszeń.</div>'
            f'<div class="kt-links">{" · ".join(links)}</div>'
            '<div class="kt-cta"><button type="button" class="btn" data-feedback>Zgłoś uwagę lub błąd</button>'
            f'<a class="btn ghost" href="{e["github"]}" rel="noopener">★ Gwiazdka na GitHubie</a>'
            '<a class="btn ghost" href="/feed.xml">Obserwuj (RSS)</a>'
            '<button type="button" class="btn ghost" data-install hidden>Zainstaluj aplikację</button></div>'
            f'<div class="kt-lic">Licencja: kod – <a href="{e["github"]}/blob/main/LICENSE" rel="license noopener">Apache 2.0</a>, '
            f'dane – <a href="{e["github"]}/blob/main/LICENSE-DATA" rel="license noopener">CC0 1.0</a> '
            '(wolno je kopiować i wykorzystywać bez ograniczeń, także komercyjnie). '
            '<a href="/o-projekcie#dolacz">Dołącz do projektu →</a></div></div>\n')


def fab() -> str:
    return ('\n<button type="button" class="fb-fab" data-feedback aria-label="Zgłoś uwagę lub błąd">'
            '<span aria-hidden="true">✎</span> Uwagi</button>')
