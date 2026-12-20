"""
Data Cleaning and Transformation Engine for OpenDataLens.
Provides deterministic, leak-free tabular data cleansing, imputation,
outlier clipping, type casting, duplicate removal, and row filtering.
"""

from typing import List, Optional, Any, Tuple, Dict
import pandas as pd
import numpy as np


def impute_missing(
    df: pd.DataFrame,
    column: str,
    strategy: str = "median",
    constant_value: Optional[Any] = None
) -> Tuple[pd.DataFrame, str]:
    """Impute missing values in a column using median, mean, mode, constant, or row drop."""
    if column not in df.columns:
        raise ValueError(f"Column '{column}' does not exist in dataset.")

    df_clean = df.copy()
    s = df_clean[column]
    null_count_before = int(s.isna().sum())

    if null_count_before == 0:
        return df_clean, f"Column '{column}' had 0 null values; no imputation performed."

    strat = strategy.lower().strip()
    if strat == "drop":
        df_clean = df_clean.dropna(subset=[column]).reset_index(drop=True)
        if df_clean.empty:
            raise ValueError(f"Dropping missing rows in '{column}' would remove all rows from the dataset.")
        return df_clean, f"Dropped {null_count_before} rows with missing values in '{column}'."

    elif strat in ["median", "mean"]:
        if not pd.api.types.is_numeric_dtype(s) or pd.api.types.is_bool_dtype(s):
            raise ValueError(f"Strategy '{strat}' requires numeric column. Column '{column}' has dtype '{s.dtype}'.")
        valid_s = s.dropna()
        if valid_s.empty:
            raise ValueError(f"Cannot compute {strat} for '{column}' because all values are missing.")
        fill_val = valid_s.median() if strat == "median" else valid_s.mean()
        df_clean[column] = s.fillna(fill_val)
        return df_clean, f"Imputed {null_count_before} missing values in '{column}' with {strat} ({round(float(fill_val), 4)})."

    elif strat == "mode":
        mode_series = s.mode()
        if mode_series.empty:
            raise ValueError(f"Cannot compute mode for '{column}' because all values are missing.")
        fill_val = mode_series.iloc[0]
        try:
            df_clean[column] = s.fillna(fill_val)
        except (TypeError, ValueError):
            df_clean[column] = s.astype(object).fillna(fill_val)
        return df_clean, f"Imputed {null_count_before} missing values in '{column}' with mode ('{fill_val}')."

    elif strat == "constant":
        val = constant_value if constant_value is not None else 0
        try:
            df_clean[column] = s.fillna(val)
        except (TypeError, ValueError):
            df_clean[column] = s.astype(object).fillna(val)
        return df_clean, f"Imputed {null_count_before} missing values in '{column}' with constant ('{val}')."

    else:
        raise ValueError(f"Unknown imputation strategy: '{strategy}'. Choose from: median, mean, mode, constant, drop.")


def remove_duplicates(
    df: pd.DataFrame,
    subset: Optional[List[str]] = None,
    keep: str = "first"
) -> Tuple[pd.DataFrame, str]:
    """Remove duplicate rows from dataset, optionally based on a subset of columns."""
    df_clean = df.copy()
    cols = [c for c in subset if c in df_clean.columns] if subset else None
    dup_mask = df_clean.duplicated(subset=cols, keep=keep)
    dup_count = int(dup_mask.sum())

    if dup_count == 0:
        return df_clean, "No duplicate rows found."

    df_clean = df_clean[~dup_mask].reset_index(drop=True)
    scope = f"on columns [{', '.join(cols)}]" if cols else "across all columns"
    return df_clean, f"Removed {dup_count} duplicate rows ({scope})."


def _parse_bool_value(val: Any) -> Any:
    """Safely parse booleans from strings/numbers without turning 'False'/'0' into True."""
    if pd.isna(val):
        return pd.NA
    if isinstance(val, (bool, np.bool_)):
        return bool(val)
    if isinstance(val, (int, float, np.integer, np.floating)):
        if np.isnan(val):
            return pd.NA
        return bool(val != 0)
    s = str(val).strip().lower()
    if s in {"true", "1", "yes", "y", "t"}:
        return True
    if s in {"false", "0", "no", "n", "f", ""}:
        return False if s != "" else pd.NA
    return pd.NA


