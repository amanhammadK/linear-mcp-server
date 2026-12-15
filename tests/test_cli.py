"""Tests for CLI subcommands, JSON/text output formats, and exit codes."""

from __future__ import annotations

import json
from pathlib import Path

from linear_mcp.cli import main


def test_cli_end_to_end_workflow_and_formats(tmp_path: Path, capsys) -> None:
    db = str(tmp_path / "cli.db")

    # Seed workspace
    assert main(["--db", db, "--mode", "local", "seed"]) == 0
    assert "Seeded 2 teams" in capsys.readouterr().out

    # List issues in JSON
    assert (
        main(["--db", db, "--mode", "local", "--format", "json", "list-issues", "--team", "ENG"])
        == 0
    )
    listed = json.loads(capsys.readouterr().out)
    assert listed["count"] == 6

    # Dry-run create issue
    assert (
        main(
            [
                "--db",
                db,
                "--mode",
                "local",
                "--format",
                "json",
                "create-issue",
                "--team",
                "ENG",
                "--title",
                "Staged CLI ticket",
                "--labels",
                "cli,mcp",
                "--dry-run",
            ]
        )
        == 0
    )
    created = json.loads(capsys.readouterr().out)
    assert created["dry_run"] is True
    assert created["committed"] is False

    # Inspect and clear staged queue
    assert main(["--db", db, "--mode", "local", "staged"]) == 0
    assert "STAGE-0001" in capsys.readouterr().out

    # Update state and fetch detail
    assert (
        main(
            [
                "--db",
                db,
                "--mode",
                "local",
                "update-state",
                "ENG-106",
                "Done",
                "--comment",
                "Shipped docs",
            ]
        )
        == 0
    )
    assert "Todo -> Done" in capsys.readouterr().out

    assert main(["--db", db, "--mode", "local", "get-issue", "ENG-106"]) == 0
    detail_out = capsys.readouterr().out
    assert "State:     Done" in detail_out
    assert "Shipped docs" in detail_out

    # Cycle velocity text output
    assert main(["--db", db, "--mode", "local", "cycle-velocity", "--cycle", "ENG-C12"]) == 0
    vel_out = capsys.readouterr().out
    assert "Cycle Velocity:" in vel_out
    assert "Blocked Items:" in vel_out

    # Export digest to file
    digest_file = tmp_path / "sprint_digest.md"
    assert (
        main(
            [
                "--db",
                db,
                "--mode",
                "local",
                "export-digest",
                "--cycle",
                "ENG-C12",
                "--include-staged",
                "--output",
                str(digest_file),
            ]
        )
        == 0
    )
    assert "Wrote sprint digest" in capsys.readouterr().out
    md_text = digest_file.read_text(encoding="utf-8")
    assert "# Sprint Digest:" in md_text
    assert "## Pending Staged Dry-Run Operations" in md_text


def test_cli_exit_codes_for_errors(tmp_path: Path, capsys) -> None:
    db = str(tmp_path / "err.db")

    # Missing issue -> exit 1
    assert main(["--db", db, "--mode", "local", "get-issue", "ENG-404"]) == 1
    assert "Not found" in capsys.readouterr().err

    # Empty title validation error -> exit 2
    assert (
        main(["--db", db, "--mode", "local", "create-issue", "--team", "ENG", "--title", "   "])
        == 2
    )
    assert "Validation error" in capsys.readouterr().err

    # Sync without API key -> exit 1
    assert main(["--db", db, "--mode", "local", "sync"]) == 1
    assert "Linear API error" in capsys.readouterr().err
