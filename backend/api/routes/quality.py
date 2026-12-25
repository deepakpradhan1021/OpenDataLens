"""
Data Quality and Diagnostics Routes for OpenDataLens.
"""

from typing import Dict, Any, List, Optional
from fastapi import APIRouter, HTTPException, Query
import pandas as pd
import numpy as np

from backend.api.session_store import store
from backend.api.models import (
    QualityAnalysisResponse,
    QualityRecommendation,
    AutomatedInsightItem,
    CleanActionRequest,
    CleanActionResponse,
    UndoRedoRequest,
    HistoryResponse,
    HistoryItem,
    PreviewCleanRequest,
    PreviewCleanResponse,
    NamedCheckpointCreateRequest,
    NamedCheckpointRestoreRequest,
    NamedCheckpointItem,
    NamedCheckpointsResponse,
)
from backend.api.routes.datasets import build_preview_response
from core.quality_analyzer import analyze_data_quality, generate_quality_recommendations
from core.cleaner import apply_cleaning_action, preview_cleaning_action, generate_cleaning_pipeline_script

router = APIRouter(prefix="/quality", tags=["Quality"])


def _matrix_dict_to_grid(matrix_dict: Optional[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
    """Convert nested {col: {col2: val}} correlation dict into API grid {columns, values}."""
    if not matrix_dict:
        return None
    cols = list(matrix_dict.keys())
    if len(cols) < 2:
        return None
    values = []
    for r in cols:
        row_vals = []
        row_map = matrix_dict.get(r, {})
        for c in cols:
            v = row_map.get(c)
            if v is None or (isinstance(v, float) and (np.isnan(v) or np.isinf(v))):
                row_vals.append(None)
            else:
                row_vals.append(round(float(v), 3))
        values.append(row_vals)
    return {"columns": cols, "values": values}


@router.get("/analysis", response_model=QualityAnalysisResponse)
def get_quality_analysis(
    session_id: str = "default",
    target_col: Optional[str] = Query(None, description="Optional target column for leakage/imbalance prioritization"),
):
    df = store.get_dataset(session_id)
    if df is None:
        raise HTTPException(status_code=404, detail="No active dataset in session. Load or upload a dataset first.")

    analysis = store.get_quality_analysis(session_id)
    if analysis is None or target_col is not None:
        meta = store.get_metadata(session_id) or {}
        effective_target = target_col or meta.get("suggested_target")
        analysis = analyze_data_quality(df, target_col=effective_target)
        if target_col is None:
            store.set_quality_analysis(session_id, analysis)

    raw_recs = generate_quality_recommendations(analysis)
    recommendations = [QualityRecommendation(**r) for r in raw_recs]
    insights = [AutomatedInsightItem(**ins) for ins in analysis.get("automated_insights", [])]

    corr_data = _matrix_dict_to_grid(analysis.get("correlation_matrix"))
    spearman_data = _matrix_dict_to_grid(analysis.get("spearman_matrix"))

    return QualityAnalysisResponse(
        overview=analysis["overview"],
        missing_summary=analysis["missing_values"]["column_summary"],
        column_types=analysis["column_types"],
        numeric_stats=analysis["statistics"]["numeric_stats"],
        categorical_stats=analysis["statistics"]["categorical_stats"],
        recommendations=recommendations,
        correlation_matrix=corr_data,
        spearman_matrix=spearman_data,
        outliers=analysis.get("outliers", {}),
        high_cardinality=analysis.get("high_cardinality", {}),
        categorical_associations=analysis.get("categorical_associations", []),
        automated_insights=insights,
    )


@router.get("/distribution")
def get_column_distribution(
    column: str = Query(..., description="Column name to profile"),
    session_id: str = "default"
):
    df = store.get_dataset(session_id)
    if df is None:
        raise HTTPException(status_code=404, detail="No active dataset in session.")
    if column not in df.columns:
        raise HTTPException(status_code=400, detail=f"Column '{column}' not found in dataset.")

    s = df[column].dropna()
    if s.empty:
        return {"type": "empty", "column": column, "data": []}

    if pd.api.types.is_numeric_dtype(s) and not pd.api.types.is_bool_dtype(s):
        num_s = pd.to_numeric(s, errors="coerce")
        fin_s = num_s[np.isfinite(num_s)]
        if fin_s.empty:
            return {"type": "empty", "column": column, "data": []}
        # Generate histogram bins safely on finite values
        counts, bin_edges = np.histogram(fin_s, bins=min(20, max(5, fin_s.nunique())))
        bins_data = []
        for i in range(len(counts)):
            bins_data.append({
                "bin": f"{bin_edges[i]:.2f} - {bin_edges[i+1]:.2f}",
                "min": round(float(bin_edges[i]), 2),
                "max": round(float(bin_edges[i+1]), 2),
                "count": int(counts[i])
            })
        return {
            "type": "numeric",
            "column": column,
            "min": round(float(fin_s.min()), 2),
            "max": round(float(fin_s.max()), 2),
            "mean": round(float(fin_s.mean()), 2),
            "median": round(float(fin_s.median()), 2),
            "bins": bins_data
        }
    else:
        # Category frequency counts
        top_cats = s.value_counts().head(15)
        cat_data = [
            {"category": str(cat), "count": int(cnt)}
            for cat, cnt in top_cats.items()
        ]
        return {
            "type": "categorical",
            "column": column,
            "unique": int(s.nunique()),
            "categories": cat_data
        }


@router.post("/clean", response_model=CleanActionResponse)
def clean_dataset(req: CleanActionRequest):
    """Apply an interactive data cleaning action, record snapshot in undo stack, and re-profile."""
    df = store.get_dataset(req.session_id)
    if df is None:
        raise HTTPException(status_code=404, detail="No active dataset in session. Load or upload a dataset first.")

    try:
        cleaned_df, action_msg = apply_cleaning_action(df, req.action_type, req.params)
        cp_info = store.push_checkpoint(
            req.session_id,
            cleaned_df,
            action_msg,
            action_spec={"action_type": req.action_type, "params": req.params},
        )
        meta = store.get_metadata(req.session_id) or {}
        analysis = analyze_data_quality(cleaned_df, target_col=meta.get("suggested_target"))
        store.set_quality_analysis(req.session_id, analysis)
        preview = build_preview_response(cleaned_df, meta, req.session_id)

        return CleanActionResponse(
            status="success",
            action=action_msg,
            rows=int(cleaned_df.shape[0]),
            cols=int(cleaned_df.shape[1]),
            can_undo=cp_info["can_undo"],
            can_redo=cp_info["can_redo"],
            preview=preview
        )
    except Exception as e:
        raise HTTPException(status_code=400, detail=str(e))


@router.post("/undo", response_model=CleanActionResponse)
def undo_clean(req: UndoRedoRequest):
    """Undo the last data transformation and restore previous dataset snapshot."""
    res = store.undo_checkpoint(req.session_id)
    if not res:
        raise HTTPException(status_code=400, detail="No further actions to undo.")

    df = store.get_dataset(req.session_id)
    if df is None:
        raise HTTPException(status_code=404, detail="No active dataset found after undo.")

    meta = store.get_metadata(req.session_id) or {}
    analysis = analyze_data_quality(df, target_col=meta.get("suggested_target"))
    store.set_quality_analysis(req.session_id, analysis)
    preview = build_preview_response(df, meta, req.session_id)

    return CleanActionResponse(
        status="success",
        action=res["action"],
        rows=res["rows"],
        cols=res["cols"],
        can_undo=res["can_undo"],
        can_redo=res["can_redo"],
        preview=preview
    )


@router.post("/redo", response_model=CleanActionResponse)
def redo_clean(req: UndoRedoRequest):
    """Redo previously undone data transformation."""
    res = store.redo_checkpoint(req.session_id)
    if not res:
        raise HTTPException(status_code=400, detail="No further actions to redo.")

    df = store.get_dataset(req.session_id)
    if df is None:
        raise HTTPException(status_code=404, detail="No active dataset found after redo.")

    meta = store.get_metadata(req.session_id) or {}
    analysis = analyze_data_quality(df, target_col=meta.get("suggested_target"))
    store.set_quality_analysis(req.session_id, analysis)
    preview = build_preview_response(df, meta, req.session_id)

    return CleanActionResponse(
        status="success",
        action=res["action"],
        rows=res["rows"],
        cols=res["cols"],
        can_undo=res["can_undo"],
        can_redo=res["can_redo"],
        preview=preview
    )


@router.get("/export-pipeline")
def export_cleaning_pipeline(session_id: str = "default"):
    """Export a reproducible Python (pandas/numpy) script reflecting applied cleaning actions."""
    meta = store.get_metadata(session_id) or {}
    dataset_name = meta.get("filename") or meta.get("name") or "dataset.csv"
    action_log = store.get_action_log(session_id)
    script = generate_cleaning_pipeline_script(action_log, dataset_name=dataset_name)
    return {
        "session_id": session_id,
        "step_count": len(action_log),
        "dataset_name": dataset_name,
        "script": script,
    }


@router.get("/history", response_model=HistoryResponse)
def get_clean_history(session_id: str = "default"):
    """Fetch timeline of cleaning transformations and undo/redo state."""
    data = store.get_history(session_id)
    history_items = [HistoryItem(**item) for item in data.get("history", [])]
    return HistoryResponse(
        history=history_items,
        can_undo=data.get("can_undo", False),
        can_redo=data.get("can_redo", False),
        last_action=data.get("last_action")
    )


@router.post("/preview-clean", response_model=PreviewCleanResponse)
def preview_clean_action(req: PreviewCleanRequest):
    """
    Execute a non-destructive dry-run preview of a cleaning transformation.
    Allows users to inspect before-and-after sample records, row counts, and summary.
    """
    df = store.get_dataset(req.session_id)
    if df is None:
        raise HTTPException(status_code=404, detail="No active dataset in session. Load or upload a dataset first.")

    try:
        preview_data = preview_cleaning_action(df, req.action_type, req.params)
        return PreviewCleanResponse(**preview_data)
    except Exception as e:
        raise HTTPException(status_code=400, detail=str(e))


@router.post("/named-checkpoint")
def save_named_checkpoint(req: NamedCheckpointCreateRequest):
    """Save the current dataset state as a named, recoverable checkpoint."""
    df = store.get_dataset(req.session_id)
    if df is None:
        raise HTTPException(status_code=404, detail="No active dataset in session to checkpoint.")

    try:
        result = store.create_named_checkpoint(req.session_id, req.name)
        return {
            "status": "success",
            "message": f"Saved checkpoint '{req.name}' successfully.",
            "checkpoint": result
        }
    except Exception as e:
        raise HTTPException(status_code=400, detail=str(e))


@router.get("/checkpoints", response_model=NamedCheckpointsResponse)
def list_named_checkpoints(session_id: str = "default"):
    """List all saved named checkpoints for the workspace session."""
    cps = store.list_named_checkpoints(session_id)
    items = [NamedCheckpointItem(**c) for c in cps]
    return NamedCheckpointsResponse(checkpoints=items, count=len(items))


@router.post("/restore-checkpoint", response_model=CleanActionResponse)
def restore_named_checkpoint(req: NamedCheckpointRestoreRequest):
    """Restore dataset to a designated named checkpoint."""
    try:
        res = store.restore_named_checkpoint(req.session_id, req.name)
        df = store.get_dataset(req.session_id)
        if df is None:
            raise HTTPException(status_code=404, detail="Dataset not found after restoring checkpoint.")

        analysis = analyze_data_quality(df)
        store.set_quality_analysis(req.session_id, analysis)
        meta = store.get_metadata(req.session_id) or {}
        preview = build_preview_response(df, meta, req.session_id)

        return CleanActionResponse(
            status="success",
            action=res["action"],
            rows=res["rows"],
            cols=res["cols"],
            can_undo=res["can_undo"],
            can_redo=res["can_redo"],
            preview=preview
        )
    except Exception as e:
        raise HTTPException(status_code=400, detail=str(e))


@router.delete("/checkpoints/{name}")
def delete_named_checkpoint(name: str, session_id: str = "default"):
    """Delete a saved checkpoint by name."""
    success = store.delete_named_checkpoint(session_id, name)
    if not success:
        raise HTTPException(status_code=404, detail=f"Checkpoint '{name}' not found.")
    return {"status": "success", "message": f"Deleted checkpoint '{name}'."}
