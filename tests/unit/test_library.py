import pytest

from auralith.core.config import Config
from auralith.core.contracts import Mode, Proposal, Risk, Role, Scope
from auralith.core.errors import Invalid, NotFound, Unavailable
from auralith.daw import ops
from auralith.daw.fake import FakeDaw
from auralith.library import plugins, samples
from auralith.library.catalog import Catalog


@pytest.mark.parametrize("rel,kind", [
    ("Packs/Drums/HIP_Kick_8.wav", "kick"), ("Dance/Basic 808 Snare.wav", "snare"), ("x/808 CH.wav", "hat"),
    ("x/tom1_oh 26.wav", "tom"), ("Kits/Hi Hats/Attack 09.wv", "hat"), ("x/ClubKick2.wav", "kick"),
    ("Risers/Riser Vocal.wv", "riser"), ("x/Spinz 808 (C).wav", "808"), ("Loops/DL Home.wav", "loop"),
    ("a/Drake Type 140bpm.wav", "loop"), ("x/808 Cowbell.wav", "perc"), ("x/bilinmez.wav", "other"),
    ("x/ridebell 08 soft.wav", "cymbal"), ("Bass/Pick (2).wav", "bass"), ("x/Bride.wav", "other")])
def test_sample_type_from_names(rel, kind):
    assert samples.classify(rel)[0] == kind


@pytest.mark.parametrize("name,role", [
    ("FabFilter Pro-Q 3", "eq"), ("FabFilter Pro-C 2", "compressor"), ("FabFilter Pro-L 2", "limiter"),
    ("FabFilter Pro-R", "reverb"), ("ValhallaVintageVerb", "reverb"), ("ValhallaRoom", "reverb"),
    ("ValhallaDelay", "delay"), ("CLA-76 Mono", "compressor"), ("CLA-2A Stereo", "compressor"), ("OTT", "multiband"),
    ("Decapitator", "saturation"), ("EchoBoy", "delay"), ("soothe2", "resonance"), ("LFOTool", "sidechain"),
    ("RC-20 Retro Color", "lofi"), ("Auto-Tune Pro", "pitch"), ("Ozone 11 Equalizer", "eq"), ("Ozone 11", "mastering"),
    ("L2 Ultramaximizer", "limiter"), ("Kickstart 2", "sidechain"), ("SSL E-Channel", "channel_strip"),
    ("Qwzx", "unknown"), ("RX 10 De-ess", "deesser")])
def test_effect_role_from_product_name(name, role):
    assert plugins.classify(name, "effect")[0] == role


@pytest.mark.parametrize("name,role", [("Serum", "synth"), ("Kontakt 7", "sampler"), ("Keyscape", "keys"),
                                       ("Autogun", "unknown"), ("Trilian", "bass"), ("Battery 4", "drums")])
def test_generator_role(name, role):
    assert plugins.classify(name, "generator")[0] == role


@pytest.fixture
def lib(tmp_path):
    root, db = tmp_path / "sesler", tmp_path / "db"
    for rel in ("Kick/Punch Kick.wav", "Kick/Trap Kick.wav", "Snare/Snap Snare.wv", "Impulses/IMP Hall.wav", "not.txt"):
        (root / rel).parent.mkdir(parents=True, exist_ok=True)
        (root / rel).write_bytes(rel.encode())

    def plugin(folder, fmt, name, binary, vendor=""):
        d = db / "Installed" / folder / fmt
        d.mkdir(parents=True, exist_ok=True)
        (d / f"{name}.fst").write_bytes(b"x")
        (d / f"{name}.nfo").write_text(f"ps_name={name}\nps_file_filename_0={binary}\nps_file_vendorname_0={vendor}\n")
    plugin("Effects", "Fruity", "Fruity Reeverb 2", r"%FLPath%\Plugins\r.dll", "Image-Line")
    plugin("Effects", "VST3", "ValhallaRoom", r"C:\VST3\ValhallaRoom.vst3")
    plugin("Effects", "New", "ValhallaRoom", r"C:\VST3\ValhallaRoom.vst3")
    plugin("Effects", "VST3", "Qwzx", r"C:\VST3\Qwzx.vst3")
    plugin("Effects", "VST", "FL Studio VSTi", r"C:\VST2\x.dll")
    plugin("Generators", "VST3", "Serum", r"C:\VST3\Serum.vst3")
    config = [Config.model_validate({"library": {"sample_root": str(root)}})]
    c = Catalog(lambda: config[0], default_root=tmp_path / "yok", database=db, kits=tmp_path / "kit")
    c.refresh()
    c.test_config = config
    return c


