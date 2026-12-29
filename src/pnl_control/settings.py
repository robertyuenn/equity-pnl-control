"""Reads settings.toml, the one place where thresholds live."""

import tomllib
from pathlib import Path

SETTINGS_FILE = Path(__file__).with_name("settings.toml")


def load_settings(path: Path = SETTINGS_FILE) -> dict[str, dict]:
    """Return each setting with its value, unit and reason."""
    return tomllib.loads(path.read_text(encoding="utf-8"))


def thresholds(path: Path = SETTINGS_FILE) -> dict[str, float]:
    """Return only the values, for the checks."""
    return {name: setting["value"] for name, setting in load_settings(path).items()}