def convert_column_dtype(
    df: pd.DataFrame,
    column: str,
    target_dtype: str
) -> Tuple[pd.DataFrame, str]:
    """Convert column data type safely."""
    if column not in df.columns:
        raise ValueError(f"Column '{column}' does not exist in dataset.")

    df_clean = df.copy()
    target = target_dtype.lower().strip()

    if target in ["numeric", "float", "number"]:
        df_clean[column] = pd.to_numeric(df_clean[column], errors="coerce")
        action = f"Converted column '{column}' to numeric float."
    elif target in ["int", "integer"]:
        df_clean[column] = pd.to_numeric(df_clean[column], errors="coerce").round().astype("Int64")
        action = f"Converted column '{column}' to nullable integer."
    elif target in ["string", "text", "str"]:
        df_clean[column] = df_clean[column].astype("string")
        action = f"Converted column '{column}' to string text."
    elif target in ["category", "categorical"]:
        df_clean[column] = df_clean[column].astype("category")
        action = f"Converted column '{column}' to categorical."
    elif target in ["datetime", "date"]:
        df_clean[column] = pd.to_datetime(df_clean[column], errors="coerce", format="mixed")
        action = f"Converted column '{column}' to datetime."
    elif target in ["bool", "boolean"]:
        df_clean[column] = df_clean[column].map(_parse_bool_value).astype("boolean")
        action = f"Converted column '{column}' to nullable boolean."
    else:
        raise ValueError(f"Unsupported target dtype: '{target_dtype}'. Choose from: numeric, integer, string, categorical, datetime, boolean.")

    return df_clean, action


def rename_column(
    df: pd.DataFrame,
    old_name: str,
    new_name: str
) -> Tuple[pd.DataFrame, str]:
    """Rename a column with whitespace strip and collision prevention."""
    if old_name not in df.columns:
        raise ValueError(f"Column '{old_name}' not found.")
    clean_new = new_name.strip()
    if not clean_new:
        raise ValueError("New column name cannot be empty.")
    if clean_new in df.columns and clean_new != old_name:
        raise ValueError(f"Column '{clean_new}' already exists in dataset.")

    df_clean = df.rename(columns={old_name: clean_new})
    return df_clean, f"Renamed column '{old_name}' to '{clean_new}'."


def drop_columns(
    df: pd.DataFrame,
    columns: List[str]
) -> Tuple[pd.DataFrame, str]:
    """Drop specified columns from the dataset."""
    valid_cols = [c for c in columns if c in df.columns]
    if not valid_cols:
        raise ValueError(f"None of the specified columns exist in dataset: {columns}")
    if len(valid_cols) >= len(df.columns):
        raise ValueError("Cannot drop all columns in dataset.")

    df_clean = df.drop(columns=valid_cols)
    return df_clean, f"Dropped {len(valid_cols)} column(s): {', '.join(valid_cols)}."


def clip_outliers(
    df: pd.DataFrame,
    column: str,
    lower_quantile: float = 0.01,
    upper_quantile: float = 0.99
) -> Tuple[pd.DataFrame, str]:
    """Winsorize/clip extreme outliers in a numeric column to specified quantiles."""
    if column not in df.columns:
        raise ValueError(f"Column '{column}' does not exist in dataset.")
    if not pd.api.types.is_numeric_dtype(df[column]):
        raise ValueError(f"Column '{column}' is not numeric; cannot clip outliers.")
    if not (0.0 <= lower_quantile < upper_quantile <= 1.0):
        raise ValueError("Quantiles must satisfy: 0.0 <= lower_quantile < upper_quantile <= 1.0.")

    df_clean = df.copy()
    s = df_clean[column].dropna()
    if s.empty:
        return df_clean, f"Column '{column}' has no non-null values; outlier clipping skipped."

    lower_val = float(s.quantile(lower_quantile))
    upper_val = float(s.quantile(upper_quantile))
    clipped_mask = (df_clean[column] < lower_val) | (df_clean[column] > upper_val)
    clipped_count = int(clipped_mask.sum())

    df_clean[column] = df_clean[column].clip(lower=lower_val, upper=upper_val)
    return df_clean, f"Clipped {clipped_count} outliers in '{column}' between [{round(lower_val, 4)}, {round(upper_val, 4)}]."


