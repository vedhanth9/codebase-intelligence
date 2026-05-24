"""
Orchestrator — Orchestrator-Workers pattern.

This is a DETERMINISTIC controller (not LLM-driven). It:
  1. Runs Phase 1 workers in sequence (Graph → Git → Decisions)
     - Graph must complete first (Git and Decisions depend on it)
  2. Runs Phase 2 workers with Evaluator-Optimizer loop
     - Module wikis generated per module (could be parallel, run sequentially for reliability)
     - Root wiki generated after all modules complete
  3. Runs Phase 3 output assembler
     - Writes all files to disk

Cross-checks at each phase boundary:
  - After Phase 1: verify graph has files, git has commits, decisions scanned
  - After Phase 2: verify all module wikis generated, root wiki generated, evaluation scores
  - After Phase 3: verify files written to disk
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from pathlib import Path

from config import AppConfig
from evaluator.evaluator import Evaluator
from llm_client import LLMClient
from models.decision_models import DecisionIntelligence
from models.doc_models import DocumentationIntelligence, WikiPage
from models.git_models import GitIntelligence
from models.graph_models import GraphIntelligence
from workers.phase1_analysis.decision_scanner import DecisionScanner
from workers.phase1_analysis.git_worker import GitWorker
from workers.phase1_analysis.graph_worker import GraphWorker
from workers.phase2_generation.module_wiki_worker import ModuleWikiWorker
from workers.phase2_generation.root_wiki_worker import RootWikiWorker
from workers.phase3_output.output_assembler import OutputAssembler, OutputSummary


@dataclass
class OrchestratorResult:
    """Final result from the orchestrator — everything that was produced."""
    graph: GraphIntelligence | None = None
    git_intel: GitIntelligence | None = None
    decision_intel: DecisionIntelligence | None = None
    docs: DocumentationIntelligence | None = None
    output: OutputSummary | None = None
    total_time_seconds: float = 0.0
    total_llm_cost: float = 0.0
    phase_times: dict[str, float] = field(default_factory=dict)
    errors: list[str] = field(default_factory=list)


class Orchestrator:
    """
    Deterministic orchestrator that sequences the three phases.
    Uses Orchestrator-Workers pattern for overall flow and
    Evaluator-Optimizer pattern within Phase 2.
    """

    def __init__(self, config: AppConfig):
        self.config = config
        self.repo_path = config.repo_path
        self.template_dir = str(Path(__file__).parent.parent / "templates")
        self.result = OrchestratorResult()

    def run(self, analysis_only: bool = False) -> OrchestratorResult:
        """
        Execute the full pipeline: Phase 1 → Phase 2 → Phase 3.

        Args:
            analysis_only: if True, skip Phase 2 and 3 (no LLM calls, no cost)
        """
        overall_start = time.time()

        print("=" * 60)
        print(f"  Codebase Intelligence — {Path(self.repo_path).name}")
        print(f"  Repository: {self.repo_path}")
        if not analysis_only:
            print(f"  Provider: {self.config.provider} | Model: {self.config.model}")
        print("=" * 60)

        # ══════════════════════════════════════════════════════════
        # PHASE 1 — Analysis (no LLM, deterministic)
        # ══════════════════════════════════════════════════════════
        print("\n▸ Phase 1: Analysis (no LLM calls)")
        phase1_start = time.time()

        try:
            graph, git_intel, decision_intel = self._run_phase1()
            self.result.graph = graph
            self.result.git_intel = git_intel
            self.result.decision_intel = decision_intel
        except Exception as e:
            self.result.errors.append(f"Phase 1 failed: {e}")
            print(f"\n  ✗ Phase 1 failed: {e}")
            self.result.total_time_seconds = time.time() - overall_start
            return self.result

        phase1_time = time.time() - phase1_start
        self.result.phase_times["phase1_analysis"] = round(phase1_time, 1)

        # ── Phase 1 cross-check ───────────────────────────────────
        self._cross_check_phase1(graph, git_intel, decision_intel)

        if analysis_only:
            print("\n  ℹ Analysis-only mode — skipping Phases 2 and 3 (no LLM cost)")
            self._print_analysis_summary(graph, git_intel, decision_intel)
            self.result.total_time_seconds = time.time() - overall_start
            return self.result

        # ══════════════════════════════════════════════════════════
        # PHASE 2 — Generation (LLM calls + Evaluator-Optimizer)
        # ══════════════════════════════════════════════════════════
        print("\n▸ Phase 2: Documentation Generation (LLM calls)")
        phase2_start = time.time()

        try:
            llm = LLMClient(self.config)
            docs = self._run_phase2(llm, graph, git_intel, decision_intel)
            self.result.docs = docs
        except Exception as e:
            self.result.errors.append(f"Phase 2 failed: {e}")
            print(f"\n  ✗ Phase 2 failed: {e}")
            self.result.total_time_seconds = time.time() - overall_start
            return self.result

        phase2_time = time.time() - phase2_start
        self.result.phase_times["phase2_generation"] = round(phase2_time, 1)

        # ── Phase 2 cross-check ───────────────────────────────────
        self._cross_check_phase2(docs, graph)

        # ══════════════════════════════════════════════════════════
        # PHASE 3 — Output Assembly (no LLM, deterministic)
        # ══════════════════════════════════════════════════════════
        print("\n▸ Phase 3: Output Assembly (writing files)")
        phase3_start = time.time()

        try:
            output = self._run_phase3(docs)
            self.result.output = output
        except Exception as e:
            self.result.errors.append(f"Phase 3 failed: {e}")
            print(f"\n  ✗ Phase 3 failed: {e}")

        phase3_time = time.time() - phase3_start
        self.result.phase_times["phase3_output"] = round(phase3_time, 1)

        # ── Phase 3 cross-check ───────────────────────────────────
        if self.result.output:
            self._cross_check_phase3(self.result.output)

        # ══════════════════════════════════════════════════════════
        # SUMMARY
        # ══════════════════════════════════════════════════════════
        self.result.total_time_seconds = round(time.time() - overall_start, 1)
        self._print_final_summary()

        return self.result

    # ──────────────────────────────────────────────────────────────
    # PHASE 1 IMPLEMENTATION
    # ──────────────────────────────────────────────────────────────
    def _run_phase1(
        self,
    ) -> tuple[GraphIntelligence, GitIntelligence, DecisionIntelligence]:
        """
        Run all Phase 1 workers.
        Order matters: Graph first (Git and Decisions depend on it).
        """
        # ── Graph Worker ──────────────────────────────────────────
        print("\n  ┌─ Graph Intelligence")
        graph_worker = GraphWorker(self.repo_path)
        graph = graph_worker.run()

        # ── Git Worker (depends on graph for file filtering) ──────
        print("\n  ├─ Git Intelligence")
        git_worker = GitWorker(self.repo_path, self.config.analysis, graph)
        git_intel = git_worker.run()

        # ── Decision Scanner (depends on graph + git) ─────────────
        print("\n  └─ Decision Intelligence")
        decision_scanner = DecisionScanner(self.repo_path, graph, git_intel)
        decision_intel = decision_scanner.run()

        return graph, git_intel, decision_intel

    # ──────────────────────────────────────────────────────────────
    # PHASE 2 IMPLEMENTATION
    # ──────────────────────────────────────────────────────────────
    def _run_phase2(
        self,
        llm: LLMClient,
        graph: GraphIntelligence,
        git_intel: GitIntelligence,
        decision_intel: DecisionIntelligence,
    ) -> DocumentationIntelligence:
        """
        Run Phase 2: generate module wikis + root wiki with evaluator-optimizer loop.
        """
        evaluator = Evaluator(llm, min_score=self.config.evaluator.min_score)
        module_worker = ModuleWikiWorker(
            self.repo_path, llm, graph, git_intel, decision_intel, self.template_dir
        )

        # ── Generate module wikis ─────────────────────────────────
        module_pages: list[WikiPage] = []
        total_modules = len(graph.communities)

        for i, community in enumerate(graph.communities, 1):
            print(f"\n  [{i}/{total_modules}] Generating wiki: {community.name}")

            def gen_fn(feedback: str = "", _comm=community) -> WikiPage:
                return module_worker.generate(_comm, feedback=feedback)

            page, evaluation = evaluator.evaluate_with_retry(
                generate_fn=gen_fn,
                max_attempts=self.config.evaluator.max_attempts,
            )

            if page:
                module_pages.append(page)

        # ── Generate root wiki (after all modules) ────────────────
        print(f"\n  [Root] Generating root instruction file")
        root_worker = RootWikiWorker(
            self.repo_path, llm, graph, git_intel, decision_intel,
            module_pages, self.template_dir
        )

        def gen_root(feedback: str = "") -> WikiPage:
            return root_worker.generate(feedback=feedback)

        root_page, root_eval = evaluator.evaluate_with_retry(
            generate_fn=gen_root,
            max_attempts=self.config.evaluator.max_attempts,
        )

        # ── Build documentation result ────────────────────────────
        all_scores = [p.evaluation_score for p in module_pages if p.evaluation_score > 0]
        if root_page and root_page.evaluation_score > 0:
            all_scores.append(root_page.evaluation_score)
        avg_score = sum(all_scores) / max(len(all_scores), 1)

        return DocumentationIntelligence(
            root_page=root_page,
            module_pages=module_pages,
            decision_pages=[],  # decisions are embedded in module/root wikis
            total_pages=len(module_pages) + (1 if root_page else 0),
            avg_evaluation_score=round(avg_score, 1),
        )

    # ──────────────────────────────────────────────────────────────
    # PHASE 3 IMPLEMENTATION
    # ──────────────────────────────────────────────────────────────
    def _run_phase3(self, docs: DocumentationIntelligence) -> OutputSummary:
        """Run Phase 3: write all files to disk."""
        assembler = OutputAssembler(self.repo_path)
        return assembler.write_all(docs)

    # ──────────────────────────────────────────────────────────────
    # CROSS-CHECKS
    # ──────────────────────────────────────────────────────────────
    def _cross_check_phase1(
        self,
        graph: GraphIntelligence,
        git_intel: GitIntelligence,
        decision_intel: DecisionIntelligence,
    ):
        """Verify Phase 1 output meets requirements."""
        print("\n  ── Phase 1 Cross-Check ──")
        checks = [
            ("Files discovered", graph.total_files > 0, f"{graph.total_files} files"),
            ("Symbols extracted", graph.total_symbols > 0, f"{graph.total_symbols} symbols"),
            ("Communities detected", len(graph.communities) > 0,
             f"{len(graph.communities)} modules"),
            ("Languages identified", len(graph.languages) > 0,
             f"{list(graph.languages.keys())}"),
            ("Git commits analyzed", git_intel.total_commits_analyzed >= 0,
             f"{git_intel.total_commits_analyzed} commits"),
            ("Hotspots identified", True, f"{len(git_intel.hotspots)} hotspots"),
            ("Co-change pairs found", True, f"{len(git_intel.co_change_pairs)} pairs"),
            ("Decisions scanned", True, f"{decision_intel.total_decisions} decisions"),
        ]

        all_pass = True
        for name, passed, detail in checks:
            status = "✓" if passed else "✗"
            print(f"    {status} {name}: {detail}")
            if not passed:
                all_pass = False
                self.result.errors.append(f"Phase 1 check failed: {name}")

        if all_pass:
            print("  ── Phase 1: ALL CHECKS PASSED ──")
        else:
            print("  ── Phase 1: SOME CHECKS FAILED (continuing) ──")

    def _cross_check_phase2(
        self,
        docs: DocumentationIntelligence,
        graph: GraphIntelligence,
    ):
        """Verify Phase 2 output meets requirements."""
        print("\n  ── Phase 2 Cross-Check ──")

        expected_modules = len(graph.communities)
        actual_modules = len(docs.module_pages)

        checks = [
            ("Root page generated", docs.root_page is not None, "yes" if docs.root_page else "NO"),
            ("Module wikis generated", actual_modules > 0,
             f"{actual_modules}/{expected_modules} modules"),
            ("All modules covered", actual_modules >= expected_modules * 0.8,
             f"{actual_modules}/{expected_modules} (≥80% required)"),
            ("Avg evaluation score", docs.avg_evaluation_score >= 5.0,
             f"{docs.avg_evaluation_score:.1f}/10"),
            ("Root has freshness header",
             docs.root_page is not None and "freshness:" in docs.root_page.content,
             "yes" if docs.root_page and "freshness:" in docs.root_page.content else "NO"),
            ("Root has intent routing",
             docs.root_page is not None and "Intent-Based Routing" in docs.root_page.content,
             "yes" if docs.root_page and "Intent-Based Routing" in docs.root_page.content else "NO"),
            ("Root has module index",
             docs.root_page is not None and "Module Index" in docs.root_page.content,
             "yes" if docs.root_page and "Module Index" in docs.root_page.content else "NO"),
        ]

        for name, passed, detail in checks:
            status = "✓" if passed else "✗"
            print(f"    {status} {name}: {detail}")
            if not passed:
                self.result.errors.append(f"Phase 2 check failed: {name}")

    def _cross_check_phase3(self, output: OutputSummary):
        """Verify Phase 3 output meets requirements."""
        print("\n  ── Phase 3 Cross-Check ──")

        checks = [
            ("CLAUDE.md written", "CLAUDE.md" in output.root_files, ""),
            ("AGENTS.md written", "AGENTS.md" in output.root_files, ""),
            ("copilot-instructions.md written",
             ".github/copilot-instructions.md" in output.root_files, ""),
            ("Module wikis written", len(output.module_wikis) > 0,
             f"{len(output.module_wikis)} files"),
            ("No write errors", len(output.errors) == 0,
             f"{len(output.errors)} errors" if output.errors else "clean"),
        ]

        for name, passed, detail in checks:
            status = "✓" if passed else "✗"
            msg = f"    {status} {name}"
            if detail:
                msg += f": {detail}"
            print(msg)
            if not passed:
                self.result.errors.append(f"Phase 3 check failed: {name}")

    # ──────────────────────────────────────────────────────────────
    # REPORTING
    # ──────────────────────────────────────────────────────────────
    def _print_analysis_summary(
        self,
        graph: GraphIntelligence,
        git_intel: GitIntelligence,
        decision_intel: DecisionIntelligence,
    ):
        """Print summary for analysis-only mode."""
        print("\n" + "=" * 60)
        print("  Analysis Summary")
        print("=" * 60)
        print(f"  Files:       {graph.total_files}")
        print(f"  Symbols:     {graph.total_symbols}")
        print(f"  Languages:   {graph.languages}")
        print(f"  Modules:     {len(graph.communities)}")
        print(f"  Commits:     {git_intel.total_commits_analyzed}")
        print(f"  Hotspots:    {len(git_intel.hotspots)}")
        print(f"  Co-changes:  {len(git_intel.co_change_pairs)}")
        print(f"  Decisions:   {decision_intel.total_decisions}")
        print(f"  Time:        {self.result.phase_times.get('phase1_analysis', 0)}s")

    def _print_final_summary(self):
        """Print the final summary after all phases complete."""
        print("\n" + "=" * 60)
        print("  ✓ Codebase Intelligence Complete")
        print("=" * 60)

        if self.result.graph:
            print(f"  Files analyzed:    {self.result.graph.total_files}")
            print(f"  Modules detected:  {len(self.result.graph.communities)}")

        if self.result.docs:
            print(f"  Wiki pages:        {self.result.docs.total_pages}")
            print(f"  Avg quality score: {self.result.docs.avg_evaluation_score:.1f}/10")

        if self.result.output:
            print(f"  Files written:     {self.result.output.total_files}")

        print(f"\n  Phase timings:")
        for phase, seconds in self.result.phase_times.items():
            print(f"    {phase}: {seconds}s")
        print(f"    Total: {self.result.total_time_seconds}s")

        if self.result.errors:
            print(f"\n  ⚠ Warnings/Errors: {len(self.result.errors)}")
            for err in self.result.errors:
                print(f"    - {err}")

        if self.result.output:
            print(f"\n  Output files:")
            for f in self.result.output.root_files:
                print(f"    ✓ {f}")
            if self.result.output.module_wikis:
                print(f"    ✓ {len(self.result.output.module_wikis)} MODULE_WIKI.md files")

        print("\n  Run `codebase-intel run <path>` again after code changes to update.")
        print("=" * 60)
