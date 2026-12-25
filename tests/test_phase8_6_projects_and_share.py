import os
import sys
from fastapi.testclient import TestClient

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from backend.api.main import app

client = TestClient(app)


def test_project_search_rename_duplicate_and_owner_scrubbing():
    sid = "phase86_owner_session"
    other_sid = "phase86_intruder_session"

    assert client.post("/api/datasets/load-curated", json={"dataset_id": "iris", "session_id": sid}).status_code == 200
    r_save = client.post("/api/projects/save", json={"name": "Alpha Iris", "description": "Baseline notes", "session_id": sid})
    assert r_save.status_code == 200
    pid = r_save.json()["project"]["id"]

    try:
        # List & search filter + scrubbed owner_session_id
        r_list = client.get("/api/projects", params={"session_id": sid, "q": "alpha"})
        assert r_list.status_code == 200
        items = r_list.json()["projects"]
        assert any(p["id"] == pid for p in items)
        assert all("owner_session_id" not in p for p in items)

        assert len(client.get("/api/projects", params={"session_id": sid, "q": "nomatch_xyz"}).json()["projects"]) == 0

        # Rename
        r_ren = client.patch(f"/api/projects/{pid}", json={"name": "Alpha Iris v2"}, headers={"X-Session-ID": sid})
        assert r_ren.status_code == 200
        assert r_ren.json()["project"]["name"] == "Alpha Iris v2"

        # Cross-session rename denied
        r_int = client.patch(f"/api/projects/{pid}", json={"name": "Hacked"}, headers={"X-Session-ID": other_sid})
        assert r_int.status_code == 404

        # Duplicate
        r_dup = client.post(f"/api/projects/{pid}/duplicate", json={"name": "Alpha Clone"}, headers={"X-Session-ID": sid})
        assert r_dup.status_code == 200
        clone_id = r_dup.json()["project"]["id"]
        assert clone_id != pid
        assert r_dup.json()["project"]["name"] == "Alpha Clone"

        # Detail view omits owner_session_id
        r_det = client.get(f"/api/projects/{clone_id}", headers={"X-Session-ID": sid})
        assert r_det.status_code == 200
        assert "owner_session_id" not in r_det.json()
    finally:
        for p in client.get("/api/projects", params={"session_id": sid}).json()["projects"]:
            client.delete(f"/api/projects/{p['id']}", headers={"X-Session-ID": sid})
