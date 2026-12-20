"""
Model Evaluation and Multi-Model Comparison Studio for OpenDataLens
Calculates performance metrics, confusion matrices, residual plots data,
automated best-model selection, and model explainability (Global & Permutation Feature Importance).
"""

from typing import Dict, Any, Tuple, List, Optional
import numpy as np
import pandas as pd

from sklearn.metrics import (
    accuracy_score,
    precision_score,
    recall_score,
    f1_score,
    roc_auc_score,
    average_precision_score,
    log_loss,
    confusion_matrix,
    classification_report,
    r2_score,
    mean_absolute_error,
    mean_squared_error,
    explained_variance_score
)
from sklearn.inspection import permutation_importance


def evaluate_classification_model(
    pipeline: Any,
    X_test: pd.DataFrame,
    y_test: pd.Series,
    model_display_name: str = "Classifier",
    fit_time: float = 0.0,
    cv_scores: Optional[Dict[str, Any]] = None
) -> Dict[str, Any]:
    """
    Evaluate a fitted classification pipeline on unseen test data.
    """
    y_pred = pipeline.predict(X_test)
    
    # Calculate probabilities if supported
    y_prob = None
    if hasattr(pipeline, "predict_proba"):
        try:
            y_prob = pipeline.predict_proba(X_test)
        except Exception:
            y_prob = None

    # Compute labels
    unique_labels = sorted(list(set(y_test).union(set(y_pred))))
    str_labels = [str(lbl) for lbl in unique_labels]

    acc = round(float(accuracy_score(y_test, y_pred)), 4)
    prec_macro = round(float(precision_score(y_test, y_pred, average="macro", zero_division=0)), 4)
    rec_macro = round(float(recall_score(y_test, y_pred, average="macro", zero_division=0)), 4)
    f1_mac = round(float(f1_score(y_test, y_pred, average="macro", zero_division=0)), 4)
    f1_wt = round(float(f1_score(y_test, y_pred, average="weighted", zero_division=0)), 4)

    cm = confusion_matrix(y_test, y_pred, labels=unique_labels)
    report = classification_report(y_test, y_pred, labels=unique_labels, output_dict=True, zero_division=0)

    # Probability-based metrics (ROC-AUC, PR-AUC, Log Loss)
    roc_auc = None
    pr_auc = None
    lloss = None
    if y_prob is not None and len(unique_labels) >= 2:
        try:
            classes = list(getattr(pipeline, "classes_", unique_labels))
            if len(classes) == 2 and y_prob.shape[1] == 2:
                pos_lbl = classes[1]
                y_bin = (pd.Series(y_test).values == pos_lbl).astype(int)
                if len(set(y_bin)) == 2:
                    roc_auc = round(float(roc_auc_score(y_bin, y_prob[:, 1])), 4)
                    pr_auc = round(float(average_precision_score(y_bin, y_prob[:, 1])), 4)
            elif len(classes) > 2 and y_prob.shape[1] == len(classes):
                roc_auc = round(float(roc_auc_score(y_test, y_prob, multi_class="ovr", average="weighted", labels=classes)), 4)
            lloss = round(float(log_loss(y_test, y_prob, labels=classes)), 4)
        except Exception:
            pass

    # Class imbalance diagnostics
    class_counts = pd.Series(y_test).value_counts(normalize=True)
    min_class_pct = round(float(class_counts.min() * 100.0), 2)
    is_imbalanced = min_class_pct < 15.0

    metrics_dict: Dict[str, float] = {
        "accuracy": acc,
        "precision_macro": prec_macro,
        "recall_macro": rec_macro,
        "f1_macro": f1_mac,
        "f1_weighted": f1_wt,
    }
    if roc_auc is not None:
        metrics_dict["roc_auc"] = roc_auc
    if pr_auc is not None:
        metrics_dict["pr_auc"] = pr_auc
    if lloss is not None:
        metrics_dict["log_loss"] = lloss

    res = {
        "model_name": model_display_name,
        "problem_type": "classification",
        "fit_time": fit_time,
        "metrics": metrics_dict,
        "confusion_matrix": cm.tolist(),
        "class_labels": str_labels,
        "classification_report": report,
        "predictions": y_pred.tolist(),
        "ground_truth": y_test.tolist(),
        "imbalance_diagnosis": {
            "is_imbalanced": is_imbalanced,
            "minority_class_pct": min_class_pct,
            "warning": "Significant class imbalance (<15% minority class). Macro F1 is the recommended evaluation metric." if is_imbalanced else None
        }
    }
    if cv_scores:
        res["cv_scores"] = cv_scores
    return res


