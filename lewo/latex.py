r"""Drzewo aktu <-> LaTeX (źródło prawdy w gałęzi `prawo`).

Zasady formatu (projektowane pod `git diff`):
  * jedna jednostka redakcyjna = jedna linia; hierarchia wynika z typu makra,
  * \art{27}{} \ust{1}{…} \pkt{3a}{…} \lit{b}{…} \tir{…} \tirr{…} \par{2}{…} (§ w kodeksach),
  * \cw{pkt}{…}           część wspólna jednostki typu pkt (po jej wyliczeniu),
  * \uchylony              treść jednostki uchylonej,
  * \tabela{a & b \\ c & d}  tabela w treści (jedna linia),
  * \rozdzial{6}{Tytuł}, \oddzial{…}{…}, \dzial{…}{…}  nagłówki systematyzujące,
  * indeks górny w oznaczeniu: \art{5[1]}{…} (ZTP § 89).
Plik kompiluje się klasą `lewo.cls` (LuaLaTeX).
"""
from __future__ import annotations

import re

from .model import Seg, Unit, UnitType

MACRO = {UnitType.ART: "art", UnitType.PAR: "paragraf", UnitType.UST: "ust", UnitType.PKT: "pkt",
         UnitType.LIT: "lit", UnitType.TIR: "tir", UnitType.TIR2: "tirr", UnitType.ZAL: "zalacznik"}
MACRO_INV = {v: k for k, v in MACRO.items()}
HEAD = {"DZIAŁ": "dzial", "Dział": "dzial", "Rozdział": "rozdzial", "Oddział": "oddzial",
        "KSIĘGA": "ksiega", "Księga": "ksiega", "TYTUŁ": "tytul", "Tytuł": "tytul"}
HEAD_INV = {"dzial": "DZIAŁ", "rozdzial": "Rozdział", "oddzial": "Oddział", "ksiega": "KSIĘGA", "tytul": "TYTUŁ"}

_ESC = [("\\", r"\textbackslash{}"), ("{", r"\{"), ("}", r"\}"), ("%", r"\%"), ("$", r"\$"),
        ("&", r"\&"), ("#", r"\#"), ("_", r"\_"), ("^", r"\textasciicircum{}"), ("~", r"\textasciitilde{}")]


def esc(s: str) -> str:
    out = []
    for ch in s:
        for a, b in _ESC:
            if ch == a:
                out.append(b)
                break
        else:
            out.append(ch)
    return "".join(out)


def unesc(s: str) -> str:
    s = s.replace(r"\textbackslash{}", "\x00")
    s = s.replace(r"\textasciicircum{}", "^").replace(r"\textasciitilde{}", "~")
    s = re.sub(r"\\([{}%$&#_])", r"\1", s)
    return s.replace("\x00", "\\")


# ------------------------------------------------------------------ render

def _text_to_tex(text: str) -> str:
    """Treść jednostki (z liniami tabel '| a | b |') -> jeden wiersz LaTeX."""
    parts: list[str] = []
    rows: list[list[str]] = []

    def flush():
        if rows:
            body = r" \\ ".join(" & ".join(esc(c) for c in r) for r in rows)
            parts.append(r"\tabela{" + body + "}")
            rows.clear()
    for ln in text.split("\n"):
        if ln.startswith("|"):
            rows.append([c.strip() for c in ln.strip().strip("|").split("|")])
        else:
            flush()
            parts.append(esc(ln))
    flush()
    return r" \par ".join(p for p in parts if p != "")


def _unit_lines(u: Unit) -> list[str]:
    out: list[str] = []
    for h in u.heading:
        m = re.match(r"^(\S+)\s+(\S+)\s*(?:\|\s*(.*))?$", h)
        if m and m.group(1) in HEAD:
            out.append(f"\\{HEAD[m.group(1)]}{{{esc(m.group(2))}}}{{{esc(m.group(3) or '')}}}")
    body = r"\uchylony" if u.repealed else _text_to_tex(u.text)
    t = u.seg.type
    if t in (UnitType.TIR, UnitType.TIR2):
        out.append(f"\\{MACRO[t]}{{{body}}}")
    else:
        out.append(f"\\{MACRO[t]}{{{esc(u.seg.num)}}}{{{body}}}")
    for c in u.children:
        out += _unit_lines(c)
    if u.tail:
        out.append(f"\\cw{{{MACRO[t]}}}{{{_text_to_tex(u.tail)}}}")
    return out


def render(root: Unit, eli: str, title: str) -> str:
    lines = [
        "% Lewo – tekst aktu w postaci źródłowej. Wygenerowane automatycznie; nie edytować ręcznie.",
        "% Jedna jednostka redakcyjna na linię. Tekst nieurzędowy – urzędowy jest w Dzienniku Ustaw.",
        r"\documentclass{lewo}",
        r"\begin{document}",
        f"\\akt{{{esc(eli)}}}{{{esc(title)}}}",
    ]
    for c in root.children:
        lines += _unit_lines(c)
    lines.append(r"\end{document}")
    return "\n".join(lines) + "\n"


# ------------------------------------------------------------------ parse

def _args(s: str, i: int, n: int) -> tuple[list[str], int]:
    """Czyta n argumentów {…} od pozycji i (z obsługą \\{ \\} i zagnieżdżeń)."""
    out = []
    for _ in range(n):
        while i < len(s) and s[i] == " ":
            i += 1
        if i >= len(s) or s[i] != "{":
            raise ValueError(f"oczekiwano '{{' w: {s[:80]}")
        depth, j = 0, i
        while j < len(s):
            c = s[j]
            if c == "\\":
                j += 2
                continue
            if c == "{":
                depth += 1
            elif c == "}":
                depth -= 1
                if depth == 0:
                    break
            j += 1
        out.append(s[i + 1:j])
        i = j + 1
    return out, i


