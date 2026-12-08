"""List terminals, open revisions, and configure commands."""
from fastapi import APIRouter, Depends

from core.access import allow
from core.db import transaction
from domain import commands, revisions

router = APIRouter(tags=["Voice contract"])


@router.get("/kiosks")
def kiosks(_actor=Depends(allow())):
    with transaction() as conn:
        return conn.execute("SELECT * FROM kiosks ORDER BY code").fetchall()


@router.post("/revisions", status_code=201)
def add(body: revisions.Revision, actor=Depends(allow("operator", "admin"))):
    with transaction() as conn:
        return revisions.add(conn, body, actor["username"])


@router.get("/revisions/{revision}/commands")
def list_commands(revision: str, _actor=Depends(allow())):
    with transaction() as conn:
        revisions.get(conn, revision)
        return conn.execute(
            "SELECT * FROM spoken_commands WHERE revision=%s ORDER BY locale,intent", (revision,),
        ).fetchall()


@router.post("/revisions/{revision}/commands", status_code=201)
def add_command(revision: str, body: commands.Command, _actor=Depends(allow("operator", "admin"))):
    with transaction() as conn:
        return commands.add(conn, revision, body)
