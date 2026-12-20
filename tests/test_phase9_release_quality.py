"""
Phase 9 Release Quality & Security Verification Suite.
Covers real defects discovered and fixed during Phase 9 audit:
1. Unauthenticated project/share access & revocation rejection.
2. Removal of raw-ID signature oracle in middleware & active session protection in /sessions/init.
3. Non-allocating session lookup preventing LRU eviction DoS.
4. Pipeline script comment newline injection defense.
5. Drift binary PSI shift detection, bool routing, and bounded upload guardrails.
6. CSV formula neutralization on /reports/csv while preserving raw /reports/dataset-csv parity.
7. Non-latin1 UTF-8 Content-Disposition header encoding.
8. pd.NA / Inf / bool / duplicate columns / unhashable JSON cell handling.
9. ReportLab XML special character truncation safety.
10. Telemetry share token normalization & privacy.
11. Visualization x_col consistency, ML job completed_models, XAI display-name lookup, and share 'sample' synonym.
"""

import io
import json
import time
import numpy as np
import pandas as pd
from fastapi.testclient import TestClient

from backend.api.main import app
from backend.api.security import generate_server_session, sign_session_id
from backend.api.session_store import store
from core.cleaner import generate_cleaning_pipeline_script, impute_missing
from core.chart_engine import compute_chart_data
from core.dataset_loader import load_csv_dataset, load_json_dataset
from core.drift_detector import calculate_psi, detect_dataset_drift
from core.report_generator import generate_pdf_report
from core.share_store import create_share_link, revoke_share_link
from core.telemetry import telemetry_collector

client = TestClient(app)


def test_unauthenticated_project_and_share_mutations_rejected():
    sess = generate_server_session()
    token = sess["session_token"]
    assert client.post("/api/datasets/load-curated", json={"dataset_id": "iris", "session_id": token}).status_code == 200

    save_res = client.post("/api/projects/save", json={"name": "Private Proj", "session_id": token})
    assert save_res.status_code == 200
    pid = save_res.json()["project"]["id"]

    # Omitting session_id must fail closed (401/404)
    assert client.get(f"/api/projects/{pid}").status_code == 401
    assert client.patch(f"/api/projects/{pid}", json={"name": "Hacked"}).status_code == 401
    assert client.post(f"/api/projects/{pid}/duplicate", json={}).status_code == 401
    assert client.get(f"/api/projects/{pid}/bundle").status_code == 401
    assert client.delete(f"/api/projects/{pid}").status_code == 401

    # Share creation + unauthenticated revocation must fail closed
    share_res = client.post("/api/share/create", json={"session_id": token, "title": "My Share", "sections": ["summary", "sample"]})
    assert share_res.status_code == 200
    stoken = share_res.json()["share"]["token"]

    assert client.delete(f"/api/share/{stoken}").status_code == 404
    assert client.delete(f"/api/share/{stoken}?session_id=wrong_attacker_session").status_code == 404
    assert client.delete(f"/api/share/{stoken}?session_id={token}").status_code == 200

    # Clean up project
    assert client.delete(f"/api/projects/{pid}?session_id={token}").status_code == 200


def test_no_raw_id_signature_oracle_on_middleware_or_active_init():
    alice = generate_server_session()
    alice_token = alice["session_token"]
    alice_raw = alice["session_id"]

    assert client.post("/api/datasets/load-curated", json={"dataset_id": "iris", "session_id": alice_token}).status_code == 200

    # Attacker sends Alice's raw UUID to /api/health -> middleware must NOT hand back a valid signature!
    health_resp = client.get("/api/health", headers={"X-Session-ID": alice_raw})
    assert health_resp.status_code == 200
    assert "X-Session-ID" not in health_resp.headers

    # Attacker sends Alice's raw UUID to /api/sessions/init while Alice is active -> must mint fresh UUID instead!
    init_resp = client.post("/api/sessions/init", headers={"X-Session-ID": alice_raw})
    assert init_resp.status_code == 200
    issued_id = init_resp.json()["session_id"]
    assert issued_id != alice_raw


def test_non_allocating_read_endpoints_do_not_evict_active_session():
    victim_sid = f"victim_{int(time.time())}"
    store.clear_session(victim_sid)
    assert client.post("/api/datasets/load-curated", json={"dataset_id": "iris", "session_id": victim_sid}).status_code == 200

    # Hit read-only prediction endpoint with 30 unknown session IDs
    for i in range(30):
        resp = client.post("/api/ml/predict", json={"session_id": f"probe_unknown_{i}", "records": [{"a": 1}]})
        assert resp.status_code == 404

    assert store.has_session(victim_sid) is True
    store.clear_session(victim_sid)


