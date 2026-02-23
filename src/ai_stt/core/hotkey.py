"""Global hotkey listener. Cross-platform: evdev (Linux), pynput (macOS/Windows)."""

from __future__ import annotations

import asyncio
import logging
import platform
from abc import ABC, abstractmethod
from collections.abc import Callable
from typing import Literal

from ai_stt.core.display import is_linux

logger = logging.getLogger(__name__)

# ── Key name mapping ──────────────────────────────────────────────────────────
# Canonical key names used in config.  Maps to platform-specific codes at runtime.

# pynput key names (macOS / Windows)
_PYNPUT_SPECIAL_KEYS: dict[str, str] = {
    "KEY_PAUSE": "pause",
    "KEY_SCROLLLOCK": "scroll_lock",
    "KEY_F1": "f1", "KEY_F2": "f2", "KEY_F3": "f3", "KEY_F4": "f4",
    "KEY_F5": "f5", "KEY_F6": "f6", "KEY_F7": "f7", "KEY_F8": "f8",
    "KEY_F9": "f9", "KEY_F10": "f10", "KEY_F11": "f11", "KEY_F12": "f12",
    "KEY_F13": "f13", "KEY_F14": "f14", "KEY_F15": "f15", "KEY_F16": "f16",
    "KEY_F17": "f17", "KEY_F18": "f18", "KEY_F19": "f19", "KEY_F20": "f20",
    "KEY_INSERT": "insert", "KEY_DELETE": "delete",
    "KEY_HOME": "home", "KEY_END": "end",
    "KEY_PAGEUP": "page_up", "KEY_PAGEDOWN": "page_down",
    "KEY_NUMLOCK": "num_lock", "KEY_CAPSLOCK": "caps_lock",
    "KEY_PRINT": "print_screen",
}


# ── Abstract base ─────────────────────────────────────────────────────────────

class BaseHotkeyListener(ABC):
    """Interface for hotkey listeners."""

    def __init__(
        self,
        key_name: str = "KEY_PAUSE",
        mode: Literal["toggle", "hold"] = "toggle",
        on_start: Callable[[], None] | None = None,
        on_stop: Callable[[], None] | None = None,
    ):
        self.key_name = key_name
        self.mode = mode
        self.on_start = on_start
        self.on_stop = on_stop
        self._recording = False

    @abstractmethod
    async def listen(self) -> None:
        """Start listening.  Blocks until stop() is called."""

    @abstractmethod
    def stop(self) -> None:
        """Signal the listener to stop."""

    @property
    def is_recording(self) -> bool:
        return self._recording

    # ── shared toggle / hold logic ────────────────────────────────────────

    def _handle_key_down(self) -> None:
        if self.mode == "toggle":
            if not self._recording:
                self._recording = True
                logger.info("Hotkey pressed: START recording")
                if self.on_start:
                    self.on_start()
            else:
                self._recording = False
                logger.info("Hotkey pressed: STOP recording")
                if self.on_stop:
                    self.on_stop()
        elif self.mode == "hold" and not self._recording:
            self._recording = True
            logger.info("Hotkey held: START recording")
            if self.on_start:
                self.on_start()

    def _handle_key_up(self) -> None:
        if self.mode == "hold" and self._recording:
            self._recording = False
            logger.info("Hotkey released: STOP recording")
            if self.on_stop:
                self.on_stop()


# ── Linux: evdev ──────────────────────────────────────────────────────────────

