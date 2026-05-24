"""
Decision Scanner — Phase 1 analysis.

Scans all source files for architectural decision markers:
  - WHY:        — explains why a design choice was made
  - DECISION:   — records a specific architectural decision
  - TRADEOFF:   — documents accepted trade-offs
  - ARCH:       — architectural notes
  - DESIGN:     — design rationale

Also cross-references with hotspots to identify ungoverned hotspots
(high-risk files with no recorded decisions).
"""

from __future__ import annotations

import re
from datetime import datetime, timezone
from pathlib import Path

from models.decision_models import (
    DECISION_MARKERS,
    Decision,
    DecisionIntelligence,
    DecisionSource,
    DecisionStatus,
)
from models.git_models import GitIntelligence
from models.graph_models import GraphIntelligence


class DecisionScanner:
    """Scans codebase for architectural decision markers."""

    def __init__(
        self,
        repo_path: str,
        graph: GraphIntelligence,
        git_intel: GitIntelligence,
    ):
        self.repo_path = Path(repo_path).resolve()
        self.graph = graph
        self.git_intel = git_intel

    def run(self) -> DecisionIntelligence:
        """Execute the decision scanning pipeline."""
        print("  [Decisions] Scanning for architectural decision markers...")

        decisions: list[Decision] = []
        decision_id = 0

        # ── Step 1: Scan source files for inline markers ─────────
        for path, file_node in self.graph.files.items():
            abs_path = self.repo_path / path
            if not abs_path.exists():
                continue

            try:
                content = abs_path.read_text(errors="replace")
            except Exception:
                continue

            lines = content.split("\n")
            for line_num, line in enumerate(lines, start=1):
                stripped = line.strip()

                for marker in DECISION_MARKERS:
                    # Check for marker in comments: // WHY:, # WHY:, /* WHY:, * WHY:
                    pattern = rf'(?://|#|\*|/\*)\s*{re.escape(marker)}\s*(.*)'
                    match = re.search(pattern, stripped, re.IGNORECASE)
                    if match:
                        decision_id += 1
                        raw_text = match.group(1).strip()

                        decisions.append(Decision(
                            id=f"DEC-{decision_id:03d}",
                            summary=self._make_summary(marker, raw_text),
                            rationale=raw_text,
                            source=DecisionSource.INLINE_COMMENT,
                            file_path=path,
                            line_number=line_num,
                            governed_files=[path],
                            captured_date=datetime.now(timezone.utc),
                            raw_text=f"{marker} {raw_text}",
                        ))
                        break  # only match one marker per line

        # ── Step 2: Extract decisions from significant commits ────
        for path, commits in self.git_intel.significant_commits.items():
            for commit in commits:
                msg = commit.message.lower()
                for marker in DECISION_MARKERS:
                    if marker.lower().rstrip(":") in msg:
                        decision_id += 1
                        decisions.append(Decision(
                            id=f"DEC-{decision_id:03d}",
                            summary=self._make_summary(marker, commit.message),
                            rationale=commit.message,
                            source=DecisionSource.COMMIT_MESSAGE,
                            file_path=path,
                            line_number=0,
                            governed_files=[path],
                            captured_date=commit.date,
                            raw_text=commit.message,
                        ))
                        break

        # ── Step 3: Find ungoverned hotspots ─────────────────────
        governed_files = set()
        for d in decisions:
            governed_files.update(d.governed_files)

        ungoverned_hotspots = [
            h.file_path for h in self.git_intel.hotspots
            if h.file_path not in governed_files
        ]

        # ── Step 4: Compute decision staleness ────────────────────
        # A decision is STALE if any of its governed files changed
        # AFTER the decision was captured.
        stale_count = 0
        for d in decisions:
            if not d.captured_date:
                continue

            # Find the most recent code change on any governed file
            latest_change = None
            for gf in d.governed_files:
                file_date = self.git_intel.file_last_commit.get(gf)
                if file_date and (latest_change is None or file_date > latest_change):
                    latest_change = file_date

            d.last_code_change_on_governed = latest_change

            if latest_change and latest_change > d.captured_date:
                d.status = DecisionStatus.STALE
                stale_count += 1

        print(f"  [Decisions] Complete: {len(decisions)} decisions found, "
              f"{stale_count} stale, {len(ungoverned_hotspots)} ungoverned hotspots")

        return DecisionIntelligence(
            decisions=decisions,
            ungoverned_hotspots=ungoverned_hotspots,
            total_decisions=len(decisions),
            stale_count=stale_count,
        )

    def _make_summary(self, marker: str, text: str) -> str:
        """Create a clean one-line summary from a decision marker."""
        clean = text.strip()
        # Truncate long text to one line
        if "\n" in clean:
            clean = clean.split("\n")[0]
        if len(clean) > 120:
            clean = clean[:117] + "..."

        prefix = marker.rstrip(":").capitalize()
        return f"[{prefix}] {clean}"
