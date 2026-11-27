"""LLM jako fallback dla przepisów, których nie rozpoznały reguły.

Zasada: LLM NIGDY nie zmienia tekstu aktu bezpośrednio. Zwraca tylko
strukturalną operację (JSON wg OP_SCHEMA), która przechodzi tę samą ścieżkę
co wynik reguł: walidacja -> apply -> raport. Do tego dwie bramki:

  1. round-trip: z operacji generujemy kanoniczną formułę ZTP (canonical())
     i porównujemy z oryginałem po normalizacji; różnica => przegląd ręczny,
  2. apply: operacja musi dać status 'ok' (jednoznaczne dopasowanie);
     'fuzzy'/'conflict' => przegląd ręczny.

Operacje z LLM mają parser='llm' i confidence < 1.0 – w UI są oznaczone.
"""
from __future__ import annotations

import json
import re
from typing import Callable, Optional

from .model import Address, Operation, OpKind, Seg, UnitType
from .parser import Unparsed, parse_address

OP_SCHEMA = {
    "type": "object",
    "required": ["operations"],
    "properties": {"operations": {"type": "array", "items": {
        "type": "object",
        "required": ["kind", "target"],
        "properties": {
            "kind": {"enum": [k.value for k in OpKind]},
            "target": {"type": "string", "description": "adres w formie 'art. 5 ust. 2 pkt 3 lit. a'"},
            "after": {"type": ["string", "null"]},
            "old": {"type": ["string", "null"]},
            "new": {"type": ["string", "null"]},
            "new_units": {"type": "array", "items": {"type": "string"}},
            "scope": {"type": ["string", "null"], "description": "np. 'zdanie drugie'"},
            "all_forms": {"type": "boolean"},
        }}}}}

PROMPT = """Jesteś parserem przepisów zmieniających polskich ustaw (Zasady techniki prawodawczej,
Dz. U. z 2026 r. poz. 300). Zamień przepis na listę operacji JSON zgodnych ze schematem.
Nie dopisuj treści, której nie ma w przepisie. Adresy podawaj w pełnej formie, uwzględniając
kontekst nadrzędny. Jeśli przepis jest niejednoznaczny, zwróć pustą listę.

Kontekst nadrzędny: {context}
Przepis ({ref}): {text}
Schemat: {schema}
Odpowiedz wyłącznie JSON-em."""


def build_prompt(u: Unparsed) -> str:
    return PROMPT.format(context=u.context or "(brak)", ref=u.ref, text=u.text,
                         schema=json.dumps(OP_SCHEMA, ensure_ascii=False))


def _addr(s: Optional[str]) -> Optional[Address]:
    if not s:
        return None
    return parse_address(s).addr


def canonical(op: Operation) -> str:
    """Kanoniczna formuła ZTP dla operacji (do porównania round-trip)."""
    t = str(op.target)
    sc = f" w {op.scope}" if op.scope else ""
    return {
        OpKind.REPLACE_UNIT: f"{t} otrzymuje brzmienie",
        OpKind.REPLACE_TEXT: f"w {t}{sc} wyrazy „{op.old}” zastępuje się wyrazami „{op.new}”",
        OpKind.DELETE_TEXT: f"w {t}{sc} skreśla się wyrazy „{op.old}”",
        OpKind.INSERT_TEXT: f"w {t}{sc} po wyrazach „{op.old}” dodaje się wyrazy „{op.new}”",
        OpKind.REPEAL_UNIT: f"uchyla się {t}",
        OpKind.INSERT_UNIT: f"w {t} dodaje się {', '.join(str(s) for s in op.new_units)} w brzmieniu",
        OpKind.REPLACE_PUNCT: f"w {t} znak „{op.old}” zastępuje się znakiem „{op.new}”",
        OpKind.RENUMBER: f"w {t} dotychczasową treść oznacza się jako {op.new}",
    }[op.kind]


def from_llm(u: Unparsed, call_llm: Callable[[str], str]) -> list[Operation]:
    """call_llm: funkcja (prompt) -> tekst odpowiedzi (np. klient Anthropic API)."""
    raw = call_llm(build_prompt(u))
    data = json.loads(re.sub(r"^```(?:json)?|```$", "", raw.strip(), flags=re.M))
    out = []
    for d in data.get("operations", []):
        op = Operation(
            kind=OpKind(d["kind"]), target=_addr(d["target"]) or Address(),
            after=_addr(d.get("after")), old=d.get("old"), new=d.get("new"),
            new_units=[(parse_address(x).addr.last) for x in d.get("new_units", []) if parse_address(x).addr.last],
            scope=d.get("scope"), all_forms=bool(d.get("all_forms")),
            source_ref=u.ref, source_text=u.text, parser="llm", confidence=0.7)
        out.append(op)
    return out
