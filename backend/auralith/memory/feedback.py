from auralith.core.contracts import FeedbackIn, Preference, PreferenceScope, new_id, now
from auralith.core.errors import NotFound
from auralith.storage.db import Database
from .preferences import Preferences
from .vault import Vault


def note(feedback: FeedbackIn, fid: str, at: str) -> tuple[str, dict, str]:
    meta = feedback.model_dump(mode="json", exclude={"comment"})
    return f"06-Feedback/{fid}.md", dict(meta, id=fid, kind="feedback", created_at=at), feedback.comment


def record(db: Database, feedback: FeedbackIn, vault: Vault | None = None) -> str:
    fid, at = new_id("feedback"), now()
    with db.tx() as conn:
        if not db.one("SELECT 1 FROM revisions WHERE id=?", (feedback.revision_id,)):
            raise NotFound("Revizyon bulunamadı")
        conn.execute("INSERT INTO feedback VALUES(?,?,?,?,?,?,?,?)", (
            fid, feedback.revision_id, feedback.decision, feedback.ratings.model_dump_json(),
            feedback.comment, feedback.target, feedback.genre, at))
        vault = vault or Vault(db.path.parent / "ProducerVault")
        vault.write_note(*note(feedback, fid, at))
    return fid


def curate(preferences: Preferences, feedback_id: str) -> Preference | None:
    row = preferences.db.one("SELECT * FROM feedback WHERE id=?", (feedback_id,))
    if not row:
        raise NotFound("Geri bildirim bulunamadı")
    comment = row["comment"].strip()
    if row["decision"] not in {"approve", "revise", "reject"} or not comment:
        return None
    scope = PreferenceScope(genres=[row["genre"].strip()] if row["genre"].strip() else [],
                            stage=row["target"].strip())
    claim = f"Gözlem: {comment}"
    return preferences.propose(claim[:2000], scope, [feedback_id])


class Feedback:
    def __init__(self, preferences: Preferences):
        self.preferences = preferences

    def record(self, feedback: FeedbackIn) -> str:
        return record(self.preferences.db, feedback, self.preferences.vault)

    def curate(self, feedback_id: str) -> Preference | None:
        return curate(self.preferences, feedback_id)
