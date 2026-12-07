"""Tests for orchestrator.ticket_files: a ticket's files written into any directory."""
from __future__ import annotations

import logging

import pytest

from integrations.base.tracker import StatusChange, TicketComment, TicketData
from orchestrator.ticket_files import (
    ticket_to_markdown,
    write_parent_file,
    write_ticket_files,
)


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
async def test_the_files_are_written_into_the_directory(tmp_path):
    ticket = _ticket(attachments=[_attachment("log.txt")])
    tracker = FakeTracker(
        ticket,
        comments=[TicketComment(id="10", author="octo", created="2026-11-30", body="Seen on tablets.")],
        history=[StatusChange(created="2026-11-29", from_status="To Do", to_status="In Progress", author="octo")],
        files={"https://acme.example/a/1": b"crash at boot"},
    )

    got = await write_ticket_files(tmp_path, "ACME-1", tracker)

    assert got is ticket
    assert (tmp_path / "ticket.md").read_text(encoding="utf-8") == ticket_to_markdown(ticket)
    comments = (tmp_path / "comments.md").read_text(encoding="utf-8")
    assert comments.startswith("# Ticket Comments\n\n")
    assert "Seen on tablets." in comments
    assert "- 2026-11-29: To Do → In Progress by octo" in (tmp_path / "history.md").read_text(encoding="utf-8")
    assert (tmp_path / "attachments" / "log.txt").read_bytes() == b"crash at boot"


@pytest.mark.asyncio
async def test_a_ticket_that_cannot_be_fetched_returns_none_and_writes_no_ticket_md(tmp_path):
    assert await write_ticket_files(tmp_path, "ACME-1", FakeTracker()) is None
    assert not (tmp_path / "ticket.md").exists()

    assert await write_ticket_files(tmp_path, "ACME-1", None) is None
    assert not (tmp_path / "ticket.md").exists()


@pytest.mark.asyncio
async def test_the_parent_is_written(tmp_path):
    ticket = _ticket(linked_issues=[{"key": "ACME-9", "type": "Parent"}])
    parent = _ticket("ACME-9")

    await write_parent_file(tmp_path, ticket, FakeTracker(ticket, parent))

    assert (tmp_path / "parent.md").read_text(encoding="utf-8") == ticket_to_markdown(parent)


@pytest.mark.asyncio
@pytest.mark.parametrize("name, kept_as", [("../evil.txt", "evil.txt"), ("a/b.txt", "b.txt"), ("/etc/x.txt", "x.txt")])
async def test_an_attachment_name_never_leaves_the_directory(tmp_path, name, kept_as):
    tracker = FakeTracker(_ticket(attachments=[_attachment(name)]), files={"https://acme.example/a/1": b"x"})

    await write_ticket_files(tmp_path, "ACME-1", tracker)

    assert [p.name for p in (tmp_path / "attachments").iterdir()] == [kept_as]
    assert not (tmp_path.parent / "evil.txt").exists()


@pytest.mark.asyncio
async def test_an_attachment_with_no_usable_name_is_skipped(tmp_path, caplog):
    names = ["..", "", "/"]
    attachments = [_attachment(n, f"https://acme.example/a/{i}") for i, n in enumerate(names)]
    tracker = FakeTracker(_ticket(attachments=attachments))

    with caplog.at_level(logging.WARNING, logger="orchestrator.ticket_files"):
        got = await write_ticket_files(tmp_path, "ACME-1", tracker)

    assert got is not None
    assert tracker.downloaded == []
    assert list((tmp_path / "attachments").iterdir()) == []
    assert len([r for r in caplog.records if "no usable name" in r.getMessage()]) == len(names)


class TestAttachmentFilter:
    """attachment_is_keepable governs which Jira attachments we download."""

    @pytest.mark.parametrize("filename,mime", [
        ("crash.txt", "text/plain"),
        ("crash.log", "application/octet-stream"),  # Jira often serves logs as octet-stream
        ("payload.json", "application/json"),
        ("screenshot.png", "image/png"),
        ("Foo.kt", ""),  # extension fallback when MIME missing
        ("stack.stacktrace", ""),
    ])
    def test_keeps_text_and_image_attachments(self, filename, mime):
        from orchestrator.ticket_files import attachment_is_keepable
        assert attachment_is_keepable(filename, mime) is True

    @pytest.mark.parametrize("filename,mime", [
        ("repro.mp4", "video/mp4"),
        ("voice.m4a", "audio/mp4"),
        ("blob.bin", "application/octet-stream"),  # unknown ext, generic mime → skip
        ("archive.zip", "application/zip"),
    ])
    def test_skips_video_audio_and_unknown_binary(self, filename, mime):
        from orchestrator.ticket_files import attachment_is_keepable
        assert attachment_is_keepable(filename, mime) is False


def test_ticket_md_lists_attachments():
    """ticket.md surfaces the attachment list so agents know what's available."""
    from orchestrator.ticket_files import ticket_to_markdown
    from integrations.base.tracker import TicketData

    ticket = TicketData(
        id="T-1",
        url="https://jira/browse/T-1",
        summary="Crash on launch",
        description="App crashes",
        acceptance_criteria="",
        labels=[],
        priority="High",
        sprint=None,
        linked_issues=[],
        assignee=None,
        reporter="QA",
        created="",
        attachments=[
            {"filename": "crash.txt", "url": "u1", "mime_type": "text/plain"},
            {"filename": "repro.mp4", "url": "u2", "mime_type": "video/mp4"},
        ],
    )
    md = ticket_to_markdown(ticket)
    assert "## Attachments" in md
    assert "crash.txt" in md
    # Video is listed but flagged as skipped so agents don't expect content.
    assert "repro.mp4" in md
    assert "skipped" in md
