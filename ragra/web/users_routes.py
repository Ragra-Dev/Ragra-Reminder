"""The owner's Users page, and the visit counting behind it."""

from __future__ import annotations

import logging

from fastapi import HTTPException, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import HTMLResponse

from ragra import visits
from ragra.db.connection import connect_closing
from ragra.web import sessions

logger = logging.getLogger(__name__)


def register(app, templates, db_path, acting_user, is_owner) -> None:
    def record(request: Request) -> None:
        try:
            with connect_closing(db_path) as conn:
                visits.record(
                    conn, user_id=acting_user(conn, request),
                    device=visits.device_type(request.headers.get("user-agent")),
                )
        except Exception as exc:  # noqa: BLE001 - counting must never break a page
            logger.debug("visit not recorded: %s", type(exc).__name__)

    @app.middleware("http")
    async def _count_visits(request: Request, call_next):
        response = await call_next(request)
        # Only pages a person opened: not background polling, files or prefetches.
        if (
            request.method == "GET"
            and response.status_code == 200
            and sessions.COOKIE_NAME in request.cookies
            and response.headers.get("content-type", "").startswith("text/html")
            and request.headers.get("sec-fetch-dest", "document") == "document"
            and "sec-purpose" not in request.headers
        ):
            await run_in_threadpool(record, request)
        return response

    def viewer_is_owner(request: Request) -> bool:
        try:
            with connect_closing(db_path) as conn:
                return is_owner(conn, acting_user(conn, request))
        except Exception:  # noqa: BLE001 - only hides a link; the page checks for itself
            return False

    templates.env.globals["viewer_is_owner"] = viewer_is_owner

    @app.get("/users", response_class=HTMLResponse)
    def users_page(request: Request):
        with connect_closing(db_path) as conn:
            if not is_owner(conn, acting_user(conn, request)):
                raise HTTPException(status_code=404, detail="Not found")
            data = visits.summary(conn)
        return templates.TemplateResponse(
            request, "users.html", data, headers={"Cache-Control": "no-store"}
        )
