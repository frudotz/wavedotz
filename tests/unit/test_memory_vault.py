from collections.abc import Iterator
from pathlib import Path
import sqlite3

import pytest

from wavedotz.core.contracts import FeedbackIn, PreferenceScope
from wavedotz.core.errors import Invalid, NotFound
from wavedotz.memory.feedback import Feedback, record
from wavedotz.memory.importer import create_project_card, scan
from wavedotz.memory.index import Index
from wavedotz.memory.preferences import Preferences
from wavedotz.memory.vault import Vault, parse
from wavedotz.storage.db import Database


@pytest.fixture
def prefs(tmp_path: Path) -> Iterator[Preferences]:
    db = Database(tmp_path / "a.db")
    vault = Vault(tmp_path / "ProducerVault")
    try:
        yield Preferences(db, vault, Index(db, vault))
    finally:
        db.close()


def test_write_and_conflict(prefs: Preferences) -> None:
    write = prefs.vault.write_note
    note = write("test.md", {}, "ilk")
    assert write("test.md", {}, "ilk") == note
    newer = write("test.md", {}, "yeni", note.content_hash)
    assert not newer.conflict
    note.path.write_text("insan", encoding="utf8")
    other = write("test.md", {}, "son", newer.content_hash)
    assert other.conflict and other.path.parent == note.path.parent
    assert other == write("test.md", {}, "son", newer.content_hash)
    assert note.path.read_text() == "insan" and parse(other.path.read_bytes())[1] == "son"


@pytest.mark.parametrize("name", ["../x.md", "a\\..\\x.md", "/x.md", "C:x.md", "D:/x.md",
                                  r"\\server\share\x.md", "com1.md", "aux /x.md", "nul.md",
                                  "x.md:ads.md", "x.flp", "Lpt².md"])
def test_paths(prefs: Preferences, name: str) -> None:
    with pytest.raises(Invalid):
        prefs.vault.write_note(name, {}, "")


def test_links(prefs: Preferences, tmp_path: Path) -> None:
    link = prefs.vault.root / "link"
    (tmp_path / "outside.wav").write_bytes(b"a")
    try:
        link.symlink_to(tmp_path, target_is_directory=True)
    except OSError:
        pytest.skip("Bağlantı izni yok")
    with pytest.raises(Invalid):
        prefs.vault.write_note("link/outside.md", {}, "x")
    assert not scan([prefs.vault.root], [prefs.vault.root])


def test_index(prefs: Preferences) -> None:
    v, idx = prefs.vault, prefs.index
    for status in ["confirmed", "candidate", "deprecated", "contradicted", "approved"]:
        folder = "04-Playbooks/" if status == "approved" else ""
        v.write_note(folder+status+".md", dict(status=status, genre="Trap", id=status), "IŞIK İzmir")
    v.write_note("a.md", {"ai_access": False}, "ışık")
    v.write_note("b.md", {"access": "denied"}, "ışık")
    v.path("bad.md").write_text("---\nid: [\n---\nx")
    v.path("big.md").write_text("---\nversion: 999999999999999999999\n---\nx")
    idx.reindex()
    before = [tuple(r) for r in prefs.db.all("SELECT * FROM memory_docs")]
    idx.reindex()
    assert before == [tuple(r) for r in prefs.db.all("SELECT * FROM memory_docs")]
    hits = idx.search("ışık izmir", "trap")
    assert hits[0].status == "approved"
    assert "confirmed" not in {h.status for h in hits}  # nota elle yazılan onay geçersizdir
    assert {h.status for h in hits[1:]} == {"candidate", "note"} and len(hits) == 3
    assert not idx.search("isik", "rock")
    for q in ['" * (', "x' --", "\0", "yok OR x*", "title:yok"]:
        assert not idx.search(q)
    for q in ["ışık OR yok", "NEAR(ışık)", "title:ışık", "ışık NOT xx"]:
        assert idx.search(q) == idx.search("ışık")
    v.path("confirmed.md").unlink()
    v.path("candidate.md").write_text("---\nai_access: false\n---\nisik")
    v.path("04-Playbooks/approved.md").write_text("deneme")
    assert not idx.search("isik")
    idx.reindex()
    assert not idx.search("isik") and len(idx.search("deneme")) == 1
    idx.rebuild()
    assert len(prefs.db.all("SELECT * FROM memory_fts")) == 1


def _feedback(prefs: Preferences, project: str, number: int, genre: str = "trap",
              decision: str = "revise", comment: str = "Bas azalt") -> str:
    rev = f"{project}-{number}"
    with prefs.db.tx() as c:
        c.execute("INSERT OR IGNORE INTO projects(id,title,created_at) VALUES(?,'','')", (project,))
        c.execute("""INSERT INTO revisions(id,project_id,number,snapshot_hash,snapshot,created_at)
                     VALUES(?,?,?,'','','')""", (rev, project, number))
    return Feedback(prefs).record(FeedbackIn(revision_id=rev, decision=decision, genre=genre,
                                            target="Mix", comment=comment))


