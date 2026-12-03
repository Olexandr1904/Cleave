# Telegram Live Messages Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** One live Telegram message per PR (per ticket before it has a PR): a press is answered inside the message as a log line, a new status replaces or edits the message instead of adding one.

**Architecture:** The reviewer and the skill flow keep rendering, sending and anchoring their messages. A new layer, `orchestrator/tg_live.py`, adopts a message once it is out: it retires the subject's previous message, carries its log over, and edits the message for log lines, state and buttons. Every caller falls back to today's message when the layer is absent or refuses.

**Tech Stack:** Python 3.10+, asyncio, python-telegram-bot 21.10, SQLite (reviewer.db), pytest (`asyncio_mode = "auto"`).

**Spec:** `docs/superpowers/specs/2026-12-03-telegram-live-messages-design.md` — read it first; this plan argues from it.

## Global Constraints

- The repo is public: no real ticket keys, company or repo names, logins or local paths in code, tests, docs or commit messages. Examples use `acme/app`, `acme-org/acme-app`, `ACME-512`.
- Nothing of the staged flow changes: `orchestrator/notify.py`, `orchestrator/ticket_announce.py`, `orchestrator/pipeline/`, `integrations/telegram/command_handler.py` stay as they are. The comparison messages (`orchestrator/skillflow/keeper.py`) stay as they are.
- `orchestrator/tg_live.py` imports nothing from `orchestrator/reviewer`, `orchestrator/skillflow` or the staged modules. Skill-flow code imports no staged module.
- With no live layer (`live is None`) every path behaves exactly as today: the existing tests must pass unchanged unless a task names the test it changes.
- No operation of the live layer raises (cancellation aside). A failure is logged with the exception's class name only: a Telegram error text can hold the bot token.
- Every literal passed to `tr()` / `N_()` gets its Ukrainian entry in `orchestrator/tg_uk/` in the same task (`tests/unit/test_tg_i18n.py` checks both directions). `tr()` never takes an f-string.
- Telegram counts UTF-16 code units: a message is at most 4096, a link entity's offset and length are in those units.
- The log keeps 5 entries. The freshness window of a silent turn edit is 10 minutes. Rows untouched for 30 days are removed at start. An answer goes into a message as a note only when it is one line of at most 200 characters.
- Line length 100 (ruff). Match the style of the file being edited. Docstrings say what and why in the codebase's plain style.
- Tests run with the main checkout's interpreter from the worktree root, under `timeout`, because pytest does not exit after its summary on this host: `timeout 300 <main checkout>/.venv/bin/python -m pytest <paths> -q -p no:cacheprovider 2>&1 | tail -15` (the path of the interpreter is for running only; it never goes into a file). Exit code 124 after a printed summary line is a pass of the command.
- Known failures on untouched master, not yours: `tests/unit/test_health_validators.py::TestCheckGitIdentity::test_not_a_git_dir` and three tests of `tests/unit/test_main.py` that need a writable `/data`.
- Each commit message ends with the line `Co-Authored-By: Claude Fable 5.2 <noreply@anthropic.com>`. Never push, never merge into master, never restart the daemon.

## Review Focus

1. An edit after a keyboard change: a note or a press result written after `refresh_buttons` removed "Push" must not bring "Push" back, and must not drop "Diff" (Task 5, `test_an_edit_keeps_the_keyboard_as_last_set`).
2. Two presses whose work overlaps on one message: both entries and all their pieces survive (Task 3, `test_two_presses_overlap`).
3. A tap or a reply on a message that was retired or moved meanwhile: the answer still arrives, sent without its reply target (Task 1, `test_a_reply_to_a_missing_message_is_sent_without_the_target`).
4. A last part at the 3900-unit limit with emoji outside the BMP, plus a full log: the edit is at most 4096 units and the link offsets are right (Task 2, `test_render_fits_the_limit`, `test_link_offsets_after_an_emoji`).
5. A previous message older than 48 hours: its delete is refused, it is edited to the "Moved" line, and the new message is still adopted (Task 3, `test_a_part_too_old_to_delete_is_edited`).

---

### Task 1: The adapter edits with buttons and links

**Files:**
- Modify: `integrations/telegram/telegram_adapter.py` (`send_message`, `edit_message`)
- Test: `tests/unit/test_telegram_adapter.py`

**Interfaces:**
- Produces:
  - `async def send_message(self, chat_id, message, buttons=None, reply_to_message_id=None, links: list[tuple[int, int, str]] | None = None) -> int`
  - `async def edit_message(self, chat_id: str, message_id: int, text: str, buttons: list[Button] | None = None, links: list[tuple[int, int, str]] | None = None) -> None`
  - A link is `(offset, length, url)` in UTF-16 units of the text as passed. A caller that passes links passes text without translation marks.

- [ ] **Step 1: Write the failing tests** in `tests/unit/test_telegram_adapter.py`, in the style of the file's existing tests of `set_buttons` and `send_message` (its fake bot records the keyword arguments):

```python
async def test_an_edit_carries_buttons_and_links(adapter, bot):
    await adapter.edit_message("7", 5, "pushed abc", buttons=[Button("Diff", "rv_diff:j1")],
                               links=[(7, 3, "https://example.test/c/abc")])
    kwargs = bot.edit_message_text.call_args.kwargs
    assert kwargs["reply_markup"].inline_keyboard[0][0].callback_data == "rv_diff:j1"
    [entity] = kwargs["entities"]
    assert (entity.type, entity.offset, entity.length, entity.url) == ("text_link", 7, 3, "https://example.test/c/abc")

async def test_an_edit_without_buttons_passes_no_keyboard(adapter, bot):
    await adapter.edit_message("7", 5, "text")
    kwargs = bot.edit_message_text.call_args.kwargs
    assert kwargs["reply_markup"] is None and not kwargs.get("entities")

async def test_an_edit_telegram_finds_unchanged_is_not_an_error(adapter, bot):
    bot.edit_message_text.side_effect = BadRequest("Message is not modified")
    await adapter.edit_message("7", 5, "text")          # does not raise

async def test_a_send_carries_links(adapter, bot):
    await adapter.send_message("7", "pushed abc", links=[(7, 3, "https://example.test/c/abc")])
    assert bot.send_message.call_args.kwargs["entities"][0].url == "https://example.test/c/abc"

async def test_a_reply_to_a_missing_message_is_sent_without_the_target(adapter, bot):
    await adapter.send_message("7", "text", reply_to_message_id=41)
    params = bot.send_message.call_args.kwargs["reply_parameters"]
    assert (params.message_id, params.allow_sending_without_reply) == (41, True)
```

Adapt the fixture names to the file's own. An existing test that asserts `reply_to_message_id` in the bot call's kwargs is changed to assert `reply_parameters.message_id`.

- [ ] **Step 2: Run** `tests/unit/test_telegram_adapter.py` — the new tests fail.
- [ ] **Step 3: Implement.** `edit_message` passes `reply_markup=self._markup(buttons)` and `entities` (`MessageEntity(MessageEntity.TEXT_LINK, offset, length, url=url)`, omitted when there are no links), and swallows the `BadRequest` whose text holds "not modified" as `set_buttons` does. `send_message` passes the same entities, and a reply target as `reply_parameters=ReplyParameters(message_id=…, allow_sending_without_reply=True)`. The `TG out` traffic line of both gains `links` (the count) when there are any. A `BadRequest` other than "not modified" still raises from `edit_message`.
- [ ] **Step 4: Run** the file again — all pass. Run `tests/unit/test_telegram_buttons_integration.py` too.
- [ ] **Step 5: Commit** `feat(telegram): an edit carries the keyboard and link entities`

