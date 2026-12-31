from __future__ import annotations

from collections.abc import Iterable
from pathlib import Path
from typing import Any

from wavedotz.core.contracts import Preference, PreferenceScope, PreferenceStatus as Status, new_id, now
from wavedotz.core.errors import Invalid, NotFound
from wavedotz.storage.db import Database
from .index import Index, normalize
from .vault import Vault, digest, encode


def identity(claim: str, scope: PreferenceScope) -> tuple[str, frozenset[str], str]:
    return normalize(claim), frozenset(map(normalize, scope.genres)), normalize(scope.stage)


def _note(p: Preference) -> tuple[Path, dict[str, Any], str]:
    folder = {Status.CONFIRMED: "Confirmed", Status.CONTRADICTED: "Deprecated",
              Status.DEPRECATED: "Deprecated"}.get(p.status, "Candidates")
    meta = p.model_dump(mode="json", exclude={"claim"})
    return Path("07-Preferences", folder, p.id + ".md"), dict(meta, kind="preference"), p.claim


def latest(db: Database) -> list[Preference]:
    rows = db.all("""SELECT body FROM preferences p WHERE version=(
        SELECT max(version) FROM preferences WHERE id=p.id) ORDER BY id""")
    return [Preference.model_validate_json(r["body"]) for r in rows]


class Preferences:
    def __init__(self, db: Database, vault: Vault, index: Index):
        self.db, self.vault, self.index = db, vault, index

    def list(self) -> list[Preference]:
        return latest(self.db)

    def get(self, id: str) -> Preference:
        row = self.db.one("SELECT body FROM preferences WHERE id=? ORDER BY version DESC LIMIT 1", (id,))
        if not row:
            raise NotFound("Tercih bulunamadı")
        return Preference.model_validate_json(row["body"])

    def _save(self, p: Preference, previous: Preference | None = None) -> Preference:
        with self.db.tx() as conn, self.vault.lock:
            if previous:
                p.version = previous.version + 1
                p.updated_at = now()
            conn.execute("INSERT INTO preferences VALUES(?,?,?,?,?)",
                         (p.id, p.version, p.status, p.model_dump_json(), p.updated_at))
            path, meta, body = _note(p)
            expected = None
            if previous:
                old, header, text = _note(previous)
                expected = digest(encode(header, text))
                if old != path:
                    src, dst = self.vault.path(old), self.vault.path(path)
                    if src.exists() and not dst.exists():
                        src.rename(dst)
            self.vault.write_note(path, meta, body, expected)
            self.index.reindex()
        return p

    def propose(self, claim: str, scope: PreferenceScope, evidence_ids: Iterable[str]) -> Preference:
        if not normalize(claim):
            raise Invalid("Tercih boş olamaz")
        ids = list(dict.fromkeys(evidence_ids))
        with self.db.tx():
            key = identity(claim, scope)
            for p in self.list():
                if identity(p.claim, p.scope) == key:
                    merged = list(dict.fromkeys(p.evidence_ids + ids))
                    if merged == p.evidence_ids:
                        return p
                    return self._save(p.model_copy(update={"evidence_ids": merged}), p)
            return self._save(Preference(id=new_id("pref"), scope=scope, claim=claim.strip(),
                                         evidence_ids=ids))

    def validate(self, id: str) -> Preference:
        with self.db.tx():
            p = self.get(id)
            if p.status != Status.CANDIDATE or p.contradicting_ids:
                return p
            genres = set(map(normalize, p.scope.genres))
            projects: dict[str, set[str]] = {}
            for fid in p.evidence_ids:
                row = self.db.one("""SELECT r.project_id, f.genre FROM feedback f
                    JOIN revisions r ON r.id=f.revision_id WHERE f.id=? AND f.decision!='skip'""", (fid,))
                if row:
                    genre = normalize(row["genre"])
                    if genre and (not genres or genre in genres):
                        projects.setdefault(genre, set()).add(row["project_id"])
            if not any(len(group) >= 3 for group in projects.values()):
                return p
            return self._save(p.model_copy(update={"status": Status.VALIDATED, "confidence": "medium"}), p)

    def review(self, id: str, decision: str) -> Preference:
        if decision not in {"confirm", "reject", "deprecate"}:
            raise Invalid("Geçersiz karar")
        with self.db.tx():
            p = self.get(id)
            confirm = decision == "confirm"
            status = Status.CONFIRMED if confirm else Status.DEPRECATED
            if p.status == status:
                return p
            return self._save(p.model_copy(update={"status": status, "explicit_confirmation": confirm,
                                                   "confidence": "high" if confirm else "low"}), p)

    def contradict(self, id: str, feedback_id: str) -> Preference:
        with self.db.tx():
            p = self.get(id)
            if not self.db.one("SELECT 1 FROM feedback WHERE id=?", (feedback_id,)):
                raise NotFound("Geri bildirim bulunamadı")
            if feedback_id in p.contradicting_ids or p.status == Status.DEPRECATED:
                return p
            return self._save(p.model_copy(update={"status": Status.CONTRADICTED, "confidence": "low",
                "explicit_confirmation": False, "contradicting_ids": p.contradicting_ids + [feedback_id]}), p)

    def active(self, genre: str, stage: str) -> list[Preference]:
        return [p for p in self.list() if p.status == Status.CONFIRMED and p.explicit_confirmation
                and (not p.scope.genres or normalize(genre) in map(normalize, p.scope.genres))
                and (not p.scope.stage or normalize(stage) == normalize(p.scope.stage))]