def filter_rows(
    df: pd.DataFrame,
    column: str,
    operator: str,
    value: Any = None
) -> Tuple[pd.DataFrame, str]:
    """Filter rows based on a typed column condition."""
    if column not in df.columns:
        raise ValueError(f"Column '{column}' does not exist in dataset.")

    df_clean = df.copy()
    op = operator.strip().lower()
    s = df_clean[column]
    rows_before = len(df_clean)

    if op == "isnull":
        mask = s.isna()
    elif op == "notnull":
        mask = s.notna()
    elif op == "contains":
        mask = s.dropna().astype(str).str.contains(str(value), case=False, na=False, regex=False).reindex(s.index, fill_value=False)
    elif op in {"==", "!=", ">", ">=", "<", "<="}:
        if pd.api.types.is_bool_dtype(s):
            parsed = _parse_bool_value(value)
            if parsed is pd.NA:
                raise ValueError(f"Invalid boolean filter value '{value}' for column '{column}'.")
            comp_val: Any = parsed
        elif pd.api.types.is_datetime64_any_dtype(s):
            try:
                comp_val = pd.to_datetime(value)
            except Exception:
                raise ValueError(f"Invalid datetime filter value '{value}' for column '{column}'.")
        elif pd.api.types.is_numeric_dtype(s):
            try:
                comp_val = float(value)
            except (TypeError, ValueError):
                raise ValueError(f"Filter value '{value}' must be numeric for column '{column}'.")
        else:
            if op in {">", ">=", "<", "<="}:
                try:
                    s_num = pd.to_numeric(s, errors="coerce")
                    if s_num.notna().any():
                        s = s_num
                        comp_val = float(value)
                    else:
                        raise ValueError(f"Operator '{operator}' requires a numeric or datetime column ('{column}' is {s.dtype}).")
                except (TypeError, ValueError) as exc:
                    raise ValueError(f"Operator '{operator}' cannot compare non-numeric column '{column}' with '{value}'.") from exc
            else:
                comp_val = str(value)
                s = s.astype("string")

        if op == "==":
            mask = (s == comp_val).fillna(False)
        elif op == "!=":
            mask = (s != comp_val).fillna(False)
        elif op == ">":
            mask = (s > comp_val).fillna(False)
        elif op == ">=":
            mask = (s >= comp_val).fillna(False)
        elif op == "<":
            mask = (s < comp_val).fillna(False)
        else:
            mask = (s <= comp_val).fillna(False)
    else:
        raise ValueError(f"Unsupported operator '{operator}'. Choose from: ==, !=, >, >=, <, <=, contains, isnull, notnull.")

    df_filtered = df_clean[mask].reset_index(drop=True)
    if df_filtered.empty:
        raise ValueError(f"Filtering resulted in 0 rows. Condition '{column} {operator} {value}' would remove all data.")

    removed = rows_before - len(df_filtered)
    return df_filtered, f"Filtered rows with condition '{column} {op} {value}'; kept {len(df_filtered)} rows (removed {removed})."


def sort_rows(
    df: pd.DataFrame,
    column: str,
    ascending: bool = True
) -> Tuple[pd.DataFrame, str]:
    """Sort dataset rows deterministically by a specified column."""
    if column not in df.columns:
        raise ValueError(f"Column '{column}' does not exist in dataset.")

    df_sorted = df.sort_values(by=column, ascending=ascending, na_position="last").reset_index(drop=True)
    direction = "ascending" if ascending else "descending"
    return df_sorted, f"Sorted dataset by column '{column}' in {direction} order."


