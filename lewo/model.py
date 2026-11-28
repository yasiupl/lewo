"""Model danych projektu Lewo ("git dla prawa").

Mapowanie pojęć:
    Act            ~ repozytorium (jeden akt normatywny, np. ustawa o PIT)
    Unit           ~ węzeł drzewa plików (art./§/ust./pkt/lit./tiret)
    Version        ~ commit (stan aktu w dniu D, z hashem i rodzicem)
    Operation      ~ hunk diffa (jedna atomowa zmiana z przepisu zmieniającego)
    AmendingAct    ~ patch / zestaw commitów (ustawa nowelizująca)
    PullRequest    ~ PR (proces legislacyjny z etapami = code review)
"""
from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field, asdict
from datetime import date
from enum import Enum
from typing import Optional


# ---------------------------------------------------------------- adresowanie

class UnitType(str, Enum):
    """Typy jednostek redakcyjnych wg ZTP (kolejność = głębokość)."""
    ART = "art"        # artykuł (ustawa) / § w rozporządzeniu
    PAR = "par"        # § w kodeksach (art. 70 § 6)
    UST = "ust"        # ustęp
    PKT = "pkt"        # punkt
    LIT = "lit"        # litera
    TIR = "tir"        # tiret
    TIR2 = "tir2"      # podwójne tiret
    ZAL = "zal"        # załącznik do ustawy (poziom artykułu)
    IN = "in"          # granica adresu zagnieżdżonego: dalej jednostki treści punktu ustawy zmieniającej (§ 91 ZTP)

    @property
    def depth(self) -> int:
        if self in (UnitType.ZAL, UnitType.IN):
            return 0
        return list(UnitType).index(self)


UNIT_LABEL = {
    UnitType.ART: "art.", UnitType.PAR: "§", UnitType.UST: "ust.",
    UnitType.PKT: "pkt", UnitType.LIT: "lit.", UnitType.TIR: "tiret",
    UnitType.TIR2: "podwójne tiret", UnitType.ZAL: "załącznik nr", UnitType.IN: "→",
}


@dataclass(frozen=True)
class Seg:
    """Jeden segment adresu, np. ('ust', '1g'). Indeks górny: '5[1]'."""
    type: UnitType
    num: str

    def __str__(self) -> str:
        return f"{UNIT_LABEL[self.type]} {self.num}"


@dataclass(frozen=True)
class Address:
    """Pełny adres jednostki w akcie: art. 30h ust. 1 pkt 2 lit. a."""
    segs: tuple[Seg, ...] = ()

    def child(self, seg: Seg) -> "Address":
        return Address(self.segs + (seg,))

    def extend(self, other: "Address") -> "Address":
        return Address(self.segs + other.segs)

    @property
    def last(self) -> Optional[Seg]:
        return self.segs[-1] if self.segs else None

    def parent(self) -> "Address":
        return Address(self.segs[:-1])

    def __str__(self) -> str:
        return " ".join(str(s) for s in self.segs) or "(akt)"

    def key(self) -> str:
        """Stabilny klucz do bazy / URL: art-30h/ust-1."""
        return "/".join(f"{s.type.value}-{s.num}" for s in self.segs)


# ---------------------------------------------------------------- drzewo aktu

@dataclass
class Unit:
    seg: Optional[Seg]                 # None dla korzenia
    text: str = ""                     # treść własna (lub wprowadzenie do wyliczenia)
    children: list["Unit"] = field(default_factory=list)
    tail: str = ""                     # część wspólna (po wyliczeniu)
    repealed: bool = False
    heading: list[str] = field(default_factory=list)   # nagłówki przed jednostką: 'Rozdział 6 | Tytuł'

    def find(self, seg: Seg) -> Optional["Unit"]:
        for c in self.children:
            if c.seg == seg:
                return c
        return None

    def index_of(self, seg: Seg) -> int:
        for i, c in enumerate(self.children):
            if c.seg == seg:
                return i
        return -1


@dataclass
class Version:
    """Stan aktu ("commit"). source: consolidated | reconstructed | original."""
    act_eli: str                       # np. 'DU/1991/350' (akt pierwotny)
    valid_from: Optional[date]
    root: Unit
    source: str
    parent: Optional[str] = None       # hash poprzedniej wersji
    applied: list[str] = field(default_factory=list)   # ELI aktów zmieniających
    consolidated_eli: Optional[str] = None             # np. 'DU/2026/592'

    def hash(self) -> str:
        from .tree import render
        h = hashlib.sha256(render(self.root).encode("utf-8")).hexdigest()
        return h[:12]


# ---------------------------------------------------------------- operacje

