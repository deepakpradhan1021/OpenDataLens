"""
Machine Learning Studio Engine for OpenDataLens
Provides:
- Intelligent Target Candidate Discovery
- Leak-Free Scikit-Learn Preprocessing (Imputation + Scaling + OneHotEncoding)
- Stratified & Shuffled Splitting
- Baseline Model Training for Classification & Regression
"""

import time
from typing import Dict, List, Tuple, Any, Optional
import pandas as pd
import numpy as np

from sklearn.model_selection import train_test_split, StratifiedKFold, KFold
from sklearn.metrics import accuracy_score, r2_score, silhouette_score
from sklearn.compose import ColumnTransformer
from sklearn.pipeline import Pipeline
from sklearn.impute import SimpleImputer
from sklearn.preprocessing import (
    StandardScaler,
    RobustScaler,
    MinMaxScaler,
    OneHotEncoder
)
from sklearn.dummy import DummyClassifier, DummyRegressor
from sklearn.cluster import KMeans
from sklearn.decomposition import PCA

# Classification Estimators
from sklearn.linear_model import LogisticRegression
from sklearn.ensemble import (
    RandomForestClassifier,
    GradientBoostingClassifier
)
from sklearn.tree import DecisionTreeClassifier
from sklearn.neighbors import KNeighborsClassifier
from sklearn.svm import SVC

# Regression Estimators
from sklearn.linear_model import LinearRegression, Ridge
from sklearn.ensemble import (
    RandomForestRegressor,
    GradientBoostingRegressor
)
from sklearn.tree import DecisionTreeRegressor
from sklearn.neighbors import KNeighborsRegressor

from core.config import (
    CLASSIFICATION_MODELS,
    REGRESSION_MODELS
)


def detect_target_candidates(df: pd.DataFrame) -> Dict[str, List[str]]:
    """
    Scan dataframe columns and suggest suitable target columns for
    Classification and Regression tasks.
    """
    classification_candidates = []
    regression_candidates = []

    n_rows = len(df)
    for col in df.columns:
        series = df[col].dropna()
        n_unique = series.nunique()

        # Discard constant columns
        if n_unique <= 1:
            continue

        name_lower = col.lower()
        has_id_keyword = any(kw in name_lower for kw in ["id", "uuid", "guid", "key", "index", "code"])
        has_target_keyword = any(kw in name_lower for kw in [
            "target", "label", "class", "survived", "outcome", "price", "quality", "churn", "medhouseval"
        ])

        # Skip obvious ID column
        if n_unique == n_rows and has_id_keyword and not has_target_keyword:
            continue

        # Classification candidate: categorical, boolean, or low unique count
        if (
            pd.api.types.is_bool_dtype(series) or
            pd.api.types.is_object_dtype(series) or
            isinstance(series.dtype, pd.CategoricalDtype) or
            (pd.api.types.is_integer_dtype(series) and 2 <= n_unique <= 20)
        ):
            if has_target_keyword:
                classification_candidates.insert(0, col)
            else:
                classification_candidates.append(col)

        # Regression candidate: continuous numerical features with diversity
        elif pd.api.types.is_numeric_dtype(series) and n_unique > 5:
            if has_target_keyword:
                regression_candidates.insert(0, col)
            else:
                regression_candidates.append(col)

    return {
        "classification": classification_candidates,
        "regression": regression_candidates
    }


