"""Bir veri klasörünü aynı anda tek süreç kullanır."""
from __future__ import annotations

import os
from pathlib import Path


def lock(home: Path):
    """Kilit dosyasını açık tutar; başka süreç tutuyorsa None."""
    f = open(home / "service.lock", "a+b")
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