---

### Task 2: The live message's row, its store and its rendering

**Files:**
- Create: `orchestrator/tg_live.py`
- Modify: `orchestrator/reviewer/db.py` (one more entry of `MIGRATIONS`)
- Create: `tests/unit/test_tg_live_render.py`

**Interfaces:**
- Produces, all in `orchestrator/tg_live.py`:

```python
LIMIT = 4096            # Telegram's, in UTF-16 units
LOG_ENTRIES = 5

def units(text: str) -> int                      # UTF-16 code units ("surrogatepass", as reviewer.messages._units)
def pr_subject(scope: str, number: int) -> str   # "acme/app#12"
def ticket_subject(scope: str, ticket: str) -> str   # "acme/app:ACME-512"
def poll_subject(scope: str) -> str              # "acme/app!poll"

@dataclass(frozen=True)
class Linked:
    text: str
    links: tuple[tuple[int, int, str], ...] = ()   # (start, length, url) in characters of text

def linked(text: str, pairs: Sequence[tuple[str, str]]) -> Linked
    # Each (needle, url) is searched from the end of the previous match; a needle not found is skipped.

@dataclass
class Entry:
    id: int
    at: str                 # "13:50", the host's local time
    label: Linked
    pieces: list[Linked]
    pending: bool = False

@dataclass
class LiveRow:
    chat_id: str
    subject: str
    message_ids: list[int]
    parts: list[str]        # the text of each part as sent, without a footer
    owner: str              # "job:<id>", "run:<id>" or "line"
    buttons: list[Button] = field(default_factory=list)
    short: str = ""
    state: str = ""
    log: list[Entry] = field(default_factory=list)
    seq: int = 0            # the id of the newest entry
    touched_at: str = ""
    @property
    def family(self) -> str     # the owner's part before ":"

class LiveStore:
    def __init__(self, conn: sqlite3.Connection)
    def get(self, chat_id: str, subject: str) -> LiveRow | None
    def save(self, row: LiveRow) -> None
    def delete(self, chat_id: str, subject: str) -> None
    def settle(self) -> None                 # pending = False in every row
    def prune(self, before: str) -> None     # rows whose touched_at < before

def render(row: LiveRow) -> tuple[str, list[tuple[int, int, str]]]
    # The last part with its footer, and the footer's links in UTF-16 units of that text.
```

- The table: `CREATE TABLE live_messages (chat_id TEXT NOT NULL, subject TEXT NOT NULL, touched_at TEXT NOT NULL, data TEXT NOT NULL, PRIMARY KEY (chat_id, subject))`; `data` is the row as JSON (buttons as `[label, action, row]`).
- Rendering, exactly: with no state and an empty log the text is `parts[-1]` and there are no links. Otherwise `parts[-1] + "\n\n" + "\n".join(lines)`, where `lines` is `→ <state>` (when there is a state) then one line per entry, oldest first: `— <at> <label>`, followed by ` → ` and the pieces joined by ` · ` (with `⏳` as a last piece while `pending`) when there is a piece or it is pending. While the text is longer than `LIMIT` units and more than one entry is shown, the oldest shown entry is left out; if it is still longer, the one entry's line is cut between code points to fit and ends with `…`, and a link that reaches into the cut is dropped.

- [ ] **Step 1: Write the failing tests** in `tests/unit/test_tg_live_render.py`:

```python
def row(part="body", **kw):
    return LiveRow("7", "acme/app#12", [100], [part], "job:j1", **kw)

def entry(n, label, *pieces, pending=False, at="12:22"):
    return Entry(n, at, Linked(label), [p if isinstance(p, Linked) else Linked(p) for p in pieces], pending)

def test_no_footer_is_the_part():
    assert render(row()) == ("body", [])

def test_footer_lines():
    r = row(state="your turn — merge",
            log=[entry(1, "push and post", "pushed 0f1e2d3c4", "replies 1 2 posted"),
                 entry(2, "Approved — the session goes on.", at="23:06"),
                 entry(3, "push", pending=True, at="23:07")])
    assert render(r)[0] == ("body\n\n→ your turn — merge\n"
                            "— 12:22 push and post → pushed 0f1e2d3c4 · replies 1 2 posted\n"
                            "— 23:06 Approved — the session goes on.\n"
                            "— 23:07 push → ⏳")

def test_link_offsets_after_an_emoji():
    piece = linked("pushed 0f1e2d3c4", [("0f1e2d3c4", "https://example.test/c")])
    text, links = render(row(part="🖥 body", log=[entry(1, "push", piece)]))
    [(offset, length, url)] = links
    encoded = text.encode("utf-16-le")
    assert encoded[offset * 2:(offset + length) * 2].decode("utf-16-le") == "0f1e2d3c4"

def test_linked_searches_in_order():
    assert linked("replies 1 2 11 posted", [("1", "a"), ("2", "b"), ("11", "c")]).links == (
        (8, 1, "a"), (10, 1, "b"), (12, 2, "c"))
    assert linked("replies posted", [("9", "a")]).links == ()

def test_render_fits_the_limit():
    part = "🖥" * 1950                                  # 3900 units
    log = [entry(n, "push and post", "pushed 0f1e2d3c4 · replies 1 2 3 posted") for n in range(1, 6)]
    text, _ = render(row(part=part, log=log))
    assert units(text) <= LIMIT and text.endswith("posted")      # the newest entry is whole
    assert text.count("—") < 5                                    # older ones were left out

def test_one_entry_too_long_is_cut():
    text, links = render(row(part="x" * 3900, log=[entry(1, "y" * 400)]))
    assert units(text) == LIMIT and text.endswith("…") and links == []

def test_store_round_trip(tmp_path):
    store = LiveStore(connect(tmp_path / "reviewer.db"))
    r = row(buttons=[Button("Diff", "rv_diff:j1", row=1)], short="s", state="st", seq=1,
            log=[entry(1, "push", linked("pushed abc", [("abc", "u")]), pending=True)], touched_at="2026-12-03T10:00:00+00:00")
    store.save(r)
    assert store.get("7", "acme/app#12") == r
    store.settle()
    assert store.get("7", "acme/app#12").log[0].pending is False
    store.prune("2026-12-04T00:00:00+00:00")
    assert store.get("7", "acme/app#12") is None

def test_subjects():
    assert (pr_subject("acme/app", 12), ticket_subject("acme/app", "ACME-512"), poll_subject("acme/app")) == (
        "acme/app#12", "acme/app:ACME-512", "acme/app!poll")
```

- [ ] **Step 2: Run** the file — fails on the import.
- [ ] **Step 3: Implement** the names above. `LiveStore` follows `SkillStore` (`orchestrator/skillflow/store.py`): the autocommit connection, a `threading.Lock`, JSON in `data`.
- [ ] **Step 4: Run** the file and `tests/unit/test_switches.py` (it checks the migrations) — all pass.
- [ ] **Step 5: Commit** `feat(telegram): the live message's row, its store and its footer`

---

### Task 3: Adopting a message, the press log, buttons and collapse

**Files:**
- Modify: `orchestrator/tg_live.py`
- Modify: `orchestrator/tg_uk/` (the module that fits; one new text)
- Create: `tests/unit/live_rig.py`, `tests/unit/test_tg_live.py`

