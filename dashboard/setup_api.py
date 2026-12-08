"""The routes of the "New Project" wizard's setup: each press of the page is one call of the setup service, and each
refusal of the service a status and a body the page shows beside the button. No answer holds a secret or an
uploaded byte."""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from starlette.requests import Request
from starlette.responses import JSONResponse
from starlette.routing import Route

from dashboard.project_create_payload import existing_projects
from orchestrator.setup.service import SetupRefused
from orchestrator.setup.uploads import MAX_UPLOAD

STATUS = {"validation_failed": 400, "busy": 409, "project_exists": 409, "repo_exists": 409,
          "env_var_conflict": 409, "state": 409, "no_setup": 404, "upload": 400, "write": 400}
TOO_LARGE = {"error": "upload", "text": "larger than 10 MB"}
SCALAR_FIELDS = ("test_all", "test_one", "lint", "build", "notes", "bug_branch", "task_branch", "run_app", "plans",
                 "commit", "owns", "base_layer")
LIST_FIELDS = ("bug_types", "build_env", "traps")


class _BadBody(Exception):
    """The body is not a JSON object."""


class _BadShape(Exception):
    """`field` is not of its shape; str(e) says how."""

    def __init__(self, field: str, text: str) -> None:
        super().__init__(text)
        self.field = field


async def _object(request: Request) -> dict:
    try:
        body = json.loads(await request.body())
    except ValueError:
        raise _BadBody from None
    if not isinstance(body, dict):
        raise _BadBody
    return body


def _strings(value: Any) -> bool:
    return isinstance(value, list) and all(isinstance(item, str) for item in value)


def checked_fields(fields: Any) -> dict:
    """The operator's fields as the service stores them: only the shape's keys, a missing `why` as ""."""
    if not isinstance(fields, dict):
        raise _BadShape("fields", "must be an object")
    out: dict = {}
    for key in SCALAR_FIELDS:
        if key in fields:
            if not isinstance(fields[key], str):
                raise _BadShape("fields", f"{key} must be a string")
            out[key] = fields[key]
    for key in LIST_FIELDS:
        if key in fields:
            if not _strings(fields[key]):
                raise _BadShape("fields", f"{key} must be a list of strings")
            out[key] = fields[key]
    if "required_files" in fields:
        items = fields["required_files"]
        if not isinstance(items, list) or not all(
                isinstance(item, dict) and isinstance(item.get("path"), str) and isinstance(item.get("why", ""), str)
                for item in items):
            raise _BadShape("fields", "required_files must be a list of objects with a string path and a string why")
        out["required_files"] = [{"path": item["path"], "why": item.get("why", "")} for item in items]
    return out


def _build_values(body: dict) -> dict[str, str]:
    values = body.get("build_values", {})
    if not isinstance(values, dict) or not all(isinstance(v, str) for v in values.values()):
        raise _BadShape("build_values", "must be an object of strings")
    return values


async def _upload_body(request: Request) -> bytes | None:
    """The raw body, or None as soon as it is larger than MAX_UPLOAD."""
    length = request.headers.get("content-length")
    if length is not None and length.isdigit() and int(length) > MAX_UPLOAD:
        return None
    body = bytearray()
    async for chunk in request.stream():
        body += chunk
        if len(body) > MAX_UPLOAD:
            return None
    return bytes(body)


def build_setup_routes(service: Any, *, config_dir: Path, global_chat_id: str) -> list[Route]:

    def answered(handler):
        async def route(request: Request) -> JSONResponse:
            try:
                return await handler(request)
            except SetupRefused as e:
                return JSONResponse({"error": e.code, **e.detail}, status_code=STATUS[e.code])
            except _BadBody:
                return JSONResponse({"error": "invalid_json"}, status_code=400)
            except _BadShape as e:
                return JSONResponse({"error": "validation_failed", "fields": {e.field: str(e)}}, status_code=400)
        return route

    @answered
    async def get_setup(request: Request) -> JSONResponse:
        return JSONResponse({"setup": service.view(),
                             "projects": existing_projects(config_dir, global_chat_id=global_chat_id)})

    @answered
    async def start(request: Request) -> JSONResponse:
        return JSONResponse({"setup": await service.start(await _object(request))}, status_code=202)

    @answered
    async def retry(request: Request) -> JSONResponse:
        return JSONResponse({"setup": await service.retry()}, status_code=202)

    @answered
    async def redraft(request: Request) -> JSONResponse:
        return JSONResponse({"setup": await service.redraft()}, status_code=202)

    @answered
    async def save_fields(request: Request) -> JSONResponse:
        fields = checked_fields((await _object(request)).get("fields"))
        return JSONResponse({"setup": service.save_fields(fields)})

    @answered
    async def upload(request: Request) -> JSONResponse:
        body = await _upload_body(request)
        if body is None:
            return JSONResponse(TOO_LARGE, status_code=413)
        return JSONResponse({"setup": await service.upload(request.query_params.get("path", ""), body)})

    @answered
    async def preview(request: Request) -> JSONResponse:
        return JSONResponse(service.preview())

    @answered
    async def write(request: Request) -> JSONResponse:
        return JSONResponse({"setup": await service.write(_build_values(await _object(request)))})

    @answered
    async def discard(request: Request) -> JSONResponse:
        await service.discard()
        return JSONResponse({"setup": None})

    @answered
    async def close(request: Request) -> JSONResponse:
        service.close()
        return JSONResponse({"setup": None})

    return [
        Route("/api/projects/setup", get_setup, methods=["GET"]),
        Route("/api/projects/setup", start, methods=["POST"]),
        Route("/api/projects/setup/retry", retry, methods=["POST"]),
        Route("/api/projects/setup/redraft", redraft, methods=["POST"]),
        Route("/api/projects/setup/fields", save_fields, methods=["PUT"]),
        Route("/api/projects/setup/upload", upload, methods=["PUT"]),
        Route("/api/projects/setup/preview", preview, methods=["GET"]),
        Route("/api/projects/setup/write", write, methods=["POST"]),
        Route("/api/projects/setup/discard", discard, methods=["POST"]),
        Route("/api/projects/setup/close", close, methods=["POST"]),
    ]
