# DM-Initiated Session Reschedule — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Let campaign DMs initiate a reschedule from their pre-session DM, poll the party for availability across suggested dates, and confirm the new date — all through Discord button interactions.

**Architecture:** Extends existing autopilot in `bot/cogs/autopilot.py` with new Views for the reschedule poll flow. New `reschedule_polls`, `reschedule_poll_dates`, and `reschedule_poll_responses` tables. Session status gains `'rescheduling'` to guard against quorum check interference. New scheduler job checks poll deadlines.

**Tech Stack:** discord.py (Views, Buttons, Embeds), aiosqlite, APScheduler

**Spec:** `docs/superpowers/specs/2026-12-16-dm-reschedule-design.md`

## Global Constraints

- All DB queries MUST include `guild_id` in WHERE clause
- Views use `custom_id` with `timeout=None` for persistence across bot restarts
- Feature-gated behind existing `session_autopilot` flag
- Session IDs extracted from embed footer (`Session #N` pattern)
- Python 3.12+, ruff lint + format clean
- `ruff check` and `pytest` must pass after every task

## Review Focus

1. **Concurrent reschedule on same session** — if DM taps Reschedule twice before poll sends, two polls could be created. Guard: check for existing `collecting` poll before creating.
2. **Bot restart mid-poll** — Views with `timeout=None` and `custom_id` survive restarts, but the bot must re-register them in `setup_hook`. Add `ReschedulePollView` and `RescheduleResultView` to persistent views.
3. **DM leaves guild while poll is open** — `guild.get_member(creator_id)` returns None. Poll should expire gracefully; session reverts to `scheduled`.
4. **Player responds after poll resolved** — button callback must check `poll.status == 'collecting'` before recording. Add test.
5. **Session date in past after reschedule** — DM picks a date that's already passed by the time they confirm. Validate `chosen_date >= today` before resolving.

---

### Task 1: Schema migration — new tables and session status

**Files:**
- Modify: `bot/db/database.py:236-255` (add v11 migration block)
- Test: `tests/test_schema_migration.py`

**Interfaces:**
- Consumes: nothing
- Produces: `reschedule_polls`, `reschedule_poll_dates`, `reschedule_poll_responses` tables; `campaigns.reschedule_deadline_hours` column; `sessions.status` CHECK widened to include `'rescheduling'`

- [ ] **Step 1: Write failing test for v11 migration**