class OpKind(str, Enum):
    REPLACE_UNIT = "replace_unit"      # „… otrzymuje brzmienie:”
    INSERT_UNIT = "insert_unit"        # „po … dodaje się … w brzmieniu:” / „dodaje się …”
    REPEAL_UNIT = "repeal_unit"        # „uchyla się …”
    REPLACE_TEXT = "replace_text"      # „wyrazy „A” zastępuje się wyrazami „B””
    DELETE_TEXT = "delete_text"        # „skreśla się wyrazy „A””
    INSERT_TEXT = "insert_text"        # „po wyrazach „A” dodaje się wyrazy „B””
    REPLACE_PUNCT = "replace_punct"    # „kropkę zastępuje się średnikiem”
    RENUMBER = "renumber"              # „dotychczasową treść oznacza się jako ust. 1”


@dataclass
class Operation:
    kind: OpKind
    target: Address                    # jednostka, której dotyczy zmiana
    old: Optional[str] = None          # wyrazy zastępowane / skreślane / kotwica
    new: Optional[str] = None          # nowe wyrazy albo nowe brzmienie (surowy tekst)
    after: Optional[Address] = None    # dla INSERT_UNIT: po jakiej jednostce
    new_units: list[Seg] = field(default_factory=list)  # dodawane oznaczenia
    scope: Optional[str] = None        # 'zdanie drugie', 'wprowadzenie do wyliczenia'
    all_forms: bool = False            # „użyte w różnej liczbie i przypadku”
    source_ref: str = ""               # np. 'Art. 1 pkt 3 lit. b tiret drugie'
    source_text: str = ""              # dosłowna formuła (do audytu)
    confidence: float = 1.0            # 1.0 reguła; <1.0 LLM
    parser: str = "rules"              # rules | llm
    rule: str = ""                     # nazwa reguły parsera, która wytworzyła operację (docs/reguly.md)
    effective_from: Optional[str] = None

    def to_json(self) -> dict:
        d = asdict(self)
        d["kind"] = self.kind.value
        d["target"] = str(self.target)
        d["after"] = str(self.after) if self.after else None
        d["new_units"] = [str(s) for s in self.new_units]
        return d


@dataclass
class AmendingAct:
    """Ustawa zmieniająca: dla każdego zmienianego aktu lista operacji."""
    title: str
    targets: dict[str, list[Operation]] = field(default_factory=dict)  # klucz: cytat Dz.U.
    entry_into_force: Optional[str] = None
    target_refs: dict[str, list[str]] = field(default_factory=dict)    # klucz -> ["Art. 1", …]
    patched_by: list[dict] = field(default_factory=list)  # ustawy, które zmieniły tę ustawę przed jej wejściem w życie


# ---------------------------------------------------------------- PR / proces

class PRState(str, Enum):
    DRAFT = "draft"            # prekonsultacje / RCL
    OPEN = "open"              # wniesiony do Sejmu
    APPROVED = "approved"      # uchwalony, czeka na podpis
    CHANGES_REQUESTED = "changes_requested"  # poprawki Senatu / weto
    MERGED = "merged"          # podpisany i ogłoszony
    CLOSED = "closed"          # odrzucony / weto nieodrzucone / porzucony
    SUPERSEDED = "superseded"  # zastąpiony innym projektem


@dataclass
class Vote:
    yes: int
    no: int
    abstain: int
    not_participating: int
    majority_rule: str = "simple"       # simple | absolute | three_fifths
    sitting: Optional[int] = None
    number: Optional[int] = None
    url: Optional[str] = None

    def passed(self, seats: int = 460) -> bool:
        if self.majority_rule == "simple":
            return self.yes > self.no
        if self.majority_rule == "absolute":
            return self.yes > (self.yes + self.no + self.abstain) / 2
        if self.majority_rule == "three_fifths":
            return self.yes >= 0.6 * (self.yes + self.no + self.abstain)
        raise ValueError(self.majority_rule)


@dataclass
class Stage:
    """Etap procesu = zdarzenie review."""
    date: Optional[str]
    kind: str                     # SejmReading, CommitteeReport, SenatePosition, Veto ...
    actor: str                    # Sejm, Komisja FPB, Senat, Prezydent
    review: str                   # opened | comment | approve | request_changes | merge | close
    summary: str
    print_no: Optional[str] = None
    vote: Optional[Vote] = None
    source: str = "api.sejm.gov.pl"


@dataclass
class PullRequest:
    id: str                       # 'sejm/10/3293'
    title: str
    author: str
    base: list[str]               # ELI wersji bazowych, np. 'DU/2026/592'
    state: PRState
    stages: list[Stage] = field(default_factory=list)
    supersedes: list[str] = field(default_factory=list)
    superseded_by: Optional[str] = None
    amending_act: Optional[AmendingAct] = None

    def to_json(self) -> str:
        def conv(o):
            if isinstance(o, Enum):
                return o.value
            if hasattr(o, "__dataclass_fields__"):
                return {k: conv(v) for k, v in asdict(o).items()}
            if isinstance(o, dict):
                return {k: conv(v) for k, v in o.items()}
            if isinstance(o, list):
                return [conv(v) for v in o]
            return o
        d = conv(self)
        d.pop("amending_act", None)
        return json.dumps(d, ensure_ascii=False, indent=2)
