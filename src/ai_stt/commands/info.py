"""Command for showing system info: platform, display server, dependencies."""

from __future__ import annotations

import platform
import shutil

import typer
from rich.console import Console
from rich.table import Table

from ai_stt.core.display import Platform, check_dependencies, detect_platform, get_install_command


def info() -> None:
    """Show system info: OS, display server, and dependency status."""
    console = Console()
    plat = detect_platform()

    # ── System info ─────────────────────────────────────────────
    console.print("[bold]System Information[/bold]\n")
    console.print(f"  [bold]OS:[/bold]              {platform.system()} {platform.release()}")
    console.print(f"  [bold]Architecture:[/bold]    {platform.machine()}")
    console.print(f"  [bold]Python:[/bold]          {platform.python_version()}")
    console.print(f"  [bold]Platform:[/bold]        {plat.value}")

    # Platform-specific details
    if plat in (Platform.LINUX_X11, Platform.LINUX_WAYLAND):
        import os
        session_type = os.environ.get("XDG_SESSION_TYPE", "not set")
        desktop = os.environ.get("XDG_CURRENT_DESKTOP", "not set")
        console.print(f"  [bold]Display server:[/bold]  {session_type}")
        console.print(f"  [bold]Desktop:[/bold]         {desktop}")

    # ── Dependencies ────────────────────────────────────────────
    console.print("\n[bold]Dependencies[/bold]\n")

    deps = _get_dependency_list(plat)
    if not deps:
        console.print("  [green]No external dependencies required for this platform.[/green]")
    else:
        table = Table(show_header=True, box=None, padding=(0, 2))
        table.add_column("Tool", style="bold")
        table.add_column("Status")
        table.add_column("Purpose")

        all_ok = True
        for name, purpose in deps:
            found = shutil.which(name) is not None
            if found:
                status = "[green]installed[/green]"
            else:
                status = "[red]NOT FOUND[/red]"
                all_ok = False
            table.add_row(name, status, purpose)

        console.print(table)

        if not all_ok:
            missing = check_dependencies(plat)
            if missing:
                install_cmd = get_install_command(plat, missing)
                if install_cmd:
                    console.print(f"\n  [yellow]Install missing tools:[/yellow]  {install_cmd}")
        else:
            console.print("\n  [green]All dependencies are installed.[/green]")

    # ── Hotkey backend ──────────────────────────────────────────
    console.print("\n[bold]Hotkey Backend[/bold]\n")
    if plat in (Platform.LINUX_X11, Platform.LINUX_WAYLAND):
        console.print("  [bold]Backend:[/bold]  evdev (/dev/input)")
        # Check input group
        _check_input_group(console)
    elif plat == Platform.MACOS:
        console.print("  [bold]Backend:[/bold]  pynput")
        console.print("  [dim]Accessibility permissions may be required "
                       "(System Settings → Privacy & Security → Accessibility)[/dim]")
    elif plat == Platform.WINDOWS:
        console.print("  [bold]Backend:[/bold]  pynput")
    else:
        console.print("  [yellow]Unknown platform — hotkey support may not work.[/yellow]")

    # ── Quick summary ───────────────────────────────────────────
    console.print()
    missing = check_dependencies(plat)
    if not missing:
        console.print("[bold green]System is ready for stt![/bold green]")
    else:
        console.print("[bold yellow]Some dependencies are missing. Install them before running stt listen.[/bold yellow]")


def _get_dependency_list(plat: Platform) -> list[tuple[str, str]]:
    """Return list of (tool_name, purpose) for the current platform."""
    if plat == Platform.LINUX_X11:
        return [
            ("xclip", "Clipboard access (copy/paste text)"),
            ("xdotool", "Simulate keystrokes (Ctrl+V paste)"),
        ]
    elif plat == Platform.LINUX_WAYLAND:
        return [
            ("wl-copy", "Clipboard write (wl-clipboard)"),
            ("wl-paste", "Clipboard read (wl-clipboard)"),
            ("ydotool", "Simulate keystrokes (Ctrl+V paste)"),
        ]
    elif plat == Platform.MACOS:
        return [
            ("pbcopy", "Clipboard write (built-in)"),
            ("pbpaste", "Clipboard read (built-in)"),
            ("osascript", "Simulate keystrokes (built-in)"),
        ]
    elif plat == Platform.WINDOWS:
        return [
            ("powershell", "Clipboard and keystroke simulation (built-in)"),
        ]
    return []


def _check_input_group(console: Console) -> None:
    """Check if the user is in the 'input' group (Linux only)."""
    try:
        import grp
        import os
        username = os.getlogin()
        try:
            input_group = grp.getgrnam("input")
            if username in input_group.gr_mem or os.getgid() == input_group.gr_gid:
                console.print(f"  [green]User '{username}' is in the 'input' group.[/green]")
            else:
                console.print(
                    f"  [red]User '{username}' is NOT in the 'input' group.[/red]\n"
                    f"  [yellow]Fix with:[/yellow]  sudo usermod -aG input {username}\n"
                    f"  [dim]Then log out and back in.[/dim]"
                )
        except KeyError:
            console.print("  [yellow]'input' group not found on this system.[/yellow]")
    except Exception:
        pass