```python
# tests/test_schema_migration.py — add to existing file
async def test_v11_reschedule_tables_created(db):
    tables = await db.fetch_all(
        "SELECT name FROM sqlite_master WHERE type='table' AND name LIKE 'reschedule_%'"
    )
    table_names = {r["name"] for r in tables}
    assert "reschedule_polls" in table_names
    assert "reschedule_poll_dates" in table_names
    assert "reschedule_poll_responses" in table_names


async def test_v11_reschedule_deadline_column(db):
    row = await db.fetch_one(
        "SELECT reschedule_deadline_hours FROM campaigns LIMIT 0"
    )
    # Query succeeds = column exists


async def test_v11_session_status_rescheduling(db):
    """Session status CHECK accepts 'rescheduling'."""
    await db.execute(
        "INSERT INTO sessions (campaign_id, session_number, date, status)"
        " VALUES (1, 99, '2099-01-01', 'rescheduling')"
    )
    row = await db.fetch_one("SELECT status FROM sessions WHERE session_number = 99")
    assert row["status"] == "rescheduling"
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `.venv/bin/python -m pytest tests/test_schema_migration.py -v -k "v11"`
Expected: FAIL — tables don't exist, column missing, CHECK rejects 'rescheduling'

- [ ] **Step 3: Add v11 migration block in `bot/db/database.py`**

After the v10 block (line ~255), add:
- Check if `reschedule_polls` table exists; if not, create all three tables via `executescript`
- Check if `reschedule_deadline_hours` column exists in campaigns; if not, ALTER TABLE ADD COLUMN
- Widen `sessions.status` CHECK: SQLite can't ALTER CHECK, so recreate table if old schema (same pattern as v2 rsvps migration at line 51). Check by attempting INSERT of `'rescheduling'` status; if it fails, recreate.

Schema for the three tables matches the spec verbatim.

- [ ] **Step 4: Run tests to verify they pass**

Run: `.venv/bin/python -m pytest tests/test_schema_migration.py -v -k "v11"`
Expected: PASS

- [ ] **Step 5: Run full suite**

Run: `.venv/bin/python -m pytest tests/ -x -q`
Expected: all pass

- [ ] **Step 6: Commit**

```bash
git add bot/db/database.py tests/test_schema_migration.py
git commit -m "feat(db): v11 migration — reschedule poll tables and session status"
```

---

### Task 2: Query functions for reschedule polls

**Files:**
- Modify: `bot/db/queries.py` (append new functions after line ~1258)
- Test: `tests/test_reschedule_queries.py` (create)

**Interfaces:**
- Consumes: tables from Task 1
- Produces:
  - `create_reschedule_poll(db: Database, session_id: int, guild_id: int, initiated_by: int, deadline: str, dates: list[dict]) -> int` — returns poll_id
  - `get_reschedule_poll(db: Database, poll_id: int, guild_id: int) -> dict | None`
  - `get_active_poll_for_session(db: Database, session_id: int, guild_id: int) -> dict | None` — returns poll with status='collecting'
  - `record_poll_response(db: Database, poll_id: int, user_id: int, date: str, available: bool, guild_id: int) -> None`
  - `get_poll_responses(db: Database, poll_id: int, guild_id: int) -> list[dict]`
  - `get_poll_summary(db: Database, poll_id: int, guild_id: int) -> dict[str, dict]` — returns `{date: {"available": int, "total": int, "users": list[int]}}`
  - `resolve_poll(db: Database, poll_id: int, guild_id: int, chosen_date: str) -> None` — sets poll status='resolved', updates session date and status back to 'scheduled'
  - `cancel_poll(db: Database, poll_id: int, guild_id: int) -> None` — sets poll status='cancelled', reverts session to 'scheduled'
  - `extend_poll_deadline(db: Database, poll_id: int, guild_id: int, hours: int) -> str` — returns new deadline
  - `get_expired_polls(db: Database, guild_id: int) -> list[dict]` — polls with status='collecting' and deadline < now

- [ ] **Step 1: Write failing tests**

Create `tests/test_reschedule_queries.py`:

```python
GUILD_ID = 100
DM_ID = 200
P1, P2, P3 = 301, 302, 303

async def test_create_and_get_poll(db):
    # setup campaign + session
    poll_id = await queries.create_reschedule_poll(
        db, session_id, GUILD_ID, DM_ID,
        "2026-12-18T09:00:00Z",
        [{"date": "2026-12-22", "block": "evening"}],
    )
    assert poll_id > 0
    poll = await queries.get_reschedule_poll(db, poll_id, GUILD_ID)
    assert poll["status"] == "collecting"
    assert poll["initiated_by"] == DM_ID


async def test_active_poll_guard(db):
    # create poll, then try get_active_poll_for_session
    poll = await queries.get_active_poll_for_session(db, session_id, GUILD_ID)
    assert poll is not None


async def test_record_and_summarize_responses(db):
    await queries.record_poll_response(db, poll_id, P1, "2026-12-22", True, GUILD_ID)
    await queries.record_poll_response(db, poll_id, P2, "2026-12-22", False, GUILD_ID)
    summary = await queries.get_poll_summary(db, poll_id, GUILD_ID)
    assert summary["2026-12-22"]["available"] == 1


async def test_resolve_poll_updates_session(db):
    await queries.resolve_poll(db, poll_id, GUILD_ID, "2026-12-22")
    poll = await queries.get_reschedule_poll(db, poll_id, GUILD_ID)
    assert poll["status"] == "resolved"
    sess = await db.fetch_one("SELECT status, date FROM sessions WHERE id = ?", (session_id,))
    assert sess["status"] == "scheduled"
    assert sess["date"] == "2026-12-22"


