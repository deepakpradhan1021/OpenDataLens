"""
Projects Management Routes for OpenDataLens (Production Hardened)
Enables users to save, list, restore, export, and delete workspace sessions
with strict guest-session isolation and path-traversal prevention.
"""

from typing import Optional
import os
import logging
from pydantic import BaseModel, Field
from fastapi import APIRouter, HTTPException, UploadFile, File, Response, Query, Header
from fastapi.responses import StreamingResponse
from starlette.concurrency import run_in_threadpool
import io

MAX_BUNDLE_UPLOAD_BYTES = 25 * 1024 * 1024  # 25 MB limit

logger = logging.getLogger("OpenDataLens.Projects")

from core.project_store import (
    list_projects,
    get_project,
    save_project,
    load_project,
    delete_project,
    rename_project,
    duplicate_project,
    export_project_bundle,
    import_project_bundle
)
from core.audit_logger import audit_logger, AuditEventType
from backend.api.security import safe_content_disposition

router = APIRouter(prefix="/projects", tags=["Projects"])


class SaveProjectRequest(BaseModel):
    name: str = Field(..., description="Project name")
    description: Optional[str] = Field("", description="Project description or notes")
    session_id: str = Field(..., description="Active workspace session ID")
    project_id: Optional[str] = Field(None, description="Optional ID to overwrite existing project")


class LoadProjectRequest(BaseModel):
    session_id: str = Field(..., description="Target session ID to restore project into")


class RenameProjectRequest(BaseModel):
    name: str = Field(..., min_length=1, max_length=120)
    description: Optional[str] = None
    session_id: Optional[str] = None


class DuplicateProjectRequest(BaseModel):
    name: Optional[str] = None
    session_id: Optional[str] = None


def _handle_project_error(e: Exception):
    err_str = str(e)
    if "tampered" in err_str.lower() or "signature" in err_str.lower() or "untrusted" in err_str.lower():
        raise HTTPException(status_code=401, detail=err_str)
    raise HTTPException(status_code=400, detail=err_str)


@router.get("")
def get_all_projects(
    session_id: Optional[str] = Query(None),
    q: Optional[str] = Query(None, description="Optional case-insensitive project search filter"),
    x_session_id: Optional[str] = Header(None, alias="X-Session-ID")
):
    """
    List all saved projects scoped strictly to the caller's workspace session.
    Protects against cross-user enumeration.
    """
    sid = x_session_id or session_id
    if not sid:
        return {"projects": []}
    try:
        return {"projects": list_projects(session_id=sid, query=q)}
    except ValueError as e:
        _handle_project_error(e)


@router.post("/save")
def save_current_project(req: SaveProjectRequest):
    """Save the active workspace as a project."""
    try:
        project = save_project(
            session_id=req.session_id,
            name=req.name,
            description=req.description or "",
            project_id=req.project_id
        )
        audit_logger.record_event(
            event_type=AuditEventType.PROJECT_CREATE,
            actor_category="guest_session",
            action=f"Saved project '{req.name}'",
            target_resource=project.get("id"),
            outcome="success",
            session_id=req.session_id,
            metadata={"name": req.name},
        )
        return {"status": "success", "project": project}
    except ValueError as e:
        _handle_project_error(e)
    except Exception as e:
        logger.error(f"Failed to save project: {e}")
        is_prod = os.getenv("ENVIRONMENT", "production").lower() == "production"
        msg = "Failed to save project due to an internal storage error." if is_prod else f"Failed to save project: {str(e)}"
        raise HTTPException(status_code=500, detail=msg)


@router.get("/{project_id}")
def get_project_details(
    project_id: str,
    session_id: Optional[str] = Query(None),
    x_session_id: Optional[str] = Header(None, alias="X-Session-ID")
):
    """Get project metadata if owned by caller session."""
    sid = x_session_id or session_id
    if not sid:
        raise HTTPException(status_code=401, detail="Session identity required.")
    try:
        proj = get_project(project_id, session_id=sid)
    except ValueError as e:
        _handle_project_error(e)

    if not proj:
        raise HTTPException(status_code=404, detail="Project not found or access denied.")
    safe_proj = {k: v for k, v in proj.items() if k != "owner_session_id"}
    return safe_proj


@router.patch("/{project_id}")
def update_project_metadata(
    project_id: str,
    req: RenameProjectRequest,
    session_id: Optional[str] = Query(None),
    x_session_id: Optional[str] = Header(None, alias="X-Session-ID"),
):
    """Rename or update description of a saved project owned by caller session."""
    sid = x_session_id or req.session_id or session_id
    if not sid:
        raise HTTPException(status_code=401, detail="Session identity required.")
    try:
        updated = rename_project(project_id, name=req.name, description=req.description, session_id=sid)
        return {"status": "success", "project": updated}
    except ValueError as e:
        if "not found" in str(e).lower() or "access denied" in str(e).lower():
            raise HTTPException(status_code=404, detail=str(e))
        _handle_project_error(e)


