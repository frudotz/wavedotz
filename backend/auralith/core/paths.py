"""Veri klasörü. Bekçi de kullanır; yalnız standart kitaplık."""
from __future__ import annotations

import os
from pathlib import Path


def data_dir() -> Path:
    base = os.environ.get("AURALITH_HOME")
    if base:
        d = Path(base).resolve()
    else:
        d = Path(os.environ.get("LOCALAPPDATA") or Path.home() / ".local" / "share") / "Auralith"
    d.mkdir(parents=True, exist_ok=True)
    return d
