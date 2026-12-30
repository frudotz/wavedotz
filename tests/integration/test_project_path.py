"""Açık projenin dosyası sohbetten gösterilir; bilinmiyorsa uzun plan ve onaydan önce söylenir."""
import json

import pytest

from auralith.orchestrator.engine import told_path

PLAN = json.dumps({"summary": "Tempo", "operations": [{"type": "set_tempo", "bpm": 150}]})
CLIPS = json.dumps({"summary": "Diziliş", "operations": [
    {"type": "arrange_patterns", "clips": [{"pattern": 1, "track": 1, "start_bar": 1, "bars": 1}]}]})


@pytest.mark.parametrize("said, path", [
    (r"proje yolu D:\test\zort\Project_1", r"D:\test\zort\Project_1"), (r'Proje yolu: "D:\a b\x.flp"', r"D:\a b\x.flp"),
    (r"D:\a\x.flp", r"D:\a\x.flp"), (r"D:\a\kick.wav", ""), (r"D:\a\kick.wav sesini projeye ekle", ""),
    (r"proje D:\x\y.flp için bas yaz", ""), ("bas ekle", "")])
def test_only_a_message_about_the_place_is_a_path(said, path):
    assert told_path(said) == path


def test_missing_file_matters_only_for_the_playlist(studio):
    st = studio(PLAN)
    st.s.daw.no_file = lambda: "Dosya belirlenemedi."
    assert st.run("tempoyu 150 yap")["status"] == "awaiting_approval"
    st = studio(CLIPS)
    st.s.daw.no_file = lambda: "Dosya belirlenemedi."
    run = st.run("patternleri diz")
    assert run["status"] == "awaiting_human" and run["summary"] == "Dosya belirlenemedi." and len(st.model.prompts) == 1
    assert not run["plan"]


def test_path_from_the_chat_is_accepted_only_for_the_open_project(studio, tmp_path):
    st, folder = studio(PLAN), tmp_path / "Projem"
    folder.mkdir()
    flp, daw = folder / "sarki.flp", st.s.daw
    flp.write_bytes(b"FLhd")
    real, daw.project_file, daw.window_name = daw.snapshot, None, lambda: "sarki.flp"
    good = [False]
    daw.snapshot = lambda: real().model_copy(update={
        "title": "sarki.flp", "path": str(daw.project_file) if good[0] and daw.project_file else None})
    before = st.http.post("/v1/projects/sync").json()["id"]
    assert "aynı görünmüyor" in st.run(f"proje yolu {folder}")["summary"] and daw.project_file is None
    good[0] = True
    assert "buldum" in st.run(f"proje yolu {folder}")["summary"] and daw.project_file == flp
    assert "bulamadım" in st.run(f"proje yolu {tmp_path}yok")["summary"]
    assert st.http.post("/v1/projects/sync").json()["id"] == before  # konuşma aynı projede sürer
    assert not st.model.prompts
