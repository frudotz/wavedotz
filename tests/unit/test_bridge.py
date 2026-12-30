import pytest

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


def _cli(monkeypatch, enabled, running, ports=("fLMCP",), kind="-3"):
    from fl_studio_mcp import cli
    wrote = []
    monkeypatch.setattr(cli, "ensure_loopmidi_port", lambda *_: "hazır")
    monkeypatch.setattr(cli, "fl_is_running", lambda: running)
    row = {"fl": "FL Studio 26", "port": cli.DEFAULT_MIDI_PORT, "Enabled": enabled, "Type": kind,
           "ScriptFolder": "fLMCP Bridge"}
    monkeypatch.setattr(cli, "midi_output_names", lambda: list(ports))
    monkeypatch.setattr(cli, "enable_fl_controller",
                        lambda port: wrote.append(port) or row.update(Enabled="1", Type="-3") or True)
    monkeypatch.setattr(cli, "fl_midi_inputs", lambda: [row])
    return wrote


def test_connect_writes_midi_settings_only_when_needed_and_fl_is_closed(monkeypatch):
    pytest.importorskip("fl_studio_mcp")
    wrote = _cli(monkeypatch, "1", False)
    assert "zaten hazır" in bridge.connect()[1] and not wrote
    wrote = _cli(monkeypatch, "0", True)
    assert bridge.connect()[1].startswith("YAPILACAK") and not wrote
    wrote = _cli(monkeypatch, "0", False)
    assert "yapıldı" in bridge.connect()[1] and wrote
    wrote = _cli(monkeypatch, "1", False, kind="0")
    assert "yapıldı" in bridge.connect()[1] and wrote


def test_missing_midi_port_is_not_reported_as_ready(monkeypatch):
    pytest.importorskip("fl_studio_mcp")
    _cli(monkeypatch, "1", False, ports=())
    assert any(x.startswith("YAPILACAK") for x in bridge.connect())
