"""
Output Assembler — Phase 3 (no LLM, fully deterministic).

Takes the generated documentation from Phase 2 and writes everything to disk:
  1. CLAUDE.md                      → repo root (for Claude Code)
  2. .github/copilot-instructions.md → for GitHub Copilot
  3. AGENTS.md                      → repo root (for OpenAI Codex)
  4. MODULE_WIKI.md per module      → inside each module's directory

All three root files contain identical content — same intelligence,
three filenames matching each tool's convention.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from models.doc_models import DocumentationIntelligence, WikiPage


@dataclass
class OutputSummary:
    files_written: list[str]
    total_files: int
    root_files: list[str]
    module_wikis: list[str]
    errors: list[str]


class OutputAssembler:
    """Writes all generated intelligence files to the repository."""

    def __init__(self, repo_path: str):
        self.repo_path = Path(repo_path).resolve()

    def write_all(self, docs: DocumentationIntelligence) -> OutputSummary:
        """
        Write all documentation files to disk.

        Output structure:
          repo/
          ├── CLAUDE.md
          ├── AGENTS.md
          ├── .github/
          │   └── copilot-instructions.md
          ├── src/
          │   ├── auth/
          │   │   └── MODULE_WIKI.md
          │   ├── payments/
          │   │   └── MODULE_WIKI.md
          │   └── ...
        """
        files_written: list[str] = []
        root_files: list[str] = []
        module_wikis: list[str] = []
        errors: list[str] = []

        # ── 1. Write root instruction files ───────────────────────
        if docs.root_page:
            root_content = docs.root_page.content

            root_targets = [
                "CLAUDE.md",
                "AGENTS.md",
                ".github/copilot-instructions.md",
            ]

            for target in root_targets:
                try:
                    target_path = self.repo_path / target
                    target_path.parent.mkdir(parents=True, exist_ok=True)

                    # Preserve user-owned section if it exists
                    content_to_write = self._merge_with_existing(target_path, root_content)
                    target_path.write_text(content_to_write, encoding="utf-8")

                    files_written.append(target)
                    root_files.append(target)
                    print(f"  [Output] ✓ {target}")

                except Exception as e:
                    errors.append(f"Failed to write {target}: {e}")
                    print(f"  [Output] ✗ {target} — {e}")

        # ── 2. Write module wiki files ────────────────────────────
        for page in docs.module_pages:
            try:
                target_path = self.repo_path / page.target_path
                target_path.parent.mkdir(parents=True, exist_ok=True)
                target_path.write_text(page.content, encoding="utf-8")

                files_written.append(page.target_path)
                module_wikis.append(page.target_path)
                print(f"  [Output] ✓ {page.target_path}")

            except Exception as e:
                errors.append(f"Failed to write {page.target_path}: {e}")
                print(f"  [Output] ✗ {page.target_path} — {e}")

        # ── 3. Write decision records if any ──────────────────────
        for page in docs.decision_pages:
            try:
                target_path = self.repo_path / page.target_path
                target_path.parent.mkdir(parents=True, exist_ok=True)
                target_path.write_text(page.content, encoding="utf-8")

                files_written.append(page.target_path)
                print(f"  [Output] ✓ {page.target_path}")

            except Exception as e:
                errors.append(f"Failed to write {page.target_path}: {e}")

        total = len(files_written)
        print(f"\n  [Output] Complete: {total} files written "
              f"({len(root_files)} root, {len(module_wikis)} module wikis)")

        if errors:
            print(f"  [Output] ⚠ {len(errors)} errors occurred")

        return OutputSummary(
            files_written=files_written,
            total_files=total,
            root_files=root_files,
            module_wikis=module_wikis,
            errors=errors,
        )

    def _merge_with_existing(self, file_path: Path, new_content: str) -> str:
        """
        If a file already exists and has a user-owned section at the top,
        preserve it and replace only the auto-generated section below.

        Convention:
          Everything ABOVE '<!-- CODEBASE-INTEL:START -->' is user-owned.
          Everything BELOW is auto-generated and will be replaced.
        """
        START_MARKER = "<!-- CODEBASE-INTEL:START -->"
        END_MARKER = "<!-- CODEBASE-INTEL:END -->"

        if not file_path.exists():
            # No existing file — wrap content in markers
            return f"{START_MARKER}\n{new_content}\n{END_MARKER}\n"

        try:
            existing = file_path.read_text(encoding="utf-8")
        except Exception:
            return f"{START_MARKER}\n{new_content}\n{END_MARKER}\n"

        # If the file has our markers, preserve the user section above
        if START_MARKER in existing:
            before_marker = existing.split(START_MARKER)[0]
            return (
                f"{before_marker}{START_MARKER}\n{new_content}\n{END_MARKER}\n"
            )

        # No markers — the file is entirely user-owned. Prepend it.
        return (
            f"{existing}\n\n"
            f"{START_MARKER}\n{new_content}\n{END_MARKER}\n"
        )
