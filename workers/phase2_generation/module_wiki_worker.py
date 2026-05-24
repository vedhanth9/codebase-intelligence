"""
Module Wiki Worker — Phase 2 generation.

For each detected module (community), generates a MODULE_WIKI.md that covers:
  - What the module does and why
  - Key files with their purpose and centrality
  - Key classes and functions with descriptions
  - Dependencies (imports from / imported by)
  - Hotspots, co-change pairs, decisions, ownership risks
  - Recent meaningful changes

Uses the LLM to synthesize human-readable descriptions from structured data.
The output is validated by the Evaluator before being accepted.
"""

from __future__ import annotations

from pathlib import Path

import jinja2

from llm_client import LLMClient
from models.decision_models import DecisionIntelligence
from models.doc_models import FreshnessScore, FreshnessStatus, WikiPage, WikiPageType
from models.git_models import GitIntelligence
from models.graph_models import GraphIntelligence, ModuleCommunity, SymbolKind


SYSTEM_PROMPT = """You are a senior software architect writing internal documentation.
Your job is to explain code modules clearly so that both human engineers and AI coding agents
can understand what the code does, why it exists, and how it connects to the rest of the system.

Rules:
- Be concise but complete. No filler.
- Explain the "why" not just the "what".
- Mention design patterns used (e.g. Factory, Observer, Repository).
- Call out non-obvious behavior or gotchas.
- Use technical language appropriate for senior engineers.
- Do NOT invent functionality — only describe what the data shows.
"""


