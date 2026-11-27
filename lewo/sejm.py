"""Adapter api.sejm.gov.pl -> PullRequest.

Endpointy (kadencja 10):
  GET /sejm/term10/processes/{druk}          przebieg procesu (etapy, głosowania)
  GET /sejm/term10/prints/{druk}             druk (załączniki PDF/DOCX)
  GET /sejm/term10/processes/{druk}/attachment/{druk}_u3.pdf   tekst po III czytaniu
  GET /sejm/term10/votings/{posiedzenie}/{nr}                 głosowanie imienne
  GET /eli/acts/DU/{rok}/{poz}                metadane aktu, references (t.j., nowelizacje)
  GET /eli/acts/DU/{rok}/{poz}/text.html|text.pdf             tekst aktu
"""
from __future__ import annotations

import json
import urllib.request
from typing import Optional

from .model import PRState, PullRequest, Stage, Vote

API = "https://api.sejm.gov.pl"

# etap API -> (aktor, zdarzenie review w semantyce GitHub)
REVIEW_MAP = {
    "Start": ("Wnioskodawca", "opened"),
    "ReadingReferral": ("Marszałek Sejmu", "assign"),
    "SejmReading": ("Sejm", "comment"),
    "CommitteeReport": ("Komisja", "review_suggestions"),
    "CommitteeWork": ("Komisja", "review_suggestions"),
    "SenatePosition": ("Senat", "approve"),
    "ToPresident": ("Marszałek Sejmu", "ready_to_merge"),
    "Veto": ("Prezydent", "request_changes"),
    "PresidentSignature": ("Prezydent", "merge"),
    "Publication": ("RCL", "release"),
    "End": ("system", "end"),
}


def fetch(path: str) -> dict:
    with urllib.request.urlopen(API + path, timeout=30) as r:   # nosec - publiczne API
        return json.loads(r.read().decode("utf-8"))


def _vote(v: Optional[dict], sitting=None) -> Optional[Vote]:
    if not v:
        return None
    rule = {"SIMPLE_MAJORITY": "simple", "ABSOLUTE_MAJORITY": "absolute",
            "MAJORITY_THREE_FIFTHS": "three_fifths"}.get(v.get("majorityType", ""), "simple")
    return Vote(v.get("yes", 0), v.get("no", 0), v.get("abstain", 0), v.get("notParticipating", 0),
                rule, sitting, v.get("votingNumber"))


def _stages(raw: list[dict]) -> list[Stage]:
    out = []
    for st in raw:
        kind = st.get("stageType", "")
        actor, review = REVIEW_MAP.get(kind, ("?", "comment"))
        decision = (st.get("decision") or "").lower()
        if kind == "SenatePosition" and "poprawk" in decision and "bez" not in decision:
            review = "request_changes"
        if kind == "SejmReading" and "uchwalono" in decision:
            review = "approve"
        children = st.get("childStages") or st.get("children") or []
        vote = _vote(st.get("voting"), st.get("sittingNum"))
        for ch in children:      # głosowania bywają w etapach-dzieciach
            vote = vote or _vote(ch.get("voting"), ch.get("sittingNum"))
        if kind == "End" and not st.get("date"):
            continue             # „Uchwalono” bez daty – etap techniczny, mylący
        out.append(Stage(st.get("date"), kind, actor, review,
                         st.get("stageName", "") + (f" – {st['decision']}" if st.get("decision") else ""),
                         st.get("printNumber"), vote))
    return out


def to_pr(proc: dict, base: list[str]) -> PullRequest:
    stages = _stages(proc.get("stages", []))
    kinds = [s.kind for s in stages]
    if "Veto" in kinds:
        state = PRState.CHANGES_REQUESTED
    elif "Publication" in kinds or "PresidentSignature" in kinds:
        state = PRState.MERGED
    elif "ToPresident" in kinds:
        state = PRState.APPROVED
    else:
        state = PRState.OPEN
    return PullRequest(id=f"sejm/{proc.get('term', 10)}/{proc['number']}", title=proc["title"],
                       author="Rada Ministrów" if proc.get("rclNum") or "Rządowy" in proc["title"] else "?",
                       base=base, state=state, stages=stages)


def veto_override_threshold(present: int) -> int:
    """Art. 122 ust. 5 Konstytucji: 3/5 głosów w obecności co najmniej połowy posłów."""
    import math
    return math.ceil(0.6 * present)
