import io
import os
import sys
from unittest.mock import patch, MagicMock
import pandas as pd
import numpy as np
from fastapi.testclient import TestClient

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from backend.api.main import app
from core.quality_analyzer import analyze_data_quality
from core.cleaner import apply_cleaning_action, convert_column_dtype, filter_rows, generate_cleaning_pipeline_script
from core.dataset_loader import load_hf_dataset_via_api, load_excel_dataset, load_sql_dataset, load_pdf_dataset

client = TestClient(app)


def test_quality_analyzer_pairwise_spearman_cramers_and_insights():
    rng = np.random.default_rng(42)
    n = 80
    x = np.linspace(1.0, 20.0, n)
    # Strong monotonic nonlinear relationship x vs exp-like x^4
    y_nl = x ** 4
    # Sparse null column that previously wiped listwise correlations across unrelated pairs
    sparse = [float(i) if i % 5 == 0 else np.nan for i in range(n)]
    cat_a = ["North" if i % 2 == 0 else "South" for i in range(n)]
    cat_b = ["Cold" if c == "North" else "Warm" for c in cat_a]

    df = pd.DataFrame({
        "record_id": list(range(1, n + 1)),
        "x": x,
        "y_nl": y_nl,
        "sparse_metric": sparse,
        "region": cat_a,
        "climate": cat_b,
        "const_col": ["same"] * n,
    })

    result = analyze_data_quality(df)
    overview = result["overview"]
    assert "health_score" in overview and 0.0 <= overview["health_score"] <= 100.0
    assert overview["missing_cells"] == overview["total_missing_cells"]
    assert overview["constant_columns"] == 1
    assert "record_id" in result["column_types"]["id_candidate"]

    # Pairwise Pearson/Spearman still populated for x vs y_nl despite nulls in sparse_metric
    assert result["correlation_matrix"]["x"]["y_nl"] is not None
    assert result["spearman_matrix"]["x"]["y_nl"] >= 0.99

    # Categorical Cramér's V association captured
    assocs = result["categorical_associations"]
    assert any(a["feature_1"] == "region" and a["feature_2"] == "climate" and a["cramers_v"] >= 0.95 for a in assocs)

    # Automated insights contain complete required metadata and non-causal wording
    insights = result["automated_insights"]
    assert len(insights) >= 2
    for ins in insights:
        for key in ("id", "category", "finding", "evidence", "columns", "method", "interpretation", "limitation"):
            assert key in ins
        assert "caus" not in ins["finding"].lower()


def test_cleaner_bool_datetime_filter_and_new_transforms():
    df = pd.DataFrame({
        "flag_str": ["True", "False", "0", "yes", None],
        "score": [10.0, 25.0, 5.0, 100.0, None],
        "category": ["A", "A", "A", "A", "RareZ"],
        "notes": ["  Hello   World ", None, "TEST", "  abc ", "xyz"],
        "event_date": ["2025-01-15", "01/20/2025", "2025-03-01", "2025-04-05", "2025-05-10"],
    })

    # Boolean string parsing must map False/0 -> False accurately and preserve NA
    df_b, _ = convert_column_dtype(df, "flag_str", "boolean")
    assert df_b["flag_str"].iloc[0] == True
    assert df_b["flag_str"].iloc[1] == False
    assert df_b["flag_str"].iloc[2] == False
    assert df_b["flag_str"].iloc[3] == True
    assert pd.isna(df_b["flag_str"].iloc[4])

    # Typed filter equality on numeric string and boolean
    df_f, _ = filter_rows(df_b, "flag_str", "==", "false")
    assert len(df_f) == 2

    df_d, _ = convert_column_dtype(df, "event_date", "datetime")
    df_df, _ = filter_rows(df_d, "event_date", ">", "2025-02-01")
    assert len(df_df) == 3

    # Text normalization preserves nulls
    df_t, _ = apply_cleaning_action(df, "normalize_text", {"column": "notes", "case": "lower"})
    assert df_t["notes"].iloc[0] == "hello world"
    assert pd.isna(df_t["notes"].iloc[1])

    # Missing indicator + log transform + datetime extraction
    df_m, _ = apply_cleaning_action(df, "add_missing_indicator", {"column": "score"})
    assert list(df_m["score_is_missing"]) == [0, 0, 0, 0, 1]

    df_l, _ = apply_cleaning_action(df_m, "log_transform", {"column": "score", "base": "log1p"})
    assert np.isclose(df_l["score"].iloc[0], np.log1p(10.0), atol=1e-5)

    df_dt, _ = apply_cleaning_action(df_d, "extract_datetime_parts", {"column": "event_date", "parts": ["year", "month"]})
    assert "event_date_year" in df_dt.columns
    assert int(df_dt["event_date_month"].iloc[0]) == 1

    # Pipeline script generation
    script = generate_cleaning_pipeline_script(
        [{"action_type": "add_missing_indicator", "params": {"column": "score"}, "summary": "Add flag"}],
        dataset_name="test.csv",
    )
    assert "df['score_is_missing'] = df['score'].isna().astype(int)" in script


