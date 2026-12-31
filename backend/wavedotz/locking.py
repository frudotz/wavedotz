"""Bir veri klasörünü aynı anda tek süreç kullanır."""
from __future__ import annotations

import os
from pathlib import Path


def lock(home: Path, name: str = "service.lock"):
    """Kilit dosyasını açık tutar; başka süreç tutuyorsa None."""
    f = open(home / name, "a+b")
    try:
        if os.name == "nt":
            import msvcrt
            f.seek(0)
            msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl
            fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        f.close()
        return None
    return f


FL_WRITER = "Local\\Wavedotz-FL-yazar"


def fl_writer():
    """FL Studio'ya yazma hakkı: oturumda tek süreç. Klasör ya da ortam değişkeninden bağımsızdır."""
    if os.name != "nt":
        return lock(Path.home(), ".wavedotz-fl-yazar.lock")
    import ctypes
    from ctypes import wintypes
    k = ctypes.WinDLL("kernel32", use_last_error=True)
    k.CreateMutexW.restype, k.CreateMutexW.argtypes = wintypes.HANDLE, (wintypes.LPVOID, wintypes.BOOL, wintypes.LPCWSTR)
    k.CloseHandle.argtypes = (wintypes.HANDLE,)
    handle = k.CreateMutexW(None, False, FL_WRITER)
    if not handle or ctypes.get_last_error() == 183:  # ERROR_ALREADY_EXISTS
        if handle:
            k.CloseHandle(handle)
        return None

    class Held:
        def close(self) -> None:
            nonlocal handle
            if handle:
                k.CloseHandle(handle)
                handle = None
    return Held()