def prepare_train_test_split(
    df: pd.DataFrame,
    feature_cols: List[str],
    target_col: str,
    test_size: float = 0.2,
    random_state: int = 42,
    problem_type: str = "classification"
) -> Tuple[pd.DataFrame, pd.DataFrame, pd.Series, pd.Series]:
    """
    Safely filter missing target values and split into training and testing sets.
    Applies stratified sampling for classification when class sample sizes permit.
    """
    if target_col not in df.columns:
        raise ValueError(f"Target column '{target_col}' not found in dataframe.")

    # Drop samples where target label itself is missing
    clean_df = df.dropna(subset=[target_col]).copy()
    if len(clean_df) < 10:
        raise ValueError("Insufficient data rows (< 10) after dropping missing targets.")

    missing_features = [col for col in feature_cols if col not in df.columns]
    if missing_features:
        raise ValueError(f"Feature columns missing from dataframe: {missing_features}")

    X = clean_df[feature_cols].copy()
    y = clean_df[target_col].copy()

    # Stratified split condition for classification
    stratify = None
    if problem_type == "classification":
        val_counts = y.value_counts()
        # Stratify only if each class has at least 2 samples
        if (val_counts >= 2).all() and len(val_counts) > 1:
            stratify = y

    X_train, X_test, y_train, y_test = train_test_split(
        X,
        y,
        test_size=test_size,
        random_state=random_state,
        stratify=stratify,
        shuffle=True
    )

    return X_train, X_test, y_train, y_test


def build_preprocessor(
    X_train: pd.DataFrame,
    scaler_type: str = "standard"
) -> ColumnTransformer:
    """
    Build a leak-free ColumnTransformer pipeline.
    - Numerical: Median imputation + Scaler
    - Categorical: Most frequent imputation + OneHotEncoder with handle_unknown='ignore'
    """
    def _sanitize_feature_frame(X_in: pd.DataFrame) -> pd.DataFrame:
        X_clean = X_in.copy()
        for col in X_clean.columns:
            dt_name = str(X_clean[col].dtype)
            if dt_name in ("Int64", "Float64", "UInt64", "Int32", "Float32") or dt_name.startswith(("Int", "UInt", "Float")):
                X_clean[col] = pd.to_numeric(X_clean[col], errors="coerce").astype(float)
            elif dt_name == "boolean" or pd.api.types.is_bool_dtype(X_clean[col]):
                X_clean[col] = X_clean[col].astype(object).where(X_clean[col].notna(), np.nan)
            elif isinstance(X_clean[col].dtype, pd.CategoricalDtype) or dt_name == "string" or X_clean[col].dtype == object:
                X_clean[col] = X_clean[col].astype(object).map(lambda v: np.nan if pd.isna(v) else str(v))
        return X_clean

    X_norm = _sanitize_feature_frame(X_train)
    num_cols = [c for c in X_norm.select_dtypes(include=[np.number]).columns.tolist() if not pd.api.types.is_bool_dtype(X_norm[c])]
    cat_cols = [c for c in X_norm.columns if c not in num_cols]

    # Select numerical scaler
    if scaler_type == "robust":
        scaler = RobustScaler()
    elif scaler_type == "minmax":
        scaler = MinMaxScaler()
    else:
        scaler = StandardScaler()

    transformers = []

    if num_cols:
        num_pipeline = Pipeline([
            ("imputer", SimpleImputer(strategy="median")),
            ("scaler", scaler)
        ])
        transformers.append(("num", num_pipeline, num_cols))

    if cat_cols:
        cat_pipeline = Pipeline([
            ("imputer", SimpleImputer(strategy="most_frequent")),
            ("encoder", OneHotEncoder(handle_unknown="ignore", sparse_output=False))
        ])
        transformers.append(("cat", cat_pipeline, cat_cols))

    if not transformers:
        raise ValueError("No valid numerical or categorical features provided for preprocessing.")

    return ColumnTransformer(transformers=transformers, remainder="drop")


