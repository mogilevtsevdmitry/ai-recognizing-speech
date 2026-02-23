"""Global hotkey listener with key-combo support.

Cross-platform: evdev (Linux), pynput (macOS/Windows).

Supported hotkey formats:
  - Single key:    KEY_F8, KEY_PAUSE
  - Combo:         ctrl+alt, cmd+option, ctrl+shift+space, ctrl+option+r

Modifier names (case-insensitive):
  ctrl, alt, option (=alt), shift, cmd/meta/super
"""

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

# pynput special keys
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
    "KEY_SPACE": "space", "KEY_TAB": "tab", "KEY_ESC": "esc",
    "KEY_BACKSPACE": "backspace", "KEY_ENTER": "enter",
}

# Modifier aliases → canonical name
_MODIFIER_ALIASES: dict[str, str] = {
    "ctrl": "ctrl", "control": "ctrl",
    "alt": "alt", "option": "alt",
    "shift": "shift",
    "cmd": "cmd", "meta": "cmd", "super": "cmd", "command": "cmd",
}


def _is_combo(key_name: str) -> bool:
    """Check if the hotkey string is a combination (contains '+')."""
    return "+" in key_name


def _parse_combo(combo_str: str) -> tuple[set[str], str | None]:
    """Parse a combo string into (modifiers_set, optional_trigger_key).

    Examples:
        "ctrl+alt"           → ({"ctrl", "alt"}, None)
        "ctrl+option"        → ({"ctrl", "alt"}, None)
        "cmd+shift+r"        → ({"cmd", "shift"}, "r")
        "ctrl+alt+space"     → ({"ctrl", "alt"}, "KEY_SPACE")
        "ctrl+alt+KEY_F8"    → ({"ctrl", "alt"}, "KEY_F8")
    """
    parts = [p.strip().lower() for p in combo_str.split("+")]
    modifiers: set[str] = set()
    trigger: str | None = None

    for part in parts:
        canonical = _MODIFIER_ALIASES.get(part)
        if canonical:
            modifiers.add(canonical)
        else:
            # It's a trigger key
            if trigger is not None:
                raise ValueError(
                    f"Multiple non-modifier keys in combo '{combo_str}': '{trigger}' and '{part}'. "
                    "Only one non-modifier key is allowed."
                )
            # Normalize: single char → KEY_X, known names stay as-is
            upper = part.upper()
            if len(part) == 1 and part.isalpha():
                trigger = part  # letter key
            elif upper.startswith("KEY_"):
                trigger = upper  # already KEY_ format
            elif upper == "SPACE":
                trigger = "KEY_SPACE"
            elif upper == "TAB":
                trigger = "KEY_TAB"
            elif upper == "ESC" or upper == "ESCAPE":
                trigger = "KEY_ESC"
            elif upper == "ENTER" or upper == "RETURN":
                trigger = "KEY_ENTER"
            elif upper == "BACKSPACE":
                trigger = "KEY_BACKSPACE"
            else:
                trigger = f"KEY_{upper}"

    if not modifiers and trigger is None:
        raise ValueError(f"Could not parse hotkey combo: '{combo_str}'")

    # If only modifiers and no trigger, the last modifier acts as trigger
    # e.g. "ctrl+alt" → fire when both ctrl and alt are held
    return modifiers, trigger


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
        from evdev import ecodes

        self._stop_event = asyncio.Event()
        self._combo = _is_combo(self.key_name)

        if self._combo:
            self._modifiers, self._trigger = _parse_combo(self.key_name)
            self._mod_codes = self._resolve_evdev_modifiers(self._modifiers)
            self._trigger_code = (
                self._resolve_evdev_key(self._trigger) if self._trigger else None
            )
            self._pressed_mods: set[int] = set()
            self._combo_active = False
        else:
            code = getattr(ecodes, self.key_name, None)
            if code is None:
                raise ValueError(
                    f"Unknown key: {self.key_name}. "
                    "Use evdev key names like KEY_PAUSE, KEY_F8, KEY_SCROLLLOCK."
                )
            self.key_code = code

    @staticmethod
    def _resolve_evdev_key(key_name: str) -> int:
        from evdev import ecodes
        # Single letter
        if len(key_name) == 1 and key_name.isalpha():
            code = getattr(ecodes, f"KEY_{key_name.upper()}", None)
            if code is not None:
                return code
        # KEY_* name
        code = getattr(ecodes, key_name, None)
        if code is not None:
            return code
        raise ValueError(f"Unknown evdev key: {key_name}")

    @staticmethod
    def _resolve_evdev_modifiers(mods: set[str]) -> dict[str, set[int]]:
        """Map modifier names to sets of evdev key codes (left + right variants)."""
        from evdev import ecodes
        mapping: dict[str, set[int]] = {
            "ctrl": {ecodes.KEY_LEFTCTRL, ecodes.KEY_RIGHTCTRL},
            "alt": {ecodes.KEY_LEFTALT, ecodes.KEY_RIGHTALT},
            "shift": {ecodes.KEY_LEFTSHIFT, ecodes.KEY_RIGHTSHIFT},
            "cmd": {ecodes.KEY_LEFTMETA, ecodes.KEY_RIGHTMETA},
        }
        result = {}
        for mod in mods:
            if mod not in mapping:
                raise ValueError(f"Unknown modifier: {mod}")
            result[mod] = mapping[mod]
        return result

    def _all_mods_pressed(self) -> bool:
        """Check if at least one variant of each required modifier is pressed."""
        for mod_name, codes in self._mod_codes.items():
            if not (self._pressed_mods & codes):
                return False
        return True

    def _is_any_mod(self, code: int) -> bool:
        for codes in self._mod_codes.values():
            if code in codes:
                return True
        return False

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
                if event.type != ecodes.EV_KEY:
                    continue
                key_event = categorize(event)

                if self._combo:
                    self._handle_combo_event(event.code, key_event.keystate, key_event)
                else:
                    if event.code != self.key_code:
                        continue
                    if key_event.keystate == key_event.key_down:
                        self._handle_key_down()
                    elif key_event.keystate == key_event.key_up:
                        self._handle_key_up()
        except (OSError, asyncio.CancelledError):
            pass

    def _handle_combo_event(self, code: int, keystate: int, key_event) -> None:
        """Handle key events for combo hotkeys."""
        is_mod = self._is_any_mod(code)
        is_trigger = (self._trigger_code is not None and code == self._trigger_code)
        is_relevant = is_mod or is_trigger

        if not is_relevant:
            return

        if keystate == key_event.key_down:
            if is_mod:
                self._pressed_mods.add(code)
            # Check if full combo is now active
            mods_ok = self._all_mods_pressed()
            trigger_ok = (self._trigger_code is None) or is_trigger
            if mods_ok and trigger_ok and not self._combo_active:
                self._combo_active = True
                logger.debug("Combo activated: mods=%s trigger=%s", self._pressed_mods, code)
                self._handle_key_down()

        elif keystate == key_event.key_up:
            if is_mod:
                self._pressed_mods.discard(code)
            if self._combo_active and (is_mod or is_trigger):
                self._combo_active = False
                logger.debug("Combo deactivated: released code=%s", code)
                self._handle_key_up()

    def stop(self) -> None:
        self._stop_event.set()


