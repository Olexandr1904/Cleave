"""Tests for orchestrator.ticket_sync: a ticket's files written into any directory."""
from __future__ import annotations

import pytest

from integrations.base.tracker import TicketData
from orchestrator.ticket_sync import (
    refetch_ticket_data,
    ticket_to_markdown,
)
from workspace.workspace import Workspace, WorkspaceState


def _ticket(key: str = "ACME-1", attachments=(), linked_issues=()) -> TicketData:
    return TicketData(
        id=key, url=f"https://acme.example/browse/{key}", summary=f"Summary of {key}", description="Body",
        attachments=list(attachments), linked_issues=list(linked_issues),
    )


def _attachment(name: str, url: str = "https://acme.example/a/1") -> dict[str, str]:
    return {"filename": name, "url": url, "mime_type": "text/plain"}


class FakeTracker:
    """Answers for the tickets it holds; any other key raises, as a tracker that cannot fetch it does."""

    def __init__(self, *tickets, comments=(), history=(), files=None):
        self.tickets = {t.id: t for t in tickets}
        self.comments, self.history, self.files = list(comments), list(history), files or {}
        self.downloaded: list[str] = []

    async def get_ticket(self, key):
        if key not in self.tickets:
            raise LookupError(key)
        return self.tickets[key]

    async def get_comments(self, key):
        return self.comments

    async def get_status_history(self, key):
        return self.history

    async def download_attachment(self, url):
        self.downloaded.append(url)
        return self.files[url]


@pytest.mark.asyncio
async def test_refetch_ticket_data_still_fills_the_workspaces_meta(tmp_path):
    root = tmp_path / "ws"
    (root / "meta").mkdir(parents=True)
    ws = Workspace(str(root), WorkspaceState(ticket_id="ACME-1", company_id="acme", repo_id="app",
                                             workspace_root=str(root)))
    ticket = _ticket()

    await refetch_ticket_data(ws, FakeTracker(ticket))

    assert (ws.meta_dir / "ticket.md").read_text(encoding="utf-8") == ticket_to_markdown(ticket)
