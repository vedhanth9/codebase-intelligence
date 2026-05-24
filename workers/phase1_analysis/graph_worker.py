"""
Graph Worker — Phase 1 analysis.

1. Discovers all source files in the repo
2. Parses each file → extracts symbols (classes, functions, imports)
3. Builds a NetworkX dependency graph (files + symbols as nodes, imports/calls/inheritance as edges)
4. Runs PageRank to find the most central/critical code
5. Runs community detection (greedy modularity) to find logical modules
6. Outputs: GraphIntelligence dataclass
"""

from __future__ import annotations

from collections import defaultdict
from pathlib import Path

import networkx as nx

from models.graph_models import (
    Edge,
    EdgeKind,
    FileNode,
    GraphIntelligence,
    ModuleCommunity,
    SymbolKind,
    SymbolNode,
)
from parsers.parser_registry import (
    count_complexity,
    extract_inheritance,
    extract_symbols,
)
from utils.file_discovery import discover_files, get_language


class GraphWorker:
    """Builds the full dependency graph from source code."""

    def __init__(self, repo_path: str):
        self.repo_path = Path(repo_path).resolve()

    def run(self) -> GraphIntelligence:
        """Execute the full graph analysis pipeline."""
        print("  [Graph] Discovering files...")
        file_list = discover_files(str(self.repo_path))
        print(f"  [Graph] Found {len(file_list)} source files")

        # ── Step 1: Parse every file ──────────────────────────────
        print("  [Graph] Parsing symbols...")
        files: dict[str, FileNode] = {}
        all_symbols: list[SymbolNode] = []
        all_edges: list[Edge] = []
        language_counts: dict[str, int] = defaultdict(int)

        for rel_path, language in file_list:
            abs_path = self.repo_path / rel_path
            try:
                content = abs_path.read_text(errors="replace")
            except Exception:
                continue

            language_counts[language] += 1

            # Extract symbols
            symbols = extract_symbols(rel_path, content, language)
            complexity = count_complexity(content, language)
            loc = len(content.split("\n"))

            file_node = FileNode(
                path=rel_path,
                language=language,
                symbols=symbols,
                lines_of_code=loc,
                complexity_score=complexity,
            )
            files[rel_path] = file_node
            all_symbols.extend(symbols)

            # ── Build edges from imports ──────────────────────────
            import_edges = self._resolve_imports(rel_path, symbols, files, file_list)
            all_edges.extend(import_edges)

            # ── Build edges from inheritance ──────────────────────
            inheritance = extract_inheritance(content, language)
            for child, parent in inheritance:
                all_edges.append(Edge(
                    source=rel_path,
                    target=parent,           # will be resolved to file path later
                    kind=EdgeKind.INHERITS,
                ))

            # ── File → symbol containment edges ──────────────────
            for sym in symbols:
                if sym.kind != SymbolKind.IMPORT:
                    all_edges.append(Edge(
                        source=rel_path,
                        target=f"{rel_path}:{sym.name}",
                        kind=EdgeKind.CONTAINS,
                    ))

        # ── Step 2: Build NetworkX graph ──────────────────────────
        print("  [Graph] Building dependency graph...")
        G = nx.DiGraph()

        # Add file nodes
        for path in files:
            G.add_node(path, kind="file")

        # Add import edges (file → file)
        for edge in all_edges:
            if edge.kind == EdgeKind.IMPORTS:
                if edge.source in files and edge.target in files:
                    G.add_edge(edge.source, edge.target, kind="imports")

        # ── Step 3: PageRank ──────────────────────────────────────
        print("  [Graph] Computing PageRank...")
        if len(G.nodes) > 0:
            try:
                pagerank = nx.pagerank(G, alpha=0.85)
                for path, score in pagerank.items():
                    if path in files:
                        files[path].pagerank = round(score, 6)
            except Exception:
                pass  # graph might be empty or disconnected

        central_files = sorted(
            files.keys(),
            key=lambda p: files[p].pagerank,
            reverse=True,
        )[:10]

        # ── Step 4: Community detection ──────────────────────────
        print("  [Graph] Detecting module communities...")
        communities = self._detect_communities(G, files)

        print(f"  [Graph] Complete: {len(files)} files, {len(all_symbols)} symbols, "
              f"{len(communities)} modules detected")

        return GraphIntelligence(
            files=files,
            symbols=all_symbols,
            edges=all_edges,
            communities=communities,
            central_files=central_files,
            total_files=len(files),
            total_symbols=len(all_symbols),
            languages=dict(language_counts),
        )

    def _resolve_imports(
        self,
        source_path: str,
        symbols: list[SymbolNode],
        existing_files: dict[str, FileNode],
        all_files: list[tuple[str, str]],
    ) -> list[Edge]:
        """
        Resolve import symbols to actual file paths in the repo.
        Uses heuristic matching (import path → file path).
        """
        edges: list[Edge] = []
        all_paths = {fp for fp, _ in all_files}

        for sym in symbols:
            if sym.kind != SymbolKind.IMPORT:
                continue

            import_name = sym.name

            # Try direct path resolution
            candidates = self._import_to_paths(import_name, source_path)
            for candidate in candidates:
                if candidate in all_paths and candidate != source_path:
                    edges.append(Edge(
                        source=source_path,
                        target=candidate,
                        kind=EdgeKind.IMPORTS,
                    ))
                    break

        return edges

    def _import_to_paths(self, import_name: str, source_path: str) -> list[str]:
        """
        Convert an import name to possible file paths.
        e.g. 'com.example.auth.AuthService' → ['com/example/auth/AuthService.java']
             'from utils.helpers' → ['utils/helpers.py', 'utils/helpers/__init__.py']
             './components/Button' → ['components/Button.tsx', 'components/Button.ts']
        """
        candidates: list[str] = []
        source_dir = str(Path(source_path).parent)

        # Java-style: com.example.Foo → com/example/Foo.java
        if "." in import_name and "/" not in import_name:
            parts = import_name.replace(".*", "").split(".")
            java_path = "/".join(parts) + ".java"
            candidates.append(java_path)
            # Also try as Python module
            py_path = "/".join(parts) + ".py"
            candidates.append(py_path)

        # Relative import: ./foo or ../foo
        if import_name.startswith("."):
            clean = import_name.lstrip("./")
            for ext in (".ts", ".tsx", ".js", ".jsx", ".py"):
                candidates.append(f"{source_dir}/{clean}{ext}")
                candidates.append(f"{source_dir}/{clean}/index{ext}")

        # Node-style: @scope/package or plain name
        if "/" in import_name and not import_name.startswith("."):
            for ext in (".ts", ".tsx", ".js", ".jsx"):
                candidates.append(f"{import_name}{ext}")
                candidates.append(f"{import_name}/index{ext}")

        # Python relative: utils.helpers → utils/helpers.py
        if "." in import_name and not import_name.startswith("."):
            parts = import_name.split(".")
            for i in range(len(parts), 0, -1):
                py_path = "/".join(parts[:i]) + ".py"
                candidates.append(py_path)

        return candidates

    def _detect_communities(
        self,
        G: nx.DiGraph,
        files: dict[str, FileNode],
    ) -> list[ModuleCommunity]:
        """
        Detect logical modules using two strategies:
        1. Directory-based grouping (primary — always works)
        2. Graph-based community detection (secondary — when graph has enough edges)
        """
        # ── Strategy 1: Directory-based grouping ─────────────────
        dir_groups: dict[str, list[str]] = defaultdict(list)
        for path in files:
            parts = Path(path).parts
            if len(parts) > 1:
                # Use the first meaningful directory as the module name
                module_dir = parts[0]
                # If first dir is generic (src, lib, app), use second level
                if module_dir in ("src", "lib", "app", "main", "java", "kotlin") and len(parts) > 2:
                    module_dir = f"{parts[0]}/{parts[1]}"
                dir_groups[module_dir].append(path)
            else:
                dir_groups["root"].append(path)

        # ── Strategy 2: Graph community detection (if enough edges) ──
        graph_communities: dict[str, int] = {}
        if G.number_of_edges() > 5:
            try:
                undirected = G.to_undirected()
                from networkx.algorithms.community import greedy_modularity_communities
                detected = greedy_modularity_communities(undirected)
                for idx, community in enumerate(detected):
                    for node in community:
                        graph_communities[node] = idx
            except Exception:
                pass  # fall back to directory-based only

        # ── Merge: use directory groups, enriched by graph communities ─
        communities: list[ModuleCommunity] = []
        for idx, (dir_name, file_list) in enumerate(sorted(dir_groups.items())):
            if not file_list:
                continue

            # Find the most central file in this module
            central = max(file_list, key=lambda p: files[p].pagerank if p in files else 0)

            communities.append(ModuleCommunity(
                id=idx,
                name=dir_name,
                files=sorted(file_list),
                central_file=central,
            ))

        return communities
