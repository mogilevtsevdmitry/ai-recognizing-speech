"""Commands for viewing and editing configuration."""

from __future__ import annotations

import typer
from rich.console import Console
from rich.syntax import Syntax

from ai_stt.config.manager import config_path, load_config, save_config, set_config_value
from ai_stt.config.schema import AppConfig

app = typer.Typer(no_args_is_help=True)
console = Console()


@app.command("show")
def show() -> None:
    """Print current configuration."""
    import tomli_w

    cfg = load_config()
    toml_str = tomli_w.dumps(cfg.model_dump())
    syntax = Syntax(toml_str, "toml", theme="monokai")
    console.print(syntax)


@app.command("set")
def set_value(
    key: str = typer.Argument(help="Config key in 'section.field' format (e.g. general.model)"),
    value: str = typer.Argument(help="New value"),
) -> None:
    """Set a configuration value."""
    try:
        cfg = set_config_value(key, value)
        console.print(f"[green]Set {key} = {value}[/green]")
    except ValueError as e:
        console.print(f"[red]{e}[/red]")
        raise typer.Exit(code=1)


@app.command("reset")
def reset() -> None:
    """Reset configuration to defaults."""
    cfg = AppConfig()
    save_config(cfg)
    console.print("[green]Configuration reset to defaults.[/green]")


@app.command("path")
def path() -> None:
    """Print config file path."""
    console.print(str(config_path()))
