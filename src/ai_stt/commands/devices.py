"""Command for listing audio input devices."""

from __future__ import annotations

import typer
from rich.console import Console
from rich.table import Table


def devices() -> None:
    """List available audio input devices."""
    from ai_stt.core.audio import list_audio_devices

    console = Console()
    devs = list_audio_devices()

    if not devs:
        console.print("[yellow]No audio input devices found.[/yellow]")
        raise typer.Exit()

    table = Table(title="Audio Input Devices")
    table.add_column("Index", style="bold")
    table.add_column("Name")
    table.add_column("Channels")
    table.add_column("Sample Rate")
    table.add_column("Default")

    for dev in devs:
        default_mark = "[green]yes[/green]" if dev["is_default"] else ""
        table.add_row(
            str(dev["index"]),
            dev["name"],
            str(dev["channels"]),
            f"{dev['sample_rate']:.0f}",
            default_mark,
        )

    console.print(table)
