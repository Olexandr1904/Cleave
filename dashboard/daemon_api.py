"""The daemon's own dashboard routes: the Auto/Manual toggle (auto makes the skill runs unattended) and the sidebar's
status line, counted on the skill runs."""
from __future__ import annotations

from collections.abc import Callable
from typing import Any

from starlette.requests import Request
from starlette.responses import JSONResponse
from starlette.routing import Route

from orchestrator.skillflow.models import PARKED_STATES, QUEUE_STATES


def _error(message: str) -> JSONResponse:
    """The shape the dashboard's actions.js reads, as the staged action routes answered."""
    return JSONResponse({"status": "error", "message": message}, status_code=400)


def build_daemon_routes(mode_handler: Any, runs: Callable[[], list], event_bus: Any | None = None) -> list[Route]:
    """`runs`: the skill runs not ended. /api/daemon/status counts as active those the runner works or queues
    (QUEUE_STATES) and as blocked those parked for the operator (PARKED_STATES)."""

    async def set_mode(request: Request) -> JSONResponse:
        try:
            body = await request.json()
        except Exception:
            return _error("Invalid JSON body")
        mode = body.get("mode", "") if isinstance(body, dict) else ""
        try:
            mode_handler.set_mode(mode)
        except ValueError as e:
            return _error(str(e))
        if event_bus:
            event_bus.emit("mode_changed", f"Mode set to {mode} via dashboard", data={"mode": mode})
        return JSONResponse({"status": "ok", "mode": mode})

    async def daemon_status(request: Request) -> JSONResponse:
        states = [run.state for run in runs()]
        return JSONResponse({
            "mode": mode_handler.get_mode(),
            "active": sum(state in QUEUE_STATES for state in states),
            "blocked": sum(state in PARKED_STATES for state in states),
        })

    return [
        Route("/api/daemon/mode", set_mode, methods=["POST"]),
        Route("/api/daemon/status", daemon_status, methods=["GET"]),
    ]