def normalize_column(
    df: pd.DataFrame,
    column: str,
    method: str = "minmax"
) -> Tuple[pd.DataFrame, str]:
    """
    Normalize numeric feature values.
    Supported methods:
      - 'minmax': Scales values to range [0, 1]
      - 'zscore': Standardizes to mean=0, std=1
      - 'robust': Scales using median and Interquartile Range (IQR)
    """
    if column not in df.columns:
        raise ValueError(f"Column '{column}' does not exist in dataset.")
    if not pd.api.types.is_numeric_dtype(df[column]):
        raise ValueError(f"Column '{column}' is not numeric; cannot normalize.")

    df_clean = df.copy()
    s = df_clean[column].astype(float)
    meth = method.lower().strip()

    if meth in ["minmax", "min_max"]:
        c_min = s.min()
        c_max = s.max()
        if pd.isna(c_min) or pd.isna(c_max) or c_max == c_min:
            df_clean[column] = 0.0
            return df_clean, f"Normalized '{column}' (constant column scaled to 0.0)."
        df_clean[column] = ((s - c_min) / (c_max - c_min)).round(5)
        return df_clean, f"Normalized '{column}' using Min-Max scaling [0, 1] (min={round(c_min, 3)}, max={round(c_max, 3)})."

    elif meth in ["zscore", "standard", "standardize"]:
        mean = s.mean()
        std = s.std(ddof=0)
        if pd.isna(std) or std == 0:
            df_clean[column] = 0.0
            return df_clean, f"Standardized '{column}' (zero variance column scaled to 0.0)."
        df_clean[column] = ((s - mean) / std).round(5)
        return df_clean, f"Standardized '{column}' using Z-score (mean={round(mean, 3)}, std={round(std, 3)})."

    elif meth in ["robust"]:
        median = s.median()
        q25 = s.quantile(0.25)
        q75 = s.quantile(0.75)
        iqr = q75 - q25
        if pd.isna(iqr) or iqr == 0:
            df_clean[column] = 0.0
            return df_clean, f"Robust-scaled '{column}' (zero IQR column scaled to 0.0)."
        df_clean[column] = ((s - median) / iqr).round(5)
        return df_clean, f"Robust-scaled '{column}' using Median-IQR (median={round(median, 3)}, IQR={round(iqr, 3)})."

    else:
        raise ValueError(f"Unsupported normalization method '{method}'. Choose from: minmax, zscore, robust.")


def remove_outliers(
    df: pd.DataFrame,
    column: str,
    method: str = "iqr",
    threshold: float = 1.5
) -> Tuple[pd.DataFrame, str]:
    """
    Detect and drop rows containing outliers in a numeric column.
    Supported methods:
      - 'iqr': Filters rows outside [Q1 - k*IQR, Q3 + k*IQR] (default k=1.5)
      - 'zscore': Filters rows outside [mean - k*std, mean + k*std] (default k=3.0)
    """
    if column not in df.columns:
        raise ValueError(f"Column '{column}' does not exist in dataset.")
    if not pd.api.types.is_numeric_dtype(df[column]):
        raise ValueError(f"Column '{column}' is not numeric; cannot filter outliers.")

    df_clean = df.copy()
    s = df_clean[column].dropna()
    if s.empty:
        return df_clean, f"Column '{column}' has no non-null values; outlier removal skipped."

    rows_before = len(df_clean)
    meth = method.lower().strip()

    if meth == "iqr":
        q25 = float(s.quantile(0.25))
        q75 = float(s.quantile(0.75))
        iqr = q75 - q25
        lower_bound = q25 - (threshold * iqr)
        upper_bound = q75 + (threshold * iqr)
    elif meth in ["zscore", "z_score", "std"]:
        mean = float(s.mean())
        std = float(s.std(ddof=0))
        lower_bound = mean - (threshold * std)
        upper_bound = mean + (threshold * std)
    else:
        raise ValueError(f"Unsupported outlier removal method: '{method}'. Choose from: iqr, zscore.")

    # Keep rows within bounds (nulls are preserved unless imputed/dropped separately)
    mask = (df_clean[column].isna()) | ((df_clean[column] >= lower_bound) & (df_clean[column] <= upper_bound))
    df_filtered = df_clean[mask].reset_index(drop=True)

    if df_filtered.empty:
        raise ValueError(f"Removing outliers from '{column}' would eliminate all {rows_before} rows.")

    removed_count = rows_before - len(df_filtered)
    return df_filtered, f"Removed {removed_count} outlier rows from '{column}' using {meth.upper()} (bounds: [{round(lower_bound, 3)}, {round(upper_bound, 3)}])."