def _tex_to_text(body: str) -> str:
    out: list[str] = []
    i = 0
    buf = ""
    while i < len(body):
        if body.startswith(r"\tabela{", i):
            if buf.strip():
                out.append(unesc(buf.strip()))
            buf = ""
            (tb,), i = _args(body, i + len(r"\tabela"), 1)
            for row in re.split(r"\s*\\\\\s*", tb):
                cells = [unesc(c.strip()) for c in re.split(r"(?<!\\)&", row)]
                out.append("| " + " | ".join(cells) + " |")
            continue
        if body.startswith(r"\par", i) and not body[i + 4:i + 5].isalpha():
            if buf.strip():
                out.append(unesc(buf.strip()))
            buf = ""
            i += 4
            continue
        buf += body[i]
        i += 1
    if buf.strip():
        out.append(unesc(buf.strip()))
    return "\n".join(out)


RX_CMD = re.compile(r"^\\([a-z]+)")


def parse(tex: str) -> tuple[Unit, dict]:
    root = Unit(seg=None)
    stack: list[tuple[Unit, int]] = [(root, -1)]
    meta: dict = {}
    pending: list[str] = []
    for raw in tex.splitlines():
        line = raw.strip()
        if not line or line.startswith("%"):
            continue
        m = RX_CMD.match(line)
        if not m:
            raise ValueError(f"nieznana linia: {line[:80]}")
        cmd = m.group(1)
        rest = line[m.end():]
        if cmd in ("documentclass", "begin", "end"):
            continue
        if cmd == "akt":
            (eli, title), _ = _args(rest, 0, 2)
            meta = {"eli": unesc(eli), "title": unesc(title)}
            continue
        if cmd in HEAD_INV:
            (num, title), _ = _args(rest, 0, 2)
            pending.append(f"{HEAD_INV[cmd]} {unesc(num)} | {unesc(title)}".rstrip(" |"))
            continue
        if cmd == "cw":
            (typ, body), _ = _args(rest, 0, 2)
            t = MACRO_INV[typ]
            idx = len(stack) - 1
            while idx > 0 and stack[idx][0].seg.type != t:
                idx -= 1
            stack[idx][0].tail = _tex_to_text(body)
            del stack[idx + 1:]
            continue
        t = MACRO_INV.get(cmd)
        if t is None:
            raise ValueError(f"nieznane makro \\{cmd}")
        if t in (UnitType.TIR, UnitType.TIR2):
            (body,), _ = _args(rest, 0, 1)
            num = None
        else:
            (num, body), _ = _args(rest, 0, 2)
            num = unesc(num)
        while stack[-1][1] >= t.depth:
            stack.pop()
        parent = stack[-1][0]
        if num is None:
            num = str(sum(1 for c in parent.children if c.seg.type == t) + 1)
        u = Unit(seg=Seg(t, num))
        if body.strip() == r"\uchylony":
            u.repealed = True
        else:
            u.text = _tex_to_text(body)
        if pending and t == UnitType.ART:
            u.heading, pending = pending, []
        parent.children.append(u)
        stack.append((u, t.depth))
    return root, meta


LEWO_CLS = r"""\NeedsTeXFormat{LaTeX2e}
\ProvidesClass{lewo}[2026/11/27 Lewo - akty prawne]
\LoadClass[11pt]{article}
\RequirePackage{fontspec}
\RequirePackage[polish]{babel}
\RequirePackage[a4paper,margin=2.2cm]{geometry}
\RequirePackage{tabularx}
\setlength{\parindent}{0pt}
\newcommand{\akt}[2]{{\Large\bfseries #2\par}\smallskip{\small ELI: #1}\par\bigskip}
\newcommand{\dzial}[2]{\bigskip{\centering\bfseries DZIAŁ #1\\ #2\par}\medskip}
\newcommand{\rozdzial}[2]{\bigskip{\centering\bfseries Rozdział #1\\ #2\par}\medskip}
\newcommand{\oddzial}[2]{\medskip{\centering Oddział #1\\ \textit{#2}\par}\smallskip}
\newcommand{\ksiega}[2]{\bigskip{\centering\bfseries KSIĘGA #1\\ #2\par}\medskip}
\newcommand{\tytul}[2]{\bigskip{\centering\bfseries TYTUŁ #1\\ #2\par}\medskip}
\newcommand{\art}[2]{\par\smallskip\textbf{Art.~#1.} #2\par}
\newcommand{\paragraf}[2]{\par\hangindent=1em \S~#1. #2\par}
\newcommand{\ust}[2]{\par\hangindent=1em #1. #2\par}
\newcommand{\pkt}[2]{\par\leftskip=1.5em\hangindent=1.2em #1) #2\par\leftskip=0pt}
\newcommand{\lit}[2]{\par\leftskip=3em\hangindent=1.2em #1) #2\par\leftskip=0pt}
\newcommand{\tir}[1]{\par\leftskip=4.5em\hangindent=1em -- #1\par\leftskip=0pt}
\newcommand{\tirr}[1]{\par\leftskip=5.5em\hangindent=1em -- -- #1\par\leftskip=0pt}
\newcommand{\cw}[2]{\par -- #2\par}
\newcommand{\uchylony}{(uchylony)}
\newcommand{\zalacznik}[2]{\clearpage{\bfseries Załącznik nr #1}\par #2\par}
\newcommand{\tabela}[1]{\par\smallskip{\small\begin{tabular}{|l|l|l|l|}\hline #1\\\hline\end{tabular}}\par\smallskip}
"""
