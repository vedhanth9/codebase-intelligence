"""
Configuration management for codebase-intelligence.

Priority:
  1. ~/.codebase-intel/config.yaml   (primary)
  2. Environment variables            (override)
  3. Gemini defaults                  (fallback)
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

import yaml


DEFAULT_CONFIG_DIR = Path.home() / ".codebase-intel"
DEFAULT_CONFIG_FILE = DEFAULT_CONFIG_DIR / "config.yaml"

# ── Defaults ──────────────────────────────────────────────────────────
DEFAULT_PROVIDER = "gemini"
DEFAULT_MODEL = "gemini-2.5-flash-lite"
DEFAULT_API_KEY = ""

DEFAULT_CONFIG_YAML = f"""\
# Codebase Intelligence — LLM Configuration
# Supported providers: gemini, anthropic, openai, deepseek, groq
provider: {DEFAULT_PROVIDER}
api_key: YOUR_API_KEY_HERE
model: {DEFAULT_MODEL}

# Analysis settings
git_commit_limit: 500          # how many commits to mine
hotspot_percentile: 75         # top N% churn × complexity = hotspot
bus_factor_threshold: 80       # ownership % that triggers bus-factor warning
co_change_min_commits: 3       # minimum co-occurrences to flag a pair

# Evaluator settings
evaluator_min_score: 7         # 0-10, wiki pages below this get regenerated
evaluator_max_attempts: 3      # max regeneration attempts before accepting best

# Output settings
output_module_wiki_name: MODULE_WIKI.md
"""


@dataclass
class AnalysisConfig:
    git_commit_limit: int = 500
    hotspot_percentile: int = 75
    bus_factor_threshold: int = 80
    co_change_min_commits: int = 3


@dataclass
class EvaluatorConfig:
    min_score: int = 7
    max_attempts: int = 3


@dataclass
class OutputConfig:
    module_wiki_name: str = "MODULE_WIKI.md"


@dataclass
class AppConfig:
    provider: str = DEFAULT_PROVIDER
    api_key: str = DEFAULT_API_KEY
    model: str = DEFAULT_MODEL
    analysis: AnalysisConfig = field(default_factory=AnalysisConfig)
    evaluator: EvaluatorConfig = field(default_factory=EvaluatorConfig)
    output: OutputConfig = field(default_factory=OutputConfig)
    repo_path: str = ""


def _ensure_config_file() -> Path:
    """Create default config file if it doesn't exist."""
    if not DEFAULT_CONFIG_FILE.exists():
        DEFAULT_CONFIG_DIR.mkdir(parents=True, exist_ok=True)
        DEFAULT_CONFIG_FILE.write_text(DEFAULT_CONFIG_YAML)
    return DEFAULT_CONFIG_FILE


def load_config(repo_path: str) -> AppConfig:
    """
    Load configuration with priority:
      1. Config file (~/.codebase-intel/config.yaml)
      2. Environment variables (LLM_PROVIDER, LLM_API_KEY, LLM_MODEL)
      3. Gemini defaults
    """
    config_path = _ensure_config_file()
    raw: dict = {}

    # ── 1. Load from YAML ─────────────────────────────────────────────
    try:
        with open(config_path) as f:
            raw = yaml.safe_load(f) or {}
    except Exception:
        raw = {}

    # ── 2. Environment variable overrides ─────────────────────────────
    provider = os.getenv("LLM_PROVIDER", raw.get("provider", DEFAULT_PROVIDER))
    api_key = os.getenv("LLM_API_KEY", raw.get("api_key", DEFAULT_API_KEY))
    model = os.getenv("LLM_MODEL", raw.get("model", DEFAULT_MODEL))

    # ── 3. Build config object ────────────────────────────────────────
    analysis = AnalysisConfig(
        git_commit_limit=raw.get("git_commit_limit", 500),
        hotspot_percentile=raw.get("hotspot_percentile", 75),
        bus_factor_threshold=raw.get("bus_factor_threshold", 80),
        co_change_min_commits=raw.get("co_change_min_commits", 3),
    )

    evaluator = EvaluatorConfig(
        min_score=raw.get("evaluator_min_score", 7),
        max_attempts=raw.get("evaluator_max_attempts", 3),
    )

    output = OutputConfig(
        module_wiki_name=raw.get("output_module_wiki_name", "MODULE_WIKI.md"),
    )

    return AppConfig(
        provider=provider,
        api_key=api_key,
        model=model,
        analysis=analysis,
        evaluator=evaluator,
        output=output,
        repo_path=str(Path(repo_path).resolve()),
    )
