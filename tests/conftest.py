import time

import pytest
from fastapi.testclient import TestClient

from auralith.api.app import create_app
from auralith.library.catalog import Catalog
from auralith.providers.fake import FakeProvider
from auralith.services import Services

TOKEN = "test-token"


class Studio:
    def __init__(self, home, *answers, **providers):
        self.model = FakeProvider(*answers, id="agy")
        self.s = Services(home, providers={"agy": self.model, **providers}, catalog=Catalog(
            lambda: self.s.config, default_root=home / "sesler", database=home / "pluginler", kits=home / "kitler"))
        self.s.open_folder = lambda p: None
        self.s.engine.retry_wait = 0.01
        self.s.engine.connected = lambda: []  # arka plandaki durum denetimi sonucu değiştirmesin
        self.http = TestClient(create_app(self.s, TOKEN), base_url="http://127.0.0.1",
                               headers={"X-Auralith-Token": TOKEN})

    def run(self, prompt="Tempoyu değiştir", **body):
        r = self.http.post("/v1/runs", json={"prompt": prompt, **body})
        assert r.status_code == 202, r.text
        return self.settle(r.json()["id"])

    def ask(self, prompt="Tempoyu değiştir", **body):
        """Copilot modunda: orta riskli plan onay bekler."""
        return self.run(prompt, mode="copilot", **body)

    def settle(self, rid):
        end = time.time() + 20
        while time.time() < end:
            run = self.http.get(f"/v1/runs/{rid}").json()
            if run["status"] not in ("queued", "running"):
                return run
            time.sleep(0.02)
        raise AssertionError("run bitmedi")

    def decide(self, run, decision="approve"):
        r = self.http.post(f"/v1/runs/{run['id']}/approve", json={
            "plan_id": run["plan"]["id"], "revision": run["plan"]["base_revision"], "decision": decision})
        assert r.status_code == 200, r.text
        return self.settle(run["id"])

    def types(self, run):
        return [e.type for e in self.s.store.events(run["id"])]


@pytest.fixture
def studio(tmp_path):
    made = []

    def make(*answers, **providers):
        st = Studio(tmp_path / f"home{len(made)}", *answers, **providers)
        st.http.__enter__()
        made.append(st)
        return st
    (tmp_path / "home0").mkdir()
    (tmp_path / "home1").mkdir()
    yield make
    for st in made:
        st.http.__exit__(None, None, None)
        st.s.db.close()
