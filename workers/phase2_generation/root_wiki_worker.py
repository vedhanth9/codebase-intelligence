"""
Root Wiki Worker — Phase 2 generation.

Generates the top-level instruction file that acts as a ROUTER:
  - Architecture overview (LLM-generated from all module data)
  - Intent-based routing table (what to read based on developer task)
  - Module index (links to all MODULE_WIKI.md files)
  - Hotspot warnings
  - Hidden coupling pairs
  - Active architectural decisions
  - Ownership & bus factor risks
  - Central files by dependency analysis

This file becomes CLAUDE.md, copilot-instructions.md, and AGENTS.md.
"""

from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path

import jinja2

from llm_client import LLMClient
from models.decision_models import DecisionIntelligence
from models.doc_models import (
    FreshnessScore,
    FreshnessStatus,
    WikiPage,
    WikiPageType,
)
from models.git_models import GitIntelligence
from models.graph_models import GraphIntelligence


SYSTEM_PROMPT = """You are a senior software architect writing a concise architecture overview.
This document will be read by AI coding agents (Claude Code, GitHub Copilot, OpenAI Codex)
at the START of every coding session.

Rules:
- Be extremely concise — every token costs money.
- Focus on architecture, not implementation details.
- Describe the application's purpose, structure, and key patterns in 3-5 paragraphs.
- Mention the tech stack, entry points, and how modules connect.
- Do NOT invent functionality — only describe what the data shows.
- Write for a senior engineer who has never seen this codebase.
"""


