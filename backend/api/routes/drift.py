"""
Data Drift Detection Route for OpenDataLens.
Compares a reference baseline dataset to a target dataset using PSI,
Kolmogorov-Smirnov statistics, categorical TVD, and schema shift analysis.
"""

from typing import Optional, Dict, Any
from fastapi import APIRouter, HTTPException, Query, UploadFile, File, Form
from starlette.concurrency import run_in_threadpool
from pydantic import BaseModel
import pandas as pd

from backend.api.session_store import store
from core.drift_detector import detect_dataset_drift
from core.dataset_loader import load_uploaded_file, MAX_FILE_SIZE_BYTES, ALLOWED_EXTENSIONS
from core.telemetry import telemetry_collector

router = APIRouter(prefix="/drift", tags=["Data Drift"])


class DriftAnalyzeRequest(BaseModel):
    session_id: str = "default"
    split_ratio: float = 0.5  # Ratio to split active dataset if no target uploaded


@router.get("/analyze")
def analyze_active_dataset_drift(
    session_id: str = "default",
    split_ratio: float = 0.5
):
    """
    Evaluate drift between training reference split and evaluation target split
    or two partitions of the active dataset.
    """
    df = store.get_dataset(session_id)
    if df is None:
        raise HTTPException(status_code=404, detail="No active dataset in session. Load a dataset first.")

    if len(df) < 15:
        raise HTTPException(status_code=400, detail="Dataset must have at least 15 rows to perform statistical drift analysis.")

    session = store.get_session(session_id) or {}
    ml_meta = session.get("ml_meta", {})
    x_train = ml_meta.get("X_train")
    x_test = ml_meta.get("X_test")

    # Prefer exact ML Studio train/test splits when present and not invalidated by cleaning
    if (
        not session.get("ml_stale")
        and x_train is not None
        and x_test is not None
        and isinstance(x_train, pd.DataFrame)
        and isinstance(x_test, pd.DataFrame)
        and len(x_train) >= 5
        and len(x_test) >= 5
    ):
        reference_df = x_train
        target_df = x_test
    else:
        # Default partition: chronologically / by index partition
        split_ratio_clamped = max(0.1, min(0.9, float(split_ratio)))
        split_point = int(len(df) * (1.0 - split_ratio_clamped))
        split_point = max(5, min(split_point, len(df) - 5))
        reference_df = df.iloc[:split_point]
        target_df = df.iloc[split_point:]

    drift_report = detect_dataset_drift(reference_df, target_df)
    return drift_report


@router.post("/compare-csv")
@router.post("/compare-file")
async def compare_target_csv_drift(
    target_file: UploadFile = File(...),
    session_id: str = Form("default")
):
    """
    Compare the currently active workspace dataset (reference) against an uploaded target dataset
    (supports CSV, TSV, Excel, JSON, PDF tables, SQL dumps).
    """
    ref_df = store.get_dataset(session_id)
    if ref_df is None:
        raise HTTPException(
            status_code=404,
            detail="No active reference dataset in workspace. Load or upload a baseline dataset first."
        )

    if telemetry_collector.is_memory_critical():
        raise HTTPException(
            status_code=503,
            detail="Server memory is critically constrained (>450 MB). Upload rejected temporarily.",
            headers={"Retry-After": "30"},
        )

    filename = target_file.filename or "target.csv"
    ext = "." + filename.rsplit(".", 1)[-1].lower() if "." in filename else ""
    if ext not in ALLOWED_EXTENSIONS:
        raise HTTPException(
            status_code=400,
            detail=f"Unsupported file format '{ext or 'unknown'}'. Allowed: {', '.join(sorted(ALLOWED_EXTENSIONS))}",
        )

    chunks = []
    total_bytes = 0
    chunk_size = 1024 * 1024
    while True:
        chunk = await target_file.read(chunk_size)
        if not chunk:
            break
        total_bytes += len(chunk)
        if total_bytes > MAX_FILE_SIZE_BYTES:
            raise HTTPException(
                status_code=413,
                detail="Uploaded target dataset exceeds the 25 MB maximum file limit.",
            )
        chunks.append(chunk)
    content = b"".join(chunks)
    if not content:
        raise HTTPException(status_code=400, detail="Uploaded target dataset file is empty.")

    try:
        target_df, _ = await run_in_threadpool(load_uploaded_file, content, filename)
    except Exception as e:
        raise HTTPException(status_code=400, detail=f"Failed to parse uploaded target file: {str(e)}")

    if len(target_df) < 5:
        raise HTTPException(status_code=400, detail="Target dataset contains insufficient rows (< 5).")

    drift_report = await run_in_threadpool(detect_dataset_drift, ref_df, target_df)
    return drift_report