async def test_cancel_poll_reverts_session(db):
    await queries.cancel_poll(db, poll_id, GUILD_ID)
    sess = await db.fetch_one("SELECT status FROM sessions WHERE id = ?", (session_id,))
    assert sess["status"] == "scheduled"


async def test_extend_deadline(db):
    new_deadline = await queries.extend_poll_deadline(db, poll_id, GUILD_ID, 24)
    assert new_deadline > poll["deadline"]


async def test_get_expired_polls(db):
    # create poll with past deadline
    polls = await queries.get_expired_polls(db, GUILD_ID)
    assert len(polls) >= 1


async def test_response_after_resolve_rejected(db):
    """Review Focus #4: player responds after poll resolved."""
    await queries.resolve_poll(db, poll_id, GUILD_ID, "2026-12-22")
    poll = await queries.get_reschedule_poll(db, poll_id, GUILD_ID)
    assert poll["status"] == "resolved"
    # record_poll_response should be a no-op or raise when status != collecting
```

Each test needs its own setup (campaign, session, poll). Use `_setup` helper pattern from existing test files.

- [ ] **Step 2: Run tests to verify they fail**

Run: `.venv/bin/python -m pytest tests/test_reschedule_queries.py -v`
Expected: FAIL — functions not defined

- [ ] **Step 3: Implement all query functions in `bot/db/queries.py`**

Each function includes `guild_id` in its WHERE clause (via JOIN to campaigns or direct column). `record_poll_response` checks poll status before inserting. `resolve_poll` updates both the poll status and the session (date + status back to `scheduled`, evaluated stays as-is). `cancel_poll` reverts session status to `scheduled`.

- [ ] **Step 4: Run tests to verify they pass**

Run: `.venv/bin/python -m pytest tests/test_reschedule_queries.py -v`
Expected: PASS

- [ ] **Step 5: Lint check**

Run: `.venv/bin/python -m ruff check bot/db/queries.py tests/test_reschedule_queries.py`
Expected: clean

- [ ] **Step 6: Commit**

```bash
git add bot/db/queries.py tests/test_reschedule_queries.py
git commit -m "feat(db): reschedule poll query functions with tests"
```

---

### Task 3: Session status guard in scheduler

**Files:**
- Modify: `bot/scheduler.py:307-345` (`_session_confirm_send`) and `bot/scheduler.py:431` (`_session_confirm_check`)
- Modify: `bot/db/queries.py` (`get_sessions_at_cutoff`)
- Test: `tests/test_autopilot_scheduler.py`

**Interfaces:**
- Consumes: `get_active_poll_for_session` from Task 2
- Produces: scheduler skips sessions with `status = 'rescheduling'` (already handled by existing `s.status = 'scheduled'` filter in `get_sessions_at_cutoff`); `_session_confirm_send` skips sessions with active polls

- [ ] **Step 1: Write failing test**

```python
async def test_session_confirm_send_skips_rescheduling_session(db):
    cid = await _setup(db)
    # create session, set status to 'rescheduling'
    sid = await queries.create_session_row(db, cid, 1, target.isoformat())
    await db.execute("UPDATE sessions SET status = 'rescheduling' WHERE id = ?", (sid,))
    # run _session_confirm_send
    # verify no DMs sent (session skipped)


async def test_session_confirm_check_skips_rescheduling_session(db):
    cid = await _setup(db)
    sid = await queries.create_session_row(db, cid, 1, yesterday.isoformat())
    await db.execute(
        "UPDATE sessions SET status = 'rescheduling' WHERE id = ?", (sid,)
    )
    # run _session_confirm_check
    # verify session NOT evaluated (status still 'rescheduling', evaluated still 0)
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `.venv/bin/python -m pytest tests/test_autopilot_scheduler.py -v -k "rescheduling"`
Expected: FAIL — 'rescheduling' rejected by old CHECK or unexpected behavior

- [ ] **Step 3: Implement guard**

`get_sessions_at_cutoff` already filters `s.status = 'scheduled'`, so `'rescheduling'` sessions are naturally excluded. Verify this is sufficient. In `_session_confirm_send`, add check: if session exists and has an active reschedule poll, skip (import `get_active_poll_for_session`).

