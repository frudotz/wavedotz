"""Hata analizi: ne söylenir, ne gönderilir, ne zaman kayıt açılır."""
import json

import pytest

from wavedotz.diagnose import Doctor, scrub
from wavedotz.providers.fake import FakeProvider

TEMPO = {"summary": "Hız", "operations": [{"type": "set_tempo", "bpm": 150}]}
FIXABLE = {"title": "Pencere açık", "cause": "Bir pencere yazmayı engelliyor.", "user_fixable": True, "fix": "Pencereyi kapat."}


@pytest.mark.parametrize("said, hidden", [
    (r"Açılamadı: C:\Users\Ada Yılmaz\Müzik\gizli şarkı.flp", ("Ada", "gizli", "Müzik")),
    (r"'D:\a b\c.wav' yok", ("a b", "c.wav")), ("'Gizli Lead' kanalında hata", ("Gizli",)),
    ("Gizli Bas.wav okunamadı", ("Gizli",)), ("ada@ornek.com 10.0.0.12", ("ada", "10.0")), ("Vokal Ada kanalı", ("Ada",))])
def test_personal_words_are_removed(said, hidden):
    out = scrub(said, ["Vokal Ada"])
    assert not [h for h in hidden if h in out] and "<" in out


@pytest.fixture
def github(monkeypatch):
    calls = []

    def gh(*args, text=""):
        calls.append((args, text))
        return {"auth": "", "issue": "" if args[1] == "list" else "https://github.com/frudotz/wavedotz/issues/7"}[args[0]]
    monkeypatch.setattr(Doctor, "_gh", staticmethod(gh))
    return calls


def broken(st, error=RuntimeError(r"C:\Users\Ada\x.flp bozuk")):
    real = st.s.daw.apply

    def fail(*a):
        raise error
    st.s.daw.apply = fail
    return lambda: setattr(st.s.daw, "apply", real)


def said(st, run):
    return [e.data for e in st.s.store.events(run["id"]) if e.type == "diagnosis.ready"]


def allow(st):
    st.s.config.privacy.error_reports = True


def test_unsolved_problem_is_reported_once_without_private_data(studio, github):
    st = studio(TEMPO, {**FIXABLE, "user_fixable": False}, TEMPO)
    allow(st)
    broken(st)
    run = st.run("gizli isteğim: hızlandır")
    assert run["status"] == "failed" and st.types(run)[-2:] == ["diagnosis.ready", "run.failed"]
    [d] = said(st, run)
    assert d["url"].endswith("/issues/7") and "engelliyor" in d["message"] and "bildirdim" in d["message"]
    [(args, body)] = [c for c in github if c[0][:2] == ("issue", "create")]
    sent = " ".join(args) + body
    assert "Ada" not in sent and "gizli" not in sent and "set_tempo" in body
    assert "gizli" not in st.model.prompts[1]
    again = st.run("hızlandır")
    assert "kayıtlı" in said(st, again)[0]["message"] and len(st.model.prompts) == 3  # yeniden çözümlenmez, yeniden açılmaz
    assert len([c for c in github if c[0][:2] == ("issue", "create")]) == 1


def test_problem_the_user_can_solve_is_reported_with_its_solution(studio, github):
    st = studio(TEMPO, FIXABLE, TEMPO)
    allow(st)
    repair = broken(st)
    first = said(st, st.run("hızlandır"))[0]
    assert "Pencereyi kapat." in first["message"] and "url" not in first and not github
    repair()
    run = st.run("hızlandır")
    assert run["status"] == "done" and said(st, run)[0]["solved"]
    [(args, body)] = [c for c in github if c[0][:2] == ("issue", "create")]
    assert any(a.startswith("--title=Çözüldü") for a in args) and "Pencereyi kapat." in body


def test_nothing_is_sent_without_permission_but_a_link_is_offered(studio, github):
    st = studio(TEMPO, {**FIXABLE, "fix": ""})
    broken(st)
    [d] = said(st, st.run("hızlandır"))
    assert d["url"].startswith("https://github.com/frudotz/wavedotz/issues/new?") and not github and "Ada" not in d["url"]


@pytest.mark.parametrize("message, cause", [
    ("Codex: 401 Unauthorized", "girişi yok"), ("FL Studio bağlantısı yok. Zaman aşımı", "köprü"), ("[Errno 28] No space left", "Diskte"),
    ("Model çağrısı sınırı doldu (12).", None), ("Projede elle değişiklik var.", None), ("agy: 429 quota", None)])
def test_known_and_everyday_problems_need_no_model_or_report(tmp_path, github, message, cause):
    d = Doctor(tmp_path, lambda: True).failed({"project_id": "p", "plan": None}, message, None, [], lambda p: pytest.fail("model çağrıldı"))
    assert (d is None) if cause is None else cause in d["message"]
    assert not github


def test_bad_analysis_does_not_hide_the_error(studio, github):
    st = studio(TEMPO, "anlamadım")
    broken(st)
    run = st.run("hızlandır")
    assert run["status"] == "failed" and "url" in said(st, run)[0]
    assert json.loads((st.s.home / "sorunlar.json").read_text(encoding="utf-8"))
    assert isinstance(st.model, FakeProvider)


def test_setup_records_only_the_permissions_it_was_given(tmp_path):
    from wavedotz.__main__ import allow as give
    from wavedotz.core import config as cfg
    give(tmp_path, None, False, False)
    assert not (tmp_path / "config.yaml").exists()  # sorulmadıysa panel sorar
    give(tmp_path, "agy, claude", True, False)
    p = cfg.load(tmp_path).privacy
    assert p.consents == {"agy": True, "codex": False, "claude": True} and p.cloud_audio and not p.error_reports
    with pytest.raises(ValueError):
        give(tmp_path, "gpt", False, False)


@pytest.mark.skipif(__import__("os").name != "nt", reason="yalnız Windows")
def test_ai_tools_get_the_real_folder_when_windows_redirects_it(tmp_path):
    import _winapi
    from wavedotz.providers.cli import Claude
    (tmp_path / "gercek").mkdir()
    _winapi.CreateJunction(str(tmp_path / "gercek"), str(tmp_path / "yonlenen"))
    assert Claude(tmp_path / "yonlenen").workdir() == (tmp_path / "gercek/work/claude").resolve()


def test_broken_model_is_noticed_even_when_another_one_finishes_the_job(studio, github):
    from wavedotz.providers.base import ProviderError
    st = studio(TEMPO, {**FIXABLE, "cause": "Araç klasörünü göremiyor.", "user_fixable": False},
                claude=FakeProvider(ProviderError(r"Claude Code: can't access C:\Users\Ada\work"), id="claude"))
    st.s.engine.connected = lambda: ["agy", "claude"]
    run = st.run("ritmi hızlandır")
    assert run["status"] == "done" and "göremiyor" in said(st, run)[0]["message"] and "Ada" not in said(st, run)[0]["url"]
