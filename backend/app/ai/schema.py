"""The shape every investigation must produce, whichever engine wrote it."""
from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Claim(Strict):
    statement: str
    evidence: list[str]  # evidence keys such as "E3"


class Cause(Strict):
    title: str
    explanation: str
    confidence: Literal["low", "medium", "high"]
    supporting: list[Claim]
    contradicting: list[Claim]


class Action(Strict):
    step: str
    kind: Literal["verify", "corrective"]
    rationale: str


class Findings(Strict):
    conclusion: Literal["probable_cause", "candidate_causes", "insufficient_evidence"]
    summary: str
    immediate_explanation: Claim | None
    observed_facts: list[Claim]
    causes: list[Cause]
    unknowns: list[str]
    actions: list[Action]
