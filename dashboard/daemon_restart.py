"""The dashboard's restart of the daemon. A repo the wizard set up is served only after the daemon starts again: the
restart shuts the daemon down for its supervisor (launchd, systemd) to start it again, and refuses while the config
would not load, while anything is live, or while nothing would start the daemon again. The daemon's start time and
what the skill flow serves since then tell the page when the new daemon answers, and with what."""
from __future__ import annotations

from collections.abc import Awaitable, Callable, Mapping

from starlette.requests import Request
from starlette.responses import JSONResponse
from starlette.routing import Route

UNSUPERVISED = "Nothing would start the daemon again: it is not run by launchd or systemd. Restart it by hand."


def supervised(environ: Mapping[str, str]) -> bool:
    """Whether a supervisor starts the daemon again once it ends: launchd sets XPC_SERVICE_NAME to the job's label for
    the job and its children (a Terminal sets another name), systemd sets INVOCATION_ID."""
    return environ.get("XPC_SERVICE_NAME") == "com.cleave.daemon" or "INVOCATION_ID" in environ


def build_restart_routes(*, live: Callable[[], list[str]], check: Callable[[], Awaitable[dict]],
                         supervised: Callable[[], bool], shutdown: Callable[[], None],
                         started_at: str, served: Callable[[], dict[str, dict]]) -> list[Route]:
    """GET /api/daemon/started and POST /api/daemon/restart. The restart awaits the config check first; from there to
    its answer nothing is awaited, so no work can start between the look at what is live and the shutdown."""

    async def started(request: Request) -> JSONResponse:
        return JSONResponse({"started_at": started_at, "served": served()})

    async def restart(request: Request) -> JSONResponse:
        result = await check()
        if not result.get("success"):
            return JSONResponse({"error": "config", "text": result.get("error"), "file": result.get("file"),
                                 "field": result.get("field")}, status_code=409)
        # No await from here on.
        in_progress = live()
        if in_progress:
            return JSONResponse({"error": "live", "live": in_progress}, status_code=409)
        if not supervised():
            return JSONResponse({"error": "unsupervised", "text": UNSUPERVISED}, status_code=409)
        shutdown()
        return JSONResponse({"restarting": True, "started_at": started_at}, status_code=202)

    return [
        Route("/api/daemon/started", started, methods=["GET"]),
        Route("/api/daemon/restart", restart, methods=["POST"]),
    ]