def _safe_metric_float(val: Any, default: float = 0.0) -> float:
    try:
        num = float(val)
        return round(num, 4) if np.isfinite(num) else default
    except Exception:
        return default


def evaluate_regression_model(
    pipeline: Any,
    X_test: pd.DataFrame,
    y_test: pd.Series,
    model_display_name: str = "Regressor",
    fit_time: float = 0.0,
    cv_scores: Optional[Dict[str, Any]] = None
) -> Dict[str, Any]:
    """
    Evaluate a fitted regression pipeline on unseen test data.
    """
    y_pred = pipeline.predict(X_test)

    r2 = _safe_metric_float(r2_score(y_test, y_pred), 0.0) if len(y_test) >= 2 else 0.0
    mae = _safe_metric_float(mean_absolute_error(y_test, y_pred), 0.0)
    mse = _safe_metric_float(mean_squared_error(y_test, y_pred), 0.0)
    rmse = _safe_metric_float(np.sqrt(mse), 0.0)
    evs = _safe_metric_float(explained_variance_score(y_test, y_pred), 0.0) if len(y_test) >= 2 else 0.0

    res = {
        "model_name": model_display_name,
        "problem_type": "regression",
        "fit_time": fit_time,
        "metrics": {
            "r2": r2,
            "mae": mae,
            "mse": mse,
            "rmse": rmse,
            "explained_variance": evs
        },
        "predictions": [round(float(p), 4) for p in y_pred],
        "ground_truth": [round(float(g), 4) for g in y_test]
    }
    if cv_scores:
        res["cv_scores"] = cv_scores
    return res


def compute_model_explainability(
    pipeline: Any,
    X_test: pd.DataFrame,
    y_test: pd.Series,
    feature_names: List[str],
    problem_type: str = "classification"
) -> Dict[str, Any]:
    """
    Compute model explainability:
    1. Permutation Feature Importance on held-out test data.
    2. Global Feature Importance from tree estimators or linear coefficients when available.
    """
    # 1. Permutation Feature Importance
    perm_importances: List[Dict[str, Any]] = []
    try:
        scoring = "accuracy" if problem_type == "classification" else "r2"
        perm_res = permutation_importance(
            pipeline,
            X_test,
            y_test,
            scoring=scoring,
            n_repeats=5,
            random_state=42
        )
        means = perm_res.importances_mean
        stds = perm_res.importances_std

        total_mean = float(np.sum(np.maximum(0, means)))
        for i, col in enumerate(feature_names):
            m_val = float(means[i])
            s_val = float(stds[i])
            rel_pct = round((max(0.0, m_val) / total_mean * 100.0), 2) if total_mean > 0 else 0.0
            perm_importances.append({
                "feature": col,
                "importance_mean": round(m_val, 4),
                "importance_std": round(s_val, 4),
                "relative_pct": rel_pct
            })
        perm_importances.sort(key=lambda x: x["importance_mean"], reverse=True)
    except Exception:
        # Fallback uniform
        for col in feature_names:
            perm_importances.append({
                "feature": col,
                "importance_mean": 0.0,
                "importance_std": 0.0,
                "relative_pct": round(100.0 / max(len(feature_names), 1), 2)
            })

    # 2. Native Model Feature Importance / Coefficients (aggregating across OneHotEncoded columns)
    native_importances: List[Dict[str, Any]] = []
    estimator = getattr(pipeline, "named_steps", {}).get("estimator", getattr(pipeline, "named_steps", {}).get("model", pipeline))
    preprocessor = getattr(pipeline, "named_steps", {}).get("preprocessor")
    has_native = False

    def _map_transformed_weights(raw_vec: np.ndarray) -> Optional[Dict[str, float]]:
        if len(raw_vec) == len(feature_names):
            return {col: float(raw_vec[i]) for i, col in enumerate(feature_names)}
        if preprocessor is not None and hasattr(preprocessor, "transformers_"):
            try:
                grouped = {col: 0.0 for col in feature_names}
                cursor = 0
                for t_name, trans_obj, t_cols in preprocessor.transformers_:
                    if t_name == "remainder" or trans_obj == "drop":
                        continue
                    if t_name == "num":
                        for col in t_cols:
                            if cursor < len(raw_vec) and col in grouped:
                                grouped[col] += float(raw_vec[cursor])
                            cursor += 1
                    elif t_name == "cat":
                        encoder = trans_obj.named_steps.get("encoder") if hasattr(trans_obj, "named_steps") else trans_obj
                        cats_list = getattr(encoder, "categories_", None)
                        if cats_list is not None and len(cats_list) == len(t_cols):
                            for col, cats in zip(t_cols, cats_list):
                                span = len(cats)
                                if col in grouped:
                                    grouped[col] += float(sum(raw_vec[cursor:cursor + span]))
                                cursor += span
                if cursor == len(raw_vec):
                    return grouped
            except Exception:
                pass
        if preprocessor is not None and hasattr(preprocessor, "get_feature_names_out"):
            try:
                t_names = list(preprocessor.get_feature_names_out())
                if len(t_names) == len(raw_vec):
                    grouped = {col: 0.0 for col in feature_names}
                    ordered_feats = sorted(feature_names, key=len, reverse=True)
                    for idx_t, t_name in enumerate(t_names):
                        stripped = t_name.split("__", 1)[-1]
                        matched = None
                        for fname in ordered_feats:
                            if stripped == fname or stripped.startswith(f"{fname}_"):
                                matched = fname
                                break
                        if matched is not None:
                            grouped[matched] += float(raw_vec[idx_t])
                    return grouped
            except Exception:
                return None
        return None

    raw_weights = None
    if hasattr(estimator, "feature_importances_"):
        raw_weights = np.asarray(estimator.feature_importances_, dtype=float)
    elif hasattr(estimator, "coef_"):
        raw_coef = np.asarray(estimator.coef_, dtype=float)
        raw_weights = np.mean(np.abs(raw_coef), axis=0) if raw_coef.ndim > 1 else np.abs(raw_coef)

    if raw_weights is not None:
        mapped = _map_transformed_weights(raw_weights)
        if mapped is not None:
            has_native = True
            total_w = float(sum(mapped.values()))
            for col in feature_names:
                val = float(mapped.get(col, 0.0))
                pct = round((val / total_w * 100.0), 2) if total_w > 0 else 0.0
                native_importances.append({
                    "feature": col,
                    "importance": round(val, 4),
                    "relative_pct": pct
                })
            native_importances.sort(key=lambda x: x["importance"], reverse=True)

    top_drivers = [item["feature"] for item in perm_importances[:3]]
    driver_desc = ", ".join(top_drivers) if top_drivers else "N/A"

    return {
        "problem_type": problem_type,
        "primary_metric": "Accuracy" if problem_type == "classification" else "R² Score",
        "top_drivers": top_drivers,
        "summary": (
            f"Top predictive drivers identified via permutation testing on held-out test data: {driver_desc}. "
            "Permuting these features resulted in the steepest drop in generalization performance."
        ),
        "permutation_importance": perm_importances,
        "native_importance": native_importances if has_native else None,
        "has_native_importance": has_native
    }


