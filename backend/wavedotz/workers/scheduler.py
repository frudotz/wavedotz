import logging
from collections.abc import Callable, Mapping
from datetime import datetime
from threading import Event, Lock, Thread

from wavedotz.storage.db import Database


class Scheduler:
    def __init__(self, db: Database, jobs: Mapping[str, Callable[[], object]],
                 clock: Callable[[], datetime] = datetime.now):
        if set(jobs) - {"weekly", "monthly", "quarterly"}:
            raise ValueError("Geçersiz dönem")
        self.db, self.jobs, self.clock = db, dict(jobs), clock
        self._stop = Event()
        self._lock = Lock()
        self._thread: Thread | None = None

    def tick(self) -> list[str]:
        local = self.clock()
        periods = {"weekly": local.strftime("%G-W%V"), "monthly": local.strftime("%Y-%m"),
                   "quarterly": f"{local.year}-Q{(local.month-1)//3+1}"}
        claimed = []
        for name, job in self.jobs.items():
            period = periods[name]
            with self.db.tx() as conn:
                changed = conn.execute("""
                    INSERT INTO jobs VALUES(?,?,?,'running','')
                    ON CONFLICT(name) DO UPDATE SET last_period=excluded.last_period,
                        last_run_at=excluded.last_run_at, status='running', detail=''
                    WHERE jobs.last_period < excluded.last_period
                """, (name, period, local.isoformat())).rowcount
            if not changed:
                continue
            claimed.append(name)
            status, detail = "done", ""
            try:
                job()
            except Exception as exc:
                status, detail = "failed", type(exc).__name__
            with self.db.tx() as conn:
                conn.execute("UPDATE jobs SET status=?, detail=? WHERE name=? AND last_period=?",
                             (status, detail, name, period))
        return claimed

    def _run(self) -> None:
        while not self._stop.is_set():
            try:
                self.tick()
            except Exception:
                logging.exception("Zamanlayıcı çalıştırılamadı")
            self._stop.wait(60)

    def start(self) -> None:
        with self._lock:
            if self._thread and self._thread.is_alive():
                return
            self._stop.clear()
            self._thread = Thread(target=self._run, daemon=True)
            self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        if self._thread:
            self._thread.join(timeout=5)
