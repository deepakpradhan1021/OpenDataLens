import os
import sys
import pandas as pd
from fastapi.testclient import TestClient

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from backend.api.main import app
from backend.api.logging_config import sanitize_message_text
from backend.api.session_store import SessionStore, MAX_HISTORY_SNAPSHOTS, MAX_ACTIVE_SESSIONS

client = TestClient(app)


def test_hex_secret_redaction_preserves_job_ids_and_scrubs_keys():
    raw_secret = "a" * 64
    msg = f"Failed auth with token {raw_secret} for job_3c10cab711294381a2c5a644a0e4edaf_a71c7d252b4a"
    clean = sanitize_message_text(msg)
    assert raw_secret not in clean
    assert "[REDACTED_HEX]" in clean
    assert "job_3c10cab711294381a2c5a644a0e4edaf" in clean


def test_session_store_bounds_redo_stack_and_lru_sessions():
    s = SessionStore(ttl_seconds=3600)
    sid = "sess_bound_test_01"
    s.set_dataset(sid, pd.DataFrame({"x": [1]}), {"name": "D0"})
    for i in range(12):
        s.push_checkpoint(sid, pd.DataFrame({"x": [i + 2]}), f"Step {i}")
    # Undo repeatedly: future redo stack must remain bounded by MAX_HISTORY_SNAPSHOTS
    for _ in range(10):
        s.undo_checkpoint(sid)
    assert len(s.get_or_create_session(sid)["future"]) <= MAX_HISTORY_SNAPSHOTS

    # Creating > MAX_ACTIVE_SESSIONS sessions triggers LRU eviction
    for idx in range(MAX_ACTIVE_SESSIONS + 5):
        s.get_or_create_session(f"lru_session_{idx:03d}")
    assert s.get_active_session_count() <= MAX_ACTIVE_SESSIONS


def test_import_project_bundle_rejects_oversized_payload_413():
    oversized = b"x" * (25 * 1024 * 1024 + 1024)
    r = client.post(
        "/api/projects/import?session_id=phase87_limit_sess",
        files={"file": ("huge.odl", oversized, "application/zip")},
    )
    assert r.status_code == 413
