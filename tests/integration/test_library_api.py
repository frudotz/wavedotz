import time


def wait_scan(st):
    end = time.time() + 5
    while (r := st.http.get("/v1/library").json())["scanning"] and time.time() < end:
        time.sleep(0.02)
    return r


def test_choose_folder_get_a_kit_and_never_touch_sources(studio, tmp_path):
    st = studio()
    root = tmp_path / "paketlerim"
    root.mkdir()
    (root / "Dark Kick.wav").write_bytes(b"RIFF-kick")
    cfg = st.http.get("/v1/config").json()
    cfg["library"]["sample_root"] = str(tmp_path / "yok")
    assert st.http.put("/v1/config", json=cfg).status_code == 422
    cfg["library"]["sample_root"] = str(root)
    assert st.http.put("/v1/config", json=cfg).status_code == 200
    info = wait_scan(st)
    assert info["count"] == 1 and info["types"] == {"kick": 1} and info["sample_root"] == str(root)
    [s] = st.http.get("/v1/library/samples", params={"q": "dark", "type": "kick"}).json()
    assert st.http.get(f"/v1/library/samples/{s['id']}/audio").content == b"RIFF-kick"
    assert st.http.get("/v1/library/samples/yok/audio").status_code == 404

    st.model.answers.append({"summary": "Kit hazır", "samples": [{"id": s["id"], "use": "Kick"}], "operations": []})
    run = st.run("trap beat yap")
    assert run["status"] == "done" and run["plan"]["proposal"]["samples"][0]["name"] == "Dark Kick.wav"
    assert s["id"] in st.model.prompts[0] and str(root) not in st.model.prompts[0]
    kit = st.http.post(f"/v1/runs/{run['id']}/kit", json={}).json()
    assert kit["files"] == ["01 Kick - Dark Kick.wav"] and (root / "Dark Kick.wav").read_bytes() == b"RIFF-kick"


def test_unknown_role_is_rejected_and_plugin_list_is_served(studio):
    st = studio()
    cfg = st.http.get("/v1/config").json()
    cfg["library"]["plugin_roles"] = {"Serum": "sihir"}
    assert st.http.put("/v1/config", json=cfg).status_code == 422
    assert st.http.get("/v1/library/plugins").json() == []


def test_run_without_samples_has_no_kit(studio):
    st = studio({"summary": "tamam", "operations": []})
    assert st.http.post(f"/v1/runs/{st.run()['id']}/kit", json={}).status_code == 409


def test_stale_config_cannot_bring_back_a_removed_permission(studio):
    st = studio()
    first = st.http.get("/v1/config")
    cfg, tag = first.json(), first.headers["etag"]
    ok = st.http.put("/v1/config", json={**cfg, "library": {"sample_root": None, "plugin_roles": {"A": "eq"}}},
                     headers={"If-Match": tag})
    assert ok.status_code == 200 and ok.headers["etag"] != tag
    late = st.http.put("/v1/config", json=cfg, headers={"If-Match": tag})
    assert late.status_code == 409 and late.json()["error"]["code"] == "config_changed"
    assert st.http.get("/v1/config").json()["library"]["plugin_roles"] == {"A": "eq"}