def test_external_plugins_are_offered_before_stock_and_roles_can_be_corrected(lib):
    p = lib.prompt("trap", Role.MIX, "a")
    assert p["efektler"]["reverb"] == {"harici": ["ValhallaRoom"], "stock": ["Fruity Reeverb 2"]}
    assert p["efektler"]["unknown"] == {"harici": ["Qwzx"]} and p["enstrümanlar"] == {"synth": {"harici": ["Serum"]}}
    assert "sesler" not in p
    lib.test_config[0] = lib.config().model_copy(deep=True)
    lib.config().library.plugin_roles["qwzx"] = "eq"
    assert lib.effect("Qwzx").role == "eq" and lib.effect("Qwzx").source == "user"


def test_samples_reach_the_model_without_full_paths(lib):
    p = lib.prompt("trap beat", Role.PRODUCER, "a")["sesler"]
    assert list(p["kick"].values())[0] == "Kick/Trap Kick.wav" and set(p) == {"kick", "snare"}
    assert str(lib.root()) not in str(p)


def test_unknown_picks_are_rejected_and_kit_is_copied(lib):
    kick = next(s for s in lib.search("trap kick"))
    good = Proposal.model_validate({"summary": "kit", "samples": [{"id": kick["id"], "use": "Kick/..\\x", "name": "sahte"}]})
    offered = lib.prompt("trap", Role.PRODUCER, "a")
    lib.check(good, offered)
    assert good.samples[0].name == "Trap Kick.wav"
    kit = lib.make_kit("Kit 1", good)
    assert kit["files"] == ["01 Kickx - Trap Kick.wav"] and lib.make_kit("Kit 1", good) == kit
    assert (lib.root() / "Kick/Trap Kick.wav").is_file()
    for bad in ({"samples": [{"id": "yok", "use": "Kick"}]},
                {"operations": [{"type": "load_effect", "track": 1, "plugin": "Olmayan"}]}):
        with pytest.raises(Invalid):
            lib.check(Proposal.model_validate({"summary": "s", **bad}), offered)
    with pytest.raises(Invalid):
        lib.check(good, {})  # bu çağrıda sunulmayan ses


def test_files_are_served_only_from_the_current_root(lib, tmp_path):
    sid = lib.search("trap kick")[0]["id"]
    assert lib.file(sid).name == "Trap Kick.wav"
    lib.test_config[0] = Config.model_validate({"library": {"sample_root": str(tmp_path)}})
    with pytest.raises(NotFound):
        lib.file(sid)


def test_loading_an_effect_always_needs_approval_and_shows_in_diff():
    daw = FakeDaw()
    p = Proposal.model_validate({"summary": "s", "operations": [{"type": "load_effect", "track": 2, "plugin": "X"}]})
    risk, diff, state = ops.review(daw.snapshot(), p, Scope(), daw.capabilities())
    assert risk == Risk.R3 and all(ops.needs_approval(risk, m) for m in (Mode.COPILOT, Mode.COLLABORATIVE, Mode.AUTONOMOUS))
    assert diff[0]["after"] == "X" and state.mixer[2].plugins == ["X"]
    with pytest.raises(Invalid, match="en çok 3"):
        ops.review(daw.snapshot(), p.model_copy(update={"operations": p.operations * 4}), Scope(), daw.capabilities())
    full = daw.snapshot()
    full.mixer[2].plugins = ["X"] * 10
    with pytest.raises(Invalid, match="yuva"):
        ops.review(full, p, Scope(), daw.capabilities())


def test_kit_failure_is_reported(lib, monkeypatch):
    kick = lib.search("trap kick")[0]
    (lib.root() / "Kick/Trap Kick.wav").unlink()
    with pytest.raises((NotFound, Unavailable)):
        lib.make_kit("Kit 2", Proposal.model_validate({"summary": "s", "samples": [{"id": kick["id"], "use": "Kick"}]}))


def test_approved_plugin_record_is_pinned(lib):
    p = Proposal.model_validate({"summary": "s", "operations": [{"type": "load_effect", "track": 1, "plugin": "valhallaroom"}]})
    lib.check(p, lib.prompt("x", Role.MIX, "a"))
    [op] = p.operations
    f = lib.effect_preset(op.plugin, op.preset)
    assert f and f.parent.name == "VST3" and lib.effect_preset(op.plugin, "") is None
    f.write_bytes(b"baska")
    assert lib.effect_preset(op.plugin, op.preset) is None
    assert lib.effect_preset("x", "../../sesler/not.txt|0") is None


def test_same_name_in_another_folder_is_another_sample(tmp_path):
    ids = set()
    for d in ("a", "b"):
        (tmp_path / d).mkdir()
        (tmp_path / d / "Kick.wav").write_bytes(b"x")
        ids |= set(samples.scan(tmp_path / d)[0])
    assert len(ids) == 2


def test_existing_folder_next_to_kit_is_untouched(lib):
    mine = lib.kits / "Kit 1.tmp"
    mine.mkdir(parents=True)
    (mine / "benim.wav").write_bytes(b"x")
    s = lib.search("trap kick")[0]
    lib.make_kit("Kit 1", Proposal.model_validate({"summary": "s", "samples": [{"id": s["id"], "use": "Kick"}]}))
    assert (mine / "benim.wav").is_file()
