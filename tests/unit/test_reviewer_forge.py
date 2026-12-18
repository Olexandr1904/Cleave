# tests/unit/test_reviewer_forge.py
from __future__ import annotations

import json

import httpx
import pytest
import respx

from orchestrator.reviewer import forge_github
from orchestrator.reviewer.forge import ForgeError, forge_error, forge_write


def _status_error(status: int) -> httpx.HTTPStatusError:
    request = httpx.Request("GET", "https://gitlab.example.com/api/v4/x")
    return httpx.HTTPStatusError("Authentication failed tok", request=request,
                                 response=httpx.Response(status, text="body tok", request=request))


@pytest.mark.parametrize("forge, error, text, status, unavailable", [
    ("GitLab", _status_error(401), "GitLab 401", 401, False),
    ("GitHub", _status_error(403), "GitHub 403", 403, False),
    ("GitLab", RuntimeError("GitLab GET /projects/x → 502: body tok"), "GitLab 502", 502, True),
    ("GitHub", RuntimeError("GitHub GET /repos/x → 404: body tok"), "GitHub 404", 404, False),
    ("GitHub", RuntimeError("GraphQL errors tok"), "RuntimeError", None, False),
    ("GitLab", httpx.ReadTimeout("timed out tok"), "ReadTimeout", None, True),
    ("GitLab", httpx.ConnectError("refused tok"), "ConnectError", None, True),
    ("GitLab", ConnectionResetError("reset tok"), "ConnectionResetError", None, True),
    ("GitLab", ValueError("not json tok"), "ValueError", None, False),
])
def test_forge_error_maps_a_failure_without_its_text(forge, error, text, status, unavailable):
    e = forge_error(forge, error)
    assert (str(e), e.status, e.unavailable) == (text, status, unavailable)


def test_status_parsed_from_text():
    assert ForgeError("GitHub 405").status == 405
    assert ForgeError("GitLab 409").status == 409
    assert ForgeError("branch moved").status is None
    assert ForgeError("x", status=422).status == 422


def test_status_needs_a_forge_and_three_digits():
    for text in ("GitHub GraphQL error", "GitHub pagination did not end", "ReadTimeout", "GitHub 4051", "405"):
        assert ForgeError(text).status is None, text


def test_text_is_unchanged():
    assert str(ForgeError("GitHub 502", unavailable=True)) == "GitHub 502"
    assert ForgeError("GitHub 502", unavailable=True).unavailable
    assert not ForgeError("GitHub 404").unavailable


def test_forge_github_reexports_the_error():
    assert forge_github.ForgeError is ForgeError


URL = "https://gitlab.example.com/api/v4/projects/7/pipeline"


@pytest.mark.parametrize("respond, answer", [
    (lambda route: route.respond(201, json={"id": 33}), {"id": 33}),
    (lambda route: route.respond(201, json=[1, 2]), {}),  # not a JSON object
    (lambda route: route.respond(204), {}),  # no body
])
@respx.mock
async def test_forge_write_answers_the_json_object(respond, answer):
    route = respx.post(URL)
    respond(route)
    async with httpx.AsyncClient() as client:
        assert await forge_write(client, "GitLab", "POST", URL, json={"a": 1}, params={"ref": "x"}) == answer
    assert json.loads(route.calls[0].request.content) == {"a": 1}
    assert dict(route.calls[0].request.url.params) == {"ref": "x"}


@pytest.mark.parametrize("respond, text, status, unavailable", [
    (lambda route: route.mock(side_effect=httpx.ReadTimeout("timed out tok")), "ReadTimeout", None, True),
    (lambda route: route.respond(503, text="tok"), "Gitea 503", 503, True),
    (lambda route: route.respond(422, json={"message": "tok"}), "Gitea 422", 422, False),
])
@respx.mock
async def test_forge_write_is_one_request_named_by_its_forge(respond, text, status, unavailable):
    route = respx.post(URL)
    respond(route)
    async with httpx.AsyncClient() as client:
        with pytest.raises(ForgeError, match=f"^{text}$") as e:
            await forge_write(client, "Gitea", "POST", URL)
    assert (e.value.status, e.value.unavailable) == (status, unavailable)
    assert route.call_count == 1
