"""
Dataset Ingestion and Exploration Routes for OpenDataLens.
"""

from typing import List, Optional
from fastapi import APIRouter, HTTPException, UploadFile, File, Form, Query, status
from fastapi.responses import JSONResponse
from starlette.concurrency import run_in_threadpool
import pandas as pd
import numpy as np

from backend.api.session_store import store
from core.telemetry import telemetry_collector
from core.audit_logger import audit_logger, AuditEventType
from backend.api.models import (
    CuratedDatasetItem,
    LoadCuratedRequest,
    LoadHFRequest,
    HFDatasetCard,
    DatasetPreviewResponse,
    ColumnSchemaInfo,
    ChartDataRequest,
    ChartDataResponse
)
from core.dataset_loader import (
    get_sample_datasets_list,
    load_curated_dataset,
    search_hf_datasets,
    load_hf_dataset_via_api,
    load_csv_dataset,
    load_uploaded_file
)
from core.quality_analyzer import analyze_data_quality
from core.chart_engine import compute_chart_data

router = APIRouter(prefix="/datasets", tags=["Datasets"])


def build_preview_response(df: pd.DataFrame, meta: dict, session_id: str, limit: int = 50) -> DatasetPreviewResponse:
    cols_info: List[ColumnSchemaInfo] = []
    for col in df.columns:
        s = df[col]
        non_null = int(s.count())
        sample_val = str(s.dropna().iloc[0]) if non_null > 0 else None
        cols_info.append(ColumnSchemaInfo(
            name=col,
            dtype=str(s.dtype),
            non_null_count=non_null,
            null_count=int(s.isna().sum()),
            unique_count=int(s.nunique()),
            sample_value=sample_val
        ))

    # Clean records for JSON compliance (replace NaN, pd.NA, pd.NaT, Infinity with None and unwrap numpy scalars)
    raw_records = df.head(limit).to_dict(orient="records")
    records = []
    for row in raw_records:
        clean_row = {}
        for k, v in row.items():
            if isinstance(v, (list, dict, tuple, set)):
                clean_row[str(k)] = str(v)
            elif pd.isna(v):
                clean_row[str(k)] = None
            elif isinstance(v, (float, np.floating)) and not np.isfinite(float(v)):
                clean_row[str(k)] = None
            elif hasattr(v, "item") and not isinstance(v, (bytes, bytearray, str)):
                val = v.item()
                clean_row[str(k)] = None if (isinstance(val, float) and not np.isfinite(val)) else val
            elif isinstance(v, pd.Timestamp):
                clean_row[str(k)] = v.isoformat()
            else:
                clean_row[str(k)] = v
        records.append(clean_row)

    memory_bytes = int(df.memory_usage(deep=True).sum())
    memory_mb = round(memory_bytes / (1024 * 1024), 2)

    return DatasetPreviewResponse(
        session_id=session_id,
        metadata=meta,
        total_rows=int(df.shape[0]),
        total_cols=int(df.shape[1]),
        memory_mb=memory_mb,
        columns=cols_info,
        records=records
    )


# Backwards compatibility alias
_build_preview_response = build_preview_response


@router.get("/curated", response_model=List[CuratedDatasetItem])
def list_curated():
    return [CuratedDatasetItem(**d) for d in get_sample_datasets_list()]


@router.post("/load-curated", response_model=DatasetPreviewResponse)
async def load_curated(req: LoadCuratedRequest):
    if telemetry_collector.is_memory_critical():
        telemetry_collector.record_event("dataset_processing_failures")
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Server memory is critically constrained (>450 MB). Curated dataset loading temporarily throttled to prevent crash.",
            headers={"Retry-After": "30"},
        )
    try:
        df, meta = await run_in_threadpool(load_curated_dataset, req.dataset_id)
        store.set_dataset(req.session_id, df, meta)
        analysis = await run_in_threadpool(analyze_data_quality, df, meta.get("suggested_target"))
        store.set_quality_analysis(req.session_id, analysis)
        return _build_preview_response(df, meta, req.session_id)
    except Exception as e:
        raise HTTPException(status_code=400, detail=str(e))


@router.get("/search-hf", response_model=List[HFDatasetCard])
def search_hf(query: str = "tabular", limit: int = 9):
    try:
        results = search_hf_datasets(query=query, limit=limit)
        return [HFDatasetCard(**r) for r in results]
    except Exception as e:
        is_prod = os.getenv("ENVIRONMENT", "production").lower() == "production"
        detail = "Failed to query Hugging Face dataset catalog." if is_prod else f"Failed to query Hugging Face API: {str(e)}"
        raise HTTPException(status_code=500, detail=detail)


@router.post("/load-hf", response_model=DatasetPreviewResponse)
async def load_hf(req: LoadHFRequest):
    if telemetry_collector.is_memory_critical():
        telemetry_collector.record_event("dataset_processing_failures")
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Server memory is critically constrained (>450 MB). Hugging Face dataset loading temporarily throttled to prevent crash.",
            headers={"Retry-After": "30"},
        )
    try:
        df, meta = await run_in_threadpool(
            load_hf_dataset_via_api,
            req.dataset_name,
            req.split,
            req.max_rows,
        )
        store.set_dataset(req.session_id, df, meta)
        analysis = await run_in_threadpool(analyze_data_quality, df, meta.get("suggested_target"))
        store.set_quality_analysis(req.session_id, analysis)
        return _build_preview_response(df, meta, req.session_id)
    except Exception as e:
        raise HTTPException(status_code=400, detail=str(e))


