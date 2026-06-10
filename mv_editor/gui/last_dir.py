"""Persist the last used directory for each file-dialog category."""
from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QSettings

_SETTINGS = QSettings("MVEditor", "MVEditor")
_PREFIX = "last_dir/"


def get_last_dir(key: str) -> str:
    """Return the last directory used for *key*, falling back to home."""
    saved = _SETTINGS.value(f"{_PREFIX}{key}", "")
    if saved and Path(str(saved)).is_dir():
        return str(saved)
    return str(Path.home())


def save_last_dir(key: str, path: str) -> None:
    """Save the parent directory of *path* (file or folder) for *key*."""
    p = Path(path)
    directory = p if p.is_dir() else p.parent
    _SETTINGS.setValue(f"{_PREFIX}{key}", str(directory))
