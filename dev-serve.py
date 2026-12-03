#!/usr/bin/env python3
"""Lokalny podglad strony Lewo: czyste adresy (/akt/X -> akt/X.html) jak na Vercelu.

python dev-serve.py <katalog> <port>
"""
import functools
import http.server
import pathlib
import socketserver
import sys


class Handler(http.server.SimpleHTTPRequestHandler):
    def translate_path(self, path):
        p = super().translate_path(path)
        root = pathlib.Path(self.directory).resolve()
        cand = pathlib.Path(p)
        if cand.is_dir() and (cand / "index.html").exists():
            return str(cand / "index.html")
        if not cand.exists():
            html = cand.with_suffix(cand.suffix + ".html") if cand.suffix else pathlib.Path(str(cand) + ".html")
            if html.exists() and root in html.resolve().parents:
                return str(html)
            if not cand.suffix:
                idx = cand / "index.html"
                if idx.exists():
                    return str(idx)
        return p

    def send_response(self, code, message=None):
        super().send_response(code, message)
        if code == 404:
            pass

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
    with Server(("0.0.0.0", port), functools.partial(Handler, directory=directory)) as s:
        s.serve_forever()
