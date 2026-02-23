"""Platform and display server detection: Linux (X11/Wayland), macOS, Windows."""

from __future__ import annotations

import os
import platform
import shutil
from enum import Enum


class Platform(Enum):
    LINUX_X11 = "linux-x11"
    LINUX_WAYLAND = "linux-wayland"
    MACOS = "macos"
    WINDOWS = "windows"
    UNKNOWN = "unknown"


def detect_platform() -> Platform:
    """Detect the current OS and display server."""
    system = platform.system()

    if system == "Darwin":
        return Platform.MACOS

    if system == "Windows":
        return Platform.WINDOWS

    if system == "Linux":
        xdg_session = os.environ.get("XDG_SESSION_TYPE", "").lower()
        if xdg_session == "wayland":
            return Platform.LINUX_WAYLAND
        if xdg_session == "x11":
            return Platform.LINUX_X11

        if os.environ.get("WAYLAND_DISPLAY"):
            return Platform.LINUX_WAYLAND
        if os.environ.get("DISPLAY"):
            return Platform.LINUX_X11

        # Fallback for Linux without graphical session (e.g. systemd service)
        return Platform.LINUX_X11

    return Platform.UNKNOWN


def check_dependencies(plat: Platform) -> list[str]:
    """Check for required system tools. Returns list of missing items with install hints."""
    missing = []

    if plat == Platform.LINUX_X11:
        if not shutil.which("xclip"):
            missing.append("xclip")
        if not shutil.which("xdotool"):
            missing.append("xdotool")

    elif plat == Platform.LINUX_WAYLAND:
        if not shutil.which("wl-copy"):
            missing.append("wl-clipboard")
        if not shutil.which("ydotool"):
            missing.append("ydotool")

    elif plat == Platform.MACOS:
        # pbcopy/pbpaste and osascript are built-in on macOS — nothing to check
        pass

    elif plat == Platform.WINDOWS:
        # All Windows tools are built-in (PowerShell, .NET clipboard) — nothing to check
        pass

    return missing


def get_install_command(plat: Platform, missing: list[str]) -> str:
    """Return platform-specific install command for missing dependencies."""
    if plat in (Platform.LINUX_X11, Platform.LINUX_WAYLAND):
        return f"sudo apt install {' '.join(missing)}"
    return ""


def is_linux() -> bool:
    return platform.system() == "Linux"


def is_macos() -> bool:
    return platform.system() == "Darwin"


def is_windows() -> bool:
    return platform.system() == "Windows"
