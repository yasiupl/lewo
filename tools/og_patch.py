"""Uzupełnia gotową stronę bez przebudowy danych: podgląd linku (Open Graph, karta X) i statystyki Plausible.

Użycie: python tools/og_patch.py <katalog strony> [adres strony] [serwer Plausible]
Kopiuje www/assets/og.png do <katalog>/assets/og.png i w każdym pliku HTML dodaje po <meta name="description">
znaczniki og:* i twitter:* oraz link kanoniczny, a przed </head> skrypt Plausible. Każdy dodatek pomija plik,
który już go ma. Tylko biblioteka standardowa Pythona.
"""
from __future__ import annotations

import hashlib
import html
import pathlib
import re
import shutil
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
RX_TITLE = re.compile(r"<title>(.*?)</title>", re.S)
RX_DESC = re.compile(r'<meta name="description" content="([^"]*)">')


def page_path(site: pathlib.Path, f: pathlib.Path) -> str:
    rel = f.relative_to(site).as_posix().removesuffix(".html")
    if rel == "index":
        return ""
    return "/" + rel.removesuffix("/index")


def block(base: str, path: str, title: str, desc: str, ver: str) -> str:
    og_title = title.removesuffix(" – Lewo") if title != "Lewo" else title
    img = f"{base}/assets/og.png?v={ver}"
    return (f'\n<meta property="og:type" content="website"><meta property="og:site_name" content="Lewo">'
            f'<meta property="og:locale" content="pl_PL">'
            f'\n<meta property="og:title" content="{og_title}"><meta property="og:description" content="{desc}">'
            f'<meta property="og:url" content="{base}{path}">'
            f'\n<meta property="og:image" content="{img}"><meta property="og:image:width" content="1200">'
            f'<meta property="og:image:height" content="630">'
            f'\n<meta property="og:image:alt" content="Lewo – git dla polskiego prawa: historia zmian ustawy jak git log --graph">'
            f'\n<meta name="twitter:card" content="summary_large_image"><meta name="twitter:title" content="{og_title}">'
            f'\n<meta name="twitter:description" content="{desc}"><meta name="twitter:image" content="{img}">'
            f'\n<link rel="canonical" href="{base}{path}">')


PLAUSIBLE = "https://plausible.yasiu.pl/js/pa-UZ9rXh3OmT-D4Xi95p811.js"


def main(site_dir: str, base: str = "https://lewo-smoky.vercel.app", plausible: str = PLAUSIBLE) -> int:
    site = pathlib.Path(site_dir)
    base = base.rstrip("/")
    src = ROOT / "www" / "assets" / "og.png"
    (site / "assets").mkdir(parents=True, exist_ok=True)
    shutil.copy(src, site / "assets" / "og.png")
    ver = hashlib.sha1(src.read_bytes()).hexdigest()[:8]
    # ten sam fragment co lewo.render.plausible_tag (tu bez importu pakietu, tylko biblioteka standardowa)
    tag = ('<!-- Privacy-friendly analytics by Plausible -->'
           f'\n<script async src="{plausible}"></script>'
           '\n<script>\n  window.plausible=window.plausible||function(){(plausible.q=plausible.q||[]).push(arguments)},'
           'plausible.init=plausible.init||function(i){plausible.o=i||{}};\n  plausible.init()\n</script>\n')
    n = n_pl = 0
    for f in sorted(site.rglob("*.html")):
        text = f.read_text(encoding="utf-8")
        if plausible and "plausible.init" not in text and "</head>" in text:
            text = text.replace("</head>", tag + "</head>", 1)
            f.write_text(text, encoding="utf-8")
            n_pl += 1
        if 'property="og:image"' in text:
            continue
        m_desc = RX_DESC.search(text)
        m_title = RX_TITLE.search(text)
        if not m_desc or not m_title:
            continue
        title = m_title.group(1).strip()
        # tytuł jest już zakodowany w HTML; po odkodowaniu kodujemy ponownie, żeby nie podwoić encji
        title = html.escape(html.unescape(title), quote=True)
        add = block(base, page_path(site, f), title, m_desc.group(1), ver)
        text = text[:m_desc.end()] + add + text[m_desc.end():]
        f.write_text(text, encoding="utf-8")
        n += 1
    print(f"og_patch: podgląd linku dodany do {n} stron, Plausible do {n_pl} stron")
    return 0


if __name__ == "__main__":
    sys.exit(main(*sys.argv[1:]))
