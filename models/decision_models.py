"""
Data models for Decision Intelligence.

Represents architectural decisions captured from code:
  - Decision: a single architectural decision
  - DecisionIntelligence: the full set of captured decisions
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from enum import Enum


class DecisionSource(Enum):
    INLINE_COMMENT = "inline_comment"   # # WHY:, # DECISION:, # TRADEOFF:
    COMMIT_MESSAGE = "commit_message"   # extracted from significant commits
    MANUAL = "manual"                   # explicitly recorded


class DecisionStatus(Enum):
    ACTIVE = "active"
    STALE = "stale"                     # governed code changed significantly
    SUPERSEDED = "superseded"


# Markers we scan for in source code
DECISION_MARKERS = [
    "WHY:",
    "DECISION:",
    "TRADEOFF:",
    "TRADE-OFF:",
    "ARCHITECTURAL:",
    "ARCH:",
    "DESIGN:",
]


@dataclass
class Decision:
    id: str                             # e.g. "DEC-001"
    summary: str                        # one-line summary
    rationale: str                      # full explanation
    source: DecisionSource
    file_path: str                      # file where the decision was found/applies
    line_number: int = 0
    governed_files: list[str] = field(default_factory=list)  # files this decision covers
    status: DecisionStatus = DecisionStatus.ACTIVE
    captured_date: datetime | None = None
    last_code_change_on_governed: datetime | None = None
    raw_text: str = ""                  # original comment/commit text


@dataclass
class DecisionIntelligence:
    """Complete output of the Decision Scanner."""
    decisions: list[Decision] = field(default_factory=list)
    ungoverned_hotspots: list[str] = field(default_factory=list)  # hotspot files with no decisions
    total_decisions: int = 0
    stale_count: int = 0
