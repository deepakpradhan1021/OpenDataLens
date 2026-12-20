"""
Report Generation and Artifact Export Routes for OpenDataLens.
Supports multi-format executive exports: PDF, Excel (.xlsx), HTML, JSON, Markdown, CSV, and Scikit-learn Pipeline (.joblib).
"""

import io
from typing import Optional, List
from fastapi import APIRouter, HTTPException, Response, Query, Header
from fastapi.responses import StreamingResponse, PlainTextResponse, HTMLResponse
import pandas as pd

from backend.api.session_store import store
from backend.api.security import safe_content_disposition
from core.report_generator import (
    generate_pdf_report,
    generate_html_report,
    generate_json_report,
    generate_markdown_report,
    export_model_pipeline_bytes,
    generate_excel_workbook,
    generate_project_state_json,
    _sanitize_excel_df,
)
from core.evaluator import get_best_model_summary
from core.audit_logger import audit_logger, AuditEventType

router = APIRouter(prefix="/reports", tags=["Reports"])


def _get_report_context(session_id: str):
    session = store.get_or_create_session(session_id)
    df = store.get_dataset(session_id)
    dataset_meta = session.get("metadata")
    quality_summary = session.get("quality_analysis")
    eval_dict = session.get("model_evaluations", {})
    comp_df = session.get("comparison_df")
    ml_meta = session.get("ml_meta", {})
    problem_type = ml_meta.get("problem_type", "classification")
    raw_action_log = store.get_action_log(session_id)
    if raw_action_log:
        from datetime import datetime
        clean_history = [
            {
                "action": item.get("action_type", "Transformation"),
                "column": (item.get("params") or {}).get("column") or (item.get("params") or {}).get("columns", "All"),
                "params": item.get("params") or {},
                "summary": item.get("summary", ""),
                "timestamp": datetime.fromtimestamp(item["timestamp"]).isoformat() if isinstance(item.get("timestamp"), (int, float)) else str(item.get("timestamp", "")),
            }
            for item in raw_action_log
        ]
    else:
        clean_history = session.get("clean_history") or store.get_history(session_id).get("history", [])

    if not dataset_meta and df is None:
        raise HTTPException(
            status_code=400,
            detail="No active dataset available in session. Please load or upload a dataset before generating reports."
        )

    # Fallback metadata if only df is present
    if not dataset_meta and df is not None:
        dataset_meta = {
            "name": "Active Dataset",
            "source": "Uploaded Workspace",
            "total_rows": len(df),
            "total_columns": len(df.columns),
            "columns": list(df.columns)
        }

    best_info = None
    if comp_df is not None and not comp_df.empty:
        best_name, primary_metric, best_val = get_best_model_summary(comp_df, problem_type=problem_type)
        best_info = {
            "name": best_name,
            "metric": primary_metric,
            "score": best_val
        }

    return df, dataset_meta, quality_summary, eval_dict, best_info, problem_type, clean_history


@router.get("/pdf")
def download_pdf_report(
    session_id: str = "default",
    sections: Optional[str] = Query(None, description="Comma-separated sections: summary,quality,cleaning,ml,dictionary,sample")
):
    df, dataset_meta, quality_summary, eval_dict, best_info, problem_type, clean_history = _get_report_context(session_id)
    sec_list = [s.strip() for s in sections.split(",")] if sections else None

    pdf_bytes = generate_pdf_report(
        df=df,
        dataset_meta=dataset_meta,
        quality_summary=quality_summary,
        model_evaluations=eval_dict,
        best_model_info=best_info,
        problem_type=problem_type,
        sections=sec_list,
        clean_history=clean_history
    )
    ds_id = dataset_meta.get("id", dataset_meta.get("name", "dataset")).replace(" ", "_")

    audit_logger.record_event(
        event_type=AuditEventType.REPORT_GENERATE,
        actor_category="guest_session",
        action=f"Generated PDF report for dataset '{ds_id}'",
        target_resource=ds_id,
        outcome="success",
        session_id=session_id,
        metadata={"format": "pdf", "size_bytes": len(pdf_bytes)},
    )

    return StreamingResponse(
        io.BytesIO(pdf_bytes),
        media_type="application/pdf",
        headers={"Content-Disposition": safe_content_disposition("OpenDataLens_Report", ds_id, ".pdf")}
    )


