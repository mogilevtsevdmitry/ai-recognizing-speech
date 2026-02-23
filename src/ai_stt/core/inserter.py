"""Text insertion at cursor position via clipboard-paste approach.

Supports: Linux (X11, Wayland), macOS, Windows.
"""

from __future__ import annotations

import logging
import subprocess
import time
from abc import ABC, abstractmethod

from ai_stt.core.display import Platform

logger = logging.getLogger(__name__)


class TextInsertionBackend(ABC):
    """Abstract backend for inserting text at cursor position."""

    def __init__(self, paste_delay_ms: int = 50, restore_clipboard: bool = True):
        self.paste_delay_ms = paste_delay_ms
        self.restore_clipboard = restore_clipboard

    @abstractmethod
    def _save_clipboard(self) -> str | None:
        """Save current clipboard content."""

    @abstractmethod
    def _set_clipboard(self, text: str) -> None:
        """Set clipboard content."""

    @abstractmethod
    def _paste(self) -> None:
        """Simulate paste keystroke."""

    def insert_text(self, text: str) -> None:
        """Insert text at the current cursor position."""
        old_clipboard = None
        if self.restore_clipboard:
            old_clipboard = self._save_clipboard()

        try:
            self._set_clipboard(text)
            time.sleep(self.paste_delay_ms / 1000)
            self._paste()
            time.sleep(0.1)  # Wait for paste to complete
        finally:
            if self.restore_clipboard and old_clipboard is not None:
                time.sleep(0.05)
                self._set_clipboard(old_clipboard)

        logger.info("Text inserted (%d chars)", len(text))


# ---------------------------------------------------------------------------
# Linux X11
# ---------------------------------------------------------------------------

class X11Backend(TextInsertionBackend):
    """Text insertion for X11 using xclip + xdotool."""

    TERMINAL_CLASSES = {
        "gnome-terminal",
        "gnome-terminal-server",
        "konsole",
        "xterm",
        "urxvt",
        "alacritty",
        "kitty",
        "terminator",
        "tilix",
        "xfce4-terminal",
        "mate-terminal",
        "lxterminal",
        "st",
        "wezterm",
    }

    def _save_clipboard(self) -> str | None:
        try:
            result = subprocess.run(
                ["xclip", "-selection", "clipboard", "-o"],
                capture_output=True, text=True, timeout=2,
            )
            return result.stdout if result.returncode == 0 else None
        except (subprocess.TimeoutExpired, FileNotFoundError):
            return None

    def _set_clipboard(self, text: str) -> None:
        subprocess.run(
            ["xclip", "-selection", "clipboard"],
            input=text, text=True, timeout=2,
        )

    def _is_terminal_focused(self) -> bool:
        try:
            result = subprocess.run(
                ["xdotool", "getactivewindow", "getwindowclassname"],
                capture_output=True, text=True, timeout=2,
            )
            return result.stdout.strip().lower() in self.TERMINAL_CLASSES
        except (subprocess.TimeoutExpired, FileNotFoundError):
            return False

    def _paste(self) -> None:
        if self._is_terminal_focused():
            subprocess.run(["xdotool", "key", "ctrl+shift+v"], timeout=2)
        else:
            subprocess.run(["xdotool", "key", "ctrl+v"], timeout=2)


# ---------------------------------------------------------------------------
# Linux Wayland
# ---------------------------------------------------------------------------

class WaylandBackend(TextInsertionBackend):
    """Text insertion for Wayland using wl-copy + ydotool."""

    def _save_clipboard(self) -> str | None:
        try:
            result = subprocess.run(
                ["wl-paste", "--no-newline"],
                capture_output=True, text=True, timeout=2,
            )
            return result.stdout if result.returncode == 0 else None
        except (subprocess.TimeoutExpired, FileNotFoundError):
            return None

    def _set_clipboard(self, text: str) -> None:
        subprocess.run(["wl-copy"], input=text, text=True, timeout=2)

    def _paste(self) -> None:
        # ydotool kernel keycodes: 29=KEY_LEFTCTRL, 47=KEY_V
        subprocess.run(["ydotool", "key", "29:1", "47:1", "47:0", "29:0"], timeout=2)


# ---------------------------------------------------------------------------
# macOS
# ---------------------------------------------------------------------------

class MacOSBackend(TextInsertionBackend):
    """Text insertion for macOS using pbcopy/pbpaste + osascript (Cmd+V)."""

    def _save_clipboard(self) -> str | None:
        try:
            result = subprocess.run(
                ["pbpaste"],
                capture_output=True, text=True, timeout=2,
            )
            return result.stdout if result.returncode == 0 else None
        except (subprocess.TimeoutExpired, FileNotFoundError):
            return None

    def _set_clipboard(self, text: str) -> None:
        subprocess.run(["pbcopy"], input=text, text=True, timeout=2)

    def _paste(self) -> None:
        # Use osascript to simulate Cmd+V
        script = 'tell application "System Events" to keystroke "v" using command down'
        subprocess.run(["osascript", "-e", script], timeout=2)


# ---------------------------------------------------------------------------
# Windows
# ---------------------------------------------------------------------------

class WindowsBackend(TextInsertionBackend):
    """Text insertion for Windows using PowerShell clipboard + SendKeys."""

    def _save_clipboard(self) -> str | None:
        try:
            result = subprocess.run(
                ["powershell", "-Command", "Get-Clipboard"],
                capture_output=True, text=True, timeout=5,
            )
            return result.stdout.rstrip("\r\n") if result.returncode == 0 else None
        except (subprocess.TimeoutExpired, FileNotFoundError):
            return None

    def _set_clipboard(self, text: str) -> None:
        # Escape text for PowerShell: wrap in single quotes, escape existing quotes
        escaped = text.replace("'", "''")
        subprocess.run(
            ["powershell", "-Command", f"Set-Clipboard -Value '{escaped}'"],
            timeout=5,
        )

    def _paste(self) -> None:
        # Use PowerShell + .NET to send Ctrl+V
        script = (
            "Add-Type -AssemblyName System.Windows.Forms; "
            "[System.Windows.Forms.SendKeys]::SendWait('^v')"
        )
        subprocess.run(["powershell", "-Command", script], timeout=5)


# ---------------------------------------------------------------------------
# Factory
# ---------------------------------------------------------------------------

def create_inserter(
    plat: Platform,
    paste_delay_ms: int = 50,
    restore_clipboard: bool = True,
) -> TextInsertionBackend:
    """Create the appropriate text insertion backend for the current platform."""
    backends = {
        Platform.LINUX_X11: X11Backend,
        Platform.LINUX_WAYLAND: WaylandBackend,
        Platform.MACOS: MacOSBackend,
        Platform.WINDOWS: WindowsBackend,
    }
    cls = backends.get(plat)
    if cls is None:
        logger.warning("Unknown platform %s, defaulting to X11 backend", plat)
        cls = X11Backend
    return cls(paste_delay_ms, restore_clipboard)
