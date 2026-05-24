"""
Git Worker — Phase 1 analysis.

Mines the last N commits (configurable) for behavioral signals:
  1. Hotspots — files with high churn × high complexity
  2. Ownership — per-author ownership percentages via git blame
  3. Co-change pairs — files that change together without import links
  4. Bus factor — files where >80% knowledge sits with one person
  5. Significant commits — last 10 meaningful commit messages per file

All signals are impossible to derive from static analysis alone.
"""

from __future__ import annotations

from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path

from config import AnalysisConfig
from models.git_models import (
    CoChangePair,
    FileOwnership,
    GitIntelligence,
    Hotspot,
    SignificantCommit,
)
from models.graph_models import GraphIntelligence


# Commit messages to skip (not meaningful)
SKIP_PATTERNS = [
    "merge", "merging", "merged",
    "bump", "update dependency", "update dependencies",
    "lint", "linting", "format", "formatting",
    "chore:", "chore(",
    "wip", "work in progress",
    "fix typo", "typos",
    "initial commit",
]


class GitWorker:
    """Mines git history for behavioral codebase signals."""

    def __init__(self, repo_path: str, config: AnalysisConfig, graph: GraphIntelligence):
        self.repo_path = Path(repo_path).resolve()
        self.config = config
        self.graph = graph

    def _git(self, *args: str) -> str:
        """Run a git command and return stdout."""
        import subprocess
        result = subprocess.run(
            ["git", *args],
            cwd=str(self.repo_path),
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=120,
        )
        return result.stdout

    def run(self) -> GitIntelligence:
        """Execute the full git analysis pipeline."""
        # Check if it's a git repo
        git_dir = self.repo_path / ".git"
        if not git_dir.exists():
            print("  [Git] Not a git repository — skipping git intelligence")
            return GitIntelligence()

        # ── Step 1: Read commit history ───────────────────────────
        print(f"  [Git] Analyzing last {self.config.git_commit_limit} commits...")
        commits_data = self._read_commits()
        total_commits = len(commits_data)

        if total_commits == 0:
            print("  [Git] No commits found")
            return GitIntelligence()

        # Determine analysis period
        dates = [c["date"] for c in commits_data if c.get("date")]
        period = ""
        if dates:
            oldest = min(dates).strftime("%Y-%m-%d")
            newest = max(dates).strftime("%Y-%m-%d")
            period = f"{oldest} to {newest}"

        # ── Step 2: Compute churn (commits per file) ─────────────
        print("  [Git] Computing file churn...")
        churn: Counter[str] = Counter()
        for commit in commits_data:
            for f in commit["files"]:
                churn[f] += 1

        # ── Step 3: Build hotspots ────────────────────────────────
        print("  [Git] Identifying hotspots...")
        hotspots = self._compute_hotspots(churn)

        # ── Step 4: Compute ownership via blame ──────────────────
        print("  [Git] Computing ownership (git blame)...")
        ownership = self._compute_ownership()

        # ── Step 5: Find co-change pairs ─────────────────────────
        print("  [Git] Finding co-change pairs...")
        co_changes = self._compute_co_changes(commits_data, churn)

        # ── Step 6: Extract significant commits ──────────────────
        print("  [Git] Extracting significant commits...")
        sig_commits = self._extract_significant_commits(commits_data)

        # ── Step 7: Compute last commit date per file ─────────────
        file_last_commit: dict[str, datetime] = {}
        for commit in commits_data:
            commit_date = commit.get("date")
            if not commit_date:
                continue
            for f in commit["files"]:
                if f not in file_last_commit or commit_date > file_last_commit[f]:
                    file_last_commit[f] = commit_date

        print(f"  [Git] Complete: {len(hotspots)} hotspots, "
              f"{len(co_changes)} co-change pairs, {total_commits} commits analyzed")

        return GitIntelligence(
            hotspots=hotspots,
            ownership=ownership,
            co_change_pairs=co_changes,
            significant_commits=sig_commits,
            file_last_commit=file_last_commit,
            total_commits_analyzed=total_commits,
            analysis_period=period,
        )

    def _read_commits(self) -> list[dict]:
        """Read the last N commits and extract files changed per commit."""
        commits_data = []
        try:
            log_output = self._git(
                "log", f"--max-count={self.config.git_commit_limit}",
                "--format=%H%x00%s%x00%an%x00%aI",
                "--name-only",
            )

            if not log_output.strip():
                return []

            # Parse line by line: lines with \x00 are commit info,
            # non-blank lines after that are file paths
            current_commit = None
            for line in log_output.split("\n"):
                stripped = line.strip()
                if not stripped:
                    continue

                if "\x00" in stripped:
                    # Save previous commit
                    if current_commit:
                        commits_data.append(current_commit)

                    # Parse new commit info
                    parts = stripped.split("\x00")
                    if len(parts) < 4:
                        current_commit = None
                        continue

                    try:
                        date = datetime.fromisoformat(parts[3])
                    except Exception:
                        date = None

                    current_commit = {
                        "hash": parts[0][:8],
                        "message": parts[1],
                        "author": parts[2],
                        "date": date,
                        "files": [],
                        "all_files": [],
                    }
                elif current_commit is not None:
                    # This is a file path
                    current_commit["all_files"].append(stripped)
                    if stripped in self.graph.files:
                        current_commit["files"].append(stripped)

            # Don't forget the last commit
            if current_commit:
                commits_data.append(current_commit)

        except Exception as e:
            print(f"  [Git] Warning: error reading commits: {e}")

        return commits_data

    def _compute_hotspots(self, churn: Counter) -> list[Hotspot]:
        """
        Hotspot = high churn × high complexity.
        Flag files in the top percentile.
        """
        if not churn:
            return []

        # Compute hotspot scores
        scored: list[Hotspot] = []
        max_churn = max(churn.values()) if churn else 1

        for path, count in churn.items():
            if path not in self.graph.files:
                continue

            file_node = self.graph.files[path]
            norm_churn = count / max_churn
            norm_complexity = min(file_node.complexity_score / 50, 1.0)  # normalize
            hotspot_score = round(norm_churn * norm_complexity, 4)

            scored.append(Hotspot(
                file_path=path,
                churn_count=count,
                complexity_score=file_node.complexity_score,
                hotspot_score=hotspot_score,
            ))

        # Sort by hotspot score and flag top percentile
        scored.sort(key=lambda h: h.hotspot_score, reverse=True)
        threshold_idx = max(1, len(scored) * (100 - self.config.hotspot_percentile) // 100)

        return scored[:threshold_idx]

    def _compute_ownership(self) -> dict[str, FileOwnership]:
        """Compute per-file ownership using git blame."""
        ownership: dict[str, FileOwnership] = {}

        for path in list(self.graph.files.keys()):
            abs_path = self.repo_path / path
            if not abs_path.exists():
                continue

            try:
                blame_output = self._git("blame", "--line-porcelain", path)
                author_lines: Counter[str] = Counter()
                total_lines = 0

                for line in blame_output.split("\n"):
                    if line.startswith("author "):
                        author = line[7:].strip()
                        author_lines[author] += 1
                        total_lines += 1

                if total_lines == 0:
                    continue

                # Convert to percentages
                owners = {
                    author: round(count / total_lines * 100, 1)
                    for author, count in author_lines.most_common()
                }

                top_author, top_pct = author_lines.most_common(1)[0]
                top_pct_float = round(top_pct / total_lines * 100, 1)

                # Bus factor: number of authors owning >5%
                significant_authors = sum(1 for pct in owners.values() if pct > 5)

                fo = FileOwnership(
                    file_path=path,
                    owners=owners,
                    bus_factor=significant_authors,
                    is_bus_factor_risk=top_pct_float >= self.config.bus_factor_threshold,
                    top_owner=top_author,
                    top_owner_pct=top_pct_float,
                )
                ownership[path] = fo

            except Exception:
                continue  # file might not exist in HEAD

        return ownership

    def _compute_co_changes(
        self,
        commits_data: list[dict],
        churn: Counter,
    ) -> list[CoChangePair]:
        """
        Find file pairs that frequently appear in the same commit.
        Filter to pairs that do NOT have an import link (hidden coupling).
        """
        # Build a set of known import edges for filtering
        import_edges: set[tuple[str, str]] = set()
        for edge in self.graph.edges:
            if edge.kind.value == "imports":
                import_edges.add((edge.source, edge.target))
                import_edges.add((edge.target, edge.source))

        # Count co-occurrences
        pair_counts: Counter[tuple[str, str]] = Counter()
        for commit in commits_data:
            files = sorted(set(commit["files"]))
            for i in range(len(files)):
                for j in range(i + 1, len(files)):
                    pair_counts[(files[i], files[j])] += 1

        # Filter: keep pairs above threshold and without import links
        co_changes: list[CoChangePair] = []
        for (a, b), count in pair_counts.most_common():
            if count < self.config.co_change_min_commits:
                break

            has_link = (a, b) in import_edges
            # Total commits touching either file
            total_either = max(churn.get(a, 0) + churn.get(b, 0), 1)
            confidence = round(count / total_either, 3)

            co_changes.append(CoChangePair(
                file_a=a,
                file_b=b,
                co_change_count=count,
                has_import_link=has_link,
                confidence=confidence,
            ))

        # Sort by co-change count descending, limit to top 50
        co_changes.sort(key=lambda c: c.co_change_count, reverse=True)
        return co_changes[:50]

    def _extract_significant_commits(
        self,
        commits_data: list[dict],
    ) -> dict[str, list[SignificantCommit]]:
        """Extract the last 10 meaningful commit messages per file."""
        file_commits: dict[str, list[SignificantCommit]] = defaultdict(list)

        for commit in commits_data:
            msg = commit["message"].lower()

            # Skip non-meaningful commits
            if any(pattern in msg for pattern in SKIP_PATTERNS):
                continue

            for path in commit["files"]:
                if len(file_commits[path]) >= 10:
                    continue

                file_commits[path].append(SignificantCommit(
                    file_path=path,
                    hash=commit["hash"],
                    message=commit["message"],
                    author=commit["author"],
                    date=commit.get("date"),
                ))

        return dict(file_commits)
