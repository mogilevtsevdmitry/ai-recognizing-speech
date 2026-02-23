"""Interactive first-run setup wizard. Cross-platform: Linux, macOS, Windows."""

from __future__ import annotations

import os
import platform
import shutil
from pathlib import Path

import typer
from rich.console import Console

from ai_stt.config.manager import load_config, models_dir, save_config
from ai_stt.core.display import Platform, check_dependencies, detect_platform, get_install_command
from ai_stt.models.downloader import download_model, is_model_downloaded
from ai_stt.models.registry import MODELS

console = Console()


# ── Permission checks ─────────────────────────────────────────────────────────

def _check_linux_input_group() -> bool:
    """Check if current user is in the 'input' group (Linux only)."""
    try:
        import grp
        input_group = grp.getgrnam("input")
        return os.getlogin() in input_group.gr_mem or os.getgid() == input_group.gr_gid
    except (KeyError, OSError, ImportError):
        return False


def _step_permissions(plat: Platform) -> None:
    """Step 1: Check platform-specific permissions."""
    console.print("[bold]1. Checking permissions...[/bold]")

    if plat in (Platform.LINUX_X11, Platform.LINUX_WAYLAND):
        if _check_linux_input_group():
            console.print("  [green]User is in 'input' group.[/green]")
        else:
            console.print(
                "  [yellow]User is NOT in 'input' group.[/yellow]\n"
                "  Global hotkeys require access to /dev/input devices.\n"
                "  Run this command and then log out/in:\n"
                "  [bold]sudo usermod -aG input $USER[/bold]"
            )

    elif plat == Platform.MACOS:
        console.print(
            "  [cyan]macOS[/cyan]: Global hotkeys require Accessibility permissions.\n"
            "  On first run, macOS will prompt you to grant access to your terminal app.\n"
            "  Go to: System Settings > Privacy & Security > Accessibility > enable your terminal."
        )

    elif plat == Platform.WINDOWS:
        console.print(
            "  [cyan]Windows[/cyan]: No special permissions needed.\n"
            "  Global hotkeys work out of the box."
        )


def _step_dependencies(plat: Platform) -> None:
    """Step 2: Check system tools."""
    console.print("\n[bold]2. Checking system dependencies...[/bold]")
    console.print(f"  Platform: [cyan]{plat.value}[/cyan]")

    missing = check_dependencies(plat)
    if missing:
        install_cmd = get_install_command(plat, missing)
        console.print(f"  [yellow]Missing tools: {', '.join(missing)}[/yellow]")
        if install_cmd:
            console.print(f"  Install with: [bold]{install_cmd}[/bold]")
    else:
        console.print("  [green]All required tools installed.[/green]")


def _step_audio() -> None:
    """Step 3: List audio devices."""
    console.print("\n[bold]3. Audio devices...[/bold]")
    try:
        from ai_stt.core.audio import list_audio_devices

        devs = list_audio_devices()
        if devs:
            for dev in devs:
                marker = " (default)" if dev["is_default"] else ""
                console.print(f"  [{dev['index']}] {dev['name']}{marker}")
        else:
            console.print("  [yellow]No audio input devices found.[/yellow]")
    except Exception as e:
        console.print(f"  [red]Error listing devices: {e}[/red]")


def _step_model(cfg, mdir) -> str:
    """Step 4: Model selection and download."""
    console.print("\n[bold]4. Model selection...[/bold]")
    console.print("  Available models:")
    for name, info in MODELS.items():
        status = "[green]downloaded[/green]" if is_model_downloaded(name, mdir) else ""
        console.print(f"  - {name} ({info.size_mb}MB, {info.params}) {status}")

    model_name = typer.prompt("\n  Which model to use?", default="small")
    if model_name not in MODELS:
        console.print(f"[red]Unknown model: {model_name}[/red]")
        raise typer.Exit(code=1)

    if not is_model_downloaded(model_name, mdir):
        if typer.confirm(f"  Download '{model_name}' now?", default=True):
            download_model(model_name, mdir)

    return model_name


def _step_hotkey(cfg, plat: Platform) -> tuple[str, str]:
    """Step 5: Hotkey configuration."""
    console.print("\n[bold]5. Hotkey configuration...[/bold]")

    if plat == Platform.MACOS:
        console.print("  [dim]On macOS, use KEY_F8, KEY_F9, etc. (Fn keys).[/dim]")
    elif plat == Platform.WINDOWS:
        console.print("  [dim]On Windows, use KEY_PAUSE, KEY_SCROLLLOCK, KEY_F8, etc.[/dim]")
    else:
        console.print("  [dim]On Linux, use evdev key names: KEY_PAUSE, KEY_F8, etc.[/dim]")

    hotkey = typer.prompt("  Hotkey", default=cfg.general.hotkey)
    mode = typer.prompt("  Mode (toggle/hold)", default=cfg.general.hotkey_mode)
    return hotkey, mode


def _step_autostart_linux() -> None:
    """Step 6 (Linux only): Optional systemd service."""
    if platform.system() != "Linux":
        return

    if not typer.confirm("\nInstall systemd user service for auto-start?", default=False):
        return

    service_dir = Path.home() / ".config" / "systemd" / "user"
    service_dir.mkdir(parents=True, exist_ok=True)
    stt_path = shutil.which("stt") or "stt"

    service_content = f"""\
[Unit]
Description=AI Speech-to-Text Listener
After=graphical-session.target

[Service]
Type=simple
ExecStart={stt_path} listen
Restart=on-failure
RestartSec=3
Environment=XDG_SESSION_TYPE={os.environ.get('XDG_SESSION_TYPE', '')}
Environment=DISPLAY={os.environ.get('DISPLAY', '')}
Environment=WAYLAND_DISPLAY={os.environ.get('WAYLAND_DISPLAY', '')}
Environment=XDG_RUNTIME_DIR={os.environ.get('XDG_RUNTIME_DIR', '')}

[Install]
WantedBy=default.target
"""
    service_file = service_dir / "ai-stt.service"
    service_file.write_text(service_content)
    console.print(f"[green]Service installed: {service_file}[/green]")
    console.print("[dim]Enable with: systemctl --user enable --now ai-stt[/dim]")


# ── Main wizard ───────────────────────────────────────────────────────────────

def setup() -> None:
    """Interactive first-run setup."""
    console.print("[bold]AI-STT Setup Wizard[/bold]\n")

    plat = detect_platform()
    cfg = load_config()
    mdir = models_dir(cfg)

    _step_permissions(plat)
    _step_dependencies(plat)
    _step_audio()

    model_name = _step_model(cfg, mdir)
    cfg.general.model = model_name

    hotkey, mode = _step_hotkey(cfg, plat)
    cfg.general.hotkey = hotkey
    cfg.general.hotkey_mode = mode

    save_config(cfg)
    console.print("\n[green]Configuration saved.[/green]")

    _step_autostart_linux()

    console.print("\n[bold green]Setup complete![/bold green]")
    console.print("Start the listener with: [bold]stt listen[/bold]")
    console.print("Or test it first with:   [bold]stt test[/bold]")