def explain_single_prediction(
    pipeline: Any,
    sample_row: pd.Series,
    feature_names: List[str],
    problem_type: str = "classification",
    X_ref: Optional[pd.DataFrame] = None,
) -> Dict[str, Any]:
    """
    Produce local feature attribution for an individual sample record via
    single-feature baseline perturbation sensitivity.
    """
    sample_df = pd.DataFrame([sample_row[feature_names]])
    pred = pipeline.predict(sample_df)[0]
    prob = None
    base_prob_vec = None
    pred_class_idx = 0
    if problem_type == "classification" and hasattr(pipeline, "predict_proba"):
        try:
            base_prob_vec = pipeline.predict_proba(sample_df)[0]
            prob = [round(float(p), 4) for p in base_prob_vec]
            classes = list(getattr(pipeline, "classes_", []))
            if pred in classes:
                pred_class_idx = classes.index(pred)
            else:
                pred_class_idx = int(np.argmax(base_prob_vec))
        except Exception:
            prob = None

    # Compute local perturbation sensitivity vs reference median/mode
    feature_impacts = []
    for col in feature_names:
        val = sample_row.get(col)
        impact_score = 0.0
        direction = "neutral"
        if X_ref is not None and col in X_ref.columns and not X_ref[col].dropna().empty:
            ref_series = X_ref[col].dropna()
            baseline_val = float(ref_series.median()) if pd.api.types.is_numeric_dtype(ref_series) else ref_series.mode().iloc[0]
            perturbed_df = sample_df.copy()
            perturbed_df.loc[perturbed_df.index[0], col] = baseline_val
            try:
                if problem_type == "classification" and base_prob_vec is not None:
                    p_prob = pipeline.predict_proba(perturbed_df)[0]
                    delta = float(base_prob_vec[pred_class_idx] - p_prob[pred_class_idx])
                    impact_score = round(delta, 4)
                    direction = "increases_confidence" if delta > 0.001 else "decreases_confidence" if delta < -0.001 else "neutral"
                elif problem_type == "regression":
                    p_pred = float(pipeline.predict(perturbed_df)[0])
                    delta = float(pred) - p_pred
                    impact_score = round(delta, 4)
                    direction = "increases_prediction" if delta > 0.001 else "decreases_prediction" if delta < -0.001 else "neutral"
            except Exception:
                impact_score = 0.0

        feature_impacts.append({
            "feature": col,
            "value": str(val) if val is not None else "None",
            "impact_score": impact_score,
            "direction": direction,
        })

    feature_impacts.sort(key=lambda item: abs(item["impact_score"]), reverse=True)

    return {
        "predicted_value": str(pred) if problem_type == "classification" else round(float(pred), 4),
        "probabilities": prob,
        "feature_values": feature_impacts
    }


