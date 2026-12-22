#!/usr/bin/env python3
"""Lokalny podgląd strony Lewo z adresami jak na Vercelu.

python dev-serve.py <katalog> <port>

Vercel serwuje `/pr` z pliku `pr.html`, a `/pr/` przekierowuje na `/pr` (cleanUrls
i trailingSlash: false w vercel.json). `python -m http.server` robi odwrotnie: pokazuje
spis plików katalogu `pr/`. Ten serwer trzyma się zachowania produkcji, łącznie z regułami
`redirects` i `rewrites` z vercel.json w podanym katalogu (np. `/ustawy` → `/prawo`,
`/prawo/DU/2024/1` → `prawo/akt.html`).
"""
from __future__ import annotations

import functools
import http.server
import json
import pathlib
import re
import socketserver
import sys


def load_rules(directory: str, kind: str) -> list[tuple[re.Pattern, str]]:
    """Reguły `rewrites` albo `redirects` z vercel.json; `:nazwa(wzorzec)` i `:nazwa` jak w path-to-regexp."""
    cfg = pathlib.Path(directory) / "vercel.json"
    if not cfg.is_file():
        return []
    out = []
    for r in json.loads(cfg.read_text(encoding="utf-8")).get(kind, []):
        rx = re.sub(r":(\w+)(\([^)]*\))?", lambda m: f"(?P<{m.group(1)}>{(m.group(2) or '([^/]+)')[1:-1]})", r["source"])
        out.append((re.compile(rx + "$"), r["destination"]))
    return out


class Handler(http.server.SimpleHTTPRequestHandler):
    rewrites: list = []
    redirects: list = []

    def do_GET(self):  # noqa: N802
        if self._redirect_rule() or self._redirect_trailing_slash():
            return
        super().do_GET()

    def do_HEAD(self):  # noqa: N802
        if self._redirect_rule() or self._redirect_trailing_slash():
            return
        super().do_HEAD()

    def _redirect_rule(self) -> bool:
        path, _, query = self.path.partition("?")
        for rx, dest in self.redirects:
            if rx.match(path):
                self.send_response(308)
                self.send_header("Location", dest + ("?" + query if query else ""))
                self.end_headers()
                return True
        return False

    def _redirect_trailing_slash(self) -> bool:
        """`/pr/` → `/pr`, gdy istnieje `pr.html` (tak jak trailingSlash: false)."""
        path = self.path.split("?", 1)[0]
        if len(path) > 1 and path.endswith("/"):
            root = pathlib.Path(self.directory)
            if (root / (path.strip("/") + ".html")).is_file():
                self.send_response(308)
                self.send_header("Location", path.rstrip("/") + self.path[len(path):])
                self.end_headers()
                return True
        return False

    def translate_path(self, path):
        bare = path.split("?", 1)[0].split("#", 1)[0]
        for rx, dest in self.rewrites:
            if rx.match(bare):
                path = dest
                break
        p = pathlib.Path(super().translate_path(path))
        root = pathlib.Path(self.directory).resolve()
        html = p.with_suffix(p.suffix + ".html") if p.suffix else pathlib.Path(str(p) + ".html")
        if not p.is_file() and html.is_file() and root in html.resolve().parents:
            return str(html)                      # /pr → pr.html, także gdy obok jest katalog pr/
        if p.is_dir() and (p / "index.html").is_file():
            return str(p / "index.html")          # /posiedzenia → posiedzenia/index.html
        return str(p)

    def list_directory(self, path):
        self.send_error(404, "Brak strony pod tym adresem")   # bez spisu plików, jak na produkcji
        return None

    def end_headers(self):
        self.send_header("Cache-Control", "no-store")
        super().end_headers()

    def log_message(self, fmt, *args):
        if "404" in (fmt % args):
            super().log_message(fmt, *args)


class Server(socketserver.ThreadingTCPServer):
    allow_reuse_address = True
    daemon_threads = True


if __name__ == "__main__":
    directory, port = str(pathlib.Path(sys.argv[1]).resolve()), int(sys.argv[2])
    Handler.rewrites = load_rules(directory, "rewrites")
    Handler.redirects = load_rules(directory, "redirects")
    with Server(("0.0.0.0", port), functools.partial(Handler, directory=directory)) as s:
        s.serve_forever()
