"""
CLI entry point for codebase-intelligence.

Usage:
    codebase-intel run /path/to/repo            # full analysis + generation
    codebase-intel run /path/to/repo --analysis-only   # no LLM calls, no cost
    codebase-intel config                       # show current config
    codebase-intel config --edit                # open config in editor

Config is loaded from ~/.codebase-intel/config.yaml (created on first run).
LLM provider, API key, and model are set in the config file — not CLI args.
"""

from __future__ import annotations

import sys
from pathlib import Path

import click

from config import AppConfig, DEFAULT_CONFIG_FILE, load_config
from orchestrator.orchestrator import Orchestrator


@click.group()
def cli():
    """Codebase Intelligence — generate documentation for AI coding agents."""
    pass


@cli.command()
@click.argument("repo_path", type=click.Path(exists=True))
@click.option(
    "--analysis-only",
    is_flag=True,
    default=False,
    help="Run analysis only (no LLM calls, no cost). Useful for testing.",
)
def run(repo_path: str, analysis_only: bool):
    """Run codebase intelligence on a repository.

    REPO_PATH is the path to the git repository to analyze.
    """
    repo = Path(repo_path).resolve()

    # Validate it's a directory
    if not repo.is_dir():
        click.echo(f"Error: {repo} is not a directory", err=True)
        sys.exit(1)

    # Load config
    config = load_config(str(repo))

    # Validate API key (unless analysis-only)
    if not analysis_only:
        if not config.api_key or config.api_key == "YOUR_API_KEY_HERE":
            click.echo(
                f"\nError: No API key configured.\n\n"
                f"Set your API key in: {DEFAULT_CONFIG_FILE}\n"
                f"Or via environment variable: export LLM_API_KEY=your-key\n\n"
                f"Current provider: {config.provider}\n"
                f"Current model: {config.model}\n\n"
                f"Tip: Run with --analysis-only to skip LLM calls (free).",
                err=True,
            )
            sys.exit(1)

    # Run the orchestrator
    orchestrator = Orchestrator(config)
    result = orchestrator.run(analysis_only=analysis_only)

    # Exit code
    if result.errors:
        sys.exit(1)
    sys.exit(0)


@cli.command()
@click.option("--edit", is_flag=True, help="Open config file in your default editor")
def config(edit: bool):
    """Show or edit the configuration file."""
    # Ensure config file exists
    cfg = load_config(".")

    if edit:
        import subprocess
        import os
        editor = os.environ.get("EDITOR", "nano")
        subprocess.run([editor, str(DEFAULT_CONFIG_FILE)])
    else:
        click.echo(f"Config file: {DEFAULT_CONFIG_FILE}\n")
        click.echo(DEFAULT_CONFIG_FILE.read_text())
        click.echo(f"\nCurrent settings:")
        click.echo(f"  Provider: {cfg.provider}")
        click.echo(f"  Model:    {cfg.model}")
        click.echo(f"  API Key:  {'***' + cfg.api_key[-4:] if len(cfg.api_key) > 4 else '(not set)'}")


if __name__ == "__main__":
    cli()
