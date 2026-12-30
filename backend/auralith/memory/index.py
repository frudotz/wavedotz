import json
import re
import unicodedata

import yaml

from auralith.core.contracts import MemoryHit, now
from auralith.core.errors import Invalid
from auralith.storage.db import Database
from .vault import Vault, digest, linked, parse


def normalize(text: str) -> str:
    return " ".join(unicodedata.normalize("NFC", text).casefold()
                    .replace("i\u0307", "i").replace("ı", "i").split())


def readable(meta: dict) -> bool:
    """Yapay zekâ bu notu görebilir mi?"""
    return (normalize(str(meta.get("status", "note"))) not in {"deprecated", "contradicted"}
            and normalize(str(meta.get("access", ""))) != "denied"
            and normalize(str(meta.get("ai_access", True))) in {"true", "1"})


class Index:
    def __init__(self, db: Database, vault: Vault):
        self.db, self.vault = db, vault

    def rebuild(self) -> None:
        with self.db.tx() as conn:
            conn.execute("DELETE FROM memory_fts")
            conn.execute("DELETE FROM memory_docs")
            self.reindex()

    def reindex(self) -> None:
        with self.db.tx() as conn, self.vault.lock:
            old = {r["path"]: r["content_hash"] for r in self.db.all("SELECT * FROM memory_docs")}

            def remove(path: str) -> None:
                conn.execute("DELETE FROM memory_fts WHERE path=?", (path,))
                conn.execute("DELETE FROM memory_docs WHERE path=?", (path,))

            for root, dirs, files in self.vault.root.walk():
                dirs[:] = [d for d in dirs if not linked(root / d)]
                for name in files:
                    if not name.lower().endswith(".md") or ".conflict-" in name:
                        continue
                    path = (root / name).relative_to(self.vault.root).as_posix()
                    try:
                        data = self.vault.path(path).read_bytes()
                        sha = digest(data)
                        previous = old.pop(path, None)
                        if previous == sha:
                            continue
                        if previous:
                            remove(path)
                        meta, body = parse(data)
                        status = normalize(str(meta.get("status", "note")))
                        if not readable(meta):
                            continue
                        scope = meta.get("scope") or {}
                        genres = meta.get("genres", meta.get("genre", scope.get("genres", [])))
                        if isinstance(genres, str):
                            genres = [genres]
                        if genres is not None and not isinstance(genres, list):
                            continue
                        genres = [normalize(g) for g in genres or [] if g.strip()]
                        kind = meta.get("kind", "playbook" if path.startswith("04-") else "note")
                        version = int(meta.get("version", 1))
                        if not 1 <= version <= 2**63 - 1:
                            continue
                        if path.startswith("07-Preferences/"):
                            pref = self.db.one("SELECT * FROM preferences WHERE id=? ORDER BY version DESC LIMIT 1",
                                               ((root / name).stem,))
                            if pref:
                                if pref["status"] in {"deprecated", "contradicted"}:
                                    continue
                                if pref["version"] != version or pref["status"] != status:
                                    continue
                        if status == "confirmed" and not (path.startswith("07-Preferences/") and pref):
                            status = "note"  # onay yalnız veritabanındaki tercihten gelir
                        title = str(meta.get("title", (root / name).stem))
                        values = (path, str(meta.get("id", path)), str(kind), status,
                                  version, json.dumps(genres), sha, now())
                        indexed = (path, normalize(title), normalize(body))
                        for value in (*values, *indexed):
                            str(value).encode()
                    except (Invalid, OSError, ValueError, TypeError, AttributeError,
                            OverflowError, RecursionError, yaml.YAMLError):
                        continue
                    conn.execute("INSERT INTO memory_docs VALUES(?,?,?,?,?,?,?,?)", values)
                    conn.execute("INSERT INTO memory_fts VALUES(?,?,?)", indexed)
            for path in old:
                remove(path)

    def search(self, query: str, genre: str | None = None, limit: int = 6) -> list[MemoryHit]:
        terms = re.findall(r"[^\W_]+", normalize(query[:4096]))[:32]
        if not terms or limit <= 0:
            return []
        queries = [" AND ".join(f'"{word}"' for word in terms)]
        fallback = " OR ".join(f'"{word}"' for word in terms if len(word) >= 3)
        if fallback and fallback != queries[0]:
            queries.append(fallback)
        sql = """
            SELECT d.*, bm25(memory_fts) AS rank,
                (status='confirmed' OR (kind='playbook' AND status='approved')) AS priority
            FROM memory_fts JOIN memory_docs d ON d.path=memory_fts.path
            WHERE memory_fts MATCH ? AND (? IS NULL OR genres='[]'
                OR EXISTS(SELECT 1 FROM json_each(genres) WHERE value=?))
            ORDER BY priority DESC, rank, version DESC, d.path
        """
        rows = (row for match in queries
                for row in self.db.all(sql, (match, genre, normalize(genre or ""))))
        hits: dict[str, MemoryHit] = {}
        for r in rows:
            if r["note_id"] in hits:
                continue
            try:
                data = self.vault.path(r["path"]).read_bytes()
                if digest(data) != r["content_hash"]:
                    continue
                _, body = parse(data)
            except (Invalid, OSError):
                continue
            body = " ".join(body.split())
            normalized = normalize(body)
            start = max(0, next((normalized.index(t) for t in terms if t in normalized), 0) - 50)
            hits[r["note_id"]] = MemoryHit(
                note_id=r["note_id"], version=r["version"], kind=r["kind"], status=r["status"],
                snippet=body[start:start+220], score=r["priority"] - r["rank"], path=r["path"])
            if len(hits) >= limit:
                break
        return list(hits.values())
