"""
Data models for Git Intelligence.

Represents behavioral signals mined from git history:
  - Hotspot: high churn × high complexity files
  - FileOwnership: per-author ownership percentages
  - CoChangePair: files that change together without import links
  - SignificantCommit: meaningful commit messages per file
  - GitIntelligence: the full git analysis result
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime


@dataclass
class Hotspot:
    file_path: str
    churn_count: int               # number of commits touching this file
    complexity_score: float        # from graph analysis
    hotspot_score: float = 0.0     # churn × complexity (normalized)
    primary_owner: str = ""


@dataclass
class FileOwnership:
    file_path: str
    owners: dict[str, float] = field(default_factory=dict)   # author → percentage (0-100)
    bus_factor: int = 0            # number of authors owning >5%
    is_bus_factor_risk: bool = False  # True if one author >80%
    top_owner: str = ""
    top_owner_pct: float = 0.0


@dataclass
class CoChangePair:
    file_a: str
    file_b: str
    co_change_count: int           # how many commits they appear together in
    has_import_link: bool = False   # True if there's an import edge in the graph
    confidence: float = 0.0        # co_change_count / total_commits_touching_either


@dataclass
class SignificantCommit:
    file_path: str
    hash: str
    message: str
    author: str
    date: datetime | None = None


@dataclass
class GitIntelligence:
    """Complete output of the Git Worker."""
    hotspots: list[Hotspot] = field(default_factory=list)
    ownership: dict[str, FileOwnership] = field(default_factory=dict)  # path → ownership
    co_change_pairs: list[CoChangePair] = field(default_factory=list)
    significant_commits: dict[str, list[SignificantCommit]] = field(
        default_factory=dict
    )  # path → commits
    file_last_commit: dict[str, datetime] = field(
        default_factory=dict
    )  # path → date of last commit touching this file
    total_commits_analyzed: int = 0
    analysis_period: str = ""      # e.g. "2024-01-15 to 2025-05-23"
