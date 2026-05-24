"""
Data models for Graph Intelligence.

Represents the dependency graph built from AST parsing:
  - FileNode: a source file in the repo
  - SymbolNode: a class, function, or method within a file
  - Edge: a relationship (import, call, inheritance) between nodes
  - ModuleCommunity: a group of files detected as a logical module
  - GraphIntelligence: the full graph analysis result
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum


class SymbolKind(Enum):
    CLASS = "class"
    FUNCTION = "function"
    METHOD = "method"
    INTERFACE = "interface"
    ENUM = "enum"
    VARIABLE = "variable"
    IMPORT = "import"


class EdgeKind(Enum):
    IMPORTS = "imports"
    CALLS = "calls"
    INHERITS = "inherits"
    IMPLEMENTS = "implements"
    CONTAINS = "contains"          # file → symbol


@dataclass
class SymbolNode:
    name: str
    kind: SymbolKind
    file_path: str
    line_start: int
    line_end: int
    signature: str = ""            # e.g. "def process(order: Order) -> Receipt"
    docstring: str = ""


@dataclass
class FileNode:
    path: str                      # relative to repo root
    language: str                  # "java", "python", "typescript", etc.
    symbols: list[SymbolNode] = field(default_factory=list)
    lines_of_code: int = 0
    complexity_score: float = 0.0  # computed from symbol count + nesting
    pagerank: float = 0.0         # centrality score from PageRank


@dataclass
class Edge:
    source: str                    # file path or "file:symbol"
    target: str                    # file path or "file:symbol"
    kind: EdgeKind
    weight: float = 1.0


@dataclass
class ModuleCommunity:
    """A group of files detected as a logical module by community detection."""
    id: int
    name: str                      # derived from common path prefix or dominant directory
    files: list[str] = field(default_factory=list)
    central_file: str = ""         # highest PageRank file in the community
    description: str = ""          # will be filled by documentation phase


@dataclass
class GraphIntelligence:
    """Complete output of the Graph Worker."""
    files: dict[str, FileNode] = field(default_factory=dict)       # path → FileNode
    symbols: list[SymbolNode] = field(default_factory=list)
    edges: list[Edge] = field(default_factory=list)
    communities: list[ModuleCommunity] = field(default_factory=list)
    central_files: list[str] = field(default_factory=list)         # top 10 by PageRank
    total_files: int = 0
    total_symbols: int = 0
    languages: dict[str, int] = field(default_factory=dict)        # language → file count
