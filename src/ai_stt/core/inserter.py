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

    def save_active_window(self) -> None:
        """Save which window/app is currently active (called when recording starts).

        Override in platform backends that need to restore focus before pasting.
        """

    def _restore_active_window(self) -> None:
        """Restore focus to the saved window/app before pasting.

        Override in platform backends that need to restore focus.
        """

    def insert_text(self, text: str) -> None:
        """Insert text at the current cursor position."""
        old_clipboard = None
        if self.restore_clipboard:
            old_clipboard = self._save_clipboard()
            logger.debug("Saved old clipboard (%s)",
                         f"{len(old_clipboard)} chars" if old_clipboard else "empty")

        try:
            self._set_clipboard(text)
            logger.debug("Clipboard set to %d chars", len(text))

            # Verify clipboard was actually set
            verify = self._save_clipboard()
            if verify and verify == text:
                logger.debug("Clipboard verified OK")
            else:
                logger.warning("Clipboard verification failed: got %d chars, expected %d",
                               len(verify) if verify else 0, len(text))

            self._restore_active_window()
            time.sleep(self.paste_delay_ms / 1000)
            logger.debug("Sending paste keystroke...")
            self._paste()
            time.sleep(0.15)  # Wait for paste to complete
            logger.debug("Paste keystroke sent")
        finally:
            if self.restore_clipboard and old_clipboard is not None:
                time.sleep(0.1)
                self._set_clipboard(old_clipboard)
                logger.debug("Restored old clipboard")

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
    """Text insertion for macOS using pbcopy/pbpaste + Quartz Cmd+V.

    Saves the frontmost application when recording starts, and re-activates it
    before pasting so text goes into the correct window (not the terminal
    running stt listen).

    Paste hierarchy (tries each, falls back on failure):
      1. Quartz CGEventPost — posts Cmd+V at HID level to the frontmost app
      2. AppleScript — requires Automation permission for System Events
      3. pynput Controller — last resort, may target wrong process
    """

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._saved_app_bundle: str | None = None

    def save_active_window(self) -> None:
        """Remember the frontmost application (called when recording starts)."""
        try:
            # Get bundle identifier of the frontmost app — doesn't need Automation perms
            result = subprocess.run(
                [
                    "osascript", "-e",
                    'tell application "System Events" to get bundle identifier '
                    'of first application process whose frontmost is true',
                ],
                capture_output=True, text=True, timeout=2,
            )
            if result.returncode == 0 and result.stdout.strip():
                self._saved_app_bundle = result.stdout.strip()
                logger.info("Saved frontmost app: %s", self._saved_app_bundle)
            else:
                self._saved_app_bundle = None
                logger.warning("Could not get frontmost app: %s", result.stderr.strip())
        except (subprocess.TimeoutExpired, FileNotFoundError) as e:
            logger.warning("Could not save frontmost app: %s", e)
            self._saved_app_bundle = None

    def _restore_active_window(self) -> None:
        """Activate the previously saved application before pasting."""
        if not self._saved_app_bundle:
            logger.debug("No saved app to restore")
            return
        try:
            # 'open -b' activates an app by bundle ID — no special perms needed
            subprocess.run(
                ["open", "-b", self._saved_app_bundle],
                capture_output=True, timeout=3,
            )
            logger.info("Activated app: %s", self._saved_app_bundle)
            time.sleep(0.3)  # Give the app time to come to front
        except (subprocess.TimeoutExpired, FileNotFoundError) as e:
            logger.warning("Could not activate app %s: %s", self._saved_app_bundle, e)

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
        try:
            self._paste_quartz()
        except Exception as e:
            logger.warning("Quartz paste failed (%s), trying AppleScript", e)
            try:
                self._paste_applescript()
            except Exception as e2:
                logger.warning("AppleScript paste failed (%s), falling back to pynput", e2)
                self._paste_pynput()

    @staticmethod
    def _paste_quartz() -> None:
        """Simulate Cmd+V via Quartz CGEventPost — posts to the frontmost app."""
        from Quartz import (
            CGEventCreateKeyboardEvent,
            CGEventPost,
            CGEventSetFlags,
            CGEventSourceCreate,
            kCGEventFlagMaskCommand,
            kCGEventSourceStateHIDSystemState,
            kCGHIDEventTap,
        )

        # macOS virtual keycode for 'v' is 9
        V_KEYCODE = 9

        # Create a proper event source (HID system state)
        source = CGEventSourceCreate(kCGEventSourceStateHIDSystemState)

        # Key down with Cmd modifier
        event_down = CGEventCreateKeyboardEvent(source, V_KEYCODE, True)
        CGEventSetFlags(event_down, kCGEventFlagMaskCommand)
        CGEventPost(kCGHIDEventTap, event_down)

        time.sleep(0.05)  # Allow key-down to be processed before key-up

        # Key up
        event_up = CGEventCreateKeyboardEvent(source, V_KEYCODE, False)
        CGEventSetFlags(event_up, kCGEventFlagMaskCommand)
        CGEventPost(kCGHIDEventTap, event_up)

        logger.debug("Cmd+V sent via Quartz CGEventPost (HID system source)")

    @staticmethod
    def _paste_applescript() -> None:
        """Fallback: simulate Cmd+V via osascript — requires Automation permission."""
        subprocess.run(
            [
                "osascript", "-e",
                'tell application "System Events" to keystroke "v" using command down',
            ],
            capture_output=True, timeout=3,
        )
        logger.debug("Cmd+V sent via AppleScript")

    @staticmethod
    def _paste_pynput() -> None:
        """Last resort fallback: simulate Cmd+V via pynput."""
        from pynput.keyboard import Controller, Key

        kb = Controller()
        kb.press(Key.cmd)
        kb.press('v')
        kb.release('v')
        kb.release(Key.cmd)
        logger.debug("Cmd+V sent via pynput")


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