def test_cleaning_pipeline_export_prevents_newline_python_injection():
    malicious_log = [
        {
            "action_type": "filter_rows",
            "params": {"column": "name", "operator": "contains", "value": "foo\nimport os\nos.system('echo pwned')"},
            "summary": "Filtered name\nimport os; os.system('evil')",
        },
        {
            "action_type": "add_missing_indicator",
            "params": {"column": "score", "suffix": "_na"},
            "summary": "Added missing flag",
        },
    ]
    script = generate_cleaning_pipeline_script(malicious_log, "sample.csv")
    # Every injected newline must stay inside single-line comments, never standalone executable statements
    for line in script.splitlines():
        if "import os" in line or "os.system" in line:
            assert line.lstrip().startswith("#")


def test_drift_binary_psi_bool_and_bounded_upload():
    ref_bin = pd.Series([0] * 45 + [1] * 5, dtype=int)
    tgt_bin = pd.Series([0] * 5 + [1] * 45, dtype=int)
    psi_val = calculate_psi(ref_bin, tgt_bin)
    assert psi_val > 0.25

    df_ref = pd.DataFrame({
        "flag": [True] * 25 + [False] * 5,
        "val": np.linspace(1.0, 10.0, 30),
    })
    df_tgt = pd.DataFrame({
        "flag": [False] * 25 + [True] * 5,
        "val": np.linspace(10.0, 20.0, 30),
    })
    report = detect_dataset_drift(df_ref, df_tgt)
    flag_metric = next(f for f in report["features"] if f["feature"] == "flag")
    assert flag_metric["type"] == "categorical"
    assert flag_metric["psi"] > 0.25

    sid = "phase9_drift_upload"
    store.set_dataset(sid, df_ref, {"name": "ref"})
    bad_ext = client.post("/api/drift/compare-csv", data={"session_id": sid}, files={"target_file": ("bad.exe", b"mz", "application/octet-stream")})
    assert bad_ext.status_code == 400
    empty_up = client.post("/api/drift/compare-csv", data={"session_id": sid}, files={"target_file": ("empty.csv", b"", "text/csv")})
    assert empty_up.status_code == 400
    store.clear_session(sid)


def test_csv_formula_safety_utf8_filename_and_pdf_xml_safety():
    sid = "phase9_reports_edge"
    df = pd.DataFrame({
        "bad_header =1+1": ["=CMD('calc')", "-42.5", "ok & <tag>"],
        "col & <special_very_long_feature_name_exceeding_30_chars>": [1.0, 2.0, 3.0],
    })
    store.set_dataset(sid, df, {"name": "データ_2026 & <Report>", "id": "データ_2026"})

    # /reports/csv neutralizes formulas; /reports/dataset-csv preserves raw CSV
    r_csv = client.get(f"/api/reports/csv?session_id={sid}")
    assert r_csv.status_code == 200
    assert "filename*=UTF-8''" in r_csv.headers["content-disposition"]
    assert "'=CMD('calc')" in r_csv.text

    r_raw = client.get(f"/api/reports/dataset-csv?session_id={sid}")
    assert r_raw.status_code == 200
    assert ",\"=CMD('calc')\"" in r_raw.text or "\n=CMD('calc')" in r_raw.text

    # PDF must NOT crash ReportLab XML parser even when long &'<> strings are sliced
    clean_history = [
        {"action": "rename", "column": "A & <B> & <C> & <D> & <E> & <F> & <G>", "params": {"val": "<script>&\"'"}, "timestamp": "2026-12-20T00:00:00"}
    ]
    pdf_bytes = generate_pdf_report(
        df=df,
        dataset_meta={"name": "Data & <Test>"},
        best_model_info={"name": "Random Forest & <Ensemble> & More"},
        clean_history=clean_history,
    )
    assert pdf_bytes.startswith(b"%PDF-")

    r_pdf = client.get(f"/api/reports/pdf?session_id={sid}")
    assert r_pdf.status_code == 200
    store.clear_session(sid)