def test_preferences(prefs: Preferences) -> None:
    scope = PreferenceScope(genres=["Trap"], stage="mix")
    ids = [_feedback(prefs, "a", i) for i in range(3)]
    p = prefs.propose(" Bas  azalt ", scope, ids)
    assert prefs.validate(p.id).status == "candidate"
    more = [_feedback(prefs, "b", 1), _feedback(prefs, "c", 1, "rock")]
    merged = prefs.propose("BAS azalt", PreferenceScope(genres=["trap"], stage="Mix"), ids+more)
    assert merged.id == p.id and merged.version == 2 and len(merged.evidence_ids) == 5
    assert prefs.validate(p.id) == merged
    prefs.propose(p.claim, scope, [_feedback(prefs, "c", 2)])
    assert prefs.validate(p.id).status == "validated"
    assert not prefs.active("trap", "mix")
    prefs.review(p.id, "confirm")
    assert prefs.active("trap", "MIX")[0].id == p.id
    assert not prefs.active("rock", "mix") and not prefs.active("trap", "drums")
    assert prefs.index.search("bas")[0].status == "confirmed"
    path = prefs.vault.path(f"07-Preferences/Confirmed/{p.id}.md")
    path.write_bytes(path.read_bytes()+b"\nhuman")
    assert prefs.contradict(p.id, _feedback(prefs, "d", 1)).status == "contradicted"
    assert not path.exists()
    assert prefs.vault.path(f"07-Preferences/Deprecated/{p.id}.md").read_bytes().endswith(b"human")
    assert not prefs.active("trap", "mix")
    assert all(hit.note_id != p.id for hit in prefs.index.search("bas", limit=50))
    assert prefs.review(p.id, "deprecate").status == "deprecated"
    assert prefs.db.one("SELECT count(*) n FROM preferences")["n"] == 7


def test_sentence_search(prefs: Preferences) -> None:
    query = "Davul pattern'ine 4 barlık karanlık bir bas yaz"
    v = prefs.vault
    v.write_note("full.md", {"id": "full", "status": "candidate"}, query)
    v.write_note("partial.md", {"id": "partial", "status": "confirmed"}, "Karanlık bas")
    v.write_note("short.md", {"id": "short"}, "4")
    prefs.index.reindex()
    assert [h.note_id for h in prefs.index.search(query)] == ["full", "partial"]
    assert [h.note_id for h in prefs.index.search(query, limit=1)] == ["full"]


def test_curate_independent_projects(prefs: Preferences) -> None:
    service = Feedback(prefs)
    for i in range(3):
        service.curate(_feedback(prefs, "a", i))
    p, = prefs.list()
    assert p.claim == "Gözlem: Bas azalt"
    assert prefs.validate(p.id).status == "candidate"
    service.curate(_feedback(prefs, "b", 1, decision="reject"))
    service.curate(_feedback(prefs, "c", 1, decision="approve"))
    merged, = prefs.list()
    assert merged.id == p.id and len(merged.evidence_ids) == 5
    assert prefs.validate(p.id).status == "validated"
    assert not prefs.active("trap", "mix")


def test_feedback(prefs: Preferences) -> None:
    with pytest.raises(NotFound):
        record(prefs.db, FeedbackIn(revision_id="unknown", decision="skip"))
    service = Feedback(prefs)
    assert service.curate(_feedback(prefs, "p", 1, decision="skip")) is None
    assert service.curate(_feedback(prefs, "p", 2, comment=" ")) is None
    fid = _feedback(prefs, "p", 3, decision="approve")
    assert parse(prefs.vault.path(f"06-Feedback/{fid}.md").read_bytes())[1] == "Bas azalt"
    p = service.curate(fid)
    assert p and p.confidence == "low" and p.status == "candidate" and p.evidence_ids == [fid]
    assert p.scope == PreferenceScope(genres=["trap"], stage="Mix")
    assert p == service.curate(fid) and prefs.review(p.id, "reject").status == "deprecated"
    with pytest.raises(sqlite3.IntegrityError), prefs.db.tx() as c:
        c.execute("UPDATE feedback SET comment=''")


def test_inventory(prefs: Preferences, tmp_path: Path) -> None:
    root = tmp_path / "allowed"
    root.mkdir()
    for name in ("a.flp", "b.flp", "c.wav", "d.mid", "e.midi", "f.txt"):
        (root/name).write_bytes(b"ab" if name.startswith("b") else name[0].encode()+b"b")
    (root/"big.wav").write_bytes(b"1234")
    (tmp_path/"other.wav").write_bytes(b"zz")
    entries = scan([tmp_path, root], [root], max_bytes=3)
    assert len(entries) == 4 and (root/"a.flp").read_bytes() == b"ab"
    card = create_project_card(prefs.vault, entries[0], {"genre": "trap"})
    meta, _ = parse(card.path.read_bytes())
    assert meta["key"] is meta["bpm"] is None and meta["cloud_audio"] == "deny"
    assert meta["genre"] == ["trap"] and str(root) not in card.path.read_text(encoding="utf8")
