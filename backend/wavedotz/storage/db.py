"""SQLite bağlantısı ve sürümlü migration. Durumun asıl kaynağı burasıdır."""
from __future__ import annotations

import sqlite3
import threading
import time
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

MIGRATIONS = Path(__file__).parent / "migrations"


class Database:
    """Tek bağlantı + kilit: yük tek kullanıcılı yerel uygulamadır, yazmalar kısa sürer."""

    def __init__(self, path: Path):
        self.path = Path(path)
        self._lock = threading.RLock()
        self._c = sqlite3.connect(self.path, check_same_thread=False, isolation_level=None)
        self._c.row_factory = sqlite3.Row
        self._c.execute("PRAGMA journal_mode=WAL")
        self._c.execute("PRAGMA foreign_keys=ON")
        self._c.execute("PRAGMA busy_timeout=5000")
        self._migrate()

    def _migrate(self) -> None:
        have = self._c.execute("PRAGMA user_version").fetchone()[0]
        files = sorted(MIGRATIONS.glob("*.sql"))
        if have > len(files):
            raise RuntimeError("Veritabanı bu sürümden yeni; uygulamayı güncelle.")
        if 0 < have < len(files):  # güncelleme geri alınabilsin
            self.backup(self.path.with_name(f"{self.path.stem}-v{have}-{time.strftime('%Y%m%d-%H%M%S')}.db"))
        for n, f in enumerate(files, 1):
            if n > have:
                self._c.executescript(
                    f"BEGIN IMMEDIATE;\n{f.read_text(encoding='utf-8')}\nPRAGMA user_version={n};\nCOMMIT;")

    @contextmanager
    def tx(self) -> Iterator[sqlite3.Connection]:
        """Yazma işlemi. İç içe çağrı dıştakine katılır."""
        with self._lock:
            if self._c.in_transaction:
                yield self._c
                return
            self._c.execute("BEGIN IMMEDIATE")
            try:
                yield self._c
            except BaseException:
                self._c.execute("ROLLBACK")
                raise
            self._c.execute("COMMIT")

    def all(self, sql: str, args: tuple = ()) -> list[sqlite3.Row]:
        with self._lock:
            return self._c.execute(sql, args).fetchall()

    def one(self, sql: str, args: tuple = ()) -> sqlite3.Row | None:
        with self._lock:
            return self._c.execute(sql, args).fetchone()

    def backup(self, target: Path) -> None:
        """WAL içeriğini de kapsayan tutarlı kopya."""
        with self._lock:
            out = sqlite3.connect(target)
            try:
                self._c.backup(out)
            finally:
                out.close()

    def close(self) -> None:
        with self._lock:
            self._c.close()