class RootWikiWorker:
    """Generates the root instruction file (CLAUDE.md / copilot-instructions.md / AGENTS.md)."""

    def __init__(
        self,
        repo_path: str,
        llm: LLMClient,
        graph: GraphIntelligence,
        git_intel: GitIntelligence,
        decision_intel: DecisionIntelligence,
        module_pages: list[WikiPage],
        template_dir: str,
    ):
        self.repo_path = Path(repo_path).resolve()
        self.repo_name = self.repo_path.name
        self.llm = llm
        self.graph = graph
        self.git_intel = git_intel
        self.decision_intel = decision_intel
        self.module_pages = module_pages

        loader = jinja2.FileSystemLoader(template_dir)
        self.env = jinja2.Environment(loader=loader, trim_blocks=True, lstrip_blocks=True)

    def generate(self, feedback: str = "") -> WikiPage:
        """Generate the root instruction file.

        Args:
            feedback: evaluator feedback from a previous attempt (empty on first try)
        """
        # ── Ask LLM for architecture overview ─────────────────────
        architecture_overview = self._llm_architecture_overview(feedback=feedback)

        # ── Build tech stack string ───────────────────────────────
        tech_stack = ", ".join(
            f"{lang} ({count})"
            for lang, count in sorted(
                self.graph.languages.items(), key=lambda x: -x[1]
            )
        )

        # ── Build module index ────────────────────────────────────
        modules_data = []
        for page in self.module_pages:
            # Find matching community
            community = None
            for c in self.graph.communities:
                if any(f in page.source_files for f in c.files):
                    community = c
                    break

            modules_data.append({
                "name": page.title.replace(" Module", ""),
                "wiki_path": page.target_path,
                "file_count": len(page.source_files),
                "central_file": community.central_file if community else "—",
                "description": self._module_one_liner(page),
            })

        # ── Hotspots with owner info ──────────────────────────────
        hotspots = self.git_intel.hotspots[:10]
        for h in hotspots:
            own = self.git_intel.ownership.get(h.file_path)
            h.primary_owner = own.top_owner if own else ""

        # ── Co-change pairs (hidden coupling only) ────────────────
        hidden_coupling = [
            c for c in self.git_intel.co_change_pairs if not c.has_import_link
        ][:10]

        # ── Decisions ─────────────────────────────────────────────
        active_decisions = self.decision_intel.decisions[:15]

        # ── Ownership risks ──────────────────────────────────────
        ownership_risks = [
            o for o in self.git_intel.ownership.values() if o.is_bus_factor_risk
        ][:10]

        # ── Freshness ─────────────────────────────────────────────
        now = datetime.now(timezone.utc)

        # Find the actual last code change date across the entire repo
        last_code_change = None
        for file_date in self.git_intel.file_last_commit.values():
            if last_code_change is None or file_date > last_code_change:
                last_code_change = file_date

        freshness = FreshnessScore(
            status=FreshnessStatus.FRESH,
            last_doc_update=now,
            last_code_change=last_code_change or now,
        )

        # ── Render template ───────────────────────────────────────
        template = self.env.get_template("root_instruction.md.j2")
        content = template.render(
            freshness_header=freshness.to_header(),
            repo_name=self.repo_name,
            generated_date=now.strftime("%Y-%m-%d %H:%M UTC"),
            architecture_overview=architecture_overview,
            tech_stack=tech_stack,
            total_files=self.graph.total_files,
            total_symbols=self.graph.total_symbols,
            modules=modules_data,
            hotspots=hotspots,
            co_changes=hidden_coupling,
            decisions=active_decisions,
            ungoverned_hotspots=self.decision_intel.ungoverned_hotspots[:10],
            ownership_risks=ownership_risks,
            central_files=self.graph.central_files[:10],
            languages=self.graph.languages,
        )

        return WikiPage(
            page_type=WikiPageType.ROOT,
            title=f"{self.repo_name} Codebase Intelligence",
            content=content,
            target_path="CLAUDE.md",
            source_files=list(self.graph.files.keys()),
            freshness=freshness,
        )

    def _llm_architecture_overview(self, feedback: str = "") -> str:
        """Ask the LLM to write a concise architecture overview."""
        module_summaries = "\n".join(
            f"  - {c.name}: {len(c.files)} files, central file: {c.central_file}"
            for c in self.graph.communities
        )
        hotspot_list = "\n".join(
            f"  - {h.file_path} (churn={h.churn_count}, complexity={h.complexity_score})"
            for h in self.git_intel.hotspots[:5]
        )
        decision_list = "\n".join(
            f"  - {d.summary}" for d in self.decision_intel.decisions[:10]
        )

        # Build evaluator feedback section if this is a retry
        feedback_section = ""
        if feedback:
            feedback_section = f"""

IMPORTANT — EVALUATOR FEEDBACK FROM PREVIOUS ATTEMPT:
{feedback}
Address ALL of the above issues in this attempt.
"""

        prompt = f"""Write a concise architecture overview for the "{self.repo_name}" codebase.

Data:
- Languages: {self.graph.languages}
- Total files: {self.graph.total_files}, Total symbols: {self.graph.total_symbols}
- Modules detected:
{module_summaries}

- Top hotspots (high churn × complexity):
{hotspot_list}

- Architectural decisions found:
{decision_list}

- Most central files (by PageRank): {', '.join(self.graph.central_files[:5])}
- Git history: {self.git_intel.total_commits_analyzed} commits analyzed ({self.git_intel.analysis_period})
{feedback_section}
Write 3-5 paragraphs. Focus on: what the application does, how it's structured,
what patterns it uses, and where the main entry points are. Be precise.
"""

        response = self.llm.generate(prompt=prompt, system=SYSTEM_PROMPT, max_tokens=1500)
        return response.content.strip()

    def _module_one_liner(self, page: WikiPage) -> str:
        """Extract a one-line description from a module wiki page."""
        lines = page.content.split("\n")
        for line in lines:
            stripped = line.strip()
            # Find the first real content line after the overview header
            if (
                stripped
                and not stripped.startswith("#")
                and not stripped.startswith("<!--")
                and not stripped.startswith("|")
                and not stripped.startswith("-")
                and len(stripped) > 20
            ):
                # Truncate to a reasonable length
                if len(stripped) > 100:
                    return stripped[:97] + "..."
                return stripped
        return "—"
