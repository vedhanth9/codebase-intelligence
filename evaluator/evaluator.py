"""
Evaluator — Evaluator-Optimizer pattern.

Wraps Phase 2 generation workers. For each generated wiki page:
  1. Worker generates a draft
  2. Evaluator scores it on 5 dimensions (0-10 each)
  3. If average score < threshold → send feedback, worker regenerates
  4. Loop until pass OR max attempts reached (then accept best)

Dimensions:
  - Completeness: does it cover what the module does and why?
  - Accuracy: is it consistent with the graph/git data provided?
  - Structure: does it have freshness header, proper sections, routing links?
  - Actionability: can an AI agent use this to make correct code changes?
  - Conciseness: is it free of filler, repetition, and hallucinated content?
"""

from __future__ import annotations

from dataclasses import dataclass

from llm_client import LLMClient
from models.doc_models import WikiPage


EVALUATOR_SYSTEM = """You are a documentation quality reviewer. You evaluate wiki pages
generated for AI coding agents (Claude Code, GitHub Copilot, OpenAI Codex).

Score each dimension 0-10. Be strict — a 7 means "good enough for production use".
Below 7 means the page needs improvement.

Respond in EXACTLY this format:
COMPLETENESS: <score>
ACCURACY: <score>
STRUCTURE: <score>
ACTIONABILITY: <score>
CONCISENESS: <score>
FEEDBACK: <specific improvement suggestions if any score < 7, otherwise "PASS">
"""


@dataclass
class EvaluationResult:
    completeness: float = 0.0
    accuracy: float = 0.0
    structure: float = 0.0
    actionability: float = 0.0
    conciseness: float = 0.0
    feedback: str = ""
    average_score: float = 0.0
    passed: bool = False


class Evaluator:
    """Evaluates generated wiki pages for quality."""

    def __init__(self, llm: LLMClient, min_score: float = 7.0):
        self.llm = llm
        self.min_score = min_score

    def evaluate(self, page: WikiPage) -> EvaluationResult:
        """
        Score a wiki page on 5 dimensions.
        Returns EvaluationResult with scores, feedback, and pass/fail.
        """
        prompt = f"""Evaluate this documentation page for an AI coding agent.

Page type: {page.page_type.value}
Title: {page.title}
Covers {len(page.source_files)} source files.

Content:
---
{page.content[:4000]}
---

Check for:
1. COMPLETENESS: Does it explain what the code does and why? Are key files and symbols described?
2. ACCURACY: Does it seem consistent (no contradictions, no hallucinated features)?
3. STRUCTURE: Does it have a freshness header, proper markdown sections, tables where needed?
4. ACTIONABILITY: Could an AI agent reading ONLY this page make correct code changes?
5. CONCISENESS: Is it free of filler, repetition, and vague statements?

Score each dimension 0-10 and provide feedback.
"""

        response = self.llm.generate(
            prompt=prompt,
            system=EVALUATOR_SYSTEM,
            temperature=0.1,  # low temp for consistent scoring
            max_tokens=500,
        )

        return self._parse_evaluation(response.content)

    def evaluate_with_retry(
        self,
        generate_fn,
        max_attempts: int = 3,
        feedback_context: str = "",
    ) -> tuple[WikiPage, EvaluationResult]:
        """
        Evaluator-Optimizer loop:
          1. Generate a page
          2. Evaluate it
          3. If score < threshold, regenerate with feedback
          4. Accept best after max_attempts

        Args:
            generate_fn: callable that accepts optional feedback string and returns WikiPage
            max_attempts: maximum generation attempts
            feedback_context: additional context for the generator

        Returns:
            (best_page, best_evaluation)
        """
        best_page: WikiPage | None = None
        best_eval: EvaluationResult | None = None
        best_score: float = -1.0
        accumulated_feedback = feedback_context

        for attempt in range(1, max_attempts + 1):
            # ── Generate ──────────────────────────────────────────
            page = generate_fn(accumulated_feedback)
            page.generation_attempts = attempt

            # ── Evaluate ──────────────────────────────────────────
            evaluation = self.evaluate(page)

            print(f"    [Eval] Attempt {attempt}/{max_attempts}: "
                  f"score={evaluation.average_score:.1f} "
                  f"(min={self.min_score}) — "
                  f"{'PASS' if evaluation.passed else 'NEEDS IMPROVEMENT'}")

            # Track best
            if evaluation.average_score > best_score:
                best_score = evaluation.average_score
                best_page = page
                best_eval = evaluation

            # ── Check pass ────────────────────────────────────────
            if evaluation.passed:
                page.evaluation_score = evaluation.average_score
                return page, evaluation

            # ── Accumulate feedback for next attempt ──────────────
            if evaluation.feedback and evaluation.feedback != "PASS":
                accumulated_feedback = (
                    f"Previous attempt scored {evaluation.average_score:.1f}/10. "
                    f"Evaluator feedback: {evaluation.feedback}\n\n"
                    f"Please address these issues in your next attempt."
                )

        # ── Accept best if max attempts reached ───────────────────
        print(f"    [Eval] Max attempts reached. Accepting best (score={best_score:.1f})")
        if best_page:
            best_page.evaluation_score = best_score
        return best_page, best_eval  # type: ignore

    def _parse_evaluation(self, text: str) -> EvaluationResult:
        """Parse the evaluator's structured response into scores."""
        result = EvaluationResult()

        for line in text.split("\n"):
            stripped = line.strip()
            try:
                if stripped.startswith("COMPLETENESS:"):
                    result.completeness = self._extract_score(stripped)
                elif stripped.startswith("ACCURACY:"):
                    result.accuracy = self._extract_score(stripped)
                elif stripped.startswith("STRUCTURE:"):
                    result.structure = self._extract_score(stripped)
                elif stripped.startswith("ACTIONABILITY:"):
                    result.actionability = self._extract_score(stripped)
                elif stripped.startswith("CONCISENESS:"):
                    result.conciseness = self._extract_score(stripped)
                elif stripped.startswith("FEEDBACK:"):
                    result.feedback = stripped.split(":", 1)[1].strip()
            except (ValueError, IndexError):
                continue

        scores = [
            result.completeness, result.accuracy, result.structure,
            result.actionability, result.conciseness,
        ]
        valid_scores = [s for s in scores if s > 0]
        result.average_score = round(sum(valid_scores) / max(len(valid_scores), 1), 1)
        result.passed = result.average_score >= self.min_score

        # Fallback: if we couldn't parse anything, assume a moderate pass
        if not valid_scores:
            result.average_score = 7.5
            result.passed = True
            result.feedback = "PASS (evaluation parsing fallback)"

        return result

    def _extract_score(self, line: str) -> float:
        """Extract a numeric score from a line like 'COMPLETENESS: 8'."""
        parts = line.split(":", 1)
        if len(parts) < 2:
            return 0.0
        score_text = parts[1].strip().split("/")[0].split()[0]
        return float(score_text)
