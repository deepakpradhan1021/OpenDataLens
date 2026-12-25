import io
import os
import sys
import json
import numpy as np
import pandas as pd
import openpyxl
from fastapi.testclient import TestClient

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from backend.api.main import app
from backend.api.session_store import store
from core.chart_engine import compute_chart_data
from core.drift_detector import detect_dataset_drift
from core.report_generator import generate_pdf_report, generate_html_report, generate_excel_workbook

client = TestClient(app)


def test_chart_engine_early_returns_filters_boxplot_and_grouped_bar():
    df = pd.DataFrame({
        "category": ["North", "North", "South", "South", "East", "East"],
        "segment": ["A", "B", "A", "B", "A", "B"],
        "val": [10.0, 20.0, 30.0, 40.0, 50.0, 60.0],
        "text_only": ["x", "y", "z", "x", "y", "z"],
    })

    # Early returns MUST include total_rows so Pydantic ChartDataResponse never throws 500
    r_hist_empty = compute_chart_data(df, "histogram", x_col="text_only")
    assert r_hist_empty["total_rows"] == 6

    r_scat_err = compute_chart_data(df, "scatter", x_col="val", y_col=None)
    assert r_scat_err["total_rows"] == 6

    r_heat_err = compute_chart_data(df[["category", "text_only"]], "heatmap", x_col="category")
    assert r_heat_err["total_rows"] == 6

    # Filter keyword + filter min on histogram
    r_kw = compute_chart_data(df, "bar", x_col="category", y_col="val", filter_keyword="nor")
    assert len(r_kw["data"]) == 1
    assert r_kw["data"][0]["name"] == "North"

    r_hist_min = compute_chart_data(df, "histogram", x_col="val", filter_min=35.0)
    assert sum(b["count"] for b in r_hist_min["data"]) == 3

    # Box plot quartiles
    r_box = compute_chart_data(df, "boxplot", x_col="category", y_col="val")
    assert len(r_box["data"]) == 3
    assert {"min", "q25", "median", "q75", "max"}.issubset(r_box["data"][0].keys())

    # Grouped Bar via color_by
    r_grp = compute_chart_data(df, "bar", x_col="category", y_col="val", color_by="segment")
    assert set(r_grp["series_keys"]) == {"A", "B"}


def test_drift_detector_stable_excludes_insufficient_and_supports_json_upload():
    ref_df = pd.DataFrame({
        "a": np.linspace(0, 10, 40),
        "small": [1.0, 2.0, 3.0] + [np.nan] * 37,  # <10 non-null => insufficient_data
    })
    tgt_df = ref_df.copy()
    rep = detect_dataset_drift(ref_df, tgt_df)
    assert rep["insufficient_features_count"] == 1
    assert rep["stable_features_count"] == 1  # NOT 2!

    # API /drift/compare-csv accepts JSON files via unified loader
    sid = "phase84_drift_test"
    store.set_dataset(sid, ref_df, {"name": "Ref", "id": "ref"})
    json_bytes = tgt_df.fillna(0).to_json(orient="records").encode("utf-8")
    r_cmp = client.post(
        "/api/drift/compare-csv",
        data={"session_id": sid},
        files={"target_file": ("target.json", json_bytes, "application/json")},
    )
    assert r_cmp.status_code == 200
    assert "features" in r_cmp.json()


def test_reports_nan_json_safety_excel_formula_neutralization_and_visual_charts():
    sid = "phase84_report_test"
    df = pd.DataFrame({
        "name": ["=CMD('calc')", "+SUM(A1)", "Normal", "-42.5"],
        "score": [10.0, np.nan, 30.0, float("inf")],
    })
    store.set_dataset(sid, df, {"name": "SafetyReport", "id": "safetyreport"})

    # 1. /reports/preview handles NaN/Inf without ValueError JSON crash
    r_prev = client.get("/api/reports/preview", params={"session_id": sid})
    assert r_prev.status_code == 200
    recs = r_prev.json()["preview_records"]
    assert recs[1]["score"] is None
    assert recs[3]["score"] is None

    # 2. Share link also sanitizes NaN/Inf preview records cleanly
    r_share = client.post("/api/share/create", json={"session_id": sid, "include_preview": True})
    assert r_share.status_code == 200

    # 3. Excel workbook neutralizes formula prefixes while keeping normal negative numbers clean
    xlsx_bytes = generate_excel_workbook(df, {"name": "SafetyReport"}, quality_summary={"overview": {"completeness_score": 87.5}})
    wb = openpyxl.load_workbook(io.BytesIO(xlsx_bytes))
    ws = wb["Data Sample (Top 100)"]
    cell_cmd = ws["A2"].value
    cell_plus = ws["A3"].value
    cell_neg = ws["A5"].value
    assert str(cell_cmd).startswith("'=CMD")
    assert str(cell_plus).startswith("'+SUM")
    assert str(cell_neg).startswith("'-42.5")

    # 4. PDF & HTML reports embed visual chart summary & methodology notes
    pdf_bytes = generate_pdf_report(df, {"name": "SafetyReport"}, quality_summary={
        "overview": {"completeness_score": 87.5, "health_score": 85.0},
        "missing_values": {"column_summary": {"score": {"present_count": 3, "missing_count": 1}}},
    })
    assert pdf_bytes.startswith(b"%PDF")

    html_str = generate_html_report({"name": "SafetyReport"}, quality_summary={
        "overview": {"completeness_score": 87.5},
        "missing_values": {"column_summary": {"score": {"present_count": 3, "missing_count": 1}}},
    })
    assert "data:image/png;base64," in html_str
    assert "Methodology, Interpretation" in html_str