- [ ] **Step 4: Run tests to verify they pass**

Run: `.venv/bin/python -m pytest tests/test_autopilot_scheduler.py -v`
Expected: all pass

- [ ] **Step 5: Commit**

```bash
git add bot/scheduler.py bot/db/queries.py tests/test_autopilot_scheduler.py
git commit -m "feat(scheduler): guard sessions with active reschedule polls"
```

---

### Task 4: Reschedule button on SessionConfirmView + RescheduleInitView

**Files:**
- Modify: `bot/cogs/autopilot.py:165-231` (add Reschedule button to `SessionConfirmView`)
- Create: `bot/cogs/reschedule.py` (new file for reschedule-specific views to avoid bloating autopilot.py further)
- Test: `tests/test_reschedule_views.py` (create)

**Interfaces:**
- Consumes: `create_reschedule_poll`, `get_active_poll_for_session`, `get_roster`, `get_roster_availability` from queries
- Produces:
  - `SessionConfirmView` gains a third "Reschedule" button (custom_id `autopilot:reschedule`, only functional for campaign creator)
  - `RescheduleInitView(db, session_id, guild_id, dates: list[dict])` — DM picks dates, sends poll
  - Poll creation + player DM dispatch on "Send Poll" button press

- [ ] **Step 1: Write failing tests**

```python
# tests/test_reschedule_views.py

async def test_reschedule_button_only_works_for_creator(db, mock_interaction):
    """Non-creator tapping Reschedule gets rejection message."""


async def test_reschedule_button_creates_init_view(db, mock_interaction):
    """Creator tapping Reschedule gets RescheduleInitView with available dates."""


async def test_reschedule_init_send_poll_creates_poll(db, mock_interaction):
    """Tapping 'Send Poll' creates reschedule_poll rows and DMs roster."""


async def test_reschedule_init_send_poll_sets_session_rescheduling(db, mock_interaction):
    """Session status changes to 'rescheduling' after poll sent."""


async def test_reschedule_blocked_if_poll_already_active(db, mock_interaction):
    """Review Focus #1: second reschedule attempt blocked while poll collecting."""
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `.venv/bin/python -m pytest tests/test_reschedule_views.py -v`
Expected: FAIL

- [ ] **Step 3: Add Reschedule button to `SessionConfirmView`**

Add `@discord.ui.button(label="Reschedule", style=discord.ButtonStyle.secondary, custom_id="autopilot:reschedule", emoji="📅")`. Callback: extract session_id from footer, look up campaign creator_id, verify `interaction.user.id == creator_id`. If not creator, ephemeral rejection. If creator, check for active poll (guard), then query DM's availability ±7 days, send `RescheduleInitView` as ephemeral followup.

- [ ] **Step 4: Implement `RescheduleInitView` in `bot/cogs/reschedule.py`**

View with dynamic date toggle buttons (`custom_id=f"resched:toggle:{session_id}:{date}"`) and "Send Poll" button (`custom_id=f"resched:send:{session_id}"`). "Send Poll" callback: creates poll via `create_reschedule_poll`, sets session status to `'rescheduling'`, DMs each active roster member with `ReschedulePollView` (Task 5).

- [ ] **Step 5: Run tests to verify they pass**

Run: `.venv/bin/python -m pytest tests/test_reschedule_views.py -v`
Expected: PASS

- [ ] **Step 6: Lint + full suite**

Run: `.venv/bin/python -m ruff check bot/cogs/ tests/ && .venv/bin/python -m pytest tests/ -x -q`
Expected: clean, all pass

- [ ] **Step 7: Commit**

```bash
git add bot/cogs/autopilot.py bot/cogs/reschedule.py tests/test_reschedule_views.py
git commit -m "feat(autopilot): reschedule button + init view for DM-initiated reschedule"
```

---

### Task 5: ReschedulePollView (player side) + RescheduleResultView (DM side)

**Files:**
- Modify: `bot/cogs/reschedule.py` (add views)
- Test: `tests/test_reschedule_views.py` (extend)

**Interfaces:**
- Consumes: `record_poll_response`, `get_poll_summary`, `get_poll_responses`, `resolve_poll`, `cancel_poll`, `extend_poll_deadline` from Task 2; `get_roster` from existing queries; `_advance_campaign_counter` from scheduler
- Produces:
  - `ReschedulePollView(db, poll_id)` — per-date confirm buttons + "Neither" for players
  - `RescheduleResultView(db, poll_id, guild_id, summary: dict)` — availability matrix + action buttons for DM

- [ ] **Step 1: Write failing tests**

```python
async def test_player_can_vote_on_dates(db, mock_interaction):
    """Player taps date button, response recorded."""