@router.get("/preview")
def get_report_preview_data(session_id: str = "default"):
    """
    Returns structured data for the interactive in-browser report preview modal.
    """
    import math
    df, dataset_meta, quality_summary, eval_dict, best_info, problem_type, clean_history = _get_report_context(session_id)

    preview_rows = []
    columns_summary = []
    if df is not None:
        for row in df.head(15).to_dict(orient="records"):
            clean_r = {}
            for k, v in row.items():
                if v is None or pd.isna(v):
                    clean_r[str(k)] = None
                elif hasattr(v, "item"):
                    py_v = v.item()
                    clean_r[str(k)] = None if isinstance(py_v, float) and (math.isnan(py_v) or math.isinf(py_v)) else py_v
                elif isinstance(v, float) and (math.isnan(v) or math.isinf(v)):
                    clean_r[str(k)] = None
                else:
                    clean_r[str(k)] = v
            preview_rows.append(clean_r)
        for col in df.columns:
            columns_summary.append({
                "name": str(col),
                "type": str(df[col].dtype),
                "missing": int(df[col].isna().sum()),
                "unique": int(df[col].nunique())
            })

    return {
        "dataset_meta": dataset_meta,
        "quality_summary": quality_summary or {},
        "clean_history": clean_history,
        "model_evaluations": eval_dict,
        "best_model_info": best_info,
        "problem_type": problem_type,
        "preview_records": preview_rows,
        "columns_summary": columns_summary
    }


@router.get("/html")
def download_html_report(session_id: str = "default", sections: Optional[str] = None):
    df, dataset_meta, quality_summary, eval_dict, best_info, problem_type, clean_history = _get_report_context(session_id)
    sec_list = [s.strip() for s in sections.split(",")] if sections else None

    html_content = generate_html_report(
        dataset_meta=dataset_meta,
        quality_summary=quality_summary,
        model_evaluations=eval_dict,
        best_model_info=best_info,
        problem_type=problem_type,
        clean_history=clean_history,
        sections=sec_list
    )
    ds_id = str(dataset_meta.get("id", "dataset"))
    audit_logger.record_event(
        event_type=AuditEventType.REPORT_GENERATE,
        actor_category="guest_session",
        action=f"Generated HTML report for dataset '{ds_id}'",
        target_resource=ds_id,
        outcome="success",
        session_id=session_id,
        metadata={"format": "html"},
    )
    return Response(
        content=html_content,
        media_type="text/html",
        headers={"Content-Disposition": safe_content_disposition("OpenDataLens_Report", ds_id, ".html")}
    )


@router.get("/json")
def download_json_report(session_id: str = "default"):
    df, dataset_meta, quality_summary, eval_dict, best_info, problem_type, clean_history = _get_report_context(session_id)
    json_content = generate_json_report(
        dataset_meta=dataset_meta,
        quality_summary=quality_summary,
        model_evaluations=eval_dict,
        best_model_info=best_info,
        problem_type=problem_type,
        clean_history=clean_history
    )
    ds_id = str(dataset_meta.get("id", "dataset"))
    return Response(
        content=json_content,
        media_type="application/json",
        headers={"Content-Disposition": safe_content_disposition("OpenDataLens_Report", ds_id, ".json")}
    )


@router.get("/markdown")
def download_markdown_report(session_id: str = "default"):
    df, dataset_meta, quality_summary, eval_dict, best_info, problem_type, clean_history = _get_report_context(session_id)
    md_content = generate_markdown_report(
        dataset_meta=dataset_meta,
        quality_summary=quality_summary,
        model_evaluations=eval_dict,
        best_model_info=best_info,
        problem_type=problem_type,
        clean_history=clean_history
    )
    ds_id = str(dataset_meta.get("id", "dataset"))
    return Response(
        content=md_content,
        media_type="text/markdown",
        headers={"Content-Disposition": safe_content_disposition("OpenDataLens_Report", ds_id, ".md")}
    )