def get_model_estimator(
    model_name: str,
    problem_type: str,
    random_state: int = 42,
    balanced: bool = False,
):
    """Instantiate the designated Scikit-learn estimator."""
    cw = "balanced" if balanced else None
    if problem_type == "classification":
        if model_name == "dummy_baseline":
            return DummyClassifier(strategy="most_frequent", random_state=random_state)
        elif model_name == "logistic_regression":
            return LogisticRegression(max_iter=1000, random_state=random_state, class_weight=cw)
        elif model_name == "random_forest":
            return RandomForestClassifier(n_estimators=100, random_state=random_state, class_weight=cw)
        elif model_name == "gradient_boosting":
            return GradientBoostingClassifier(n_estimators=100, random_state=random_state)
        elif model_name == "decision_tree":
            return DecisionTreeClassifier(max_depth=10, random_state=random_state, class_weight=cw)
        elif model_name == "k_nearest_neighbors":
            return KNeighborsClassifier(n_neighbors=5)
        elif model_name == "support_vector_machine":
            return SVC(probability=True, random_state=random_state, class_weight=cw)
        else:
            raise ValueError(f"Unknown classification model: '{model_name}'. Available: {list(CLASSIFICATION_MODELS.keys())}")
    else:
        if model_name == "dummy_baseline":
            return DummyRegressor(strategy="mean")
        elif model_name == "ridge_regression":
            return Ridge(random_state=random_state)
        elif model_name == "linear_regression":
            return LinearRegression()
        elif model_name == "random_forest":
            return RandomForestRegressor(n_estimators=100, random_state=random_state)
        elif model_name == "gradient_boosting":
            return GradientBoostingRegressor(n_estimators=100, random_state=random_state)
        elif model_name == "decision_tree":
            return DecisionTreeRegressor(max_depth=10, random_state=random_state)
        elif model_name == "k_nearest_neighbors":
            return KNeighborsRegressor(n_neighbors=5)
        else:
            raise ValueError(f"Unknown regression model: '{model_name}'. Available: {list(REGRESSION_MODELS.keys())}")


def _sanitize_ml_inputs(X: pd.DataFrame) -> pd.DataFrame:
    X_clean = X.copy()
    for col in X_clean.columns:
        dt_name = str(X_clean[col].dtype)
        if pd.api.types.is_bool_dtype(X_clean[col]) or dt_name == "boolean":
            X_clean[col] = X_clean[col].astype(object).map(lambda v: np.nan if pd.isna(v) else str(v))
        elif pd.api.types.is_numeric_dtype(X_clean[col]):
            arr = pd.to_numeric(X_clean[col], errors="coerce").astype(float)
            X_clean[col] = arr.replace([np.inf, -np.inf], np.nan)
        else:
            X_clean[col] = X_clean[col].astype(object).map(lambda v: np.nan if pd.isna(v) else str(v))
    return X_clean


def train_model_pipeline(
    model_name: str,
    problem_type: str,
    X_train: pd.DataFrame,
    y_train: pd.Series,
    scaler_type: str = "standard",
    random_state: int = 42,
    balanced: bool = False,
) -> Tuple[Pipeline, float]:
    """
    Construct and fit an end-to-end Pipeline ensuring strict zero data leakage.
    Pipeline = Preprocessor (fitted strictly on X_train) -> Estimator
    Returns the fitted pipeline and elapsed training time in seconds.
    """
    X_safe = _sanitize_ml_inputs(X_train)
    preprocessor = build_preprocessor(X_safe, scaler_type=scaler_type)
    estimator = get_model_estimator(model_name, problem_type=problem_type, random_state=random_state, balanced=balanced)
    if model_name == "k_nearest_neighbors" and hasattr(estimator, "n_neighbors"):
        estimator.n_neighbors = max(1, min(int(estimator.n_neighbors), len(X_safe)))

    full_pipeline = Pipeline([
        ("preprocessor", preprocessor),
        ("estimator", estimator)
    ])

    start_time = time.perf_counter()
    full_pipeline.fit(X_safe, y_train)
    fit_time = round(time.perf_counter() - start_time, 4)

    return full_pipeline, fit_time