async def test_player_vote_updates_embed(db, mock_interaction):
    """After voting, embed shows player's selections."""


async def test_all_responded_triggers_result(db, mock_interaction):
    """When all roster members respond, bot sends RescheduleResultView to DM."""


async def test_dm_confirm_date_resolves_poll(db, mock_interaction):
    """DM picks a date, session updated, roster notified."""


async def test_dm_cancel_session_from_results(db, mock_interaction):
    """DM cancels, session cancelled, sessions_completed incremented."""


async def test_dm_extend_deadline(db, mock_interaction):
    """DM extends deadline by 24h, poll stays collecting."""


async def test_dm_try_different_dates(db, mock_interaction):
    """DM requests new dates, old poll cancelled, new init view shown."""


async def test_player_vote_after_resolved_rejected(db, mock_interaction):
    """Review Focus #4: late vote gets ephemeral rejection."""


async def test_confirm_past_date_rejected(db, mock_interaction):
    """Review Focus #5: DM can't confirm a date that's already passed."""
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `.venv/bin/python -m pytest tests/test_reschedule_views.py -v -k "player or dm_confirm or dm_cancel or dm_extend or dm_try or resolved or past_date"`
Expected: FAIL

- [ ] **Step 3: Implement `ReschedulePollView`**

Buttons: one per poll date with `custom_id=f"resched:vote:{poll_id}:{date}"`, plus "Neither" button `custom_id=f"resched:vote:{poll_id}:none"`. Callbacks: check poll status is `'collecting'`, then `record_poll_response`. After recording, check if all roster members have responded; if so, build summary and send `RescheduleResultView` to DM.

- [ ] **Step 4: Implement `RescheduleResultView`**

Shows embed with availability grid. Dynamic buttons:
- "Confirm {date}" (green) for each date — `custom_id=f"resched:pick:{poll_id}:{date}"`
- "Extend 24h" (yellow) — `custom_id=f"resched:extend:{poll_id}"`
- "Try Different Dates" (grey) — `custom_id=f"resched:retry:{poll_id}"`
- "Cancel Session" (red) — `custom_id=f"resched:cancel:{poll_id}"`

Confirm callback: validate date >= today, call `resolve_poll`, update session, notify roster, update Discord event if exists. Cancel callback: cancel poll, cancel session, increment `sessions_completed` via `_advance_campaign_counter`, notify roster.

- [ ] **Step 5: Run tests to verify they pass**

Run: `.venv/bin/python -m pytest tests/test_reschedule_views.py -v`
Expected: PASS

- [ ] **Step 6: Lint + full suite**

Run: `.venv/bin/python -m ruff check bot/ tests/ && .venv/bin/python -m pytest tests/ -x -q`
Expected: clean, all pass

- [ ] **Step 7: Commit**

```bash
git add bot/cogs/reschedule.py tests/test_reschedule_views.py
git commit -m "feat(reschedule): player poll view + DM result view with all actions"
```

---

### Task 6: Scheduler job for poll deadline + persistent view registration

**Files:**
- Modify: `bot/scheduler.py` (add `_reschedule_poll_check` job)
- Modify: `bot/bot.py` (register persistent views in `setup_hook`)
- Test: `tests/test_reschedule_scheduler.py` (create)

**Interfaces:**
- Consumes: `get_expired_polls`, `get_poll_summary`, `get_roster` from queries; `RescheduleResultView` from Task 5
- Produces: scheduler job that checks expired polls and DMs results to creator