def build_comparison_table(
    evaluated_models: Dict[str, Dict[str, Any]],
    problem_type: str = "classification"
) -> pd.DataFrame:
    """
    Transform evaluation dictionary into a structured comparison table for display.
    """
    rows = []
    for model_key, res in evaluated_models.items():
        name = res.get("model_name", model_key)
        fit_time = res.get("fit_time", 0.0)
        metrics = res.get("metrics", {})
        cv = res.get("cv_scores", {})
        cv_str = f"{cv.get('mean', 0.0):.3f} ± {cv.get('std', 0.0):.3f}" if cv.get("mean") is not None else "N/A"

        if problem_type == "classification":
            row_entry: Dict[str, Any] = {
                "Model": name,
                "Accuracy": metrics.get("accuracy", 0.0),
                "F1 Score (Macro)": metrics.get("f1_macro", 0.0),
                "Precision (Macro)": metrics.get("precision_macro", 0.0),
                "Recall (Macro)": metrics.get("recall_macro", 0.0),
                "CV Score (Mean ± Std)": cv_str,
                "Training Time (s)": fit_time
            }
            if "roc_auc" in metrics:
                row_entry["ROC-AUC"] = metrics["roc_auc"]
            if "log_loss" in metrics:
                row_entry["Log Loss"] = metrics["log_loss"]
            rows.append(row_entry)
        else:
            rows.append({
                "Model": name,
                "R² Score": metrics.get("r2", 0.0),
                "RMSE": metrics.get("rmse", 0.0),
                "MAE": metrics.get("mae", 0.0),
                "MSE": metrics.get("mse", 0.0),
                "CV Score (Mean ± Std)": cv_str,
                "Training Time (s)": fit_time
            })

    df = pd.DataFrame(rows)
    if not df.empty:
        primary_sort_col = "F1 Score (Macro)" if problem_type == "classification" else "R² Score"
        if primary_sort_col in df.columns:
            df = df.sort_values(by=primary_sort_col, ascending=False).reset_index(drop=True)
    return df


def get_best_model_summary(
    comparison_df: pd.DataFrame,
    problem_type: str = "classification"
) -> Tuple[str, str, float]:
    """
    Determine the best-performing model based on the primary domain metric.
    Classification: F1 Score (Macro) or Accuracy
    Regression: R² Score
    Returns: (best_model_name, metric_name, best_metric_value)
    """
    if comparison_df.empty:
        return "None", "N/A", 0.0

    if problem_type == "classification":
        target_metric = "F1 Score (Macro)" if "F1 Score (Macro)" in comparison_df.columns else "Accuracy"
        valid_col = pd.to_numeric(comparison_df[target_metric], errors="coerce").dropna()
        best_idx = valid_col.idxmax() if not valid_col.empty else comparison_df.index[0]
        best_row = comparison_df.loc[best_idx]
        val = pd.to_numeric(best_row[target_metric], errors="coerce")
        return str(best_row["Model"]), target_metric, float(val) if pd.notna(val) and np.isfinite(val) else 0.0
    else:
        target_metric = "R² Score" if "R² Score" in comparison_df.columns else comparison_df.columns[1]
        valid_col = pd.to_numeric(comparison_df[target_metric], errors="coerce").dropna()
        best_idx = valid_col.idxmax() if not valid_col.empty else comparison_df.index[0]
        best_row = comparison_df.loc[best_idx]
        val = pd.to_numeric(best_row[target_metric], errors="coerce")
        return str(best_row["Model"]), target_metric, float(val) if pd.notna(val) and np.isfinite(val) else 0.0