def run_kfold_cross_validation(
    model_name: str,
    problem_type: str,
    X_train: pd.DataFrame,
    y_train: pd.Series,
    scaler_type: str = "standard",
    cv_folds: int = 5,
    random_state: int = 42,
    balanced: bool = False,
) -> Dict[str, Any]:
    """
    Execute leak-free K-Fold or Stratified K-Fold cross validation.
    The preprocessor is fitted strictly on each training fold and only transforms the validation fold.
    """
    if len(X_train) < cv_folds * 2:
        cv_folds = max(2, len(X_train) // 2)

    if problem_type == "classification":
        val_counts = y_train.value_counts()
        if (val_counts >= cv_folds).all() and len(val_counts) > 1:
            splitter = StratifiedKFold(n_splits=cv_folds, shuffle=True, random_state=random_state)
            splits = list(splitter.split(X_train, y_train))
        else:
            splitter = KFold(n_splits=cv_folds, shuffle=True, random_state=random_state)
            splits = list(splitter.split(X_train))
    else:
        splitter = KFold(n_splits=cv_folds, shuffle=True, random_state=random_state)
        splits = list(splitter.split(X_train))

    scores = []
    for train_idx, val_idx in splits:
        X_tr, X_val = X_train.iloc[train_idx], X_train.iloc[val_idx]
        y_tr, y_val = y_train.iloc[train_idx], y_train.iloc[val_idx]

        pipe, _ = train_model_pipeline(
            model_name=model_name,
            problem_type=problem_type,
            X_train=X_tr,
            y_train=y_tr,
            scaler_type=scaler_type,
            random_state=random_state,
            balanced=balanced,
        )
        preds = pipe.predict(X_val)

        if problem_type == "classification":
            score = float(accuracy_score(y_val, preds))
        else:
            score = float(r2_score(y_val, preds))
        scores.append(round(score, 4))

    return {
        "folds": scores,
        "mean": float(round(np.mean(scores), 4)),
        "std": float(round(np.std(scores), 4)),
        "metric": "Accuracy" if problem_type == "classification" else "R² Score",
        "num_folds": len(scores)
    }


def validate_training_features(
    df: pd.DataFrame,
    feature_cols: List[str],
    target_col: str,
) -> Tuple[List[str], List[str]]:
    """
    Pre-training data quality guardrails:
    - Auto-drop constant zero-variance columns (if >=1 variable column remains)
    - Flag ID-like unique columns, high-cardinality (>50 categories), and potential target leakage (|r| >= 0.95).
    """
    warnings: List[str] = []
    constant_cols = [c for c in feature_cols if df[c].dropna().nunique() <= 1]
    effective_features = [c for c in feature_cols if c not in constant_cols]
    if constant_cols:
        if effective_features:
            warnings.append(f"Auto-excluded constant or empty column(s): {', '.join(constant_cols)}.")
        else:
            warnings.append("All selected features have zero variance or contain only missing values.")

    n_rows = max(len(df), 1)
    id_kws = ("id", "uuid", "guid", "index", "key")
    for c in effective_features:
        s = df[c].dropna()
        nunq = int(s.nunique())
        if any(kw in c.lower() for kw in id_kws) and nunq / max(len(s), 1) >= 0.98 and nunq >= 10:
            warnings.append(f"Identifier risk: '{c}' is {nunq}/{n_rows} unique and may cause memorization.")
        elif not pd.api.types.is_numeric_dtype(df[c]) and nunq > 50:
            warnings.append(f"High cardinality: '{c}' has {nunq} unique categories (OneHot dimensionality risk).")

    if target_col in df.columns and pd.api.types.is_numeric_dtype(df[target_col]):
        num_feats = [c for c in effective_features if pd.api.types.is_numeric_dtype(df[c])]
        if num_feats:
            tgt_s = pd.to_numeric(df[target_col], errors="coerce")
            for c in num_feats:
                pair = pd.concat([pd.to_numeric(df[c], errors="coerce"), tgt_s], axis=1).dropna()
                if len(pair) >= 5:
                    r_val = float(pair.iloc[:, 0].corr(pair.iloc[:, 1]))
                    if not np.isnan(r_val) and abs(r_val) >= 0.95:
                        warnings.append(f"Potential target leakage: '{c}' has |r|={round(abs(r_val), 3)} correlation with '{target_col}'.")

    return effective_features, warnings


def run_kmeans_pca(
    df: pd.DataFrame,
    feature_cols: List[str],
    n_clusters: int = 3,
    scaler_type: str = "standard",
    random_state: int = 42,
) -> Dict[str, Any]:
    """
    Execute unsupervised K-Means clustering and 2D PCA projection over selected features.
    """
    if not feature_cols:
        raise ValueError("Select at least 2 features for clustering.")
    X = df[feature_cols].copy()
    if len(X) < max(6, n_clusters + 1):
        raise ValueError(f"Need at least {max(6, n_clusters + 1)} rows for K-Means with k={n_clusters}.")

    preprocessor = build_preprocessor(X, scaler_type=scaler_type)
    X_mat = preprocessor.fit_transform(X)
    if X_mat.shape[1] < 2:
        raise ValueError("Transformed feature matrix has fewer than 2 dimensions; add more features.")

    k = max(2, min(int(n_clusters), min(10, len(X) - 1)))
    km = KMeans(n_clusters=k, n_init=10, random_state=random_state)
    labels = km.fit_predict(X_mat)

    sil = None
    if len(set(labels)) > 1 and len(X_mat) > k:
        try:
            sil = round(float(silhouette_score(X_mat, labels)), 4)
        except Exception:
            sil = None

    pca = PCA(n_components=2, random_state=random_state)
    coords = pca.fit_transform(X_mat)
    evr = [round(float(v), 4) for v in pca.explained_variance_ratio_.tolist()]

    cluster_counts = pd.Series(labels).value_counts().sort_index()
    cluster_sizes = [{"cluster": int(c), "count": int(cnt)} for c, cnt in cluster_counts.items()]

    max_pts = min(300, len(coords))
    step = max(1, len(coords) // max_pts)
    points = []
    for idx in range(0, len(coords), step):
        if len(points) >= 300:
            break
        points.append({
            "index": int(idx),
            "cluster": int(labels[idx]),
            "pc1": round(float(coords[idx, 0]), 4),
            "pc2": round(float(coords[idx, 1]), 4),
        })

    return {
        "n_clusters": k,
        "silhouette_score": sil,
        "inertia": round(float(km.inertia_), 3),
        "explained_variance_ratio": evr,
        "cluster_sizes": cluster_sizes,
        "points": points,
        "total_rows": int(len(df)),
    }


def predict_with_trained_model(
    pipeline: Any,
    records: List[Dict[str, Any]],
    feature_cols: List[str],
    problem_type: str = "classification",
) -> List[Dict[str, Any]]:
    """Run live batch/single-record inference through a fitted Scikit-learn pipeline."""
    if not records:
        raise ValueError("Provide at least one record for prediction.")
    rows_norm = [{col: rec.get(col, np.nan) for col in feature_cols} for rec in records[:50]]
    df_in = pd.DataFrame(rows_norm)
    for col in feature_cols:
        # Attempt numeric coercion when string numbers were passed from web forms
        coerced = pd.to_numeric(df_in[col], errors="coerce")
        if coerced.notna().sum() == df_in[col].notna().sum() and df_in[col].notna().any():
            df_in[col] = coerced

    preds = pipeline.predict(df_in)
    probs = None
    if problem_type == "classification" and hasattr(pipeline, "predict_proba"):
        try:
            probs = pipeline.predict_proba(df_in)
        except Exception:
            probs = None

    classes = [str(c) for c in getattr(pipeline, "classes_", [])]
    outputs: List[Dict[str, Any]] = []
    for idx, p in enumerate(preds):
        item: Dict[str, Any] = {
            "row_index": idx,
            "prediction": str(p) if problem_type == "classification" else round(float(p), 4),
        }
        if probs is not None:
            row_probs = probs[idx]
            item["probabilities"] = {
                (classes[c_i] if c_i < len(classes) else f"class_{c_i}"): round(float(pv), 4)
                for c_i, pv in enumerate(row_probs)
            }
        outputs.append(item)
    return outputs

