"""Bulk onsite reading imports with resumable worker processing."""
from fastapi import APIRouter, Depends

from core.access import allow
from core.db import transaction
from domain import reading_import
from domain.reading_import import ReadingImportRequest

router = APIRouter(tags=["Bulk reading import"])


@router.post("/revisions/{revision}/reading-imports", status_code=202)
def create_import(revision: str, body: ReadingImportRequest,
                  _actor=Depends(allow("operator", "admin"))):
    with transaction() as conn:
        created = reading_import.create(conn, revision, body)
        return {"import_id": created["import_id"], "job": created["job"],
                "expected": created["expected"]}


@router.get("/reading-imports/{import_id}")
def import_status(import_id: int, _actor=Depends(allow())):
    with transaction() as conn:
        header = reading_import.get(conn, import_id)
        progress = reading_import.progress(conn, import_id)
        return {"import": header, "progress": progress}
