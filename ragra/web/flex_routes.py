"""The Flex tab, and the three calls the phone app makes.

/flex/app/* carry no session cookie, so they are exempt from CSRF: account and
link are authorised by a one-time code, sync by the phone's token.
"""

from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone

from fastapi import Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse

from ragra import flex
from ragra.db.connection import connect_closing

_MAX_BODY = 3 * 1024 * 1024
_BAD_CODE = "This link has expired. Open Ragra and tap Connect Flex again."


async def _json_body(request: Request) -> dict | None:
    body = bytearray()
    async for chunk in request.stream():
        body += chunk
        if len(body) > _MAX_BODY:
            return None
    try:
        parsed = json.loads(bytes(body))
    except ValueError:
        return None
    return parsed if isinstance(parsed, dict) else None


def register(app, templates, db_path, acting_user) -> None:
    def render(request: Request, user_id: int, conn):
        state = flex.account(conn, user_id=user_id)
        recent = (datetime.now(timezone.utc) - timedelta(days=2)).isoformat()
        return templates.TemplateResponse(
            request, "flex.html", {**state, "recent": recent},
            headers={"Cache-Control": "no-store"},
        )

    @app.get("/flex", response_class=HTMLResponse)
    def flex_page(request: Request):
        with connect_closing(db_path) as conn:
            return render(request, acting_user(conn, request), conn)

    @app.post("/flex/connect")
    def flex_connect(request: Request):
        """The code the Connect Flex button passes to the app."""
        with connect_closing(db_path) as conn:
            code = flex.new_code(conn, user_id=acting_user(conn, request))
        return JSONResponse({"code": code}, headers={"Cache-Control": "no-store"})

    @app.post("/flex/delete")
    def flex_delete(request: Request):
        with connect_closing(db_path) as conn:
            flex.forget(conn, user_id=acting_user(conn, request))
        return RedirectResponse("/flex", status_code=303)

    @app.post("/flex/app/account")
    async def flex_app_account(request: Request):
        """Lets the app show whose account it is about to link."""
        body = await _json_body(request)
        code = str((body or {}).get("code", ""))

        def look():
            with connect_closing(db_path) as conn:
                return flex.code_owner(conn, code=code)

        owner = await run_in_threadpool(look)
        if owner is None:
            return JSONResponse({"error": _BAD_CODE}, status_code=401)
        return JSONResponse({"account": owner})

    @app.post("/flex/app/link")
    async def flex_app_link(request: Request):
        body = await _json_body(request)
        code = str((body or {}).get("code", ""))

        def swap():
            with connect_closing(db_path) as conn:
                return flex.link(conn, code=code)

        token = await run_in_threadpool(swap)
        if token is None:
            return JSONResponse({"error": _BAD_CODE}, status_code=401)
        return JSONResponse({"token": token})

    @app.post("/flex/app/sync")
    async def flex_app_sync(request: Request):
        token = request.headers.get("authorization", "").removeprefix("Bearer ").strip()
        body = await _json_body(request)

        def store():
            with connect_closing(db_path) as conn:
                user_id = flex.user_for_token(conn, token=token) if token else None
                if user_id is None:
                    return JSONResponse({"error": "This phone is no longer linked."}, status_code=401)
                if body is None:
                    return JSONResponse({"error": "Could not read the request."}, status_code=400)
                marks = flex.parse_marks(str(body.get("marks") or ""))
                transcript = flex.parse_transcript(str(body.get("transcript") or ""))
                if marks is None and transcript is None:
                    return JSONResponse({"error": "Flex page layout not recognised."}, status_code=422)
                now = datetime.now(timezone.utc)
                old = flex.account(conn, user_id=user_id)["data"]
                data, updates = flex.merge(old, marks, transcript, now=now)
                flex.save(conn, user_id=user_id, data=data, now=now)
                return JSONResponse({
                    "updates": updates,
                    "marks": marks is not None,
                    "transcript": transcript is not None,
                })

        return await run_in_threadpool(store)