MAX_FILE_SIZE_BYTES = 25 * 1024 * 1024  # 25 MB limit
ALLOWED_UPLOAD_EXTENSIONS = (".csv", ".tsv", ".txt", ".xlsx", ".xls", ".json", ".jsonl", ".pdf", ".sql")


@router.post("/upload-file", response_model=DatasetPreviewResponse)
async def upload_file(
    file: UploadFile = File(...),
    session_id: str = Form("default"),
    sheet_name: Optional[str] = Form(None),
):
    """
    Multi-format dataset ingestion endpoint supporting:
    - CSV / TSV (.csv, .tsv, .txt)
    - Excel Workbooks (.xlsx, .xls)
    - JSON / JSON Lines (.json, .jsonl)
    - PDF Document Tables (.pdf)
    - SQL DDL / DML dumps (.sql)
    """
    fn = (file.filename or "").lower().strip()
    if not fn or not any(fn.endswith(ext) for ext in ALLOWED_UPLOAD_EXTENSIONS):
        raise HTTPException(
            status_code=400,
            detail=(
                f"Unsupported file format '{file.filename}'. "
                f"Allowed formats: CSV (.csv), Excel (.xlsx, .xls), JSON (.json), PDF (.pdf), SQL (.sql)."
            )
        )

    chunks = []
    total_read = 0
    while True:
        chunk = await file.read(1024 * 1024)
        if not chunk:
            break
        total_read += len(chunk)
        if total_read > MAX_FILE_SIZE_BYTES:
            raise HTTPException(
                status_code=413,
                detail="Uploaded file exceeds the maximum 25 MB size limit."
            )
        chunks.append(chunk)
    content = b"".join(chunks)
    if len(content) == 0:
        raise HTTPException(
            status_code=400,
            detail=f"The uploaded file '{file.filename}' is empty (0 bytes). Please upload a valid dataset."
        )

    if telemetry_collector.is_memory_critical():
        telemetry_collector.record_event("upload_failures")
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Server memory is critically constrained (>450 MB). File upload temporarily throttled to prevent crash.",
            headers={"Retry-After": "30"},
        )

    try:
        df, meta = await run_in_threadpool(load_uploaded_file, content, file.filename or "upload.csv", None, sheet_name)
        store.set_dataset(session_id, df, meta)
        analysis = await run_in_threadpool(analyze_data_quality, df, meta.get("suggested_target"))
        store.set_quality_analysis(session_id, analysis)
        audit_logger.record_event(
            event_type=AuditEventType.DATASET_UPLOAD,
            actor_category="guest_session",
            action=f"Uploaded dataset '{file.filename}'",
            target_resource=meta.get("id") or file.filename,
            outcome="success",
            session_id=session_id,
            metadata={
                "filename": file.filename,
                "rows": int(len(df)),
                "cols": int(len(df.columns)),
                "size_bytes": len(content),
            },
        )
        return build_preview_response(df, meta, session_id)
    except Exception as e:
        audit_logger.record_event(
            event_type=AuditEventType.DATASET_UPLOAD,
            actor_category="guest_session",
            action=f"Failed dataset upload for '{file.filename}'",
            target_resource=file.filename,
            outcome="failure",
            session_id=session_id,
            metadata={"error": str(e)},
        )
        raise HTTPException(status_code=400, detail=f"Failed to process uploaded file: {str(e)}")


@router.post("/upload-csv", response_model=DatasetPreviewResponse)
async def upload_csv(
    file: UploadFile = File(...),
    session_id: str = Form("default")
):
    return await upload_file(file=file, session_id=session_id)


@router.post("/clear-workspace")
def clear_workspace(session_id: str = Query("default")):
    """Clear all loaded datasets, models, evaluations, and jobs for the active workspace."""
    cleared = store.clear_session(session_id)
    audit_logger.record_event(
        event_type=AuditEventType.DATASET_DELETE,
        actor_category="guest_session",
        action="Cleared workspace and active dataset",
        target_resource=session_id,
        outcome="success",
        session_id=session_id,
    )
    return {
        "status": "cleared",
        "session_id": session_id,
        "cleared": cleared,
        "message": "Workspace successfully cleared and resources released."
    }


@router.get("/active", response_model=DatasetPreviewResponse)
def get_active_dataset(session_id: str = "default", limit: int = Query(50, ge=1, le=500), allow_empty: bool = False):
    df = store.get_dataset(session_id)
    meta = store.get_metadata(session_id)
    if df is None or meta is None:
        if allow_empty:
            return JSONResponse({"active": False, "session_id": session_id, "records": []}, status_code=200)
        raise HTTPException(status_code=404, detail="No active dataset in session. Load or upload a dataset first.")
    return _build_preview_response(df, meta, session_id, limit=limit)


@router.post("/chart-data", response_model=ChartDataResponse)
def get_chart_data(req: ChartDataRequest):
    """
    Computes mathematically rigorous, full-dataset aggregations, binning,
    and statistical relationship insights using Pandas and NumPy.
    """
    df = store.get_dataset(req.session_id)
    if df is None:
        raise HTTPException(
            status_code=404,
            detail="No active dataset found in session. Please load a dataset first."
        )

    res = compute_chart_data(
        df=df,
        chart_type=req.chart_type,
        x_col=req.x_col,
        y_col=req.y_col,
        aggregation=req.aggregation,
        bins=req.bins,
        bin_numeric=req.bin_numeric,
        sort_by=req.sort_by,
        top_n=req.top_n,
        filter_min=req.filter_min,
        filter_max=req.filter_max,
        filter_keyword=req.filter_keyword,
        color_by=req.color_by,
        exclude_nulls=req.exclude_nulls
    )
    return ChartDataResponse(**res)

