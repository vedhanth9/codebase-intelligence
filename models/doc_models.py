"""
Data models for Documentation Intelligence.

Represents generated wiki pages and their metadata:
  - WikiPage: a single generated documentation page
  - FreshnessScore: how current a doc page is relative to code changes
  - DocumentationIntelligence: the full set of generated docs
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from enum import Enum


class FreshnessStatus(Enum):
    FRESH = "FRESH"
    STALE = "STALE"
    UNKNOWN = "UNKNOWN"


class WikiPageType(Enum):
    ROOT = "root"                  # top-level repo overview + routing
    MODULE = "module"              # per-module documentation
    DECISION = "decision"          # architectural decision record


@dataclass
class FreshnessScore:
    status: FreshnessStatus = FreshnessStatus.UNKNOWN
    last_doc_update: datetime | None = None
    last_code_change: datetime | None = None

    def to_header(self) -> str:
        doc_date = self.last_doc_update.strftime("%Y-%m-%d") if self.last_doc_update else "unknown"
        code_date = (
            self.last_code_change.strftime("%Y-%m-%d") if self.last_code_change else "unknown"
        )
        return f"<!-- freshness: {self.status.value} | lastDocUpdate: {doc_date} | lastCodeChange: {code_date} -->"


@dataclass
class WikiPage:
    page_type: WikiPageType
    title: str
    content: str                   # full markdown content
    target_path: str               # where to write (relative to repo root)
    source_files: list[str] = field(default_factory=list)  # files this doc covers
    freshness: FreshnessScore = field(default_factory=FreshnessScore)
    evaluation_score: float = 0.0  # 0-10 from evaluator
    generation_attempts: int = 0


@dataclass
class DocumentationIntelligence:
    """Complete output of the documentation generation phase."""
    root_page: WikiPage | None = None
    module_pages: list[WikiPage] = field(default_factory=list)
    decision_pages: list[WikiPage] = field(default_factory=list)
    total_pages: int = 0
    avg_evaluation_score: float = 0.0
