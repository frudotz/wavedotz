import os

import pytest

from wavedotz.core.errors import NotFound
from wavedotz.storage.db import Database
from wavedotz.storage.store import Store


@pytest.mark.skipif(os.name != "nt", reason="Windows")
def test_files_redirected_by_the_store_python_are_still_ours(tmp_path):
    import _winapi
    home, real, outside = tmp_path / "home", tmp_path / "LocalCache", tmp_path / "disarida.wav"
    home.mkdir()
    real.mkdir()
    _winapi.CreateJunction(str(real), str(home / "artifacts"))  # klasörün içi başka yere çözülür
    store = Store(Database(home / "a.db"), home)
    try:
        pid = store.project_for("k", "Proje")
        f = store.artifact_folder(pid) / "kopya.flp"
        f.write_bytes(b"flp")
        art = store.add_artifact(pid, None, "checkpoint", f)
        assert store.artifact_path(art["id"]).read_bytes() == b"flp"
        outside.write_bytes(b"x")
        with pytest.raises(ValueError):
            store.add_artifact(pid, None, "render", outside)
        with store.db.tx() as c:
            c.execute("UPDATE artifacts SET relative_path='../disarida.wav'")
        with pytest.raises(NotFound):
            store.artifact_path(art["id"])
    finally:
        store.db.close()
