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


RX_KONTAKT = re.compile(r'<div class="kontakt".*?</div></div>\n(?=Tekst nieurzędowy)', re.S)
OLD_BASES = ("https://lewo-smoky.vercel.app",)   # dawne adresy strony


def main(site_dir: str, base: str = "https://lewo.yasiu.pl", plausible: str = PLAUSIBLE) -> int:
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
    n = n_pl = n_base = 0
    for f in sorted(site.rglob("*.html")):
        text = f.read_text(encoding="utf-8")
        # zmiana adresu strony: linki kanoniczne i Open Graph wskazują nowy adres, obrazek podglądu ma nową wersję
        new = text
        for old in OLD_BASES:
            if old != base:
                new = new.replace(f'content="{old}', f'content="{base}').replace(f'href="{old}', f'href="{base}')
        new = re.sub(r"/assets/og\.png\?v=\w+", f"/assets/og.png?v={ver}", new)
        if new != text:
            text = new
            f.write_text(text, encoding="utf-8")
            n_base += 1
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
    n_ch = chrome_patch(site)
    print(f"og_patch: podgląd linku dodany do {n} stron, adres lub obrazek zmieniony na {n_base} stronach, "
          f"Plausible do {n_pl} stron, kontakt i aplikacja do {n_ch} stron")
    return 0


def chrome_patch(site: pathlib.Path) -> int:
    """Kontakt, link do GitHuba, przycisk uwag, aplikacja (PWA) i funkcja formularza – te same elementy co w szablonie."""
    sys.path.insert(0, str(ROOT))
    from lewo import chrome
    www = ROOT / "www"
    for rel in ("assets/kontakt.js", "assets/pwa.js", "assets/lewo.css", "assets/icon-180.png", "assets/icon-192.png",
                "assets/icon-512.png", "assets/icon-maskable-512.png", "sw.js", "manifest.webmanifest", "vercel.json",
                "api/feedback.js"):
        (site / rel).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy(www / rel, site / rel)
    css_v = hashlib.sha1((www / "assets" / "lewo.css").read_text(encoding="utf-8").encode()).hexdigest()[:8]
    k = chrome.contact()
    head, header, footer, fab = chrome.head_tags(), chrome.header_link(k), chrome.footer_block(k), chrome.fab()
    n = 0
    for f in sorted(site.rglob("*.html")):
        text = f.read_text(encoding="utf-8")
        new = re.sub(r"/assets/lewo\.css\?v=\w+", f"/assets/lewo.css?v={css_v}", text)
        if 'rel="manifest"' not in new and "</head>" in new:
            new = new.replace("</head>", head.lstrip("\n") + "\n</head>", 1)
        if 'class="gh"' not in new and '<button class="theme"' in new:
            new = new.replace('<button class="theme"', header + '<button class="theme"', 1)
        if 'class="kontakt"' not in new and '<footer class="foot"><div class="wrap">' in new:
            new = new.replace('<footer class="foot"><div class="wrap">', '<footer class="foot"><div class="wrap">' + footer, 1)
        else:
            # blok kontaktu ze starszej wersji szablonu → aktualny (np. z licencją)
            new = RX_KONTAKT.sub(lambda m: footer, new, count=1)
        if "fb-fab" not in new and "</body>" in new:
            new = new.replace("</body>", fab.lstrip("\n") + "\n</body>", 1)
        if new != text:
            f.write_text(new, encoding="utf-8")
            n += 1
    return n


if __name__ == "__main__":
    sys.exit(main(*sys.argv[1:]))
