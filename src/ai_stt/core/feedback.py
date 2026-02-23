"""Audio and visual feedback for recording states."""

from __future__ import annotations

import logging
import platform
import subprocess
import sys
import threading

logger = logging.getLogger(__name__)


def _play_tone_macos(freq: int, duration_ms: int) -> None:
    """Play a tone using macOS afplay + generated sound via say -o or afplay."""
    try:
        # Use osascript to trigger system sound
        subprocess.Popen(
            ["afplay", "/System/Library/Sounds/Tink.aiff"],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
    except FileNotFoundError:
        # Fallback: terminal bell
        sys.stderr.write("\a")
        sys.stderr.flush()


def _play_tone_macos_stop() -> None:
    """Play stop-recording sound on macOS (different from start)."""
    try:
        subprocess.Popen(
            ["afplay", "/System/Library/Sounds/Pop.aiff"],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
    except FileNotFoundError:
        sys.stderr.write("\a")
        sys.stderr.flush()


def _play_tone_linux(freq: int, duration_ms: int) -> None:
    """Play a tone on Linux using paplay or speaker-test or bell."""
    # Try paplay with a system sound
    for sound_path in (
        "/usr/share/sounds/freedesktop/stereo/message-new-instant.oga",
        "/usr/share/sounds/freedesktop/stereo/bell.oga",
        "/usr/share/sounds/gnome/default/alerts/drip.ogg",
    ):
        try:
            subprocess.Popen(
                ["paplay", sound_path],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
            return
        except FileNotFoundError:
            continue
    # Fallback: terminal bell
    sys.stderr.write("\a")
    sys.stderr.flush()


def _play_tone_windows(freq: int, duration_ms: int) -> None:
    """Play a beep on Windows."""
    try:
        import winsound
        winsound.Beep(freq, duration_ms)
    except (ImportError, RuntimeError):
        sys.stderr.write("\a")
        sys.stderr.flush()


def beep_start() -> None:
    """Play a short high-pitched beep indicating recording started."""
    def _play():
        system = platform.system()
        if system == "Darwin":
            _play_tone_macos(880, 150)
        elif system == "Windows":
            _play_tone_windows(880, 150)
        else:
            _play_tone_linux(880, 150)

    # Play in background thread to not block the event loop
    threading.Thread(target=_play, daemon=True).start()


def beep_stop() -> None:
    """Play a lower beep indicating recording stopped."""
    def _play():
        system = platform.system()
        if system == "Darwin":
            _play_tone_macos_stop()
        elif system == "Windows":
            _play_tone_windows(440, 200)
        else:
            _play_tone_linux(440, 200)

    threading.Thread(target=_play, daemon=True).start()


def beep_error() -> None:
    """Play error sound."""
    sys.stderr.write("\a")
    sys.stderr.flush()
