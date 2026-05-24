"""
Parser registry — maps languages to symbol extraction logic.

Uses regex-based parsing for maximum portability (no compiled tree-sitter
binaries required). Extracts classes, functions, methods, imports, and
inheritance from source files across all supported languages.

Extensible: to add a new language, add an entry to PARSERS with the
regex patterns for that language's syntax.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path

from models.graph_models import SymbolKind, SymbolNode


# ── Pattern sets per language ────────────────────────────────────────
@dataclass
class LanguagePatterns:
    """Regex patterns for extracting symbols from a specific language."""
    class_pattern: str = ""
    function_pattern: str = ""
    method_pattern: str = ""           # often same as function but inside class context
    import_pattern: str = ""
    inheritance_pattern: str = ""
    interface_pattern: str = ""
    comment_single: str = "//"
    comment_multi_start: str = "/*"
    comment_multi_end: str = "*/"


# ── Java ─────────────────────────────────────────────────────────────
JAVA = LanguagePatterns(
    class_pattern=r'(?:public\s+|private\s+|protected\s+)?(?:abstract\s+|final\s+)?class\s+(\w+)',
    function_pattern=r'(?:public|private|protected)\s+(?:static\s+)?(?:[\w<>\[\],\s]+)\s+(\w+)\s*\(',
    import_pattern=r'import\s+([\w.]+(?:\.\*)?)\s*;',
    inheritance_pattern=r'class\s+\w+\s+extends\s+(\w+)',
    interface_pattern=r'(?:public\s+)?interface\s+(\w+)',
    comment_single="//",
)

# ── Python ───────────────────────────────────────────────────────────
PYTHON = LanguagePatterns(
    class_pattern=r'^class\s+(\w+)',
    function_pattern=r'^def\s+(\w+)\s*\(',
    import_pattern=r'^(?:from\s+([\w.]+)\s+)?import\s+([\w., ]+)',
    inheritance_pattern=r'class\s+\w+\(([^)]+)\)',
    comment_single="#",
    comment_multi_start='"""',
    comment_multi_end='"""',
)

# ── TypeScript / JavaScript ──────────────────────────────────────────
TYPESCRIPT = LanguagePatterns(
    class_pattern=r'(?:export\s+)?(?:abstract\s+)?class\s+(\w+)',
    function_pattern=r'(?:export\s+)?(?:async\s+)?function\s+(\w+)',
    import_pattern=r'import\s+(?:{[^}]+}|\w+|\*\s+as\s+\w+)\s+from\s+[\'"]([^\'"]+)[\'"]',
    inheritance_pattern=r'class\s+\w+\s+extends\s+(\w+)',
    interface_pattern=r'(?:export\s+)?interface\s+(\w+)',
    comment_single="//",
)

# ── Go ───────────────────────────────────────────────────────────────
GO = LanguagePatterns(
    class_pattern=r'type\s+(\w+)\s+struct',
    function_pattern=r'func\s+(?:\([^)]*\)\s+)?(\w+)\s*\(',
    import_pattern=r'"([\w./\-]+)"',
    interface_pattern=r'type\s+(\w+)\s+interface',
    comment_single="//",
)

# ── Rust ─────────────────────────────────────────────────────────────
RUST = LanguagePatterns(
    class_pattern=r'(?:pub\s+)?struct\s+(\w+)',
    function_pattern=r'(?:pub\s+)?(?:async\s+)?fn\s+(\w+)',
    import_pattern=r'use\s+([\w:]+)',
    inheritance_pattern=r'impl\s+(\w+)\s+for\s+(\w+)',
    comment_single="//",
)

# ── C / C++ ──────────────────────────────────────────────────────────
CPP = LanguagePatterns(
    class_pattern=r'class\s+(\w+)',
    function_pattern=r'(?:[\w:*&<>]+\s+)+(\w+)\s*\([^)]*\)\s*(?:const\s*)?{',
    import_pattern=r'#include\s+[<"]([^>"]+)[>"]',
    inheritance_pattern=r'class\s+\w+\s*:\s*(?:public|private|protected)\s+(\w+)',
    comment_single="//",
)

# ── Ruby ─────────────────────────────────────────────────────────────
RUBY = LanguagePatterns(
    class_pattern=r'^class\s+(\w+)',
    function_pattern=r'^def\s+(\w+)',
    import_pattern=r"require\s+['\"]([^'\"]+)['\"]",
    inheritance_pattern=r'class\s+\w+\s*<\s*(\w+)',
    comment_single="#",
)

