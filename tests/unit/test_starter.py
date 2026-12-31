import pytest

from wavedotz.core.config import Ui
from wavedotz.memory import starter
from wavedotz.memory.vault import Vault


@pytest.fixture
def vault(tmp_path):
    return Vault(tmp_path / "vault")


def test_seeds_respect_edited_and_deleted_notes(vault, tmp_path):
    state = tmp_path / "seeds.json"
    starter.seed(vault, state)
    notes = sorted((vault.root / "04-Playbooks").glob("*.md"))
    assert len(notes) == len(list(starter.SEEDS.glob("*.md"))) >= 7
    notes[0].write_text("benim notum", encoding="utf-8")
    notes[1].unlink()
    starter.seed(vault, state)
    assert notes[0].read_text(encoding="utf-8") == "benim notum" and not notes[1].exists()


def test_name_keeps_what_the_producer_wrote(vault):
    assert starter.identity(vault) is None
    starter.set_name(vault, "Deneme")
    note = vault.root / starter.IDENTITY
    note.write_text(note.read_text(encoding="utf-8") + "\nDrill severim.\n", encoding="utf-8")
    starter.set_name(vault, "Yeni")
    said = starter.identity(vault).snippet
    assert "Yeni" in said and "Drill severim." in said and "Deneme" not in said


def test_unknown_theme_is_refused():
    with pytest.raises(ValueError):
        Ui(theme="turuncu")


def test_a_new_vault_gets_its_own_notes(vault, tmp_path):
    other = Vault(tmp_path / "baska")
    for v in (vault, other):
        starter.seed(v, tmp_path / "seeds.json")
        assert list((v.root / "04-Playbooks").glob("*.md"))


@pytest.mark.parametrize("line", ["access: DENIED", "ai_access: false", "status: deprecated"])
def test_closed_identity_note_is_not_sent(vault, line):
    note = vault.root / starter.IDENTITY
    note.parent.mkdir(parents=True, exist_ok=True)
    note.write_text(f"---\nname: Gizli\n{line}\n---\nözel", encoding="utf-8")
    assert starter.identity(vault) is None


def test_name_goes_to_the_vault_chosen_in_the_same_save(studio, tmp_path):
    st, new = studio(), tmp_path / "yeni-kasa"
    old = st.s.vault.root
    c = st.http.get("/v1/config").json()
    c["vault_path"], c["ui"]["producer_name"] = str(new), "Deneme"
    assert st.http.put("/v1/config", json=c).status_code == 200
    assert "Deneme" in (new / starter.IDENTITY).read_text(encoding="utf-8") and not (old / starter.IDENTITY).exists()
