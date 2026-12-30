"""FL Studio'nun kurulum ve kullanıcı klasörleri (Image-Line'ın kendi kayıt defteri değerleri)."""
from __future__ import annotations

import os
from pathlib import Path


def _registry(name: str) -> Path | None:
    if os.name != "nt":
        return None
    import winreg
    for hive in (winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE):
        try:
            with winreg.OpenKey(hive, r"Software\Image-Line\Shared\Paths") as k:
                p = Path(str(winreg.QueryValueEx(k, name)[0]))
        except OSError:
            continue
        if p.is_dir():
            return p
    return None


def install_dir() -> Path | None:
    found = _registry("Install path")
    if found:
        return found
    base = Path(os.environ.get("ProgramFiles", r"C:\Program Files")) / "Image-Line"
    hits = [d for d in base.glob("FL Studio *") if (d / "Data").is_dir()] if base.is_dir() else []
    return max(hits, key=lambda d: d.name, default=None)


def user_dir() -> Path:
    return (_registry("Shared data") or Path.home() / "Documents" / "Image-Line") / "FL Studio"


def default_sample_root() -> Path | None:
    d = install_dir()
    return d / "Data" if d else None


def plugin_database() -> Path:
    return user_dir() / "Presets" / "Plugin database"