def test_dataset_loader_hf_pagination_excel_sheet_and_sql_nested():
    # 1. HF Pagination across 2 batches (100 + 25 = 125 rows)
    def fake_get(url, timeout=10):
        resp = MagicMock()
        resp.status_code = 200
        if "/splits" in url:
            resp.json.return_value = {"splits": [{"config": "default", "split": "train"}]}
        elif "offset=0&length=100" in url:
            resp.json.return_value = {"rows": [{"row": {"id": i, "v": i * 2}} for i in range(100)]}
        elif "offset=100&length=25" in url:
            resp.json.return_value = {"rows": [{"row": {"id": i, "v": i * 2}} for i in range(100, 125)]}
        else:
            resp.json.return_value = {"rows": []}
        return resp

    with patch("core.dataset_loader.requests.get", side_effect=fake_get):
        hf_df, hf_meta = load_hf_dataset_via_api("org/sample", split="train", max_rows=125)
    assert len(hf_df) == 125
    assert hf_meta["rows"] == 125

    # 2. Multi-sheet Excel selection
    buf = io.BytesIO()
    with pd.ExcelWriter(buf, engine="openpyxl") as writer:
        pd.DataFrame({"first_a": [1, 2]}).to_excel(writer, sheet_name="Summary", index=False)
        pd.DataFrame({"target_b": [10, 20, 30]}).to_excel(writer, sheet_name="RawData", index=False)
    ex_df, ex_meta = load_excel_dataset(buf.getvalue(), filename="multi.xlsx", sheet_name="RawData")
    assert ex_meta["sheet_name"] == "RawData"
    assert list(ex_df.columns) == ["target_b"]
    assert len(ex_df) == 3

    # 3. SQL nested parentheses, commas in strings, escaped quotes, CREATE TABLE fallback cols
    sql_bytes = (
        b"CREATE TABLE orders (order_id INT, vendor VARCHAR(50), amount FLOAT);\n"
        b"INSERT INTO orders VALUES (1, 'Acme (North), Inc.', 12.5), (2, 'O''Brien Corp', NULL);\n"
    )
    sql_df, _ = load_sql_dataset(sql_bytes, filename="orders.sql")
    assert list(sql_df.columns) == ["order_id", "vendor", "amount"]
    assert sql_df["vendor"].iloc[0] == "Acme (North), Inc."
    assert sql_df["vendor"].iloc[1] == "O'Brien Corp"
    assert pd.isna(sql_df["amount"].iloc[1])


def test_pdf_formatted_numbers_parsing():
    fake_reader = MagicMock()
    page = MagicMock()
    page.extract_text.return_value = "Item | Revenue | Units\nWidget A | 1,250.50 | 10\nItem | Revenue | Units\nWidget B | 3,400.00 | 25\n"
    fake_reader.pages = [page]
    with patch("pypdf.PdfReader", return_value=fake_reader):
        df, _ = load_pdf_dataset(b"%PDF-1.4 fake", filename="sales.pdf")
    assert len(df) == 2
    assert float(df["Revenue"].iloc[0]) == 1250.50


def test_api_quality_insights_and_export_pipeline():
    sid = "phase82_test_session"
    r_load = client.post("/api/datasets/load-curated", json={"dataset_id": "iris", "session_id": sid})
    assert r_load.status_code == 200

    r_q = client.get("/api/quality/analysis", params={"session_id": sid})
    assert r_q.status_code == 200
    q_data = r_q.json()
    assert "health_score" in q_data["overview"]
    assert "automated_insights" in q_data
    assert "spearman_matrix" in q_data

    cat_cols = q_data["column_types"].get("categorical", []) or list(q_data["missing_summary"].keys())
    target_str_col = cat_cols[-1]
    r_clean = client.post("/api/quality/clean", json={
        "session_id": sid,
        "action_type": "normalize_text",
        "params": {"column": target_str_col, "case": "upper"},
    })
    assert r_clean.status_code == 200

    r_pipe = client.get("/api/quality/export-pipeline", params={"session_id": sid})
    assert r_pipe.status_code == 200
    pipe = r_pipe.json()
    assert pipe["step_count"] == 1
    assert target_str_col in pipe["script"]
