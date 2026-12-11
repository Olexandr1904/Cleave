"""Commit attribution on the dashboard: the daemon-wide default, `git.cleave_attribution` in global.yaml.

A save rewrites only that line of the file's `git:` block (adding it, or the block, when missing) and checks the
result by reading the file back, as the Telegram language's does. Each repo takes its value when the config is
loaded: a save applies from the daemon's next start."""
from __future__ import annotations

from pathlib import Path
from typing import Any

from starlette.requests import Request
from starlette.responses import JSONResponse
from starlette.routing import Route

from dashboard.reviews_api import _cross_site
from dashboard.telegram_language import YamlEditError, set_yaml_value


def build_attribution_routes(global_config: Any, config_dir: str) -> list[Route]:
    """GET and PUT /api/settings/commit-attribution: {"enabled": true | false}."""

    async def get_attribution(request: Request) -> JSONResponse:
        return JSONResponse({"enabled": global_config.cleave_attribution})

    async def put_attribution(request: Request) -> JSONResponse:
        if _cross_site(request):
            return JSONResponse({"error": "cross-site request refused"}, status_code=403)
        try:
            body = await request.json()
        except ValueError:  # not JSON, or not UTF-8
            return JSONResponse({"error": "Invalid JSON body"}, status_code=400)
        enabled = body.get("enabled") if isinstance(body, dict) else None
        if not isinstance(enabled, bool):
            return JSONResponse({"error": "enabled must be true or false"}, status_code=400)
        path = Path(config_dir) / "global.yaml"
        try:
            set_yaml_value(path, "git", "cleave_attribution", enabled, "true" if enabled else "false")
        except YamlEditError as e:
            return JSONResponse({"error": f"{path.name}: {e}"}, status_code=409)
        global_config.cleave_attribution = enabled
        return JSONResponse({"enabled": enabled})

    return [
        Route("/api/settings/commit-attribution", get_attribution, methods=["GET"]),
        Route("/api/settings/commit-attribution", put_attribution, methods=["PUT"]),
    ]
