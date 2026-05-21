"""Tests for scihub_cli.cli."""

from __future__ import annotations

from typer.testing import CliRunner

from scihub_cli.cli import app

runner = CliRunner()


class TestCli:
    def test_help(self) -> None:
        result = runner.invoke(app, ["--help"])
        assert result.exit_code == 0
        assert "download" in result.output.lower() or "DOI" in result.output

    def test_no_args_shows_help(self) -> None:
        result = runner.invoke(app, [])
        # Should show help when no args given
        assert result.exit_code == 0

    def test_version_info(self) -> None:
        from scihub_cli import __version__

        assert __version__ == "1.0.0"