- [ ] **Step 1: Write failing tests**

```python
async def test_expired_poll_sends_result_to_dm(db):
    """Poll past deadline triggers RescheduleResultView DM to creator."""


async def test_expired_poll_marked_expired(db):
    """Poll status changes to 'expired' after deadline check."""


async def test_non_expired_poll_untouched(db):
    """Poll with future deadline not processed."""
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `.venv/bin/python -m pytest tests/test_reschedule_scheduler.py -v`
Expected: FAIL

- [ ] **Step 3: Implement `_reschedule_poll_check` in `bot/scheduler.py`**

Add scheduler job at `minute=45` (staggered from `:00` send and `:30` quorum check). For each guild: query `get_expired_polls`, build summary via `get_poll_summary`, DM creator with `RescheduleResultView`, set poll status to `'expired'`.

- [ ] **Step 4: Register persistent views in `bot/bot.py`**

In `setup_hook` (or equivalent), add:
```python
from bot.cogs.reschedule import ReschedulePollView, RescheduleResultView
self.add_view(ReschedulePollView())
self.add_view(RescheduleResultView())
```

- [ ] **Step 5: Run tests to verify they pass**

Run: `.venv/bin/python -m pytest tests/test_reschedule_scheduler.py -v`
Expected: PASS

- [ ] **Step 6: Full suite + lint**

Run: `.venv/bin/python -m ruff check bot/ tests/ && .venv/bin/python -m pytest tests/ -x -q`
Expected: clean, all pass

- [ ] **Step 7: Commit**

```bash
git add bot/scheduler.py bot/bot.py tests/test_reschedule_scheduler.py
git commit -m "feat(scheduler): poll deadline check job + persistent view registration"
```

---

### Task 7: Integration test + CHANGELOG + docs

**Files:**
- Create: `tests/test_e2e_reschedule.py`
- Modify: `CHANGELOG.md`
- Modify: `README.md` (command table if applicable)
- Modify: `docs/explainer/index.html` (if architecture changed — likely not, feature addition only)

**Interfaces:**
- Consumes: all prior tasks
- Produces: end-to-end test covering full DM→poll→respond→confirm flow

- [ ] **Step 1: Write end-to-end test**

```python
async def test_full_reschedule_flow(db):
    """DM initiates reschedule → players respond → DM confirms new date."""
    # 1. Setup: campaign, roster, session
    # 2. Simulate DM tapping Reschedule button
    # 3. Simulate DM selecting dates and sending poll
    # 4. Verify session status = 'rescheduling'
    # 5. Simulate all players responding
    # 6. Verify DM receives result summary
    # 7. Simulate DM confirming a date
    # 8. Verify session date updated, status = 'scheduled'
    # 9. Verify poll status = 'resolved'


async def test_full_reschedule_cancel_flow(db):
    """DM initiates reschedule → timeout → DM cancels session."""
    # 1. Setup with past deadline
    # 2. Run _reschedule_poll_check
    # 3. Verify DM receives timeout result
    # 4. Simulate DM cancelling
    # 5. Verify session cancelled, sessions_completed incremented
```

- [ ] **Step 2: Run to verify they pass**

Run: `.venv/bin/python -m pytest tests/test_e2e_reschedule.py -v`
Expected: PASS

- [ ] **Step 3: Update CHANGELOG.md**

Add under `[Unreleased]`:
```
### Added
- DM-initiated session reschedule with party availability poll
- Reschedule button on pre-session confirmation DM (campaign creators only)
- Per-date availability poll sent to roster members via DM
- Availability summary with quorum status for DM decision
- Extend deadline, try different dates, and cancel options
- Configurable reschedule deadline (default 24h)
```

- [ ] **Step 4: Full suite + lint**

Run: `.venv/bin/python -m ruff check bot/ tests/ && .venv/bin/python -m pytest tests/ -x -q`
Expected: clean, all pass

- [ ] **Step 5: Commit**

```bash
git add tests/test_e2e_reschedule.py CHANGELOG.md README.md
git commit -m "test: end-to-end reschedule flow + changelog update"
```