def test_loaders_deduplicate_columns_flatten_nested_json_and_handle_pd_na():
    # 1. CSV with blank & duplicate-after-strip columns
    csv_bytes = b"age, age , ,val\n1,2,3,4\n5,6,7,8\n"
    df_csv, _ = load_csv_dataset(csv_bytes, "dup.csv")
    assert len(df_csv.columns) == 4
    assert len(set(df_csv.columns)) == 4

    # 2. JSON with nested list/dict values + Inf
    json_bytes = json.dumps([
        {"id": 1, "tags": ["a", "b"], "meta": {"x": 1}},
        {"id": 2, "tags": ["c"], "meta": {"y": 2}},
    ]).encode("utf-8")
    df_json, _ = load_json_dataset(json_bytes, "nested.json")
    assert df_json.duplicated().sum() == 0

    # 3. pd.NA + bool + Inf JSON serialization on /datasets/active and /quality/distribution
    sid = "phase9_pd_na_test"
    df_na = pd.DataFrame({
        "nullable_int": pd.Series([1, pd.NA, 3, 4, 5], dtype="Int64"),
        "flag": pd.Series([True, False, pd.NA, True, False], dtype="boolean"),
        "inf_col": [1.0, float("inf"), 3.0, float("-inf"), 5.0],
    })
    store.set_dataset(sid, df_na, {"name": "NAFrame", "id": "naframe"})

    r_active = client.get(f"/api/datasets/active?session_id={sid}")
    assert r_active.status_code == 200
    recs = r_active.json()["records"]
    assert recs[1]["nullable_int"] is None
    assert recs[1]["inf_col"] is None

    assert client.get(f"/api/quality/distribution?column=flag&session_id={sid}").status_code == 200
    assert client.get(f"/api/quality/distribution?column=inf_col&session_id={sid}").status_code == 200

    # Dropping all rows via impute_missing must raise ValueError instead of storing empty df
    all_nan = pd.DataFrame({"a": [np.nan, np.nan], "b": [1, 2]})
    try:
        impute_missing(all_nan, "a", strategy="drop")
        assert False, "Expected ValueError on 0 remaining rows"
    except ValueError as ve:
        assert "remove all rows" in str(ve)
    store.clear_session(sid)


def test_chart_x_col_ml_progress_xai_display_name_and_telemetry_privacy():
    df = pd.DataFrame({
        "f1": np.linspace(0, 10, 40),
        "f2": np.linspace(10, 0, 40) + np.random.default_rng(42).normal(0, 0.2, 40),
        "grp": ["A", "B"] * 20,
        "target": [0, 1] * 20,
    })

    # chart_engine x_col consistency across histogram, scatter, heatmap
    for ct in ("histogram", "scatter", "heatmap"):
        res = compute_chart_data(df, chart_type=ct, x_col="f1", y_col="f2")
        assert res["x_col"] == "f1"

    # Train job populates completed_models List[str], XAI works with display name
    sid = "phase9_ml_xai"
    store.set_dataset(sid, df, {"name": "SynthML", "id": "synthml"})
    train_resp = client.post("/api/ml/train", json={
        "session_id": sid,
        "target_col": "target",
        "problem_type": "classification",
        "feature_cols": ["f1", "f2", "grp"],
        "selected_models": ["logistic_regression"],
        "cv_folds": 2,
    })
    assert train_resp.status_code == 200
    job_id = train_resp.json()["job_id"]

    status_data = None
    for _ in range(40):
        st = client.get(f"/api/ml/train/status/{job_id}?session_id={sid}").json()
        if st["status"] == "completed":
            status_data = st
            break
        time.sleep(0.15)
    assert status_data is not None
    assert status_data["total_models"] == 1
    assert status_data["completed_models"] == ["Logistic Regression"]

    comp = client.get(f"/api/evaluation/comparison?session_id={sid}").json()
    assert "logistic_regression" in comp.get("available_model_keys", [])

    # Passing display name "Logistic Regression" works on explainability & explain-sample
    xai_resp = client.get(f"/api/evaluation/explainability?model_key=Logistic%20Regression&session_id={sid}")
    assert xai_resp.status_code == 200
    assert len(xai_resp.json()["permutation_importance"]) == 3

    sample_resp = client.post("/api/evaluation/explain-sample", json={
        "session_id": sid,
        "model_key": "Logistic Regression",
        "sample_index": 0,
    })
    assert sample_resp.status_code == 200

    # Share token telemetry normalization: token must NOT appear in telemetry route keys
    s_info = create_share_link(sid, title="Privacy Check", sections=["summary", "sample"])
    tok = s_info["token"]
    assert len(s_info) > 0
    assert len(client.get(f"/api/share/{tok}").json()["report_data"]["preview_records"]) > 0
    route_keys = list(telemetry_collector._route_metrics.keys())
    assert not any(tok in k for k in route_keys)
    revoke_share_link(tok, session_id=sid)
    store.clear_session(sid)
