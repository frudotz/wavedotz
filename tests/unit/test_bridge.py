from auralith.daw import bridge


def test_install_backs_up_and_remove_spares_edited_files(tmp_path):
    src, dst = tmp_path / "s.py", tmp_path / "fl" / "d.py"
    src.write_text("yeni")
    dst.parent.mkdir()
    dst.write_text("kullanıcının", encoding="utf-8")
    pairs = [(src, dst)]
    bridge.install(pairs)
    [old] = dst.parent.glob("*.yedek-*")
    assert dst.read_text() == "yeni" and old.read_text(encoding="utf-8") == "kullanıcının"
    assert "Zaten" in bridge.install(pairs)[0]
    dst.write_text("elle")
    assert "bırakıldı" in bridge.remove(pairs)[0] and dst.exists()
    dst.write_text("yeni")
    bridge.remove(pairs)
    assert not dst.exists() and old.exists()
