from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime
from pathlib import Path
from threading import Barrier, Event

from auralith.memory.index import Index
from auralith.memory.preferences import Preferences
from auralith.memory.vault import Vault
from auralith.core.contracts import PreferenceScope
from auralith.evaluation.suite import GATES, add_case, record_result
from auralith.storage.db import Database
from auralith.workers.reports import weekly_report, monthly_report, quarterly_report
from auralith.workers.scheduler import Scheduler


def test_race_and_catchup(tmp_path: Path) -> None:
    a, b = Database(tmp_path/"jobs.db"), Database(tmp_path/"jobs.db")
    clock = datetime(2025, 12, 31)
    calls = []
    barrier = Barrier(2)

    def worker(db: Database) -> None:
        scheduler = Scheduler(db, {"weekly": lambda: calls.append(clock)}, lambda: clock)
        barrier.wait(timeout=5)
        scheduler.tick()

    try:
        with ThreadPoolExecutor(2) as pool:
            list(pool.map(worker, [a, b]))
        assert calls == [clock]
        clock = datetime(2026, 1, 1)
        scheduler = Scheduler(a, {"weekly": lambda: calls.append(clock)}, lambda: clock)
        assert scheduler.tick() == []
        clock = datetime(2027, 5, 10)
        assert scheduler.tick() == ["weekly"] and scheduler.tick() == [] and len(calls) == 2
    finally:
        a.close()
        b.close()


def test_failure_and_daemon(tmp_path: Path) -> None:
    db = Database(tmp_path/"jobs.db")
    done = Event()
    scheduler = Scheduler(db, {"monthly": lambda: 1/0, "quarterly": done.set})
    try:
        scheduler.start()
        assert done.wait(5)
        scheduler.stop()
        assert db.one("SELECT status FROM jobs WHERE name='monthly'")[0] == "failed"
        assert scheduler.tick() == []
    finally:
        scheduler.stop()
        db.close()


def test_reports(tmp_path: Path) -> None:
    db, vault = Database(tmp_path/"reports.db"), Vault(tmp_path/"vault")
    try:
        prefs = Preferences(db, vault, Index(db, vault))
        p = prefs.propose("bas", PreferenceScope(), [])
        before = prefs.review(p.id, "confirm")
        prefs.propose("melodi", PreferenceScope(), [])
        case = add_case(db, "holdout", "g", "f", {})
        for policy, score in [("v1", 3), ("v2", 4)]:
            record_result(db, case, "s", policy, dict.fromkeys(GATES, True), {"mix_master": score})
        with db.tx() as conn:
            conn.execute("UPDATE eval_results SET created_at='2026-09-15T12:00:00Z'")
            conn.execute("""INSERT INTO provider_usage(id,run_id,provider,model,seconds,cost,currency,created_at)
                            VALUES('u','r','test','m',5,3,'TRY','2026-09-15T12:00:00Z')""")
        body = monthly_report(db, vault, date(2026, 10, 1)).path.read_text(encoding="utf8")
        assert "1 eşleşme" in body and "Örneklem yetersiz" in body and "3.0 TRY" in body
        for report in weekly_report, monthly_report, quarterly_report:
            result = report(db, vault)
            assert result.path.parent.name == "11-LearningReports"
            assert report(db, vault) == result
        assert prefs.active("", "") == [before]
    finally:
        db.close()
