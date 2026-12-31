"""Proje, revizyon, run, olay ve işlem kayıtları."""
from __future__ import annotations

import hashlib
import json
import re
import shutil
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from ..core.contracts import (TERMINAL, Budget, Event, Plan, RunRequest, RunStatus, Snapshot, new_id, now)
from ..core.errors import NotFound, Unavailable
from .db import Database


MIN_FREE = 500_000_000


def dumps(v: Any) -> str:
    return json.dumps(v, ensure_ascii=False, separators=(",", ":"))


def snapshot_hash(s: Snapshot) -> str:
    """Yol ve 'kaydedilmedi' işareti müzikal durum değildir; hash'e girmez."""
    data = s.model_dump(mode="json", exclude={"dirty", "path", "title"})

    def rounded(v):
        if isinstance(v, float):
            return round(v, 3) + 0.0
        if isinstance(v, dict):
            return {k: rounded(x) for k, x in v.items()}
        return [rounded(x) for x in v] if isinstance(v, list) else v
    return hashlib.sha256(json.dumps(rounded(data), sort_keys=True).encode()).hexdigest()


def file_sha256(path: Path) -> str:
    with open(path, "rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


class Store:
    def __init__(self, db: Database, home: Path):
        self.db, self.home = db, home

    # --- proje ve revizyon ----------------------------------------------
    def project(self, pid: str) -> dict:
        r = self.db.one(
            "SELECT p.*, r.id AS active_revision_id FROM projects p "
            "LEFT JOIN revisions r ON r.project_id=p.id AND r.number=p.active_revision WHERE p.id=?", (pid,))
        if not r:
            raise NotFound("Proje bulunamadı.")
        return {k: r[k] for k in ("id", "title", "active_revision", "active_revision_id", "status")}

    def projects(self) -> list[dict]:
        return [self.project(r["id"]) for r in self.db.all("SELECT id FROM projects ORDER BY created_at DESC")]

    def project_for(self, source_key: str, title: str) -> str:
        with self.db.tx() as c:
            r = c.execute("SELECT id FROM projects WHERE source_key=?", (source_key,)).fetchone()
            if r:
                return r["id"]
            pid = new_id("p")
            c.execute("INSERT INTO projects(id,title,created_at,source_key) VALUES(?,?,?,?)",
                      (pid, title or "Adsız proje", now(), source_key))
            return pid

    def project_files(self, daw: str) -> list[Path]:
        """Bu bağlantıyla açılmış, dosyası bilinen projeler."""
        keys = [r["source_key"].removeprefix(f"{daw}:") for r in self.db.all("SELECT source_key FROM projects")
                if r["source_key"].startswith(f"{daw}:")]
        return [Path(k) for k in keys if not k.startswith("kaydedilmemis:")]

    def adopt(self, pid: str, old_key: str, new_key: str, title: str) -> None:
        with self.db.tx() as c:
            c.execute("UPDATE projects SET source_key=?, title=? WHERE id=? AND source_key=? "
                      "AND NOT EXISTS (SELECT 1 FROM projects WHERE source_key=?)", (new_key, title, pid, old_key, new_key))

    def add_revision(self, pid: str, snap: Snapshot, reason: str, flp_artifact_id: str | None = None) -> dict:
        with self.db.tx() as c:
            p = self.project(pid)
            rid, number = new_id("rev"), c.execute(
                "SELECT COALESCE(MAX(number),0)+1 FROM revisions WHERE project_id=?", (pid,)).fetchone()[0]
            c.execute("INSERT INTO revisions(id,project_id,number,parent_id,snapshot_hash,snapshot,flp_artifact_id,"
                      "reason,created_at) VALUES(?,?,?,?,?,?,?,?,?)",
                      (rid, pid, number, p["active_revision_id"], snapshot_hash(snap), snap.model_dump_json(),
                       flp_artifact_id, reason, now()))
            c.execute("UPDATE projects SET active_revision=? WHERE id=?", (number, pid))
        return self.revision(rid)

    def found_file(self, rid: str, snap: Snapshot) -> None:
        """Revizyonun proje dosyası sonradan bulundu; yol müzikal durum değildir, yeni revizyon açılmaz."""
        with self.db.tx() as c:
            c.execute("UPDATE revisions SET snapshot=? WHERE id=? AND snapshot_hash=?",
                      (snap.model_dump_json(), rid, snapshot_hash(snap)))

    def _rev(self, r) -> dict:
        return {**{k: r[k] for k in ("id", "project_id", "number", "parent_id", "reason", "created_at",
                                     "snapshot_hash", "flp_artifact_id")}, "restorable": self._present(r["flp_artifact_id"])}

    def _present(self, aid: str | None) -> bool:
        """Kopya diskte mi (yedekten dönüşte dosyalar olmayabilir)."""
        r = self.db.one("SELECT relative_path FROM artifacts WHERE id=?", (aid,)) if aid else None
        return bool(r) and (self.home / r["relative_path"]).is_file()

    def revision(self, rid: str) -> dict:
        r = self.db.one("SELECT * FROM revisions WHERE id=?", (rid,))
        if not r:
            raise NotFound("Revizyon bulunamadı.")
        return self._rev(r)

    def revision_no(self, pid: str, number: int) -> dict:
        r = self.db.one("SELECT * FROM revisions WHERE project_id=? AND number=?", (pid, number))
        if not r:
            raise NotFound("Revizyon bulunamadı.")
        return self._rev(r)

    def revisions(self, pid: str) -> list[dict]:
        return [self._rev(r) for r in
                self.db.all("SELECT * FROM revisions WHERE project_id=? ORDER BY number DESC", (pid,))]

    def snapshot(self, rid: str) -> Snapshot:
        r = self.db.one("SELECT snapshot FROM revisions WHERE id=?", (rid,))
        if not r:
            raise NotFound("Revizyon bulunamadı.")
        return Snapshot.model_validate_json(r["snapshot"])

    def set_checkpoint(self, rid: str, artifact_id: str) -> None:
        with self.db.tx() as c:
            c.execute("UPDATE revisions SET flp_artifact_id=? WHERE id=?", (artifact_id, rid))

    # --- dosyalar -------------------------------------------------------
    def artifact_folder(self, pid: str) -> Path:
        if shutil.disk_usage(self.home).free < MIN_FREE:
            raise Unavailable("Diskte 500 MB'den az yer var; yeni dosya yazılmadı. Yer açıp yeniden dene.")
        d = self.home / "artifacts" / pid
        d.mkdir(parents=True, exist_ok=True)
        return d

    def _relative(self, path: Path) -> str:
        """Veri klasörüne göre yol. Microsoft Store Python'unda klasörün kendisi ve içindekiler ayrı yerlere çözülebilir."""
        real = path.resolve()
        for base in (self.home, self.home / "artifacts"):
            if real.is_relative_to(base.resolve()):
                return (base.relative_to(self.home) / real.relative_to(base.resolve())).as_posix()
        raise ValueError("Dosya veri klasörünün dışında.")

    def add_artifact(self, pid: str, rid: str | None, kind: str, path: Path, rights: str = "user") -> dict:
        aid = new_id("art")
        with self.db.tx() as c:
            c.execute("INSERT INTO artifacts(id,project_id,revision_id,kind,relative_path,sha256,rights,created_at)"
                      " VALUES(?,?,?,?,?,?,?,?)",
                      (aid, pid, rid, kind, self._relative(path),
                       file_sha256(path), rights, now()))
        return self.artifact(aid)

    def artifact(self, aid: str) -> dict:
        r = self.db.one("SELECT * FROM artifacts WHERE id=?", (aid,))
        if not r:
            raise NotFound("Dosya kaydı bulunamadı.")
        a = self.db.one("SELECT id, metrics FROM analyses WHERE artifact_id=? ORDER BY created_at DESC", (aid,))
        return {**{k: r[k] for k in ("id", "project_id", "revision_id", "kind", "created_at", "status")},
                "analysis": {"id": a["id"], "metrics": json.loads(a["metrics"])} if a else None}

    def artifacts(self, pid: str) -> list[dict]:
        return [self.artifact(r["id"]) for r in self.db.all(
            "SELECT id FROM artifacts WHERE project_id=? AND kind!='take' ORDER BY created_at DESC LIMIT 200", (pid,))]

    def drop_takes(self, pid: str, keep: int) -> None:
        """Eski karşılaştırma kayıtlarını siler; en yeni `keep` tanesi kalır."""
        old = self.db.all("SELECT id, relative_path FROM artifacts WHERE project_id=? AND kind='take' "
                          "ORDER BY rowid DESC LIMIT -1 OFFSET ?", (pid, keep))
        for r in old:
            (self.home / r["relative_path"]).unlink(missing_ok=True)
        with self.db.tx() as c:
            c.executemany("DELETE FROM artifacts WHERE id=?", [(r["id"],) for r in old])

    def artifact_path(self, aid: str) -> Path:
        r = self.db.one("SELECT relative_path, sha256 FROM artifacts WHERE id=?", (aid,))
        if not r:
            raise NotFound("Dosya kaydı bulunamadı.")
        p = (self.home / r["relative_path"]).resolve()
        try:
            self._relative(p)
        except ValueError:
            raise NotFound("Dosya yerinde değil.") from None
        if not p.is_file():
            raise NotFound("Dosya yerinde değil.")
        if file_sha256(p) != r["sha256"]:
            raise NotFound("Dosya kayıttan sonra değişmiş; kullanılmadı.")
        return p

    def add_analysis(self, aid: str, version: str, metrics: dict) -> None:
        with self.db.tx() as c:
            c.execute("INSERT OR REPLACE INTO analyses(id,artifact_id,algorithm_version,metrics,created_at)"
                      " VALUES(?,?,?,?,?)", (new_id("an"), aid, version, dumps(metrics), now()))

    # --- run ve olaylar -------------------------------------------------
    def add_run(self, pid: str, base: int, req: RunRequest, budget: Budget) -> dict:
        rid = new_id("r")
        with self.db.tx() as c:
            c.execute("INSERT INTO runs(id,project_id,base_revision,prompt,mode,scope,budget,provider,status,start_at)"
                      " VALUES(?,?,?,?,?,?,?,?,?,?)",
                      (rid, pid, base, req.prompt, req.mode, req.scope.model_dump_json(), budget.model_dump_json(),
                       req.provider, RunStatus.QUEUED, now()))
        return self.run(rid)

    def run(self, rid: str) -> dict:
        r = self.db.one("SELECT *, (SELECT COUNT(*) FROM provider_usage u WHERE u.run_id=runs.id) AS calls_used "
                        "FROM runs WHERE id=?", (rid,))
        if not r:
            raise NotFound("Çalışma bulunamadı.")
        d = dict(r)
        for k in ("scope", "budget", "plan"):
            d[k] = json.loads(d[k]) if d[k] else None
        made = self.db.one("SELECT v.id FROM events e JOIN revisions v ON v.project_id=? AND v.number=e.revision "
                           "WHERE e.run_id=? AND e.type='verify.completed' ORDER BY e.seq DESC", (d["project_id"], rid))
        d["result_revision_id"] = made["id"] if made else None
        return d

    def runs(self, pid: str | None) -> list[dict]:
        where, args = ("WHERE project_id=?", (pid,)) if pid else ("", ())
        return [self.run(r["id"]) for r in
                self.db.all(f"SELECT id FROM runs {where} ORDER BY start_at DESC LIMIT 50", args)]

    def active_run(self) -> dict | None:
        r = self.db.one("SELECT id FROM runs WHERE status IN ('queued','running','awaiting_approval') "
                        "ORDER BY start_at DESC LIMIT 1")
        return self.run(r["id"]) if r else None

    def move_run(self, rid: str, expected: set[RunStatus], status: RunStatus, *, plan: Plan | None = None,
                 base_revision: int | None = None, summary: str | None = None, error: str | None = None,
                 seconds_left: float | None = None) -> bool:
        """Durumu yalnız beklenen durumdaysa değiştirir; iki onay tıklaması yarışamaz."""
        sets, args = ["status=?"], [status]
        for col, v in (("plan", plan and plan.model_dump_json()), ("base_revision", base_revision),
                       ("summary", summary), ("error", error), ("seconds_left", seconds_left)):
            if v is not None:
                sets.append(f"{col}=?")
                args.append(v)
        if status in TERMINAL:
            sets.append("end_at=?")
            args.append(now())
        marks = ",".join("?" * len(expected))
        with self.db.tx() as c:
            n = c.execute(f"UPDATE runs SET {','.join(sets)} WHERE id=? AND status IN ({marks})",
                          (*args, rid, *expected)).rowcount
        return n == 1

    def emit(self, rid: str, type_: str, *, task_id: str | None = None, revision: int | None = None,
             **data: Any) -> Event:
        with self.db.tx() as c:
            seq = c.execute("SELECT COALESCE(MAX(seq),0)+1 FROM events WHERE run_id=?", (rid,)).fetchone()[0]
            e = Event(seq=seq, run_id=rid, type=type_, task_id=task_id, revision=revision, at=now(), data=data)
            c.execute("INSERT INTO events VALUES(?,?,?,?,?,?,?)",
                      (rid, seq, type_, task_id, revision, e.at, dumps(data)))
        return e

    def events(self, rid: str, after: int = 0) -> list[Event]:
        return [Event(**{**dict(r), "data": json.loads(r["data"])}) for r in
                self.db.all("SELECT * FROM events WHERE run_id=? AND seq>? ORDER BY seq", (rid, after))]

    # --- görev, işlem, kullanım -----------------------------------------
    def start_task(self, run_id: str, role: str, provider: str, model: str, version: str, reason: str,
                   memory_ids: list[str]) -> str:
        tid = new_id("t")
        with self.db.tx() as c:
            c.execute("INSERT INTO tasks(id,run_id,role,provider,model,prompt_version,reason,status,memory_ids,"
                      "started_at) VALUES(?,?,?,?,?,?,?,?,?,?)",
                      (tid, run_id, role, provider, model, version, reason, "running", dumps(memory_ids), now()))
        return tid

    def written_notes(self, pid: str) -> dict[int, dict[int, list[dict]]]:
        """Wavedotz'un yazdığı ve geri alınmamış notalar: pattern -> kanal -> notalar. FL'den okunmaz."""
        undone = [(int(m.group(1)), r["number"]) for r in self.db.all(
            "SELECT number, reason FROM revisions WHERE project_id=?", (pid,))
            if (m := re.fullmatch(r"Revizyon (\d+) geri yüklendi", r["reason"]))]
        out: dict[int, dict[int, list[dict]]] = {}
        for r in self.db.all(
                "SELECT o.payload, o.expected_revision AS rev FROM operations o JOIN runs ON runs.id=o.run_id "
                "WHERE runs.project_id=? AND o.type='write_notes' AND o.status='applied' "
                "ORDER BY o.created_at, o.rowid", (pid,)):
            if not any(to <= r["rev"] < at for to, at in undone):
                op = json.loads(r["payload"])
                out.setdefault(op["pattern"], {})[op["channel"]] = op["notes"]
        return {p: {c: n for c, n in rows.items() if n} for p, rows in out.items() if any(rows.values())}

    def recent_calls(self) -> dict[str, int]:
        """Son 24 saatte sağlayıcı başına çağrı; iş dağıtımı bununla dengelenir."""
        since = (datetime.now(UTC) - timedelta(days=1)).isoformat()
        return {r["provider"]: r["n"] for r in self.db.all(
            "SELECT provider, COUNT(*) n FROM tasks WHERE started_at > ? GROUP BY provider", (since,))}

    def end_task(self, tid: str, status: str, error: str = "") -> None:
        with self.db.tx() as c:
            c.execute("UPDATE tasks SET status=?, error=?, ended_at=? WHERE id=?", (status, error, now(), tid))

    def add_usage(self, run_id: str, task_id: str, provider: str, model: str, inp: int | None, out: int | None,
                  seconds: float) -> None:
        with self.db.tx() as c:
            c.execute("INSERT INTO provider_usage(id,run_id,task_id,provider,model,input_tokens,output_tokens,seconds,"
                      "created_at) VALUES(?,?,?,?,?,?,?,?,?)",
                      (new_id("u"), run_id, task_id, provider, model, inp, out, seconds, now()))

    def usage(self) -> list[dict]:
        return [dict(r) for r in self.db.all(
            "SELECT provider, model, COUNT(*) AS calls, SUM(input_tokens) AS input_tokens, "
            "SUM(output_tokens) AS output_tokens, SUM(seconds) AS seconds FROM provider_usage "
            "GROUP BY provider, model ORDER BY calls DESC")]

    def operation(self, key: str) -> dict | None:
        r = self.db.one("SELECT * FROM operations WHERE idempotency_key=?", (key,))
        return dict(r) if r else None

    def journal(self, key: str, plan: Plan, position: int, before: Any) -> None:
        """Yazmadan ÖNCE çağrılır; çökmede yarım işlem 'applying' olarak görünür."""
        op = plan.proposal.operations[position]
        with self.db.tx() as c:
            c.execute("INSERT INTO operations(id,run_id,plan_id,position,type,payload,expected_revision,before,status,"
                      "idempotency_key,created_at) VALUES(?,?,?,?,?,?,?,?,?,?,?)",
                      (new_id("op"), plan.run_id, plan.id, position, op.type, op.model_dump_json(),
                       plan.base_revision, dumps(before), "applying", key, now()))

    def journal_end(self, key: str, status: str, after: Any = None, error: str = "") -> None:
        with self.db.tx() as c:
            c.execute("UPDATE operations SET status=?, after=?, error=? WHERE idempotency_key=?",
                      (status, dumps(after), error, key))

    def recover(self) -> None:
        """Servis kapanınca yarım kalanlar. Eski run kendiliğinden sürmez."""
        with self.db.tx() as c:
            c.execute("UPDATE operations SET status='interrupted' WHERE status='applying'")
            c.execute("UPDATE tasks SET status='interrupted', ended_at=? WHERE status='running'", (now(),))
            rows = c.execute("SELECT id FROM runs WHERE status IN ('queued','running')").fetchall()
        for r in rows:
            msg = "Servis kapandığı için yarıda kaldı. Uygulanan işlemler kayıtta."
            if self.move_run(r["id"], {RunStatus.QUEUED, RunStatus.RUNNING}, RunStatus.FAILED, error=msg):
                self.emit(r["id"], "run.failed", message=msg)