@router.post("/{project_id}/duplicate")
def clone_saved_project(
    project_id: str,
    req: Optional[DuplicateProjectRequest] = None,
    session_id: Optional[str] = Query(None),
    x_session_id: Optional[str] = Header(None, alias="X-Session-ID"),
):
    """Duplicate a saved project and its underlying dataset snapshot cleanly."""
    sid = x_session_id or (req.session_id if req else None) or session_id
    if not sid:
        raise HTTPException(status_code=401, detail="Session identity required.")
    try:
        cloned = duplicate_project(project_id, new_name=(req.name if req else None), session_id=sid)
        return {"status": "success", "project": cloned}
    except ValueError as e:
        if "not found" in str(e).lower() or "access denied" in str(e).lower():
            raise HTTPException(status_code=404, detail=str(e))
        _handle_project_error(e)


@router.post("/{project_id}/load")
def restore_project(project_id: str, req: LoadProjectRequest):
    """Restore a saved project into the active workspace."""
    try:
        result = load_project(project_id=project_id, session_id=req.session_id)
        return {"status": "success", "result": result}
    except ValueError as e:
        if "access denied" in str(e).lower() or "not found" in str(e).lower():
            raise HTTPException(status_code=404, detail=str(e))
        _handle_project_error(e)
    except Exception as e:
        logger.error(f"Failed to restore project: {e}")
        is_prod = os.getenv("ENVIRONMENT", "production").lower() == "production"
        msg = "Failed to restore project due to an internal error." if is_prod else f"Failed to restore project: {str(e)}"
        raise HTTPException(status_code=500, detail=msg)


@router.delete("/{project_id}")
def remove_project(
    project_id: str,
    session_id: Optional[str] = Query(None),
    x_session_id: Optional[str] = Header(None, alias="X-Session-ID")
):
    """Delete a saved project after verifying session ownership."""
    sid = x_session_id or session_id
    if not sid:
        raise HTTPException(status_code=401, detail="Session identity required.")
    try:
        success = delete_project(project_id, session_id=sid)
    except ValueError as e:
        _handle_project_error(e)

    if not success:
        raise HTTPException(status_code=404, detail="Project not found, already deleted, or access denied.")
    audit_logger.record_event(
        event_type=AuditEventType.PROJECT_DELETE,
        actor_category="guest_session",
        action=f"Deleted project '{project_id}'",
        target_resource=project_id,
        outcome="success",
        session_id=sid,
    )
    return {"status": "success", "message": f"Project '{project_id}' deleted."}


@router.get("/{project_id}/bundle")
def download_bundle(
    project_id: str,
    session_id: Optional[str] = Query(None),
    x_session_id: Optional[str] = Header(None, alias="X-Session-ID")
):
    """Download project archive (.odl) after ownership verification."""
    sid = x_session_id or session_id
    if not sid:
        raise HTTPException(status_code=401, detail="Session identity required.")
    try:
        bundle_bytes = export_project_bundle(project_id, session_id=sid)
        return StreamingResponse(
            io.BytesIO(bundle_bytes),
            media_type="application/zip",
            headers={"Content-Disposition": safe_content_disposition("project", project_id[:8], ".odl")}
        )
    except ValueError as e:
        if "not found" in str(e).lower() or "access denied" in str(e).lower():
            raise HTTPException(status_code=404, detail=str(e))
        _handle_project_error(e)
    except Exception as e:
        logger.error(f"Failed to bundle project {project_id}: {e}")
        is_prod = os.getenv("ENVIRONMENT", "production").lower() == "production"
        msg = "Failed to package project bundle due to an internal storage error." if is_prod else f"Failed to bundle project: {str(e)}"
        raise HTTPException(status_code=500, detail=msg)


@router.post("/import")
async def import_bundle(
    file: UploadFile = File(...),
    session_id: Optional[str] = Query(None),
    x_session_id: Optional[str] = Header(None, alias="X-Session-ID")
):
    """Import an uploaded .odl bundle with streaming size bounds and traversal defense."""
    sid = x_session_id or session_id
    if not sid or len(sid) < 8:
        raise HTTPException(status_code=400, detail="Valid session ID (8+ chars) required to import project bundle.")
    try:
        chunks = []
        total_read = 0
        while True:
            chunk = await file.read(1024 * 1024)
            if not chunk:
                break
            total_read += len(chunk)
            if total_read > MAX_BUNDLE_UPLOAD_BYTES:
                raise HTTPException(
                    status_code=413,
                    detail="Uploaded project bundle exceeds the maximum 25 MB limit."
                )
            chunks.append(chunk)
        content = b"".join(chunks)
        res = await run_in_threadpool(import_project_bundle, content, sid)
        return {"status": "success", "project": res}
    except HTTPException:
        raise
    except ValueError as e:
        _handle_project_error(e)
    except Exception as e:
        logger.error(f"Failed to import project bundle: {e}")
        is_prod = os.getenv("ENVIRONMENT", "production").lower() == "production"
        msg = "Failed to import project bundle due to an internal error." if is_prod else f"Failed to import project bundle: {str(e)}"
        raise HTTPException(status_code=500, detail=msg)