**Interfaces:**
- Consumes: Task 1's `send_message` / `edit_message` signatures, `delete_message(chat_id, message_id)`; Task 2's names.
- Produces:

```python
class LiveMessages:
    def __init__(self, notifier, store: LiveStore, now: Callable[[], datetime] = <UTC now>,
                 local_time: Callable[[], time] = <the host's local time>)
    def row(self, chat_id: str, subject: str) -> LiveRow | None
    async def adopt(self, chat_id: str, subject: str, message_ids: list[int], parts: list[str],
                    buttons: list[Button] | None, *, owner: str, short: str = "",
                    replaces: Sequence[str] = ()) -> bool
    async def begin(self, chat_id: str, subject: str, label: str) -> Press | None
    async def note(self, chat_id: str, subject: str, text: Linked | str) -> bool
    async def set_buttons(self, chat_id: str, subject: str, owner: str, buttons: list[Button] | None) -> bool
    async def collapse(self, chat_id: str, subject: str, owner: str) -> bool
    def settle(self) -> None        # store.settle(), then store.prune(now - 30 days)

class Press:
    async def add(self, piece: Linked | str) -> None
    async def end(self) -> None     # idempotent
```

- `tests/unit/live_rig.py`: `FakeNotifier` with `sent: list[tuple[str, str, dict]]` (chat id, text, the other keyword arguments), `edits: list[tuple[int, str, dict]]` (the message id, the text, and `{"buttons": buttons or None, "links": list(links or [])}`), `buttons_set: list[tuple[int, list | None]]` (its `set_buttons`), `deleted: list[int]`, ids from 1001 up, and the sets `fail_delete`, `fail_edit`, `fail_send` (a text) that make the matching call raise `RuntimeError("token 123")`; and `live_rig(tmp_path) -> (LiveMessages, FakeNotifier, Clock)` with a settable UTC clock and local time "12:22". Later tasks import it.
- Behaviour (the spec's "The live layer" section is the reference):
  - One `asyncio.Lock` serialises every operation. The row is saved before Telegram is called. Each operation that changes what the message shows edits `message_ids[-1]` with `render(row)` and `row.buttons`.
  - `adopt`: refuses (False, nothing sent, nothing changed) when the subject's row has buttons and another family. Otherwise the new row takes `state`, `log` and `seq` from the subject's row, else from the first row found among `replaces`; previous messages of the subject and of same-family `replaces` rows are retired (never a message id that is also among the new ids), the `replaces` rows deleted. The last part is edited only when the footer is not empty. Re-adopting the same ids only updates the row.
  - Retire: `delete_message` for each part; a part whose delete raises is edited to `tr("Moved: the newest message about this is below.")` with no buttons; if that raises too, a warning.
  - `begin`: None without a row. The entry's `at` is `local_time()` as `HH:MM`; the log is cut to its newest `LOG_ENTRIES`. `Press.add` / `end` find their entry by id in the subject's current row (so they follow a message that replaced the one pressed) and do nothing when it is gone.
  - `set_buttons` and `collapse` act only when `row.owner == owner`. `collapse` does nothing when `short` is empty or `parts == [short]`; otherwise it deletes every part but the last (failures logged), sets `parts = [short]`, `message_ids` to the last id, and edits.
  - `touched_at` is set to `now()` by `adopt`, `begin`, `Press.add` and `note`.

- [ ] **Step 1: Write `tests/unit/live_rig.py` and the failing tests** in `tests/unit/test_tg_live.py`:

```python
SUBJECT = "acme/app#12"

async def test_adopt_then_note_edits_the_last_part(tmp_path):
    live, tg, _ = live_rig(tmp_path)
    assert await live.adopt("7", SUBJECT, [100, 101], ["a", "b"], [Button("Push", "rv_push:j1")], owner="job:j1")
    assert tg.edits == []                                   # no footer yet: nothing to edit
    assert await live.note("7", SUBJECT, "Approved")
    assert tg.edits == [(101, "b\n\n— 12:22 Approved", {"buttons": [Button("Push", "rv_push:j1")], "links": []})]

async def test_a_new_message_replaces_the_old_and_keeps_the_log(tmp_path):
    live, tg, _ = live_rig(tmp_path)
    await live.adopt("7", SUBJECT, [100, 101], ["a", "b"], None, owner="job:j1")
    await live.note("7", SUBJECT, "Approved")
    await live.adopt("7", SUBJECT, [200], ["new"], None, owner="job:j2")
    assert tg.deleted == [100, 101]
    assert tg.edits[-1][:2] == (200, "new\n\n— 12:22 Approved")

async def test_a_part_too_old_to_delete_is_edited(tmp_path):
    live, tg, _ = live_rig(tmp_path)
    tg.fail_delete = {100}
    await live.adopt("7", SUBJECT, [100], ["old"], [Button("Push", "rv_push:j1")], owner="job:j1")
    assert await live.adopt("7", SUBJECT, [200], ["new"], None, owner="job:j2")
    assert tg.edits == [(100, "Moved: the newest message about this is below.", {"buttons": None, "links": []})]
    assert live.row("7", SUBJECT).message_ids == [200]

async def test_another_family_never_replaces_a_message_with_buttons(tmp_path):
    live, tg, _ = live_rig(tmp_path)
    await live.adopt("7", SUBJECT, [100], ["ask"], [Button("Approve", "sk_ok:r1")], owner="run:r1")
    assert not await live.adopt("7", SUBJECT, [200], ["card"], None, owner="job:j1")
    assert tg.deleted == [] and live.row("7", SUBJECT).owner == "run:r1"
    await live.set_buttons("7", SUBJECT, "run:r1", None)
    assert await live.adopt("7", SUBJECT, [200], ["card"], None, owner="job:j1")     # no buttons left: replaced

async def test_replaces_takes_the_other_subjects_log(tmp_path):
    live, tg, _ = live_rig(tmp_path)
    await live.adopt("7", "acme/app:ACME-512", [100], ["ask"], None, owner="run:r1")
    await live.note("7", "acme/app:ACME-512", "Approved")
    await live.adopt("7", SUBJECT, [200], ["pr"], None, owner="run:r1", replaces=["acme/app:ACME-512"])
    assert tg.deleted == [100] and live.row("7", "acme/app:ACME-512") is None
    assert tg.edits[-1][:2] == (200, "pr\n\n— 12:22 Approved")

async def test_a_press_is_one_entry(tmp_path):
    live, tg, _ = live_rig(tmp_path)
    await live.adopt("7", SUBJECT, [100], ["card"], None, owner="job:j1")
    press = await live.begin("7", SUBJECT, "push and post")
    assert tg.edits[-1][1] == "card\n\n— 12:22 push and post → ⏳"
    await press.add(linked("pushed 0f1e2d3c4", [("0f1e2d3c4", "https://example.test/c")]))
    assert tg.edits[-1][1] == "card\n\n— 12:22 push and post → pushed 0f1e2d3c4 · ⏳"
    assert tg.edits[-1][2]["links"] == [(37, 9, "https://example.test/c")]
    await press.add("replies 1 2 posted")
    await press.end(); await press.end()
    assert tg.edits[-1][1] == "card\n\n— 12:22 push and post → pushed 0f1e2d3c4 · replies 1 2 posted"

async def test_two_presses_overlap(tmp_path):
    live, tg, _ = live_rig(tmp_path)
    await live.adopt("7", SUBJECT, [100], ["card"], None, owner="job:j1")
    one, two = await live.begin("7", SUBJECT, "push"), await live.begin("7", SUBJECT, "diff")
    await asyncio.gather(one.add("pushed abc"), two.add("shown"), one.end(), two.end())
    assert tg.edits[-1][1] == "card\n\n— 12:22 push → pushed abc\n— 12:22 diff → shown"

async def test_a_press_follows_the_message_that_replaced_it(tmp_path):
    live, tg, _ = live_rig(tmp_path)
    await live.adopt("7", SUBJECT, [100], ["card"], None, owner="job:j1")
    press = await live.begin("7", SUBJECT, "push")
    await live.adopt("7", SUBJECT, [200], ["next"], None, owner="job:j2")
    await press.add("pushed abc"); await press.end()
    assert tg.edits[-1][:2] == (200, "next\n\n— 12:22 push → pushed abc")

async def test_the_log_keeps_five_entries(tmp_path):
    live, tg, _ = live_rig(tmp_path)
    await live.adopt("7", SUBJECT, [100], ["card"], None, owner="job:j1")
    for n in range(7):
        await live.note("7", SUBJECT, f"n{n}")
    assert [e.label.text for e in live.row("7", SUBJECT).log] == ["n2", "n3", "n4", "n5", "n6"]

async def test_buttons_and_collapse_are_the_owners(tmp_path):
    live, tg, _ = live_rig(tmp_path)
    await live.adopt("7", SUBJECT, [100, 101], ["a", "b"], [Button("Push", "rv_push:j1")], owner="job:j1",
                     short="title\nhttps://example.test/pr")
    assert not await live.set_buttons("7", SUBJECT, "job:other", None)
    assert not await live.collapse("7", SUBJECT, "job:other")
    assert await live.set_buttons("7", SUBJECT, "job:j1", [Button("Diff", "rv_diff:j1")])
    assert await live.collapse("7", SUBJECT, "job:j1")
    assert tg.deleted == [100]
    assert tg.edits[-1] == (101, "title\nhttps://example.test/pr", {"buttons": [Button("Diff", "rv_diff:j1")], "links": []})
    assert not await live.collapse("7", SUBJECT, "job:j1")           # already collapsed

async def test_nothing_raises_and_no_error_text_is_logged(tmp_path, caplog):
    live, tg, _ = live_rig(tmp_path)
    await live.adopt("7", SUBJECT, [100], ["card"], None, owner="job:j1")
    tg.fail_edit = {100}
    assert await live.note("7", SUBJECT, "Approved")                 # the row holds it; the edit failed
    assert live.row("7", SUBJECT).log[0].label.text == "Approved"
    assert "token 123" not in caplog.text and "RuntimeError" in caplog.text

async def test_without_a_row_nothing_is_done(tmp_path):
    live, tg, _ = live_rig(tmp_path)
    assert await live.begin("7", SUBJECT, "push") is None
    assert not await live.note("7", SUBJECT, "x") and tg.edits == []

async def test_settle_drops_the_pending_marks(tmp_path):
    live, tg, clock = live_rig(tmp_path)
    await live.adopt("7", SUBJECT, [100], ["card"], None, owner="job:j1")
    await live.begin("7", SUBJECT, "push")
    live.settle()
    assert live.row("7", SUBJECT).log[0].pending is False
    clock.advance(days=31); live.settle()
    assert live.row("7", SUBJECT) is None
```

- [ ] **Step 2: Run** `tests/unit/test_tg_live.py` — fails.
- [ ] **Step 3: Implement** `LiveMessages` and `Press`, and add the Ukrainian text of the "Moved" line.
- [ ] **Step 4: Run** `tests/unit/test_tg_live.py tests/unit/test_tg_live_render.py tests/unit/test_tg_i18n.py` — all pass.
- [ ] **Step 5: Commit** `feat(telegram): a live message is adopted, logs its presses and collapses`

---

### Task 4: Turns, moves and lines

**Files:**
- Modify: `orchestrator/tg_live.py`
- Modify: `tests/unit/test_tg_live.py`

**Interfaces:**
- Produces:

```python
FRESH = timedelta(minutes=10)

    def on_move(self, family: str, handler: Callable[[str, str, list[int], list[int]], None]) -> None
        # handler(chat_id, owner, old_ids, new_ids): the family anchors the new ids
    async def turn(self, chat_id: str, subject: str, state: str, line: str,
                   send: Callable[[str], Awaitable[int]]) -> bool
    async def clear_turn(self, chat_id: str, subject: str) -> bool
    async def close(self, chat_id: str, subject: str, state: str) -> bool
    async def line(self, chat_id: str, subject: str, text: str, send: Callable[[str], Awaitable[int]]) -> bool
```

- Behaviour:
  - `line`: `send(text)` (a raise: logged, False), then the message is adopted with owner `"line"`.
  - `turn`, no row or a `line` row: as `line(chat_id, subject, line, send)`. A job's or a run's row: `state` is saved; touched within `FRESH`, or no handler for the family: an edit in place. Otherwise a move.
  - Move: each part is sent with `notifier.send_message(chat_id, text)`; the last as `render(row)` with `buttons=row.buttons` and `links`. A send that raises: the parts sent so far are deleted and the message is edited in place instead. Then the handler (a raise is logged; the move goes on), the old parts are retired, the row gets the new ids and `touched_at = now()`.
  - `clear_turn`: a `line` row: its message is deleted and the row removed. Another row with a state: the state is emptied and the message edited. Nothing else: False.
  - `close`: a `line` row: as `clear_turn`. Another row: `state` set, `buttons` emptied, then collapsed when it has a `short` not yet shown, else edited.

- [ ] **Step 1: Write the failing tests** (append to `tests/unit/test_tg_live.py`):

```python
def sender(tg, chat="7"):
    async def send(text):
        return await tg.send_message(chat, text)
    return send

async def test_a_turn_without_a_message_is_a_line_and_never_repeats(tmp_path):
    live, tg, _ = live_rig(tmp_path)
    await live.turn("7", SUBJECT, "your turn — merge", "[acme/app] #12: your turn — merge · u", sender(tg))
    await live.turn("7", SUBJECT, "your turn — resolve_conflicts", "[acme/app] #12: your turn — resolve_conflicts · u", sender(tg))
    assert [text for _, text, _ in tg.sent] == ["[acme/app] #12: your turn — merge · u",
                                                "[acme/app] #12: your turn — resolve_conflicts · u"]
    assert tg.deleted == [1001] and live.row("7", SUBJECT).owner == "line"

async def test_a_turn_on_a_fresh_message_is_a_silent_edit(tmp_path):
    live, tg, clock = live_rig(tmp_path)
    live.on_move("job", lambda *a: None)
    await live.adopt("7", SUBJECT, [100], ["card"], [Button("Diff", "rv_diff:j1")], owner="job:j1")
    clock.advance(minutes=9)
    await live.turn("7", SUBJECT, "your turn — merge", "line", sender(tg))
    assert tg.sent == [] and tg.edits[-1][:2] == (100, "card\n\n→ your turn — merge")

async def test_a_turn_on_a_stale_message_moves_it(tmp_path):
    live, tg, clock = live_rig(tmp_path)
    moved = []
    live.on_move("job", lambda *a: moved.append(a))
    await live.adopt("7", SUBJECT, [100, 101], ["a", "b"], [Button("Diff", "rv_diff:j1")], owner="job:j1")
    clock.advance(minutes=11)
    await live.turn("7", SUBJECT, "your turn — merge", "line", sender(tg))
    assert [(text, kw.get("buttons")) for _, text, kw in tg.sent] == [
        ("a", None), ("b\n\n→ your turn — merge", [Button("Diff", "rv_diff:j1")])]
    assert moved == [("7", "job:j1", [100, 101], [1001, 1002])] and tg.deleted == [100, 101]
    assert live.row("7", SUBJECT).message_ids == [1001, 1002]

async def test_a_move_whose_send_fails_edits_in_place(tmp_path):
    live, tg, clock = live_rig(tmp_path)
    live.on_move("job", lambda *a: None)
    await live.adopt("7", SUBJECT, [100, 101], ["a", "b"], None, owner="job:j1")
    clock.advance(minutes=11)
    tg.fail_send = {"b\n\n→ your turn — merge"}
    await live.turn("7", SUBJECT, "your turn — merge", "line", sender(tg))
    assert tg.deleted == [1001]                              # the part that did go out
    assert live.row("7", SUBJECT).message_ids == [100, 101] and tg.edits[-1][0] == 101

async def test_a_family_without_a_handler_is_edited_in_place(tmp_path):
    live, tg, clock = live_rig(tmp_path)
    await live.adopt("7", SUBJECT, [100], ["card"], None, owner="run:r1")
    clock.advance(hours=3)
    await live.turn("7", SUBJECT, "your turn — merge", "line", sender(tg))
    assert tg.sent == [] and tg.edits[-1][0] == 100

async def test_clear_turn(tmp_path):
    live, tg, _ = live_rig(tmp_path)
    await live.turn("7", SUBJECT, "s", "line", sender(tg))
    assert await live.clear_turn("7", SUBJECT) and tg.deleted == [1001] and live.row("7", SUBJECT) is None
    await live.adopt("7", SUBJECT, [100], ["card"], None, owner="job:j1")
    assert not await live.clear_turn("7", SUBJECT)           # no state to clear
    await live.turn("7", SUBJECT, "s", "line", sender(tg))
    assert await live.clear_turn("7", SUBJECT) and tg.edits[-1][:2] == (100, "card")

async def test_close(tmp_path):
    live, tg, _ = live_rig(tmp_path)
    await live.adopt("7", SUBJECT, [100, 101], ["a", "b"], [Button("Push", "rv_push:j1")], owner="job:j1", short="title")
    assert await live.close("7", SUBJECT, "the PR is closed or merged")
    assert tg.deleted == [100]
    assert tg.edits[-1] == (101, "title\n\n→ the PR is closed or merged", {"buttons": None, "links": []})
    assert live.row("7", SUBJECT) is not None                # kept: its last state

async def test_a_poll_line_replaces_the_last(tmp_path):
    live, tg, _ = live_rig(tmp_path)
    await live.line("7", "acme/app!poll", "poll failed: a", sender(tg))
    await live.line("7", "acme/app!poll", "poll failed: b", sender(tg))
    assert tg.deleted == [1001]
```

- [ ] **Step 2: Run** — the new tests fail.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** `tests/unit/test_tg_live.py tests/unit/test_tg_live_render.py` — all pass.
- [ ] **Step 5: Commit** `feat(telegram): a turn edits or moves the live message, a line replaces the last`

---

### Task 5: The reviewer's job message is live

**Files:**
- Modify: `orchestrator/reviewer/chat.py`, `orchestrator/reviewer/messages.py` (`short_message`), `orchestrator/reviewer/runner.py` (`_deliver`), `orchestrator/reviewer/replies.py` (`refresh_buttons`), `main.py` (the layer is built and handed over)
- Test: `tests/unit/test_reviewer_chat.py`, `tests/unit/test_reviewer_runner.py`, `tests/unit/test_reviewer_replies.py`, `tests/unit/test_main_reviewer.py`

**Interfaces:**
- Consumes: `LiveMessages`, `Press`, `Linked`, `pr_subject` (Tasks 2–4).
- Produces:
  - `messages.short_message(text: str) -> str`: the first two lines and the last line of a job message's whole text, joined by newlines; `""` when the text has fewer than four lines.
  - `ReviewerChat` gains the field `live: LiveMessages | None = None` and:

```python
    async def card(self, job: Job, message_ids: list[int], parts: list[str], buttons: list[Button] | None) -> None
    async def is_live(self, job: Job) -> bool           # the PR's live message is this job's
    async def press(self, job: Job, label: str) -> Press | None
    async def note(self, job: Job, text: Linked | str) -> bool      # on the PR's live message, whichever job's it is
    async def set_buttons(self, job: Job, message_id: int, buttons: list[Button] | None) -> None
    async def collapse(self, job: Job) -> None
    def moved(self, chat_id: str, owner: str, old_ids: list[int], new_ids: list[int]) -> None
```

  The subject of a job is `pr_subject(job.scope, job.number)`, its owner `f"job:{job.id}"`. `card` adopts with `short=short_message("\n".join(parts))`. `press` returns None unless `is_live(job)`. `set_buttons` goes through the layer when `is_live(job)`, else calls `notifier.set_buttons(chat_id, message_id, buttons)` as today. `moved` anchors every new id to the job (`store.add_anchor`) and saves `JobRun.message_ids = new_ids`. With `live is None`: `card` and `collapse` do nothing, `is_live` and `note` are False, `press` is None.
  - `main.py`: one `LiveMessages` for the daemon, built when there is a Telegram notifier and the reviewer.db connection, `settle()` called once at start, passed to `_reviewer_chat(..., live=…)`, and `live.on_move("job", reviewer_chat.moved)`. `main.py` exposes it to Task 9 under the local name `live`.

- [ ] **Step 1: Write the failing tests.**

In `tests/unit/test_reviewer_chat.py` (a `ReviewerChat` over `live_rig`'s notifier and a real `ReviewerStore`):

```python
async def test_card_adopts_under_the_prs_subject(...):
    await chat.card(job, [1001, 1002], ["title\ncounts\n\n1. x\n\nhint\nhttps://example.test/pr/12", "tail"], [Button("Push", "rv_push:j1")])
    row = live.row("7", "acme/app#12")
    assert (row.owner, row.message_ids, row.short) == ("job:j1", [1001, 1002], "title\ncounts\ntail")

async def test_an_edit_keeps_the_keyboard_as_last_set(...):
    await chat.card(job, [1001], [TEXT], [Button("Push", "rv_push:j1"), Button("Diff", "rv_diff:j1")])
    await chat.set_buttons(job, 1001, [Button("Diff", "rv_diff:j1")])
    await chat.note(job, "🖥 push — done")
    assert tg.edits[-1][2]["buttons"] == [Button("Diff", "rv_diff:j1")]

async def test_set_buttons_of_a_job_that_is_not_live_goes_to_the_message(...):
    await chat.set_buttons(job, 555, None)
    assert tg.buttons_set == [(555, None)]              # the rig records notifier.set_buttons

async def test_moved_anchors_the_new_ids_and_keeps_them_on_the_run(...):
    chat.moved("7", "job:j1", [1001], [2001, 2002])
    assert store.run("j1").message_ids == [2001, 2002]
    assert store.anchor("7", 2002).job_id == "j1"

async def test_short_message():
    assert short_message("a\nb\nc\nd") == "a\nb\nd" and short_message("a\nb\nc") == ""
```

In `tests/unit/test_reviewer_runner.py`: a job delivered by a runner whose chat has a live layer leaves a row for its PR with the run's `message_ids`, the buttons of the message and owner `job:<id>`; a delivery whose second part fails adopts nothing until the retry gets it out.

In `tests/unit/test_reviewer_replies.py`: with a live job message, after a push and a post of every reply `refresh_buttons` leaves the row's buttons `[Diff]` and the message collapsed (`row.parts == [row.short]`); after a push that leaves replies to post the message is not collapsed.

In `tests/unit/test_main_reviewer.py`: `_reviewer_chat(..., live=x).live is x`.

- [ ] **Step 2: Run** the four files — the new tests fail, the old ones pass.
- [ ] **Step 3: Implement.** `JobRunner._deliver` calls `self._chat.card(job, run.message_ids, parts, buttons)` after `run.message_sent = True` is saved. `refresh_buttons` calls `self._chat.set_buttons(job, run.message_ids[-1], buttons)` and then, when no button's action starts with anything but `rv_diff`, `self._chat.collapse(job)`.
- [ ] **Step 4: Run** `tests/unit/test_reviewer_chat.py tests/unit/test_reviewer_runner.py tests/unit/test_reviewer_replies.py tests/unit/test_main_reviewer.py tests/unit/test_dashboard_reviews.py tests/integration/test_reviewer_job.py` — all pass.
- [ ] **Step 5: Commit** `feat(reviewer): a job's message is the PR's live message`

---

### Task 6: A post's outcome in a few words, and what each text of a command is

**Files:**
- Modify: `orchestrator/reviewer/lines.py`, `orchestrator/reviewer/posting.py`, `orchestrator/reviewer/actions.py`, `orchestrator/tg_uk/reviewer.py`
- Test: `tests/unit/test_reviewer_lines.py` (or the file that tests `lines.py`), `tests/unit/test_reviewer_push.py`, `tests/unit/test_reviewer_posting_replies.py`, the posting test of a review, `tests/unit/test_reviewer_actions.py`

**Interfaces:**
- Consumes: `Linked`, `linked` (Task 2).
- Produces:
  - `lines.pushed_brief(sha: str, url: str) -> Linked` — `tr("pushed {sha}")`, the 9-character hash linking `url`.
  - `lines.replies_posted_brief(urls: dict[int, str], numbers: Sequence[int]) -> Linked` — `tr("replies {numbers} posted")` with the numbers spaced as `_spaced` does; each number that has a URL links it.
  - `lines.review_posted_brief(event: str, url: str) -> Linked` — `tr("{event} posted")`, the event linking `url` (no link for an empty URL).
  - `PostOutcome` gains `brief: Linked | None = None`. It is set only where a `PostOutcome("posted", …)` is returned today, and only when the "held anyway" note of that outcome is empty: the review post (`review_posted_brief(cmd.event, urls[0] if urls else "")`), the approval without a body (`review_posted_brief("APPROVE", url)`), the replies post (`replies_posted_brief(links, numbers)`), the push (`pushed_brief(sha, url)`).
  - In `actions.py`:

```python
@dataclass(frozen=True)
class Told:
    text: str
    kind: str = "answer"                 # "progress", "outcome" or "answer"
    outcome: PostOutcome | None = None   # an outcome's

    async def run(self, job: Job, cmd: ReplyCommand, say: Callable[[str], Awaitable[None]] | None = None, *,
                  told: Callable[[Told], Awaitable[None]] | None = None) -> ActionResult
```

  Every text still lands in `ActionResult.texts`. With `told` given, each text goes to `told` and `say` is not called; the progress line of `_post_all` is `kind="progress"`, every `outcome.text` of a post or push is `kind="outcome"` with its `PostOutcome`, anything else `kind="answer"`.

- [ ] **Step 1: Write the failing tests.**

```python
def test_briefs():                                                    # English context
    assert pushed_brief("0f1e2d3c4d65", "https://example.test/c") == Linked("pushed 0f1e2d3c4", ((7, 9, "https://example.test/c"),))
    assert replies_posted_brief({1: "u1", 3: "u3"}, [1, 2, 3]) == Linked("replies 1 2 3 posted", ((8, 1, "u1"), (12, 1, "u3")))
    assert review_posted_brief("APPROVE", "") == Linked("APPROVE posted")
```

In the push, replies and review posting tests: the clean `posted` outcome carries the brief above with the test's own sha, numbers and URLs; an outcome with a "held anyway" note, and every state but `posted`, has `brief is None`.

In `tests/unit/test_reviewer_actions.py`:

```python
async def test_told_gets_each_text_with_its_kind(rig):                # the push_post rig of the file
    got = []
    async def told(t): got.append((t.kind, t.text, t.outcome.state if t.outcome else None))
    said = []
    async def say(text): said.append(text)
    result = await rig.actions.run(job, ReplyCommand("push_post"), say=say, told=told)
    assert got == [("outcome", "Pushed …", "posted"), ("progress", "Checking before posting: post replies 1 3.", None),
                   ("outcome", "Posted 1, not 3 …", "partial")]
    assert said == [] and result.texts == [text for _, text, _ in got]
```

- [ ] **Step 2: Run** the files — the new tests fail.
- [ ] **Step 3: Implement**, with the three Ukrainian texts.
- [ ] **Step 4: Run** `tests/unit -k "reviewer or tg_i18n or dashboard_reviews"` — all pass.
- [ ] **Step 5: Commit** `feat(reviewer): a posted outcome has its few words, and a command says what each text is`

---

### Task 7: A press on a job message is a line of its log

**Files:**
- Modify: `orchestrator/reviewer/replies.py`, `orchestrator/tg_uk/reviewer.py`
- Test: `tests/unit/test_reviewer_replies.py` (new tests; a rig variant whose chat is a real `ReviewerChat` over `live_rig`'s notifier, with the job's message adopted)

**Interfaces:**
- Consumes: `ReviewerChat.press / note / is_live` (Task 5), `Told`, `PostOutcome.brief` (Task 6).
- Produces (behaviour of `ReviewerReplies`):
  - `_start`: for a post or a push, `press = await self._chat.press(job, describe(cmd, job.head_sha))`; only when that is None is the progress line answered as today. The command then runs with `told` bound to the press, and the press ends when the command has run, whatever it did or raised.
  - Each `Told` with a press: `progress` — nothing; `outcome` with a `brief` — `press.add(brief)`; an outcome whose text is one line of at most 200 characters — `press.add(text)`; any other outcome — `press.add(tr(OUTCOME[state]))` and the text as today's reply (`OUTCOME` gains `"refused": N_("refused")`); `answer` — as `_answer`. Without a press every text is answered as today.
  - `_answer(to, text, buttons=None, *, card=True)`: after the text is localized, when `card`, there are no buttons, `to.job_id` is set, and the text is one line of at most 200 characters, it is `self._chat.note(job, text)`; when that returns True nothing is sent. `start()` (the interrupted posts) passes `card=False`.
  - A claimed Yes / No (`_claimed`) whose job's message is live: the echo is deleted (`notifier.delete_message`, a failure logged) and the answers go to `_To(run.message_ids[-1], conf.job_id)`. Not live: as today.
  - `announce_dashboard`: the text is first offered as `self._chat.note(job, linked(text, [(outcome_word, url)]) if url else text)`; the reply as today only when that returns False. The buttons are refreshed either way.

- [ ] **Step 1: Write the failing tests:**

```python
async def test_a_tap_is_one_log_entry_and_no_message(live_rig_replies):
    rig = live_rig_replies                          # address job j1 on acme/app#12, its message adopted as [1001]
    rig.posting.outcomes = {"push_fix": PostOutcome("posted", "Pushed …", pushed_brief(SHA, COMMIT_URL)),
                            "post_replies": PostOutcome("posted", "Posted …", replies_posted_brief({1: "u1", 3: "u3"}, [1, 3]))}
    await rig.tap("rv_pushpost"); await rig.replies.wait_idle()
    assert rig.tg.sent == []
    assert rig.row().log[-1].pieces == [pushed_brief(SHA, COMMIT_URL), replies_posted_brief({1: "u1", 3: "u3"}, [1, 3])]
    assert rig.row().log[-1].pending is False
    assert rig.tg.edits[-1][1].endswith("— 12:22 push and post → pushed 26c4929c5 · replies 1 3 posted")

async def test_an_outcome_to_read_is_a_reply_and_a_word(live_rig_replies):
    rig.posting.outcomes = {"post_replies": PostOutcome("partial", "Partly posted replies on #12 — …\n1: …\n3: not seen")}
    await rig.reply("post replies 1 3"); await rig.replies.wait_idle()
    assert [text for _, text, _ in rig.tg.sent] == ["Partly posted replies on #12 — …\n1: …\n3: not seen"]
    assert [p.text for p in rig.row().log[-1].pieces] == ["partly done"]

async def test_a_short_refusal_is_the_entry(live_rig_replies):       # e.g. "Already pushed as 26c4929c5. Nothing was done."
    ...
    assert rig.tg.sent == [] and rig.row().log[-1].pieces[0].text == "Already pushed as 26c4929c5. Nothing was done."

async def test_a_command_that_raises_ends_its_entry(live_rig_replies):
    rig.posting.raises = RuntimeError("x")
    await rig.tap("rv_push"); await rig.replies.wait_idle()
    assert rig.row().log[0].pending is False
    assert rig.row().log[-1].label.text == "Internal error (RuntimeError); nothing was done."

async def test_a_one_line_answer_is_a_note_a_long_one_a_message(live_rig_replies):
    await rig.reply("post 99")                       # "Unknown number: 99. Nothing was done."
    assert rig.tg.sent == [] and rig.row().log[-1].label.text == "Unknown number: 99. Nothing was done."
    await rig.reply("text 1")                        # several lines
    assert len(rig.tg.sent) == 1

async def test_an_answer_with_buttons_stays_a_message(live_rig_replies):      # the Yes / No echo
async def test_a_claimed_echo_is_deleted_and_answered_on_the_message(live_rig_replies):
    # "push anyway" tapped, Yes tapped: tg.deleted == [echo id]; the push's entry is on the job's message
async def test_interrupted_posts_are_messages(live_rig_replies):     # start() sends, the log is untouched
async def test_the_dashboard_announcement_is_a_note(live_rig_replies):
    await rig.replies.announce_dashboard("j1", ReplyCommand("push"), "posted")
    assert rig.tg.sent == [] and rig.row().log[-1].label == linked("🖥 Dashboard: push — done", [("done", COMMIT_URL)])
```

Write each sketched test in full, with its assertions. The existing tests of the file (whose rig has no live layer) are not edited: they prove the fallback.

- [ ] **Step 2: Run** `tests/unit/test_reviewer_replies.py` — the new tests fail, the old pass.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** `tests/unit/test_reviewer_replies.py tests/unit/test_reviewer_actions.py tests/unit/test_dashboard_reviews.py tests/unit/test_dashboard_actions.py tests/integration/test_reviewer_posting.py tests/unit/test_tg_i18n.py` — all pass.
- [ ] **Step 5: Commit** `feat(reviewer): a press is answered in the job's message`

---

### Task 8: Turns live in the PR's message

**Files:**
- Modify: `orchestrator/reviewer/lines.py` (`turn_state`), `orchestrator/reviewer/jobs.py` (`Plan`, `plan_jobs`), `orchestrator/reviewer/service.py` (`_Outcome`, `_poll`, `_failed`, `_finish`, the constructor), `orchestrator/reviewer/chat.py`, `main.py`, `orchestrator/tg_uk/reviewer.py`
- Test: `tests/unit/test_reviewer_jobs.py` (the file that tests `plan_jobs`), `tests/unit/test_reviewer_service.py`, `tests/unit/test_reviewer_chat.py`

**Interfaces:**
- Consumes: `LiveMessages.turn / clear_turn / close / line`, `pr_subject`, `poll_subject`.
- Produces:
  - `lines.turn_state(change: TurnChange) -> str`: `tr("your turn — {action}", action=tr(change.action))`; for `answer_threads`, `tr("replies in {threads} thread(s) — handle them locally", threads=…)`.
  - `jobs.Turn(number: int, state: str, line: str)` (frozen dataclass). `Plan` gains `turns: list[Turn]` and `cleared: list[int]`. The turn lines move from `Plan.lines` to `Plan.turns` (the `line` is `turn_line(...)` as today). `cleared`: the PRs of `update.gone_turns` that are still in `update.rows` and whose remaining turns of mine would make no turn line by the rule `plan_jobs` uses for new turns. Both are empty on the first poll.
  - `ReviewerChat`:

```python
    async def turn(self, scope: str, number: int, state: str, line: str) -> None
    async def clear_turn(self, scope: str, number: int) -> None
    async def close(self, scope: str, number: int, state: str) -> None
    async def poll_line(self, scope: str, line: str) -> None
```

    With a live layer they call it with `send=lambda text: self.send(text, scope=scope)` (so the line is anchored as today); `turn` and `poll_line` without one send the line as today, the other two do nothing.
  - `ReviewerService.__init__` gains the keyword `chat: ReviewerChat | None = None`. `_finish`: each turn through `chat.turn` (without a chat: `self._send(turn.line, scope=ctx.scope)`, as today); each `cleared` through `chat.clear_turn`; each PR that was on the stored board before this poll and is not in `update.rows`, through `chat.close(scope, number, tr("the PR is closed or merged"))`, except on the repo's first poll. The poll-failed and readiness-failed lines go through `chat.poll_line` (without a chat: `_send`, as today). A raise from the chat is logged like a failed line and stops nothing.
  - `main.py` passes `chat=reviewer_chat` to `ReviewerService`.

- [ ] **Step 1: Write the failing tests.**

`plan_jobs`: a new `merge` turn gives `plan.turns == [Turn(2, "your turn — merge", "[acme/app] #2: your turn — merge · u2")]` and no such line in `plan.lines`; a new `answer_threads` turn gives the state `replies in 3 thread(s) — handle them locally`; a PR whose `merge` turn is gone and that has no other line-making turn is in `plan.cleared`, one that still has `resolve_conflicts` is not; the first poll gives neither. The existing assertions on `plan.lines` that name turn lines move to `plan.turns`.

`ReviewerService` (a fake chat recording calls): a poll with a new turn calls `chat.turn("acme/app", 2, "your turn — merge", "[acme/app] #2: your turn — merge · u2")` and sends no line; a gone turn calls `clear_turn`; a PR gone from the board calls `close("acme/app", 2, "the PR is closed or merged")` and the first poll does not; a failed poll calls `poll_line("acme/app", "[acme/app] poll failed: …")`; a chat whose `turn` raises does not stop the poll. The existing tests of the file (no chat) pass unchanged: the lines are sent as today.

`ReviewerChat`: `turn` on a PR with a live job message edits it and sends nothing; without one the line is sent and anchored to the scope; `poll_line` twice deletes the first.

- [ ] **Step 2: Run** — the new tests fail.
- [ ] **Step 3: Implement**, with the Ukrainian texts.
- [ ] **Step 4: Run** `tests/unit -k "reviewer or tg_i18n"` and `tests/integration -k reviewer` — all pass.
- [ ] **Step 5: Commit** `feat(reviewer): a turn is the state of the PR's message, and a line never repeats`

---

### Task 9: A skill run's messages are live

**Files:**
- Modify: `orchestrator/skillflow/chat.py`, `orchestrator/skillflow/runner.py` (`_send_outbox`, `_say`), `orchestrator/skillflow/replies.py` (`_act`, `_answer`), `orchestrator/skillflow/store.py`, `main.py`
- Test: `tests/unit/test_skillflow_chat.py`, `tests/unit/test_skillflow_runner.py`, `tests/unit/test_skillflow_replies.py`, `tests/unit/test_skillflow_store.py`, `tests/unit/skillflow_rig.py` (its `FakeNotifier` gains `edit_message` and `set_buttons` only if a test needs them)

**Interfaces:**
- Consumes: `LiveMessages`, `pr_subject`, `ticket_subject`.
- Produces:
  - `chat.run_subject(run: SkillRun) -> str`: `pr_subject(run.scope, n)` when `run.pr_url` ends in `/pull/<n>` or `/merge_requests/<n>` (a trailing slash allowed), else `ticket_subject(run.scope, run.ticket_id)`.
  - `SkillChat.__init__` gains the keyword `live: LiveMessages | None = None`, and:

```python
    async def adopt(self, run: SkillRun, ids: list[int], text: str, buttons: list[Button] | None) -> None
    async def note(self, run: SkillRun, text: str) -> bool
    async def settle(self, run: SkillRun) -> None       # the buttons of the run's live message are removed
    def moved(self, chat_id: str, owner: str, old_ids: list[int], new_ids: list[int]) -> None
```

    `adopt` splits `text` into the parts `send` sends (one shared helper) and adopts them under `run_subject(run)`, owner `f"run:{run.id}"`, with `replaces=[ticket_subject(...)]` when the subject is the PR's. `note` is False for a text with a line break, without a layer, or when the subject's live message is not there. `moved` anchors each new id to the run and, when `set(run.ask_message_ids) == set(old_ids)`, stores the new ids as the run's `ask_message_ids`. None of them raises.
  - `SkillStore.set_ask_message_ids(run_id: str, ids: list[int], now: str) -> None`, on the stored row as `drop_sent` writes.
  - `SkillRunner._send_outbox`: once an entry's ids are complete and the entry is dropped from the store, `await self._chat.adopt(run, ids, text, buttons)` unless the entry has `"live": False`. `_say` appends its entry with `"live": False` (the result note stays an ordinary message).
  - `SkillReplies._answer`: for a `SkillRun` target, `if await self._chat.note(target, text): return`, else today's reply. `_act`: after a successful claim, `await self._chat.settle(taken)` before the answer.
  - `main.py`: `SkillChat(notifier, skill_store, translator=translator, live=live)` and `live.on_move("run", skill_chat.moved)`.

- [ ] **Step 1: Write the failing tests.**

```python
def test_run_subject():
    assert run_subject(run(pr_url="")) == "acme/app:ACME-512"
    assert run_subject(run(pr_url="https://github.com/acme-org/acme-app/pull/412")) == "acme/app#412"
    assert run_subject(run(pr_url="https://gitlab.example.test/acme/app/-/merge_requests/7/")) == "acme/app#7"

async def test_a_runs_question_then_its_pr_message_are_one_chain(...):
    await chat.adopt(run, [1001], "question", parked_buttons(run.id))
    assert await chat.note(run, "Approved — the session goes on.")
    run.pr_url = "https://github.com/acme-org/acme-app/pull/412"
    await chat.adopt(run, [1002], "PR opened", None)
    assert tg.deleted == [1001]
    assert tg.edits[-1][:2] == (1002, "PR opened\n\n— 12:22 Approved — the session goes on.")
    assert live.row("7", "acme/app:ACME-512") is None and live.row("7", "acme/app#412").owner == f"run:{run.id}"

async def test_a_note_with_a_line_break_is_refused(...):          # note() is False, nothing edited
async def test_settle_removes_the_buttons(...):                   # row.buttons == [] and the edit carries no keyboard
async def test_moved_keeps_the_asking_message(...):
    chat.moved("7", f"run:{run.id}", [1001], [2001])              # run.ask_message_ids == [1001] before
    assert store.run(run.id).ask_message_ids == [2001] and store.anchor("7", 2001) == run.id
async def test_moved_of_a_message_that_did_not_ask_leaves_the_ask_ids(...)
```

Runner (`tests/unit/test_skillflow_runner.py`, a rig with a live layer): a waiting run's message is adopted with its Approve / Drop buttons; the result note of a run that goes on to publish is sent and not adopted; a long message in three parts is adopted once, with the three ids, after the third part. Replies (`tests/unit/test_skillflow_replies.py`): Approve on a live question sends no reply, the log holds `Approved — the session goes on.` and the buttons are gone; an answer about no run and a comparison's answer are replies as today; without a live layer the existing tests pass unchanged.

- [ ] **Step 2: Run** the skill-flow test files — the new tests fail, the old pass.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** `tests/unit -k "skillflow or tg_live"` and `tests/unit/test_main.py tests/unit/test_main_reviewer.py` (the three known `/data` failures aside) — all pass.
- [ ] **Step 5: Commit** `feat(skillflow): a run's messages are the ticket's live message`

---

### Task 10: The docs, and the whole suite

**Files:**
- Modify: `docs/telegram.md`, `docs/skill-flow.md` (where it describes the run's messages and their answers)

- [ ] **Step 1: Write "Live messages"** in `docs/telegram.md`, before "Reviewer lines": what a subject is, what replaces and what edits, the footer's two kinds of line with the example of the spec's "What the operator sees", the 10 minutes, the 48 hours, the 5 entries, what is never live (the staged flow's messages, the comparison's, the result note, the interrupted-post lines, an answer of several lines), and that a message sent before this version is answered as before. Then bring the sections "Reviewer lines" (the turn line's row, the poll lines), "Replying to reviewer messages", "Posting a review", "Posting re-check replies", "Actions from the dashboard" and the skill-run paragraphs of `docs/skill-flow.md` in line: wherever they say an answer is a reply to the message, say where it goes now. Examples use `acme/app` only.
- [ ] **Step 2: Run the whole suite:** `timeout 600 <main checkout>/.venv/bin/python -m pytest tests --ignore=tests/e2e -q -p no:cacheprovider > /tmp/live-suite.log 2>&1; tail -25 /tmp/live-suite.log` — only the four known failures.
- [ ] **Step 3: Run** `ruff check orchestrator/tg_live.py orchestrator/reviewer orchestrator/skillflow integrations/telegram main.py` with the main checkout's interpreter (`-m ruff`) — no new finding.
- [ ] **Step 4: Commit** `docs(telegram): the live messages`
