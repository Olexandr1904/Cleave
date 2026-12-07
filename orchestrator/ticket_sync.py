"""Keep ticket metadata files (ticket.md, comments.md, history.md, attachments)
in sync with the tracker.

Provider-neutral: uses the TrackerInterface public API only. No
Jira/Trello-specific code lives here.
"""
from __future__ import annotations

from integrations.base.tracker import TrackerInterface
from orchestrator.ticket_files import (  # noqa: F401
    MAX_ATTACHMENT_BYTES,
    attachment_is_keepable,
    ticket_to_markdown,
    write_parent_file,
    write_ticket_files,
)
from workspace.workspace import Workspace


async def refetch_ticket_data(
    workspace: Workspace, tracker: TrackerInterface | None,
) -> None:
    """Write or append the workspace's ticket meta files: see write_ticket_files."""
    await write_ticket_files(workspace.meta_dir, workspace.state.ticket_id, tracker)