class EvdevHotkeyListener(BaseHotkeyListener):
    """Linux-specific listener using evdev (/dev/input)."""

    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        import evdev
        from evdev import ecodes

        code = getattr(ecodes, self.key_name, None)
        if code is None:
            raise ValueError(
                f"Unknown key: {self.key_name}. "
                "Use evdev key names like KEY_PAUSE, KEY_F8, KEY_SCROLLLOCK."
            )
        self.key_code = code
        self._stop_event = asyncio.Event()

    async def listen(self) -> None:
        import evdev
        from evdev import InputDevice, ecodes

        keyboards = []
        for path in evdev.list_devices():
            try:
                dev = InputDevice(path)
                caps = dev.capabilities(verbose=False)
                if ecodes.EV_KEY in caps:
                    key_caps = caps[ecodes.EV_KEY]
                    if ecodes.KEY_A in key_caps and ecodes.KEY_ENTER in key_caps:
                        keyboards.append(dev)
            except (PermissionError, OSError) as e:
                logger.debug("Cannot access %s: %s", path, e)

        if not keyboards:
            raise RuntimeError(
                "No keyboard devices found. "
                "Make sure your user is in the 'input' group:\n"
                "  sudo usermod -aG input $USER\n"
                "Then log out and back in."
            )

        logger.info(
            "Listening for %s on %d keyboard(s) [mode=%s]",
            self.key_name, len(keyboards), self.mode,
        )

        tasks = [asyncio.create_task(self._monitor(kb)) for kb in keyboards]
        stop_task = asyncio.create_task(self._stop_event.wait())

        done, pending = await asyncio.wait(
            [*tasks, stop_task], return_when=asyncio.FIRST_COMPLETED,
        )
        for t in pending:
            t.cancel()
            try:
                await t
            except asyncio.CancelledError:
                pass
        for kb in keyboards:
            try:
                kb.close()
            except OSError:
                pass

    async def _monitor(self, device) -> None:
        from evdev import categorize, ecodes

        try:
            async for event in device.async_read_loop():
                if event.type != ecodes.EV_KEY or event.code != self.key_code:
                    continue
                key_event = categorize(event)
                if key_event.keystate == key_event.key_down:
                    self._handle_key_down()
                elif key_event.keystate == key_event.key_up:
                    self._handle_key_up()
        except (OSError, asyncio.CancelledError):
            pass

    def stop(self) -> None:
        self._stop_event.set()


# ── macOS / Windows: pynput ───────────────────────────────────────────────────

class PynputHotkeyListener(BaseHotkeyListener):
    """Cross-platform listener using pynput (works on macOS and Windows)."""

    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        self._stop_event = asyncio.Event()
        self._target_key = self._resolve_pynput_key(self.key_name)

    @staticmethod
    def _resolve_pynput_key(key_name: str):
        """Convert canonical key name to pynput Key object."""
        from pynput.keyboard import Key, KeyCode

        pynput_name = _PYNPUT_SPECIAL_KEYS.get(key_name)
        if pynput_name:
            key_obj = getattr(Key, pynput_name, None)
            if key_obj is not None:
                return key_obj

        # Try raw character key (e.g. KEY_A → 'a')
        if key_name.startswith("KEY_") and len(key_name) == 5:
            return KeyCode.from_char(key_name[-1].lower())

        raise ValueError(
            f"Cannot map '{key_name}' to a pynput key. "
            f"Supported special keys: {', '.join(sorted(_PYNPUT_SPECIAL_KEYS))}"
        )

    async def listen(self) -> None:
        from pynput import keyboard

        loop = asyncio.get_event_loop()

        def on_press(key):
            if self._matches(key):
                loop.call_soon_threadsafe(self._handle_key_down)

        def on_release(key):
            if self._matches(key):
                loop.call_soon_threadsafe(self._handle_key_up)

        listener = keyboard.Listener(on_press=on_press, on_release=on_release)
        listener.start()

        logger.info(
            "Listening for %s [mode=%s] (pynput)",
            self.key_name, self.mode,
        )

        await self._stop_event.wait()
        listener.stop()

    def _matches(self, key) -> bool:
        """Check if pressed key matches our target."""
        from pynput.keyboard import Key, KeyCode

        if isinstance(self._target_key, Key):
            return key == self._target_key
        if isinstance(self._target_key, KeyCode) and isinstance(key, KeyCode):
            return key.char == self._target_key.char
        return False

    def stop(self) -> None:
        self._stop_event.set()


# ── Factory ───────────────────────────────────────────────────────────────────

def create_hotkey_listener(
    key_name: str = "KEY_PAUSE",
    mode: Literal["toggle", "hold"] = "toggle",
    on_start: Callable[[], None] | None = None,
    on_stop: Callable[[], None] | None = None,
) -> BaseHotkeyListener:
    """Create the appropriate hotkey listener for the current platform."""
    kwargs = dict(key_name=key_name, mode=mode, on_start=on_start, on_stop=on_stop)

    if is_linux():
        return EvdevHotkeyListener(**kwargs)
    else:
        # macOS and Windows — use pynput
        return PynputHotkeyListener(**kwargs)
