"""
File discovery — walks a repository and returns source files.

Respects .gitignore via pathspec. Skips hidden dirs, node_modules,
vendor, build artifacts, and binary files.
"""

from __future__ import annotations

from pathlib import Path

import pathspec


# ── File extensions we parse ──────────────────────────────────────────
LANGUAGE_EXTENSIONS: dict[str, str] = {
    ".py": "python",
    ".java": "java",
    ".ts": "typescript",
    ".tsx": "typescript",
    ".js": "javascript",
    ".jsx": "javascript",
    ".go": "go",
    ".rs": "rust",
    ".c": "c",
    ".cpp": "cpp",
    ".cc": "cpp",
    ".h": "cpp",
    ".hpp": "cpp",
    ".rb": "ruby",
    ".kt": "kotlin",
    ".kts": "kotlin",
}

# ── Always-skipped directories ───────────────────────────────────────
SKIP_DIRS: set[str] = {
    ".git", ".svn", ".hg",
    "node_modules", "vendor", "venv", ".venv", "__pycache__",
    "build", "dist", "target", "out", "bin", "obj",
    ".idea", ".vscode", ".eclipse", ".settings",
    ".gradle", ".mvn",
    ".repowise", ".codebase-intel",
}


def get_language(file_path: str) -> str | None:
    """Return the language for a file path, or None if unsupported."""
    suffix = Path(file_path).suffix.lower()
    return LANGUAGE_EXTENSIONS.get(suffix)


def discover_files(repo_path: str) -> list[tuple[str, str]]:
    """
    Walk the repository and return (relative_path, language) pairs
    for all parseable source files.

    Respects .gitignore if present.
    """
    root = Path(repo_path).resolve()

    # ── Load .gitignore patterns ──────────────────────────────────────
    gitignore_path = root / ".gitignore"
    spec = None
    if gitignore_path.exists():
        with open(gitignore_path) as f:
            spec = pathspec.PathSpec.from_lines("gitwildmatch", f)

    results: list[tuple[str, str]] = []

    for path in root.rglob("*"):
        # Skip directories
        if path.is_dir():
            continue

        # Skip if any parent is in SKIP_DIRS
        parts = path.relative_to(root).parts
        if any(part in SKIP_DIRS for part in parts):
            continue

        # Skip hidden files
        if any(part.startswith(".") for part in parts):
            continue

        # Check .gitignore
        rel_path = str(path.relative_to(root))
        if spec and spec.match_file(rel_path):
            continue

        # Check if it's a supported language
        lang = get_language(rel_path)
        if lang:
            results.append((rel_path, lang))

    return sorted(results)
