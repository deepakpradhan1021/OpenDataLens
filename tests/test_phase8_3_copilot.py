import os
import sys
from unittest.mock import patch, MagicMock
import pandas as pd
import numpy as np
from fastapi.testclient import TestClient

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from backend.api.main import app
from backend.api.session_store import store
from core.ai_context import build_dataset_context
from core.ai_agent import execute_approved_action, run_agent_query
from core.ai_provider import AIProviderManager
from core.copilot import analyze_with_local_engine
from core.quality_analyzer import analyze_data_quality

client = TestClient(app)


def test_ai_context_reads_real_missing_target_and_recommendations():
    df = pd.DataFrame({
        "age": [20.0, np.nan, 30.0, np.nan, 50.0, 25.0, 35.0, 45.0],
        "target_y": [0, 1, 0, 1, 0, 1, 0, 1],
    })
    qa = analyze_data_quality(df, target_col="target_y")
    ml_res = {
        "comparison_table": [{"Model": "Random Forest", "Accuracy": 0.88}],
        "ml_meta": {"problem_type": "classification", "target_col": "target_y"},
    }
    ctx = build_dataset_context(df, metadata={"name": "Sample"}, quality_analysis=qa, ml_results=ml_res)
    assert ctx["quality_overview"]["total_missing_cells"] == 2
    assert ctx["ml_summary"]["target_column"] == "target_y"
    assert len(ctx.get("quality_recommendations", [])) >= 1


def test_copilot_keyword_routing_column_qa_and_leakage_truthfulness():
    x = np.linspace(1, 50, 30)
    df = pd.DataFrame({
        "age": [25.0, np.nan, 35.0, 40.0] * 7 + [45.0, 50.0],
        "leak_proxy": x * 2.0,
        "salary": x * 2.0 + 0.0001,
        "dept": ["Eng", "Sales"] * 15,
    })
    meta = {"name": "Staff", "suggested_target": "salary", "task": "regression"}

    # "about" must NOT hijack "missing values"
    res_miss = analyze_with_local_engine("Tell me about missing values in this data", df=df, metadata=meta)
    assert res_miss["intent"] == "missing_values"

    # "model" must NOT hijack "export"
    res_exp = analyze_with_local_engine("How do I export my model?", df=df, metadata=meta)
    assert res_exp["intent"] == "export_guide"

    # Column-specific Q&A
    res_col = analyze_with_local_engine("Tell me about age", df=df, metadata=meta)
    assert res_col["intent"] == "column_profile"
    assert "age" in res_col["answer"]
    assert res_col["proposed_action"]["action_type"] == "impute_missing"

    # Executive summary must report real leakage rather than hardcoded zero-leakage text
    res_sum = analyze_with_local_engine("Prepare a professional analysis report", df=df, metadata=meta)
    assert res_sum["intent"] == "report_summary"
    assert "leakage risk" in res_sum["answer"].lower()


def test_execute_approved_action_canonical_and_legacy_aliases():
    sid = "phase83_exec_test"
    df = pd.DataFrame({"a": ["True", "False", "0"], "b": [1, 2, 3], "c": [" x ", " y ", " z "]})
    store.set_dataset(sid, df, {"name": "Test83", "id": "test83"})

    # Legacy alias cast_column_type -> canonical convert_dtype (and boolean fix works)
    r1 = execute_approved_action(sid, "cast_column_type", {"column": "a", "target_dtype": "boolean"})
    assert r1["success"] is True
    assert store.get_dataset(sid)["a"].iloc[1] == False

    # Legacy alias drop_column -> canonical drop_columns
    r2 = execute_approved_action(sid, "drop_column", {"column": "b"})
    assert r2["success"] is True
    assert "b" not in store.get_dataset(sid).columns

    # New Phase 8.2 action normalize_text
    r3 = execute_approved_action(sid, "normalize_text", {"column": "c", "case": "upper"})
    assert r3["success"] is True
    assert store.get_dataset(sid)["c"].iloc[0] == "X"


def test_byok_failure_surfaces_warning_and_openrouter_supported():
    sid = "phase83_byok_test"
    df = pd.DataFrame({"x": [1, 2, 3, 4], "y": ["a", "b", "a", "b"]})
    store.set_dataset(sid, df, {"name": "BYOKTest"})

    mock_resp = MagicMock()
    mock_resp.status_code = 401
    with patch("httpx.Client.post", return_value=mock_resp):
        res = run_agent_query("Explain this dataset", sid, custom_api_key="bad-openrouter-key", custom_provider="openrouter")
    assert res["provider_used"] == "local_heuristic"
    assert res.get("byok_warning") is not None
    assert "openrouter" in res["byok_warning"].lower()

    status_resp = AIProviderManager().get_provider_status()
    assert "has_openrouter" in status_resp
