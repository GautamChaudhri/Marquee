"""Connections to outside services: read, test, save, check. Needs the API key.

No answer carries a secret. A save tests the values again itself and refuses what does not
pass, so the page's disabled button is a convenience, not the guard. Only ``test``,
``save``, and ``check`` reach the outside world; the list reads the database alone.
"""

from __future__ import annotations

from fastapi import APIRouter, HTTPException, status
from fastapi.responses import JSONResponse

from marquee.api.schemas.connections import (
    ConnectionEntry,
    ConnectionFolder,
    ConnectionList,
    ConnectionRefused,
    ConnectionSaveRequest,
    ConnectionTestRequest,
    ConnectionTestResult,
)
from marquee.api.sessions import Session
from marquee.db.models.connection import KINDS, Connection
from marquee.library import connections

router = APIRouter(tags=["connections"])

_STATUS_WORDS = {
    "connected": "Connected",
    "unreachable": "Unreachable",
    "key_refused": "Key refused",
    "error": "Error",
}


def _folders(raw: object) -> list[ConnectionFolder] | None:
    if not isinstance(raw, list):
        return None
    return [
        ConnectionFolder(path=item["path"], state=item["state"])
        for item in raw
        if isinstance(item, dict)
        and item.get("state") in {"readable", "not_readable", "not_mapped"}
    ]


def _entry(row: Connection) -> ConnectionEntry:
    unreadable = not connections.readable(row)
    return ConnectionEntry(
        id=row.id,
        kind=row.kind,  # type: ignore[arg-type]
        name=row.name,
        address=row.address,
        key_set=True,
        key_hint=row.secret_hint or None,
        personal_key_set=row.extra_secret is not None,
        personal_key_hint=(row.extra_secret_hint or None) if row.extra_secret is not None else None,
        status="key_unreadable" if unreadable else (row.status or "unchecked"),  # type: ignore[arg-type]
        detail=connections.UNREADABLE_DETAIL if unreadable else row.detail,
        checked_at=row.checked_at,
        app_version=row.app_version,
        folders=_folders(row.folders) if row.kind == "radarr" else None,
        env_ignored=connections.env_lines_set(row.kind),
        verify_tls=row.verify_tls,
    )


def _not_set(kind: str) -> ConnectionEntry:
    return ConnectionEntry(
        id=None,
        kind=kind,  # type: ignore[arg-type]
        name=connections.DEFAULT_NAMES[kind],
        address=None,
        key_set=False,
        key_hint=None,
        status="not_set",
        detail=None,
        checked_at=None,
        app_version=None,
        folders=None,
        env_ignored=False,
    )


def _result(outcome: connections.Outcome) -> ConnectionTestResult:
    return ConnectionTestResult(
        status=outcome.status,  # type: ignore[arg-type]
        detail=outcome.detail,
        app_version=outcome.app_version,
        folders=_folders(outcome.folders),
    )


def _refused(outcome: connections.Outcome) -> JSONResponse:
    # The reason says by itself what the status word would ("Radarr refused the API key").
    words = outcome.detail or _STATUS_WORDS.get(outcome.status, outcome.status)
    body = ConnectionRefused(
        detail=f"Not saved. {words}",
        outcome=_result(outcome),
    )
    return JSONResponse(status_code=status.HTTP_409_CONFLICT, content=body.model_dump())


def _unprocessable(exc: connections.ConnectionDetailsError) -> HTTPException:
    return HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(exc))


async def _row(session: Session, connection_id: int) -> Connection:
    row = await session.get(Connection, connection_id)
    if row is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"no connection {connection_id}")
    return row


_REFUSED = {409: {"model": ConnectionRefused, "description": "The test did not pass; not saved"}}


@router.get("/connections")
async def list_connections(session: Session) -> ConnectionList:
    """Every stored connection, and for a kind with none an entry saying ``not_set``.
    Imports a kind once from the environment when it has no row; no outside request."""
    await connections.ensure_all_imported(session)
    items: list[ConnectionEntry] = []
    for kind in KINDS:
        rows = await connections.rows_of(session, kind)
        if rows:
            items.extend(_entry(row) for row in rows)
        else:
            items.append(_not_set(kind))
    return ConnectionList(items=items)


@router.post("/connections/test")
async def test_connection(body: ConnectionTestRequest, session: Session) -> ConnectionTestResult:
    """Test what was typed without saving it. With no key and an ``id``, the stored key is
    used with the typed address. A failed test is an answer, not an HTTP error."""
    try:
        typed = connections.draft(
            body.kind,
            name=None,
            address=body.address,
            secret=body.api_key,
            extra_secret=body.personal_key,
            verify_tls=body.verify_tls,
        )
        outcome = await connections.try_draft(session, typed, body.id)
    except connections.ConnectionDetailsError as exc:
        raise _unprocessable(exc) from None
    except LookupError:
        raise HTTPException(
            status.HTTP_404_NOT_FOUND, f"no {body.kind} connection {body.id}"
        ) from None
    return _result(outcome)


@router.post(
    "/connections",
    status_code=status.HTTP_201_CREATED,
    response_model=ConnectionEntry,
    responses=_REFUSED,
)
async def create_connection(
    body: ConnectionSaveRequest, session: Session
) -> ConnectionEntry | JSONResponse:
    """Save a new connection. The server tests it first and refuses one that fails (409)."""
    try:
        typed = connections.draft(
            body.kind,
            name=body.name,
            address=body.address,
            secret=body.api_key,
            extra_secret=body.personal_key,
            verify_tls=body.verify_tls,
        )
        row, outcome = await connections.create(session, typed)
    except connections.LimitError as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, str(exc)) from None
    except connections.ConnectionDetailsError as exc:
        raise _unprocessable(exc) from None
    if row is None:
        return _refused(outcome)
    return _entry(row)


@router.put("/connections/{connection_id}", response_model=ConnectionEntry, responses=_REFUSED)
async def update_connection(
    connection_id: int, body: ConnectionSaveRequest, session: Session
) -> ConnectionEntry | JSONResponse:
    """Save new values over a connection. No ``api_key`` keeps the stored one. The server
    tests the values first and refuses them if the test fails (409)."""
    existing = await _row(session, connection_id)
    if existing.kind != body.kind:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "The kind cannot change")
    try:
        typed = connections.draft(
            body.kind,
            name=body.name,
            address=body.address,
            secret=body.api_key,
            extra_secret=body.personal_key,
            verify_tls=body.verify_tls,
        )
        row, outcome = await connections.update(session, existing, typed)
    except connections.ConnectionDetailsError as exc:
        raise _unprocessable(exc) from None
    if row is None:
        return _refused(outcome)
    return _entry(row)


@router.post("/connections/{connection_id}/check")
async def check_connection(connection_id: int, session: Session) -> ConnectionEntry:
    """Test the stored connection as it is and record the outcome on it."""
    row = await connections.check(session, await _row(session, connection_id))
    return _entry(row)