# ── Kotlin ───────────────────────────────────────────────────────────
KOTLIN = LanguagePatterns(
    class_pattern=r'(?:data\s+|sealed\s+|abstract\s+|open\s+)?class\s+(\w+)',
    function_pattern=r'(?:fun|suspend\s+fun)\s+(\w+)\s*\(',
    import_pattern=r'import\s+([\w.]+)',
    inheritance_pattern=r'class\s+\w+\s*(?:\([^)]*\))?\s*:\s*(\w+)',
    interface_pattern=r'interface\s+(\w+)',
    comment_single="//",
)

# ── Registry ─────────────────────────────────────────────────────────
PARSERS: dict[str, LanguagePatterns] = {
    "java": JAVA,
    "python": PYTHON,
    "typescript": TYPESCRIPT,
    "javascript": TYPESCRIPT,      # JS uses same patterns as TS
    "go": GO,
    "rust": RUST,
    "c": CPP,
    "cpp": CPP,
    "ruby": RUBY,
    "kotlin": KOTLIN,
}


def extract_symbols(file_path: str, content: str, language: str) -> list[SymbolNode]:
    """
    Extract all symbols (classes, functions, methods, imports, interfaces)
    from a source file using regex patterns.
    """
    patterns = PARSERS.get(language)
    if not patterns:
        return []

    symbols: list[SymbolNode] = []
    lines = content.split("\n")

    for line_num, line in enumerate(lines, start=1):
        stripped = line.strip()

        # Skip empty lines and comments
        if not stripped or stripped.startswith(patterns.comment_single):
            continue

        # ── Classes ───────────────────────────────────────────────
        if patterns.class_pattern:
            match = re.search(patterns.class_pattern, stripped)
            if match:
                symbols.append(SymbolNode(
                    name=match.group(1),
                    kind=SymbolKind.CLASS,
                    file_path=file_path,
                    line_start=line_num,
                    line_end=line_num,
                    signature=stripped,
                ))

        # ── Interfaces ────────────────────────────────────────────
        if patterns.interface_pattern:
            match = re.search(patterns.interface_pattern, stripped)
            if match:
                symbols.append(SymbolNode(
                    name=match.group(1),
                    kind=SymbolKind.INTERFACE,
                    file_path=file_path,
                    line_start=line_num,
                    line_end=line_num,
                    signature=stripped,
                ))

        # ── Functions / Methods ───────────────────────────────────
        if patterns.function_pattern:
            match = re.search(patterns.function_pattern, stripped)
            if match:
                name = match.group(1)
                # Skip common false positives
                if name not in ("if", "for", "while", "switch", "catch", "return"):
                    symbols.append(SymbolNode(
                        name=name,
                        kind=SymbolKind.FUNCTION,
                        file_path=file_path,
                        line_start=line_num,
                        line_end=line_num,
                        signature=stripped,
                    ))

        # ── Imports ───────────────────────────────────────────────
        if patterns.import_pattern:
            match = re.search(patterns.import_pattern, stripped)
            if match:
                import_name = match.group(1)
                symbols.append(SymbolNode(
                    name=import_name,
                    kind=SymbolKind.IMPORT,
                    file_path=file_path,
                    line_start=line_num,
                    line_end=line_num,
                    signature=stripped,
                ))

    return symbols


def extract_inheritance(content: str, language: str) -> list[tuple[str, str]]:
    """
    Extract inheritance relationships from source.
    Returns list of (child_class, parent_class) tuples.
    """
    patterns = PARSERS.get(language)
    if not patterns or not patterns.inheritance_pattern:
        return []

    results: list[tuple[str, str]] = []

    # Find class declarations with inheritance
    class_matches = re.finditer(
        patterns.class_pattern, content
    ) if patterns.class_pattern else []

    for cm in class_matches:
        child = cm.group(1)
        # Look for extends/inherits near this class declaration
        # Search in a window around the class declaration
        start = max(0, cm.start() - 10)
        end = min(len(content), cm.end() + 200)
        window = content[start:end]

        inherit_match = re.search(patterns.inheritance_pattern, window)
        if inherit_match:
            parent = inherit_match.group(1)
            # Handle multiple parents (e.g. Python: class Foo(Bar, Baz))
            for p in parent.split(","):
                p = p.strip()
                if p and p not in ("object", "Object", "ABC"):
                    results.append((child, p))

    return results


def count_complexity(content: str, language: str) -> float:
    """
    Simple complexity heuristic: count nesting depth indicators.
    Higher score = more complex file.
    """
    score = 0.0
    lines = content.split("\n")

    for line in lines:
        stripped = line.strip()
        # Count control flow keywords (rough cyclomatic complexity proxy)
        for keyword in ("if ", "else ", "for ", "while ", "switch ", "case ",
                        "catch ", "try ", "except ", "elif "):
            if keyword in stripped:
                score += 1
        # Count nesting depth
        indent = len(line) - len(line.lstrip())
        if indent > 12:       # deeply nested
            score += 0.5

    # Normalize by file length
    return round(score / max(len(lines), 1) * 100, 2)