# ── macOS / Windows: pynput ───────────────────────────────────────────────────

class PynputHotkeyListener(BaseHotkeyListener):
    """Cross-platform listener using pynput (works on macOS and Windows)."""

    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        self._stop_event = asyncio.Event()
        self._combo = _is_combo(self.key_name)

        if self._combo:
            self._modifiers, self._trigger = _parse_combo(self.key_name)
            self._mod_keys = self._resolve_pynput_modifiers(self._modifiers)
            self._trigger_key = (
                self._resolve_pynput_key(self._trigger) if self._trigger else None
            )
            self._pressed_mods: set[str] = set()  # canonical modifier names
            self._combo_active = False
        else:
            self._target_key = self._resolve_pynput_key(self.key_name)

    @staticmethod
    def _resolve_pynput_key(key_name: str):
        """Convert canonical key name to pynput Key object."""
        from pynput.keyboard import Key, KeyCode

        # Check special keys mapping
        pynput_name = _PYNPUT_SPECIAL_KEYS.get(key_name)
        if pynput_name:
            key_obj = getattr(Key, pynput_name, None)
            if key_obj is not None:
                return key_obj

        # Single letter: KEY_A → 'a', or just 'a' → 'a'
        if key_name.startswith("KEY_") and len(key_name) == 5:
            return KeyCode.from_char(key_name[-1].lower())
        if len(key_name) == 1 and key_name.isalpha():
            return KeyCode.from_char(key_name.lower())

        raise ValueError(
            f"Cannot map '{key_name}' to a pynput key. "
            f"Supported special keys: {', '.join(sorted(_PYNPUT_SPECIAL_KEYS))}"
        )

    @staticmethod
    def _resolve_pynput_modifiers(mods: set[str]) -> dict[str, set]:
        """Map modifier names to sets of pynput Key objects (left + right)."""
        from pynput.keyboard import Key

        mapping: dict[str, set] = {
            "ctrl": {Key.ctrl, Key.ctrl_l, Key.ctrl_r},
            "alt": {Key.alt, Key.alt_l, Key.alt_r},
            "shift": {Key.shift, Key.shift_l, Key.shift_r},
            "cmd": {Key.cmd, Key.cmd_l, Key.cmd_r},
        }
        result = {}
        for mod in mods:
            if mod not in mapping:
                raise ValueError(f"Unknown modifier: {mod}")
            result[mod] = mapping[mod]
        return result

    def _identify_modifier(self, key) -> str | None:
        """If the key is a modifier we care about, return its canonical name."""
        for mod_name, key_set in self._mod_keys.items():
            if key in key_set:
                return mod_name
        return None

    def _all_mods_pressed(self) -> bool:
        return self._modifiers <= self._pressed_mods

    def _matches_trigger(self, key) -> bool:
        """Check if a key matches the trigger key."""
        from pynput.keyboard import Key, KeyCode

        if self._trigger_key is None:
            return False
        if isinstance(self._trigger_key, Key):
            return key == self._trigger_key
        if isinstance(self._trigger_key, KeyCode) and isinstance(key, KeyCode):
            if self._trigger_key.char and key.char:
                return key.char.lower() == self._trigger_key.char.lower()
        return False

    async def listen(self) -> None:
        from pynput import keyboard

        loop = asyncio.get_event_loop()

        if self._combo:
            def on_press(key):
                loop.call_soon_threadsafe(self._combo_on_press, key)

            def on_release(key):
                loop.call_soon_threadsafe(self._combo_on_release, key)
        else:
            def on_press(key):
                if self._matches_single(key):
                    loop.call_soon_threadsafe(self._handle_key_down)

            def on_release(key):
                if self._matches_single(key):
                    loop.call_soon_threadsafe(self._handle_key_up)

        listener = keyboard.Listener(on_press=on_press, on_release=on_release)
        listener.start()

        logger.info(
            "Listening for %s [mode=%s] (pynput)",
            self.key_name, self.mode,
        )

        await self._stop_event.wait()
        listener.stop()

    def _matches_single(self, key) -> bool:
        """Check if pressed key matches our single target key."""
        from pynput.keyboard import Key, KeyCode

        if isinstance(self._target_key, Key):
            return key == self._target_key
        if isinstance(self._target_key, KeyCode) and isinstance(key, KeyCode):
            if self._target_key.char and key.char:
                return key.char.lower() == self._target_key.char.lower()
        return False

    def _combo_on_press(self, key) -> None:
        """Handle key press for combo hotkeys."""
        mod_name = self._identify_modifier(key)
        if mod_name:
            self._pressed_mods.add(mod_name)

        # Check if full combo is now active
        mods_ok = self._all_mods_pressed()
        trigger_ok = (self._trigger_key is None) or self._matches_trigger(key)

        if mods_ok and trigger_ok and not self._combo_active:
            self._combo_active = True
            logger.debug("Combo activated: mods=%s key=%s", self._pressed_mods, key)
            self._handle_key_down()

    def _combo_on_release(self, key) -> None:
        """Handle key release for combo hotkeys."""
        mod_name = self._identify_modifier(key)
        is_trigger = self._matches_trigger(key)

        if mod_name:
            self._pressed_mods.discard(mod_name)

        if self._combo_active and (mod_name or is_trigger):
            self._combo_active = False
            logger.debug("Combo deactivated: released %s", key)
            self._handle_key_up()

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