def normalize_text(
    df: pd.DataFrame,
    column: str,
    case: str = "lower",
    trim_whitespace: bool = True,
    collapse_spaces: bool = True,
) -> Tuple[pd.DataFrame, str]:
    """Normalize text values (whitespace trimming, space collapsing, case folding) while preserving nulls."""
    if column not in df.columns:
        raise ValueError(f"Column '{column}' does not exist in dataset.")
    df_clean = df.copy()
    mask_notnull = df_clean[column].notna()
    s = df_clean.loc[mask_notnull, column].astype(str)
    if trim_whitespace:
        s = s.str.strip()
    if collapse_spaces:
        s = s.str.replace(r"\s+", " ", regex=True)
    c = (case or "none").lower().strip()
    if c == "lower":
        s = s.str.lower()
    elif c == "upper":
        s = s.str.upper()
    elif c == "title":
        s = s.str.title()
    elif c != "none":
        raise ValueError(f"Unsupported text case option '{case}'. Choose from: lower, upper, title, none.")
    df_clean[column] = df_clean[column].astype("object")
    df_clean.loc[mask_notnull, column] = s
    return df_clean, f"Normalized text formatting in '{column}' (case={c}, trim={trim_whitespace})."


def group_rare_categories(
    df: pd.DataFrame,
    column: str,
    min_freq_pct: float = 0.05,
    other_label: str = "Other",
) -> Tuple[pd.DataFrame, str]:
    """Collapse infrequent categories below min_freq_pct share into a shared label."""
    if column not in df.columns:
        raise ValueError(f"Column '{column}' does not exist in dataset.")
    if not (0.0 < float(min_freq_pct) < 0.5):
        raise ValueError("min_freq_pct must be between 0.0 and 0.5 (e.g. 0.05 for 5%).")
    df_clean = df.copy()
    non_null = df_clean[column].dropna()
    if non_null.empty:
        return df_clean, f"Column '{column}' has no non-null values; rare category grouping skipped."
    freqs = non_null.value_counts(normalize=True)
    rare_cats = freqs[freqs < float(min_freq_pct)].index.tolist()
    if not rare_cats:
        return df_clean, f"No categories below {round(float(min_freq_pct) * 100, 1)}% found in '{column}'."
    if isinstance(df_clean[column].dtype, pd.CategoricalDtype):
        df_clean[column] = df_clean[column].astype("object")
    df_clean.loc[df_clean[column].isin(rare_cats), column] = other_label
    return df_clean, f"Grouped {len(rare_cats)} rare categories (<{round(float(min_freq_pct) * 100, 1)}%) in '{column}' into '{other_label}'."


def log_transform(
    df: pd.DataFrame,
    column: str,
    base: str = "log1p",
) -> Tuple[pd.DataFrame, str]:
    """Apply logarithmic transformation (log1p or log10) to reduce right skewness."""
    if column not in df.columns:
        raise ValueError(f"Column '{column}' does not exist in dataset.")
    if not pd.api.types.is_numeric_dtype(df[column]):
        raise ValueError(f"Column '{column}' must be numeric for logarithmic transformation.")
    s = df[column].astype(float)
    non_null = s.dropna()
    if non_null.empty:
        return df.copy(), f"Column '{column}' has no non-null values; log transform skipped."
    b = (base or "log1p").lower().strip()
    df_clean = df.copy()
    if b in {"log1p", "ln1p", "natural"}:
        if float(non_null.min()) < 0:
            raise ValueError(f"log1p requires non-negative values; '{column}' has min={round(float(non_null.min()), 4)}.")
        df_clean[column] = np.log1p(s).round(6)
        return df_clean, f"Applied natural log1p(x) transform to '{column}'."
    elif b == "log10":
        if float(non_null.min()) <= 0:
            raise ValueError(f"log10 requires strictly positive values (> 0); '{column}' has min={round(float(non_null.min()), 4)}.")
        df_clean[column] = np.log10(s).round(6)
        return df_clean, f"Applied base-10 log10(x) transform to '{column}'."
    else:
        raise ValueError(f"Unsupported log base '{base}'. Choose from: log1p, log10.")


