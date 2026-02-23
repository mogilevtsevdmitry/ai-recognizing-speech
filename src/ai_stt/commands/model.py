"""Commands for managing speech recognition models."""

from __future__ import annotations

import typer
from rich.console import Console
from rich.table import Table

from ai_stt.config.manager import load_config, models_dir, save_config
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
    active_model = cfg.general.model

    table = Table(title="Available Models")
    table.add_column("", style="bold")  # active indicator
    table.add_column("Name", style="bold")
    table.add_column("Params")
    table.add_column("Size")
    table.add_column("Device")
    table.add_column("Status")
    table.add_column("Description")

    for name, info in MODELS.items():
        is_active = name == active_model
        marker = "[green]>[/green]" if is_active else " "
        if name in downloaded:
            status = "[green]downloaded[/green]"
            if is_active:
                status += " [bold green](active)[/bold green]"
        else:
            status = "[dim]not downloaded[/dim]"
        table.add_row(
            marker,
            name,
            info.params,
            f"{info.size_mb} MB",
            info.recommended_device,
            status,
            info.description,
        )

    console.print(table)
    console.print(f"\n[dim]Active model: [bold]{active_model}[/bold]. "
                  f"Change with: stt model use <name>[/dim]")


@app.command("download")
def download(
    name: str = typer.Argument(help="Model name to download"),
    set_active: bool = typer.Option(True, "--set-active/--no-set-active",
                                     help="Set as active model after download"),
) -> None:
    """Download a speech recognition model."""
    cfg = load_config()
    mdir = models_dir(cfg)

    if is_model_downloaded(name, mdir):
        console.print(f"[yellow]Model '{name}' is already downloaded.[/yellow]")
        if cfg.general.model != name:
            console.print(
                f"[dim]To use it: [bold]stt model use {name}[/bold][/dim]"
            )
        raise typer.Exit()

    try:
        download_model(name, mdir)
    except ValueError as e:
        console.print(f"[red]{e}[/red]")
        raise typer.Exit(code=1)

    # Auto-set as active model
    if set_active:
        cfg.general.model = name
        save_config(cfg)
        console.print(f"[green]Model '{name}' set as active.[/green]")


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
    is_active = cfg.general.model == name

    console.print(f"[bold]Model:[/bold] {name}")
    console.print(f"[bold]Parameters:[/bold] {model_info.params}")
    console.print(f"[bold]Size:[/bold] {model_info.size_mb} MB")
    console.print(f"[bold]HuggingFace repo:[/bold] {model_info.repo}")
    console.print(f"[bold]Recommended device:[/bold] {model_info.recommended_device}")
    console.print(f"[bold]Description:[/bold] {model_info.description}")
    console.print(f"[bold]Downloaded:[/bold] {'yes' if downloaded else 'no'}")
    console.print(f"[bold]Active:[/bold] {'yes' if is_active else 'no'}")
    if downloaded:
        console.print(f"[bold]Local path:[/bold] {model_path}")


@app.command("use")
def use(
    name: str = typer.Argument(help="Model name to set as active"),
) -> None:
    """Set the active model for speech recognition."""
    cfg = load_config()
    mdir = models_dir(cfg)

    # Validate model name
    try:
        get_model_info(name)
    except ValueError as e:
        console.print(f"[red]{e}[/red]")
        raise typer.Exit(code=1)

    if not is_model_downloaded(name, mdir):
        console.print(
            f"[red]Model '{name}' is not downloaded.[/red]\n"
            f"Download it first: [bold]stt model download {name}[/bold]"
        )
        raise typer.Exit(code=1)

    cfg.general.model = name
    save_config(cfg)
    console.print(f"[green]Active model set to [bold]{name}[/bold].[/green]")


@app.command("scan")
def scan() -> None:
    """Scan the computer for existing Whisper models."""
    from ai_stt.models.scanner import scan_all_models, link_model, FoundModel

    cfg = load_config()
    mdir = models_dir(cfg)

    console.print("[bold]Scanning for Whisper models...[/bold]\n")
    found = scan_all_models(mdir)

    if not found:
        console.print("[dim]No external Whisper models found on this computer.[/dim]")
        return

    # Split into compatible and incompatible
    compatible = [m for m in found if m.compatible]
    incompatible = [m for m in found if not m.compatible]

    if compatible:
        table = Table(title="Compatible Models (CTranslate2 format)")
        table.add_column("#", style="bold")
        table.add_column("Name", style="bold green")
        table.add_column("Size")
        table.add_column("Source")
        table.add_column("Path")

        for i, m in enumerate(compatible, 1):
            size_str = f"{m.size_bytes / 1024 / 1024:.0f} MB" if m.size_bytes else "?"
            table.add_row(
                str(i),
                m.name,
                size_str,
                m.source,
                str(m.path),
            )
        console.print(table)

        # Offer to link compatible models
        for m in compatible:
            if m.name in MODELS and not is_model_downloaded(m.name, mdir):
                console.print(
                    f"\n[green]Model '{m.name}' can be linked instead of downloading![/green]"
                )
                console.print(
                    f"  Run: [bold]stt model link {m.name}[/bold]"
                )

    if incompatible:
        console.print()
        table = Table(title="Incompatible Models (GGML / whisper.cpp format)")
        table.add_column("Name", style="bold yellow")
        table.add_column("Size")
        table.add_column("Source")
        table.add_column("Path")
        table.add_column("Notes")

        for m in incompatible:
            size_str = f"{m.size_bytes / 1024 / 1024:.0f} MB" if m.size_bytes else "?"
            table.add_row(
                m.name,
                size_str,
                m.source,
                str(m.path),
                m.notes,
            )
        console.print(table)
        console.print(
            "\n[yellow]GGML models (whisper.cpp) are not compatible with this tool.[/yellow]\n"
            "[dim]This tool uses faster-whisper (CTranslate2 format).\n"
            "Download compatible versions with: stt model download <name>[/dim]"
        )


@app.command("link")
def link(
    name: str = typer.Argument(help="Model name to link from external location"),
) -> None:
    """Link an existing CTranslate2 model found by 'stt model scan'."""
    from ai_stt.models.scanner import scan_all_models, link_model

    cfg = load_config()
    mdir = models_dir(cfg)

    if is_model_downloaded(name, mdir):
        console.print(f"[yellow]Model '{name}' is already available locally.[/yellow]")
        raise typer.Exit()

    # Scan and find the requested model
    found = scan_all_models(mdir)
    matching = [m for m in found if m.name == name and m.compatible]

    if not matching:
        console.print(
            f"[red]No compatible external model '{name}' found.[/red]\n"
            f"Run [bold]stt model scan[/bold] to see available models,\n"
            f"or [bold]stt model download {name}[/bold] to download from HuggingFace."
        )
        raise typer.Exit(code=1)

    model = matching[0]
    try:
        target = link_model(model, mdir)
        console.print(
            f"[green]Model '{name}' linked:[/green]\n"
            f"  {target} -> {model.path}"
        )
    except (ValueError, FileExistsError) as e:
        console.print(f"[red]{e}[/red]")
        raise typer.Exit(code=1)
