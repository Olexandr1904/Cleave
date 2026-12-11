"""Dashboard route for the sidebar's tree: the organizations (projects) and their repos."""
from __future__ import annotations

from collections.abc import Callable, Collection, Mapping

from starlette.requests import Request
from starlette.responses import JSONResponse
from starlette.routing import Route

from config.schemas import LoadedProject
from orchestrator.skillflow.labelfree import is_label_free
from orchestrator.switches import scope_of


def build_tree(projects: Mapping[str, LoadedProject], served: Collection[str], reviewed: Collection[str]) -> dict:
    """The projects and their repos, in config order, each named by its name, else its id. A repo's `tickets` says
    the skill flow serves it (its scope is in `served`), `reviews` that its reviewer is on (in `reviewed`)."""
    return {"orgs": [
        {"id": project_id, "name": project.config.project.name or project_id, "label_free": is_label_free(project),
         "repos": [{"id": repo_id, "name": repo.repo.name or repo_id,
                    "tickets": scope_of(project_id, repo_id) in served,
                    "reviews": scope_of(project_id, repo_id) in reviewed}
                   for repo_id, repo in project.repos.items()]}
        for project_id, project in projects.items()
    ]}


def build_tree_routes(tree: Callable[[], dict]) -> list[Route]:
    async def get_tree(request: Request) -> JSONResponse:
        return JSONResponse(tree())

    return [Route("/api/tree", get_tree, methods=["GET"])]
