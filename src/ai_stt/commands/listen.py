"""Commands for starting/stopping/checking the STT listener."""

from __future__ import annotations

import asyncio
import os
import signal
from typing import Optional

import typer
from rich.console import Console

from ai_stt.config.manager import load_config, models_dir, pid_file_path
from ai_stt.models.downloader import is_model_downloaded

console = Console()


def listen(
    model: Optional[str] = typer.Option(None, help="Override model from config"),
    language: Optional[str] = typer.Option(None, help="Language code or 'auto'"),
    hotkey: Optional[str] = typer.Option(None, help="Hotkey (e.g. KEY_PAUSE, KEY_F8)"),
    mode: Optional[str] = typer.Option(None, help="Mode: toggle or hold"),
    device: Optional[str] = typer.Option(None, help="Audio input device"),
    verbose: bool = typer.Option(False, "--verbose", "-v", help="Enable debug logging"),
) -> None:
    """Start listening for hotkey to record and transcribe speech."""
    if verbose:
        import logging
        logging.basicConfig(
            level=logging.DEBUG,
            format="%(asctime)s [%(name)s] %(levelname)s: %(message)s",
            datefmt="%H:%M:%S",
        )

    cfg = load_config()
    mdir = models_dir(cfg)

    # Apply CLI overrides
    if model:
        cfg.general.model = model
    if language:
        cfg.general.language = language
    if hotkey:
        cfg.general.hotkey = hotkey
    if mode:
        cfg.general.hotkey_mode = mode
    if device:
        cfg.audio.device = device

    # Check model is downloaded
    model_name = cfg.general.model
    model_path = mdir / model_name

    if not is_model_downloaded(model_name, mdir):
        from ai_stt.models.downloader import get_downloaded_models
        available = get_downloaded_models(mdir)
        console.print(
            f"[red]Model '{model_name}' is not downloaded.[/red]"
        )
        if available:
            console.print(
                f"[yellow]Downloaded models: {', '.join(available)}[/yellow]\n"
                f"Switch model:   [bold]stt model use {available[0]}[/bold]\n"
                f"Or use flag:    [bold]stt listen --model {available[0]}[/bold]\n"
                f"Or download:    [bold]stt model download {model_name}[/bold]"
            )
        else:
            console.print(
                f"Download it first: [bold]stt model download {model_name}[/bold]"
            )
        raise typer.Exit(code=1)

    # Write PID file
    pid_path = pid_file_path()
    pid_path.parent.mkdir(parents=True, exist_ok=True)
    pid_path.write_text(str(os.getpid()))

    try:
        from ai_stt.core.pipeline import Pipeline

        pipeline = Pipeline(cfg=cfg, model_path=model_path)
        asyncio.run(pipeline.run())
    finally:
        if pid_path.exists():
            pid_path.unlink()


def stop() -> None:
    """Stop a running STT listener."""
    pid_path = pid_file_path()
    if not pid_path.exists():
        console.print("[yellow]No running listener found.[/yellow]")
        raise typer.Exit()

    pid = int(pid_path.read_text().strip())
    try:
        os.kill(pid, signal.SIGTERM)
        console.print(f"[green]Sent stop signal to listener (PID {pid}).[/green]")
    except ProcessLookupError:
        console.print(f"[yellow]Listener process (PID {pid}) not found. Cleaning up.[/yellow]")
        pid_path.unlink()
    except PermissionError:
        console.print(f"[red]Cannot stop listener (PID {pid}): permission denied.[/red]")
        raise typer.Exit(code=1)


def status() -> None:
    """Show listener status."""
    pid_path = pid_file_path()

    if not pid_path.exists():
        console.print("[dim]Listener is not running.[/dim]")
        return

    pid = int(pid_path.read_text().strip())
    try:
        os.kill(pid, 0)  # Check if process exists
        console.print(f"[green]Listener is running (PID {pid}).[/green]")

        cfg = load_config()
        console.print(f"  Model: {cfg.general.model}")
        console.print(f"  Hotkey: {cfg.general.hotkey}")
        console.print(f"  Mode: {cfg.general.hotkey_mode}")
    except ProcessLookupError:
        console.print("[yellow]Listener PID file exists but process is not running. Cleaning up.[/yellow]")
        pid_path.unlink()