def add_missing_indicator(
    df: pd.DataFrame,
    column: str,
    suffix: str = "_is_missing",
) -> Tuple[pd.DataFrame, str]:
    """Add a binary 0/1 indicator column capturing where values in column were missing."""
    if column not in df.columns:
        raise ValueError(f"Column '{column}' does not exist in dataset.")
    df_clean = df.copy()
    indicator_col = f"{column}{suffix}"
    if indicator_col in df_clean.columns:
        raise ValueError(f"Indicator column '{indicator_col}' already exists in dataset.")
    missing_count = int(df_clean[column].isna().sum())
    df_clean[indicator_col] = df_clean[column].isna().astype(int)
    return df_clean, f"Added missingness indicator '{indicator_col}' ({missing_count} missing flags)."


def extract_datetime_parts(
    df: pd.DataFrame,
    column: str,
    parts: Optional[List[str]] = None,
) -> Tuple[pd.DataFrame, str]:
    """Parse a datetime column cleanly and extract calendar features (year, month, day, dayofweek, hour)."""
    if column not in df.columns:
        raise ValueError(f"Column '{column}' does not exist in dataset.")
    requested = parts or ["year", "month", "dayofweek"]
    allowed = {"year", "month", "day", "dayofweek", "hour"}
    clean_parts = [p.lower().strip() for p in requested if p.lower().strip() in allowed]
    if not clean_parts:
        raise ValueError(f"No valid date parts specified. Choose from: {', '.join(sorted(allowed))}.")
    parsed = pd.to_datetime(df[column], errors="coerce", format="mixed")
    if parsed.notna().sum() == 0:
        raise ValueError(f"Column '{column}' could not be parsed as valid datetimes.")
    df_clean = df.copy()
    created = []
    for p in clean_parts:
        new_col = f"{column}_{p}"
        if new_col not in df_clean.columns:
            if p == "year":
                df_clean[new_col] = parsed.dt.year.astype("Int64")
            elif p == "month":
                df_clean[new_col] = parsed.dt.month.astype("Int64")
            elif p == "day":
                df_clean[new_col] = parsed.dt.day.astype("Int64")
            elif p == "dayofweek":
                df_clean[new_col] = parsed.dt.dayofweek.astype("Int64")
            elif p == "hour":
                df_clean[new_col] = parsed.dt.hour.astype("Int64")
            created.append(new_col)
    if not created:
        raise ValueError(f"Requested date-part columns already exist for '{column}'.")
    return df_clean, f"Extracted {len(created)} datetime features from '{column}': {', '.join(created)}."


