import os
import sys
import time
import numpy as np
import pandas as pd
from fastapi.testclient import TestClient

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from backend.api.main import app
from backend.api.session_store import store
from core.ml_studio import validate_training_features, train_model_pipeline, run_kmeans_pca
from core.evaluator import evaluate_classification_model, compute_model_explainability, explain_single_prediction

client = TestClient(app)


def test_dummy_baseline_balanced_weights_and_onehot_native_importances():
    rng = np.random.default_rng(7)
    n = 90
    cat_feat = ["High" if i % 3 == 0 else "Low" for i in range(n)]
    num_feat = rng.normal(loc=10.0, scale=2.0, size=n) + np.where(np.array(cat_feat) == "High", 5.0, 0.0)
    y = pd.Series([1 if num_feat[i] > 12.0 else 0 for i in range(n)])
    X = pd.DataFrame({"num_feat": num_feat, "cat_feat": cat_feat})

    # 1. DummyClassifier baseline works
    dummy_pipe, _ = train_model_pipeline("dummy_baseline", "classification", X, y)
    dummy_eval = evaluate_classification_model(dummy_pipe, X, y, model_display_name="Dummy Baseline")
    assert "accuracy" in dummy_eval["metrics"]

    # 2. LogisticRegression with class_weight="balanced" + roc_auc / pr_auc / log_loss + mapped OneHot native importances
    lr_pipe, _ = train_model_pipeline("logistic_regression", "classification", X, y, balanced=True)
    lr_eval = evaluate_classification_model(lr_pipe, X, y, model_display_name="Logistic Regression")
    assert "roc_auc" in lr_eval["metrics"]
    assert "pr_auc" in lr_eval["metrics"]
    assert "log_loss" in lr_eval["metrics"]

    xai = compute_model_explainability(lr_pipe, X, y, ["num_feat", "cat_feat"], problem_type="classification")
    assert xai["has_native_importance"] is True
    assert len(xai["native_importance"]) == 2

    # 3. Real local perturbation impacts vary rather than constant zeros
    local = explain_single_prediction(lr_pipe, X.iloc[0], ["num_feat", "cat_feat"], problem_type="classification", X_ref=X)
    assert any(abs(fv["impact_score"]) > 0.0 for fv in local["feature_values"])


def test_pretraining_guardrails_drop_constant_and_flag_id():
    df = pd.DataFrame({
        "user_id": list(range(1, 31)),
        "const_f": ["same"] * 30,
        "x": np.linspace(1.0, 30.0, 30),
        "target": np.linspace(2.0, 60.0, 30),
    })
    cleaned, warns = validate_training_features(df, ["user_id", "const_f", "x"], "target")
    assert "const_f" not in cleaned
    assert any("constant" in w.lower() for w in warns)
    assert any("identifier" in w.lower() for w in warns)
    assert any("leakage" in w.lower() for w in warns)


def test_kmeans_pca_and_live_predict_api_endpoints():
    sid = "phase85_ml_api_test"
    r_load = client.post("/api/datasets/load-curated", json={"dataset_id": "iris", "session_id": sid})
    assert r_load.status_code == 200
    cols = [c["name"] for c in r_load.json()["columns"]]
    target_col = cols[-1]
    feature_cols = cols[:-1]

    # 1. Clustering + 2D PCA endpoint
    r_cl = client.post("/api/ml/cluster", json={"session_id": sid, "feature_cols": feature_cols, "n_clusters": 3})
    assert r_cl.status_code == 200
    cl_data = r_cl.json()
    assert cl_data["n_clusters"] == 3
    assert len(cl_data["explained_variance_ratio"]) == 2
    assert len(cl_data["points"]) > 0

    # 2. Train dummy + random_forest then run /ml/predict and /evaluation/explain-sample
    r_tr = client.post("/api/ml/train", json={
        "session_id": sid,
        "problem_type": "classification",
        "target_col": target_col,
        "feature_cols": feature_cols,
        "selected_models": ["dummy_baseline", "random_forest"],
        "scaler_type": "standard",
        "test_size": 0.2,
        "cv_folds": 3,
        "balanced": True,
    })
    assert r_tr.status_code == 200
    job_id = r_tr.json()["job_id"]

    deadline = time.time() + 15.0
    while time.time() < deadline:
        st = client.get(f"/api/ml/train/status/{job_id}", params={"session_id": sid}).json()
        if st["status"] == "completed":
            break
        assert st["status"] != "failed"
        time.sleep(0.15)
    assert st["status"] == "completed"

    sample_rec = r_load.json()["records"][0]
    row_payload = {c: sample_rec[c] for c in feature_cols}
    r_pred = client.post("/api/ml/predict", json={"session_id": sid, "model_key": "random_forest", "records": [row_payload]})
    assert r_pred.status_code == 200
    pred_item = r_pred.json()["predictions"][0]
    assert "prediction" in pred_item
    assert "probabilities" in pred_item

    r_exp = client.post("/api/evaluation/explain-sample", json={"session_id": sid, "model_key": "random_forest", "sample_index": 0})
    assert r_exp.status_code == 200
    assert "impact_score" in r_exp.json()["feature_values"][0]
