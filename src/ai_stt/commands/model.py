"""Commands for managing speech recognition models."""

from __future__ import annotations

import typer
from rich.console import Console
from rich.table import Table

from ai_stt.config.manager import load_config, models_dir
from ai_stt.models.downloader import download_model, get_downloaded_models, is_model_downloaded, remove_model
from ai_stt.models.registry import MODELS, get_model_info

app = typer.Typer(no_args_is_help=True)
console = Console()


@app.command("list")
def list_models() -> None:
    """Show available models with sizes and download status."""
    cfg = load_config()
    mdir = models_dir(cfg)
    downloaded = set(get_downloaded_models(mdir))

    table = Table(title="Available Models")
    table.add_column("Name", style="bold")
    table.add_column("Params")
    table.add_column("Size")
    table.add_column("Device")
    table.add_column("Status")
    table.add_column("Description")

    for name, info in MODELS.items():
        status = "[green]downloaded[/green]" if name in downloaded else "[dim]not downloaded[/dim]"
        table.add_row(
            name,
            info.params,
            f"{info.size_mb} MB",
            info.recommended_device,
            status,
            info.description,
        )

    console.print(table)


@app.command("download")
def download(
    name: str = typer.Argument(help="Model name to download"),
) -> None:
    """Download a speech recognition model."""
    cfg = load_config()
    mdir = models_dir(cfg)

    if is_model_downloaded(name, mdir):
        console.print(f"[yellow]Model '{name}' is already downloaded.[/yellow]")
        raise typer.Exit()

    try:
        download_model(name, mdir)
    except ValueError as e:
        console.print(f"[red]{e}[/red]")
        raise typer.Exit(code=1)


@app.command("remove")
def remove(
    name: str = typer.Argument(help="Model name to remove"),
) -> None:
    """Remove a downloaded model."""
    cfg = load_config()
    mdir = models_dir(cfg)

    try:
        remove_model(name, mdir)
    except (ValueError, FileNotFoundError) as e:
        console.print(f"[red]{e}[/red]")
        raise typer.Exit(code=1)


@app.command("info")
def info(
    name: str = typer.Argument(help="Model name"),
) -> None:
    """Show detailed information about a model."""
    cfg = load_config()
    mdir = models_dir(cfg)

    try:
        model_info = get_model_info(name)
    except ValueError as e:
        console.print(f"[red]{e}[/red]")
        raise typer.Exit(code=1)

    downloaded = is_model_downloaded(name, mdir)
    model_path = mdir / name

    console.print(f"[bold]Model:[/bold] {name}")
    console.print(f"[bold]Parameters:[/bold] {model_info.params}")
    console.print(f"[bold]Size:[/bold] {model_info.size_mb} MB")
    console.print(f"[bold]HuggingFace repo:[/bold] {model_info.repo}")
    console.print(f"[bold]Recommended device:[/bold] {model_info.recommended_device}")
    console.print(f"[bold]Description:[/bold] {model_info.description}")
    console.print(f"[bold]Downloaded:[/bold] {'yes' if downloaded else 'no'}")
    if downloaded:
        console.print(f"[bold]Local path:[/bold] {model_path}")
