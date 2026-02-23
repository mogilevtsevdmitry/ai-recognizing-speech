"""Configuration schema with Pydantic validation."""

from __future__ import annotations

import platform
from typing import Literal

from pydantic import BaseModel, Field


def _default_hotkey() -> str:
    """Platform-aware default hotkey."""
    if platform.system() == "Darwin":
        return "KEY_F8"  # F8 is less likely to conflict on macOS
    return "KEY_PAUSE"   # Works well on Linux and Windows


class GeneralConfig(BaseModel):
    model: str = "small"
    language: str = "auto"
    hotkey: str = Field(default_factory=_default_hotkey)
    hotkey_mode: Literal["toggle", "hold"] = "toggle"


class AudioConfig(BaseModel):
    device: str = "default"
    sample_rate: int = 16000
    channels: int = 1


class RecognitionConfig(BaseModel):
    compute_type: Literal["float16", "int8", "int8_float16", "float32"] = "int8"
    device: Literal["cpu", "cuda"] = "cpu"
    beam_size: int = Field(default=5, ge=1, le=10)
    vad_filter: bool = True
    vad_min_silence_ms: int = 500


class InsertionConfig(BaseModel):
    method: Literal["clipboard", "type"] = "clipboard"
    paste_delay_ms: int = 50
    restore_clipboard: bool = True


class FeedbackConfig(BaseModel):
    beep_on_start: bool = True
    beep_on_stop: bool = True
    print_text: bool = True


class PathsConfig(BaseModel):
    models_dir: str = ""


class AppConfig(BaseModel):
    general: GeneralConfig = GeneralConfig()
    audio: AudioConfig = AudioConfig()
    recognition: RecognitionConfig = RecognitionConfig()
    insertion: InsertionConfig = InsertionConfig()
    feedback: FeedbackConfig = FeedbackConfig()
    paths: PathsConfig = PathsConfig()