@router.get("/model/{model_key}")
def download_model_joblib(model_key: str, session_id: str = "default"):
    session = store.get_or_create_session(session_id)
    trained_models = session.get("trained_models", {})
    eval_dict = session.get("model_evaluations", {})
    ml_meta = session.get("ml_meta", {})
    dataset_meta = session.get("metadata", {})

    pipeline = trained_models.get(model_key)
    if not pipeline:
        for k, v in eval_dict.items():
            if v.get("model_name") == model_key:
                pipeline = trained_models.get(k)
                model_key = k
                break

    if not pipeline:
        raise HTTPException(
            status_code=404,
            detail=f"Model '{model_key}' not found in trained models. Available: {list(trained_models.keys())}"
        )

    export_meta = {
        "model_name": eval_dict.get(model_key, {}).get("model_name", model_key),
        "problem_type": ml_meta.get("problem_type"),
        "target": ml_meta.get("target_col"),
        "features": ml_meta.get("feature_cols"),
        "scaler": ml_meta.get("scaler"),
        "metrics": eval_dict.get(model_key, {}).get("metrics")
    }

    joblib_bytes = export_model_pipeline_bytes(pipeline, export_meta)
    return StreamingResponse(
        io.BytesIO(joblib_bytes),
        media_type="application/octet-stream",
        headers={"Content-Disposition": safe_content_disposition("opendatalens", f"{model_key}_{dataset_meta.get('id', 'model')}", ".joblib")}
    )


def _export_csv_response(session_id: str, sanitize_formulas: bool) -> StreamingResponse:
    df = store.get_dataset(session_id)
    dataset_meta = store.get_metadata(session_id) or {}
    if df is None:
        raise HTTPException(status_code=404, detail="No active dataset to export.")

    export_df = _sanitize_excel_df(df) if sanitize_formulas else df
    csv_data = export_df.to_csv(index=False).encode("utf-8")
    ds_name = dataset_meta.get("id", dataset_meta.get("name", "dataset")).replace(" ", "_")

    return StreamingResponse(
        io.BytesIO(csv_data),
        media_type="text/csv",
        headers={"Content-Disposition": safe_content_disposition("opendatalens", ds_name, ".csv")}
    )


@router.get("/csv")
def download_dataset_csv(session_id: str = "default"):
    return _export_csv_response(session_id=session_id, sanitize_formulas=True)


@router.get("/dataset-csv")
def download_raw_dataset_csv(session_id: str = "default"):
    return _export_csv_response(session_id=session_id, sanitize_formulas=False)


@router.get("/excel")
def download_excel_report(session_id: str = "default"):
    df, dataset_meta, quality_summary, eval_dict, best_info, problem_type, clean_history = _get_report_context(session_id)

    excel_bytes = generate_excel_workbook(
        df=df,
        dataset_meta=dataset_meta,
        quality_summary=quality_summary,
        model_evaluations=eval_dict,
        best_model_info=best_info,
        problem_type=problem_type,
        clean_history=clean_history
    )
    ds_id = dataset_meta.get("id", dataset_meta.get("name", "dataset")).replace(" ", "_")

    return StreamingResponse(
        io.BytesIO(excel_bytes),
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": safe_content_disposition("OpenDataLens_Dossier", ds_id, ".xlsx")}
    )


@router.get("/project-state")
def download_project_state(session_id: str = "default"):
    session = store.get_or_create_session(session_id)
    dataset_meta = session.get("metadata") or {}
    json_str = generate_project_state_json(session)

    return Response(
        content=json_str,
        media_type="application/json",
        headers={"Content-Disposition": safe_content_disposition("OpenDataLens_Project", str(dataset_meta.get("id", "workspace")), ".json")}
    )
