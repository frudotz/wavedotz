import pytest

from auralith.core.config import Ui
from auralith.memory import starter
from auralith.memory.vault import Vault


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
