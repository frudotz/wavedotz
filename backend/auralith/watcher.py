"""FL Studio açılınca sohbet balonunu getiren hafif bekçi (Windows oturumuyla başlar).

Yalnız FL penceresinin varlığına bakar; FL'ye dokunmaz. Bellekte küçük kalsın diye servis modüllerini içe aktarmaz;
`ui.open_with_fl` ayarına başlattığı süreç bakar.
"""
from __future__ import annotations

import argparse
import ctypes
import os
import subprocess
import sys
import time
from collections.abc import Callable
from ctypes import wintypes
from pathlib import Path

from .locking import lock
from .widget import FL_CLASS

EVERY = 3  # saniye


def fl_pid() -> int:
    """Görünen FL ana penceresinin süreç numarası; yoksa 0."""
    u = ctypes.WinDLL("user32")
    u.FindWindowW.restype = wintypes.HWND
    hwnd = u.FindWindowW(FL_CLASS, None)
    if not hwnd or not u.IsWindowVisible(wintypes.HWND(hwnd)):
        return 0
    p = wintypes.DWORD()
    u.GetWindowThreadProcessId(wintypes.HWND(hwnd), ctypes.byref(p))
    return p.value


def launch(home: Path) -> None:
    exe = Path(sys.executable).with_name("pythonw.exe")
    subprocess.Popen([str(exe if exe.is_file() else sys.executable), "-m", "auralith", "--home", str(home), "--icon"],
                     cwd=home, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                     creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))


def step(seen: int, pid: int, start: Callable[[], None]) -> int:
    """Her FL oturumunda bir kez başlatır; kullanıcı balonu kapattıysa aynı oturumda geri getirmez."""
    if pid and pid != seen:
        start()
    return pid or seen


def main() -> int:
    if os.name != "nt":
        return 0
    from .core.paths import data_dir
    p = argparse.ArgumentParser(prog="auralith.watcher")
    p.add_argument("--home", type=Path)
    home = p.parse_args().home or data_dir()
    held = lock(home, "watcher.lock")
    if held is None:
        return 0
    seen = 0
    try:
        while True:
            try:
                seen = step(seen, fl_pid(), lambda: launch(home))
            except OSError:
                pass  # süreç başlatılamadı; sonraki turda yeniden dener
            time.sleep(EVERY)
    finally:
        held.close()


if __name__ == "__main__":
    sys.exit(main())