class ModuleWikiWorker:
    """Generates a MODULE_WIKI.md for a single module."""

    def __init__(
        self,
        repo_path: str,
        llm: LLMClient,
        graph: GraphIntelligence,
        git_intel: GitIntelligence,
        decision_intel: DecisionIntelligence,
        template_dir: str,
    ):
        self.repo_path = Path(repo_path).resolve()
        self.llm = llm
        self.graph = graph
        self.git_intel = git_intel
        self.decision_intel = decision_intel

        loader = jinja2.FileSystemLoader(template_dir)
        self.env = jinja2.Environment(loader=loader, trim_blocks=True, lstrip_blocks=True)

    def generate(self, module: ModuleCommunity, feedback: str = "") -> WikiPage:
        """
        Generate a MODULE_WIKI.md for a single module.
        Returns a WikiPage ready for evaluation.

        Args:
            module: the community/module to document
            feedback: evaluator feedback from a previous attempt (empty on first try)
        """
        # ── Gather structured data for this module ────────────────
        module_files = [
            self.graph.files[f] for f in module.files if f in self.graph.files
        ]
        module_symbols = [
            s for s in self.graph.symbols
            if s.file_path in module.files and s.kind != SymbolKind.IMPORT
        ]
        module_hotspots = [
            h for h in self.git_intel.hotspots if h.file_path in module.files
        ]
        module_co_changes = [
            c for c in self.git_intel.co_change_pairs
            if c.file_a in module.files or c.file_b in module.files
        ]
        module_decisions = [
            d for d in self.decision_intel.decisions if d.file_path in module.files
        ]
        module_ownership = {
            path: own for path, own in self.git_intel.ownership.items()
            if path in module.files
        }

        # ── Ask LLM to generate overview + file purposes ─────────
        overview, file_purposes, symbol_descriptions = self._llm_describe_module(
            module, module_files, module_symbols, feedback=feedback
        )

        # ── Compute dependencies ─────────────────────────────────
        imports_from, imported_by = self._compute_deps(module)

        # ── Build template context ────────────────────────────────
        key_files = []
        for fn in sorted(module_files, key=lambda f: f.pagerank, reverse=True)[:15]:
            owner = module_ownership.get(fn.path)
            key_files.append({
                "path": fn.path,
                "purpose": file_purposes.get(fn.path, "—"),
                "centrality": f"{fn.pagerank:.4f}",
                "owner": owner.top_owner if owner else "—",
            })

        key_symbols = []
        for sym in sorted(module_symbols, key=lambda s: s.name)[:20]:
            key_symbols.append({
                "name": sym.name,
                "kind": sym.kind.value,
                "description": symbol_descriptions.get(sym.name, "—"),
            })

        # Hotspots with owner info
        for h in module_hotspots:
            own = module_ownership.get(h.file_path)
            h.primary_owner = own.top_owner if own else "—"

        ownership_risks = [
            o for o in module_ownership.values() if o.is_bus_factor_risk
        ]

        # Significant commits (flatten, deduplicate, limit)
        sig_commits = []
        for path in module.files:
            for c in self.git_intel.significant_commits.get(path, [])[:3]:
                sig_commits.append(c)
        sig_commits = sig_commits[:10]

        # ── Compute freshness ─────────────────────────────────────
        from datetime import datetime, timezone
        now = datetime.now(timezone.utc)

        # Find the actual last code change date across all files in this module
        last_code_change = None
        for f in module.files:
            file_date = self.git_intel.file_last_commit.get(f)
            if file_date and (last_code_change is None or file_date > last_code_change):
                last_code_change = file_date

        # At generation time, doc is fresh (we're generating it now).
        # On future re-runs, if lastCodeChange > lastDocUpdate → STALE.
        freshness = FreshnessScore(
            status=FreshnessStatus.FRESH,
            last_doc_update=now,
            last_code_change=last_code_change or now,
        )

        # ── Render template ───────────────────────────────────────
        template = self.env.get_template("module_wiki.md.j2")
        content = template.render(
            freshness_header=freshness.to_header(),
            module_name=module.name,
            overview=overview,
            key_files=key_files,
            key_symbols=key_symbols,
            imports_from=sorted(imports_from),
            imported_by=sorted(imported_by),
            hotspots=module_hotspots,
            co_changes=module_co_changes[:5],
            decisions=module_decisions,
            ownership_risks=ownership_risks,
            significant_commits=sig_commits,
        )

        # ── Determine output path ────────────────────────────────
        wiki_path = f"{module.name}/MODULE_WIKI.md"

        return WikiPage(
            page_type=WikiPageType.MODULE,
            title=f"{module.name} Module",
            content=content,
            target_path=wiki_path,
            source_files=module.files,
            freshness=freshness,
        )

    def _llm_describe_module(
        self,
        module: ModuleCommunity,
        files: list,
        symbols: list,
        feedback: str = "",
    ) -> tuple[str, dict[str, str], dict[str, str]]:
        """
        Ask the LLM to generate:
          1. A 2-4 paragraph overview of the module
          2. A one-line purpose for each key file
          3. A one-line description for each key symbol
        """
        # Build a structured summary of what we know
        file_list = "\n".join(
            f"  - {f.path} ({f.language}, {f.lines_of_code} lines, "
            f"complexity={f.complexity_score})"
            for f in files[:30]
        )
        symbol_list = "\n".join(
            f"  - {s.name} ({s.kind.value}) in {s.file_path}"
            for s in symbols[:40]
        )

        # Read a sample of actual code for context (first 80 lines of central file)
        code_sample = ""
        central_path = self.repo_path / module.central_file
        if central_path.exists():
            try:
                lines = central_path.read_text(errors="replace").split("\n")[:80]
                code_sample = f"\nSample code from {module.central_file}:\n```\n"
                code_sample += "\n".join(lines) + "\n```"
            except Exception:
                pass

        # Build evaluator feedback section if this is a retry
        feedback_section = ""
        if feedback:
            feedback_section = f"""

IMPORTANT — EVALUATOR FEEDBACK FROM PREVIOUS ATTEMPT:
{feedback}
Address ALL of the above issues in this attempt.
"""

        prompt = f"""Analyze this module and provide documentation.

Module: {module.name}
Files ({len(files)} total):
{file_list}

Symbols ({len(symbols)} total):
{symbol_list}
{code_sample}
{feedback_section}
Respond in EXACTLY this format (no markdown fences, no extra text):

OVERVIEW:
<2-4 paragraphs explaining what this module does, why it exists, and how it fits into the larger application>

FILE_PURPOSES:
<file_path>: <one-line purpose>
<file_path>: <one-line purpose>
...

SYMBOL_DESCRIPTIONS:
<symbol_name>: <one-line description>
<symbol_name>: <one-line description>
...
"""

        response = self.llm.generate(prompt=prompt, system=SYSTEM_PROMPT, max_tokens=3000)
        return self._parse_llm_response(response.content, files, symbols)

    def _parse_llm_response(
        self,
        text: str,
        files: list,
        symbols: list,
    ) -> tuple[str, dict[str, str], dict[str, str]]:
        """Parse the structured LLM response into overview, file purposes, symbol descriptions."""
        overview = ""
        file_purposes: dict[str, str] = {}
        symbol_descriptions: dict[str, str] = {}

        current_section = ""
        overview_lines: list[str] = []

        for line in text.split("\n"):
            stripped = line.strip()

            if stripped.startswith("OVERVIEW:"):
                current_section = "overview"
                continue
            elif stripped.startswith("FILE_PURPOSES:"):
                current_section = "file_purposes"
                continue
            elif stripped.startswith("SYMBOL_DESCRIPTIONS:"):
                current_section = "symbol_descriptions"
                continue

            if current_section == "overview":
                overview_lines.append(line)
            elif current_section == "file_purposes" and ":" in stripped:
                parts = stripped.split(":", 1)
                path = parts[0].strip().strip("`")
                purpose = parts[1].strip() if len(parts) > 1 else "—"
                file_purposes[path] = purpose
            elif current_section == "symbol_descriptions" and ":" in stripped:
                parts = stripped.split(":", 1)
                name = parts[0].strip().strip("`")
                desc = parts[1].strip() if len(parts) > 1 else "—"
                symbol_descriptions[name] = desc

        overview = "\n".join(overview_lines).strip()

        # Fallback if LLM didn't follow format
        if not overview:
            overview = (
                f"The `{files[0].path.split('/')[0] if files else 'unknown'}` module "
                f"contains {len(files)} files and {len(symbols)} symbols."
            )

        return overview, file_purposes, symbol_descriptions

    def _compute_deps(self, module: ModuleCommunity) -> tuple[set[str], set[str]]:
        """Compute what this module imports from and what imports it."""
        module_file_set = set(module.files)
        imports_from: set[str] = set()
        imported_by: set[str] = set()

        for edge in self.graph.edges:
            if edge.kind.value != "imports":
                continue

            if edge.source in module_file_set and edge.target not in module_file_set:
                # Find which module the target belongs to
                for comm in self.graph.communities:
                    if edge.target in comm.files:
                        imports_from.add(comm.name)
                        break

            if edge.target in module_file_set and edge.source not in module_file_set:
                for comm in self.graph.communities:
                    if edge.source in comm.files:
                        imported_by.add(comm.name)
                        break

        return imports_from, imported_by