def preview_cleaning_action(
    df: pd.DataFrame,
    action_type: str,
    params: Dict[str, Any]
) -> Dict[str, Any]:
    """
    Execute a dry-run of a cleaning operation without modifying workspace state.
    Returns preview metrics, row counts, and before/after sample records.
    """
    rows_before = int(df.shape[0])
    cols_before = int(df.shape[1])
    target_col = params.get("column") or params.get("old_name")

    # Run action on a copy
    transformed_df, summary = apply_cleaning_action(df, action_type, params)
    rows_after = int(transformed_df.shape[0])
    cols_after = int(transformed_df.shape[1])

    def sanitize_records(records_list: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        clean_list = []
        for r in records_list:
            clean_r = {}
            for k, v in r.items():
                if pd.isna(v) or v is np.nan:
                    clean_r[k] = None
                elif isinstance(v, (np.floating, float)) and (np.isinf(v) or np.isnan(v)):
                    clean_r[k] = None
                elif hasattr(v, "item"):
                    clean_r[k] = v.item()
                else:
                    clean_r[k] = v
            clean_list.append(clean_r)
        return clean_list

    sample_before = sanitize_records(df.head(5).to_dict(orient="records"))
    sample_after = sanitize_records(transformed_df.head(5).to_dict(orient="records"))

    # Compute stats if target column is numeric
    stats_before = None
    stats_after = None
    if target_col and target_col in df.columns and pd.api.types.is_numeric_dtype(df[target_col]):
        s_b = df[target_col].dropna()
        if not s_b.empty:
            stats_before = {
                "min": round(float(s_b.min()), 4),
                "max": round(float(s_b.max()), 4),
                "mean": round(float(s_b.mean()), 4),
                "null_count": int(df[target_col].isna().sum())
            }

    effective_col = params.get("new_name") or target_col
    if effective_col and effective_col in transformed_df.columns and pd.api.types.is_numeric_dtype(transformed_df[effective_col]):
        s_a = transformed_df[effective_col].dropna()
        if not s_a.empty:
            stats_after = {
                "min": round(float(s_a.min()), 4),
                "max": round(float(s_a.max()), 4),
                "mean": round(float(s_a.mean()), 4),
                "null_count": int(transformed_df[effective_col].isna().sum())
            }

    return {
        "status": "preview",
        "action_type": action_type,
        "summary": summary,
        "rows_before": rows_before,
        "rows_after": rows_after,
        "cols_before": cols_before,
        "cols_after": cols_after,
        "affected_column": target_col,
        "sample_before": sample_before,
        "sample_after": sample_after,
        "stats_before": stats_before,
        "stats_after": stats_after
    }


def apply_cleaning_action(df: pd.DataFrame, action_type: str, params: Dict[str, Any]) -> Tuple[pd.DataFrame, str]:
    """Unified dispatcher for data cleaning operations."""
    act = action_type.lower().strip()
    if act == "impute_missing":
        return impute_missing(
            df=df,
            column=params.get("column", ""),
            strategy=params.get("strategy", "median"),
            constant_value=params.get("constant_value")
        )
    elif act == "remove_duplicates":
        return remove_duplicates(
            df=df,
            subset=params.get("subset"),
            keep=params.get("keep", "first")
        )
    elif act == "convert_dtype":
        return convert_column_dtype(
            df=df,
            column=params.get("column", ""),
            target_dtype=params.get("target_dtype", "numeric")
        )
    elif act == "rename_column":
        return rename_column(
            df=df,
            old_name=params.get("old_name") or params.get("column", ""),
            new_name=params.get("new_name", "")
        )
    elif act == "drop_columns":
        return drop_columns(
            df=df,
            columns=params.get("columns", [])
        )
    elif act == "clip_outliers":
        return clip_outliers(
            df=df,
            column=params.get("column", ""),
            lower_quantile=float(params.get("lower_quantile", 0.01)),
            upper_quantile=float(params.get("upper_quantile", 0.99))
        )
    elif act in ["remove_outliers", "drop_outliers"]:
        return remove_outliers(
            df=df,
            column=params.get("column", ""),
            method=params.get("method", "iqr"),
            threshold=float(params.get("threshold", 1.5))
        )
    elif act in ["normalize", "normalize_column"]:
        return normalize_column(
            df=df,
            column=params.get("column", ""),
            method=params.get("method", "minmax")
        )
    elif act in ["sort_rows", "sort"]:
        return sort_rows(
            df=df,
            column=params.get("column", ""),
            ascending=bool(params.get("ascending", True))
        )
    elif act == "filter_rows":
        return filter_rows(
            df=df,
            column=params.get("column", ""),
            operator=params.get("operator", "=="),
            value=params.get("value")
        )
    elif act == "normalize_text":
        return normalize_text(
            df=df,
            column=params.get("column", ""),
            case=params.get("case", "lower"),
            trim_whitespace=bool(params.get("trim_whitespace", True)),
            collapse_spaces=bool(params.get("collapse_spaces", True)),
        )
    elif act == "group_rare_categories":
        return group_rare_categories(
            df=df,
            column=params.get("column", ""),
            min_freq_pct=float(params.get("min_freq_pct", 0.05)),
            other_label=str(params.get("other_label", "Other")),
        )
    elif act == "log_transform":
        return log_transform(
            df=df,
            column=params.get("column", ""),
            base=params.get("base", "log1p"),
        )
    elif act == "add_missing_indicator":
        return add_missing_indicator(
            df=df,
            column=params.get("column", ""),
            suffix=str(params.get("suffix", "_is_missing")),
        )
    elif act == "extract_datetime_parts":
        return extract_datetime_parts(
            df=df,
            column=params.get("column", ""),
            parts=params.get("parts"),
        )
    else:
        raise ValueError(f"Unknown cleaning action type: '{action_type}'.")


def generate_cleaning_pipeline_script(action_log: List[Dict[str, Any]], dataset_name: str = "dataset.csv") -> str:
    """
    Generate a clean, reproducible Python (pandas/numpy) script reflecting the applied cleaning steps.
    """
    lines = [
        "# Reproducible OpenDataLens Data Cleaning Pipeline",
        "import numpy as np",
        "import pandas as pd",
        "",
        f"df = pd.read_csv({repr(dataset_name)})",
        "",
    ]
    if not action_log:
        lines.append("# No cleaning transformations have been applied yet.")
        lines.append("print(df.shape)")
        return "\n".join(lines) + "\n"

    for idx, entry in enumerate(action_log, start=1):
        act = (entry.get("action_type") or "").lower().strip()
        p = entry.get("params") or {}
        raw_summary = entry.get("summary") or act
        summary = " ".join(str(raw_summary).splitlines()).strip()
        lines.append(f"# Step {idx}: {summary}")
        col = p.get("column", "")
        if act == "impute_missing":
            strat = (p.get("strategy") or "median").lower()
            if strat == "drop":
                lines.append(f"df = df.dropna(subset=[{repr(col)}]).reset_index(drop=True)")
            elif strat in {"median", "mean"}:
                lines.append(f"df[{repr(col)}] = df[{repr(col)}].fillna(df[{repr(col)}].{strat}())")
            elif strat == "mode":
                lines.append(f"df[{repr(col)}] = df[{repr(col)}].fillna(df[{repr(col)}].mode().iloc[0])")
            else:
                lines.append(f"df[{repr(col)}] = df[{repr(col)}].fillna({repr(p.get('constant_value', 0))})")
        elif act == "remove_duplicates":
            subset = p.get("subset")
            keep = repr(p.get("keep", "first"))
            if subset:
                lines.append(f"df = df.drop_duplicates(subset={repr(subset)}, keep={keep}).reset_index(drop=True)")
            else:
                lines.append(f"df = df.drop_duplicates(keep={keep}).reset_index(drop=True)")
        elif act == "rename_column":
            old_n = p.get("old_name") or col
            new_n = p.get("new_name", "")
            lines.append(f"df = df.rename(columns={{{repr(old_n)}: {repr(new_n)}}})")
        elif act == "drop_columns":
            lines.append(f"df = df.drop(columns={repr(p.get('columns', []))})")
        elif act == "convert_dtype":
            target = (p.get("target_dtype") or "numeric").lower()
            if target in {"numeric", "float", "number"}:
                lines.append(f"df[{repr(col)}] = pd.to_numeric(df[{repr(col)}], errors='coerce')")
            elif target in {"int", "integer"}:
                lines.append(f"df[{repr(col)}] = pd.to_numeric(df[{repr(col)}], errors='coerce').round().astype('Int64')")
            elif target in {"datetime", "date"}:
                lines.append(f"df[{repr(col)}] = pd.to_datetime(df[{repr(col)}], errors='coerce', format='mixed')")
            else:
                lines.append(f"# Convert {repr(col)} to {target} (via OpenDataLens convert_column_dtype)")
        elif act == "clip_outliers":
            lq = float(p.get("lower_quantile", 0.01))
            uq = float(p.get("upper_quantile", 0.99))
            lines.append(f"df[{repr(col)}] = df[{repr(col)}].clip(lower=df[{repr(col)}].quantile({lq}), upper=df[{repr(col)}].quantile({uq}))")
        elif act == "normalize_text":
            lines.append(f"_mask = df[{repr(col)}].notna()")
            lines.append(f"df.loc[_mask, {repr(col)}] = df.loc[_mask, {repr(col)}].astype(str).str.strip().str.lower()")
        elif act == "log_transform":
            fn_name = "np.log10" if p.get("base") == "log10" else "np.log1p"
            lines.append(f"df[{repr(col)}] = {fn_name}(df[{repr(col)}].astype(float))")
        elif act == "add_missing_indicator":
            suf = str(p.get("suffix", "_is_missing"))
            lines.append(f"df[{repr(str(col) + suf)}] = df[{repr(col)}].isna().astype(int)")
        elif act in {"sort_rows", "sort"}:
            lines.append(f"df = df.sort_values(by={repr(col)}, ascending={bool(p.get('ascending', True))}).reset_index(drop=True)")
        elif act == "filter_rows":
            lines.append(f"# Filtered {repr(col)} {p.get('operator', '==')} {repr(p.get('value'))}")
        else:
            lines.append(f"# Applied {act}: {summary}")
        lines.append("")

    lines.append("print('Cleaned shape:', df.shape)")
    return "\n".join(lines) + "\n"
