"""Configuration loading, saving, and path management.

Cross-platform paths:
  Linux:   ~/.config/ai-stt/  and  ~/.local/share/ai-stt/
  macOS:   ~/Library/Application Support/ai-stt/
  Windows: %APPDATA%/ai-stt/
"""

from __future__ import annotations

import os
import platform
import tomllib
from pathlib import Path

import tomli_w

from ai_stt.config.schema import AppConfig


def _get_config_dir() -> Path:
    system = platform.system()
    if system == "Windows":
        base = Path(os.environ.get("APPDATA", Path.home() / "AppData" / "Roaming"))
        return base / "ai-stt"
    if system == "Darwin":
        return Path.home() / "Library" / "Application Support" / "ai-stt"
    # Linux / other Unix
    return Path.home() / ".config" / "ai-stt"


def _get_data_dir() -> Path:
    system = platform.system()
    if system == "Windows":
        base = Path(os.environ.get("LOCALAPPDATA", Path.home() / "AppData" / "Local"))
        return base / "ai-stt"
    if system == "Darwin":
        return Path.home() / "Library" / "Application Support" / "ai-stt"
    return Path.home() / ".local" / "share" / "ai-stt"


def _get_state_dir() -> Path:
    system = platform.system()
    if system == "Windows":
        return _get_data_dir()
    if system == "Darwin":
        return Path.home() / "Library" / "Application Support" / "ai-stt"
    return Path.home() / ".local" / "state" / "ai-stt"


_CONFIG_DIR = _get_config_dir()
_CONFIG_FILE = _CONFIG_DIR / "config.toml"
_DATA_DIR = _get_data_dir()
_MODELS_DIR = _DATA_DIR / "models"
_PID_FILE = _get_state_dir() / "stt.pid"


def config_path() -> Path:
    return _CONFIG_FILE


def models_dir(cfg: AppConfig | None = None) -> Path:
    if cfg and cfg.paths.models_dir:
        return Path(cfg.paths.models_dir)
    return _MODELS_DIR


def pid_file_path() -> Path:
    return _PID_FILE


def load_config() -> AppConfig:
    """Load config from TOML file, falling back to defaults."""
    if _CONFIG_FILE.exists():
        with open(_CONFIG_FILE, "rb") as f:
            data = tomllib.load(f)
        return AppConfig.model_validate(data)
    return AppConfig()


def save_config(cfg: AppConfig) -> None:
    """Save config to TOML file."""
    _CONFIG_DIR.mkdir(parents=True, exist_ok=True)
    data = cfg.model_dump()
    with open(_CONFIG_FILE, "wb") as f:
        tomli_w.dump(data, f)


def set_config_value(key: str, value: str) -> AppConfig:
    """Set a dotted config key (e.g. 'general.model') to a value."""
    cfg = load_config()
    parts = key.split(".")
    if len(parts) != 2:
        raise ValueError(f"Key must be in 'section.field' format, got: {key}")

    section_name, field_name = parts
    section = getattr(cfg, section_name, None)
    if section is None:
        raise ValueError(f"Unknown config section: {section_name}")
    if not hasattr(section, field_name):
        raise ValueError(f"Unknown field '{field_name}' in section '{section_name}'")

    field_info = section.model_fields[field_name]
    field_type = field_info.annotation

    # Coerce string value to the target type
    if field_type is bool or str(field_type) == "bool":
        coerced = value.lower() in ("true", "1", "yes")
    elif field_type is int or str(field_type) == "int":
        coerced = int(value)
    else:
        coerced = value

    setattr(section, field_name, coerced)
    save_config(cfg)
    return cfg
