"""Command-line interface for scihub-cli."""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Optional

import typer
from rich.console import Console
from rich.logging import RichHandler

from scihub_cli.client import SciHub

app = typer.Typer(
    name="scihub-cli",
    help="Download scientific papers from Sci-Hub.",
    add_completion=False,
)
console = Console()

logger = logging.getLogger("scihub_cli")


@app.command()
def main(
    ctx: typer.Context,
    download: Optional[str] = typer.Option(
        None, "-d", "--download", metavar="DOI|PMID|URL",
        help="Download a paper by DOI, PMID, or URL",
    ),
    file: Optional[Path] = typer.Option(
        None, "-f", "--file", metavar="PATH",
        help="File with identifiers to download (one per line)",
    ),
    search: Optional[str] = typer.Option(
        None, "-s", "--search", metavar="QUERY",
        help="Search Google Scholar",
    ),
    search_download: Optional[str] = typer.Option(
        None, "-sd", "--search_download", metavar="QUERY",
        help="Search Google Scholar and download results",
    ),
    limit: int = typer.Option(
        10, "-l", "--limit",
        help="Number of search results",
    ),
    output: str = typer.Option(
        "", "-o", "--output",
        help="Output directory for papers",
    ),
    verbose: bool = typer.Option(
        False, "-v", "--verbose",
        help="Enable verbose/debug logging",
    ),
    proxy: Optional[str] = typer.Option(
        None, "-p", "--proxy",
        help="Proxy URL (e.g. socks5://user:pass@host:port)",
    ),
    mirror: Optional[list[str]] = typer.Option(
        None, "-m", "--mirror",
        help="Sci-Hub mirror URL (can be repeated)",
    ),
) -> None:
    """Download scientific papers from Sci-Hub by DOI, PMID, or URL."""
    # Configure logging
    log_level = logging.DEBUG if verbose else logging.INFO
    logging.basicConfig(
        level=log_level,
        format="%(message)s",
        handlers=[RichHandler(console=console, show_time=False, show_path=False)],
    )

    sh = SciHub(mirrors=mirror, proxy=proxy)

    try:
        if download:
            result = sh.download(download, output)
            if not result or "err" in result:
                console.print(f"[red]Failed:[/red] {result.get('err', 'Unknown error') if result else 'No result'}")
                raise typer.Exit(code=1)
            console.print(f"[green]Downloaded:[/green] {result['name']}")

        elif file:
            identifiers = file.read_text().strip().splitlines()
            identifiers = [line.strip() for line in identifiers if line.strip()]
            total = len(identifiers)
            for i, identifier in enumerate(identifiers, 1):
                logger.info("[%d/%d] Downloading: %s", i, total, identifier)
                result = sh.download(identifier, output)
                if not result or "err" in result:
                    console.print(f"[red]  Failed:[/red] {result.get('err', 'Unknown error') if result else 'No result'}")
                else:
                    console.print(f"[green]  Saved:[/green] {result['name']}")

        elif search:
            results = sh.search(search, limit)
            if "err" in results:
                console.print(f"[red]{results['err']}[/red]")
                raise typer.Exit(code=1)
            console.print(f"Found {len(results['papers'])} results for query [bold]\"{search}\"[/bold]")
            for i, paper in enumerate(results["papers"], 1):
                pdf_tag = " [cyan][PDF][/cyan]" if "pdf" in paper else ""
                console.print(f"{i}. {paper['name']}{pdf_tag}")
                console.print(f"   {paper['url']}")
                if "authors" in paper:
                    console.print(f"   {paper['authors']}")
                console.print()

        elif search_download:
            results = sh.search(search_download, limit)
            if "err" in results:
                console.print(f"[red]{results['err']}[/red]")
                raise typer.Exit(code=1)
            logger.info("Found %d results, downloading...", len(results["papers"]))
            for i, paper in enumerate(results["papers"], 1):
                logger.info("[%d/%d] %s", i, len(results["papers"]), paper["name"])
                result = sh.download(paper["url"], output, title=paper["name"])
                if not result or "err" in result:
                    console.print(f"[red]  Failed:[/red] {result.get('err', 'Unknown error') if result else 'No result'}")
                else:
                    console.print(f"[green]  Saved:[/green] {result['name']}")

        else:
            console.print(ctx.get_help())
    finally:
        sh.close()
