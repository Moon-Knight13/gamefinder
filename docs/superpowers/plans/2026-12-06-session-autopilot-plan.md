# Session Autopilot Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Automate campaign session attendance confirmation, reschedule when quorum isn't met, and fill roster vacancies from compatible players.

**Architecture:** Scheduler-driven confirmation loop. Daily job DMs roster members for upcoming sessions. Hourly job checks quorum at cutoff. Discord Events created only on confirmation. Backfill posts to scheduling channel with DM approval gate.

**Tech Stack:** Python, discord.py 2.4+ (persistent views, DMs, scheduled events), SQLite, APScheduler

**Spec:** `docs/superpowers/specs/2026-12-06-session-autopilot-design.md`

## Global Constraints

- All queries scope by `guild_id` — no cross-guild data leakage
- Feature gated behind `session_autopilot` guild toggle (off by default)
- Discord Events only created when quorum confirmed
- DM stays in control — bot suggests, never auto-decides
- Schema migrations idempotent (try/except ALTER pattern from database.py)
- Cancelled sessions do NOT count toward `sessions_completed`

## Review Focus

1. **Campaign with no roster members:** `_session_confirm_send` should skip campaigns where active roster is empty, not send zero DMs and auto-confirm at cutoff.
2. **Player on two campaign rosters same day/block:** Gets two separate confirmation DMs. Confirming one must not affect the other. `session_confirmations` is keyed on `(session_id, user_id)` — distinct sessions = distinct rows.
3. **Reschedule to a date that's also another campaign's session:** No conflict check in spec. Bot should not block it — DM decides. But the DM's embed should show if the player is on another campaign that day.
4. **Backfill request from player already on roster (re-join after leaving):** `campaign_roster` has `status='left'` rows. Backfill accept should update status back to `'active'`, not INSERT OR IGNORE.
5. **Lead time shorter than cutoff:** `lead_time_days=1` with `rsvp_cutoff_hours=24` means cutoff arrives at send time. Scheduler should handle gracefully — send and check in same cycle, don't create two session rows.

---

### Task 1: Schema Migration — New Tables and Columns

**Files:**
- Modify: `bot/db/database.py` (migration block ~line 75)

**Interfaces:**
- Consumes: nothing
- Produces: `session_confirmations` table, `backfill_requests` table, `auto_confirm`/`lead_time_days`/`rsvp_cutoff_hours` columns on campaigns, `session_autopilot` feature toggle

- [ ] **Step 1: Write failing test for migration**

```python
# tests/test_schema_migration.py
@pytest.mark.asyncio
async def test_session_autopilot_schema():
    db = await create_test_db()
    # Verify new columns exist on campaigns
    row = await db.fetch_one("PRAGMA table_info(campaigns)")
    cols = {r["name"] for r in await db.fetch_all("PRAGMA table_info(campaigns)")}
    assert "auto_confirm" in cols
    assert "lead_time_days" in cols
    assert "rsvp_cutoff_hours" in cols
    # Verify new tables exist
    await db.execute("SELECT * FROM session_confirmations LIMIT 0")
    await db.execute("SELECT * FROM backfill_requests LIMIT 0")
```

- [ ] **Step 2: Run test to verify it fails**

Run: `pytest tests/test_schema_migration.py::test_session_autopilot_schema -v`
Expected: FAIL

- [ ] **Step 3: Add migration to `bot/db/database.py`**

Add a new version block (v5 or next) after existing migrations. Use the same `try/except` ALTER pattern as v3 (line 75). Add `session_confirmations` and `backfill_requests` CREATE TABLE IF NOT EXISTS. Add `session_autopilot` to the default features insert pattern.

- [ ] **Step 4: Add `session_autopilot` to `FEATURE_DESCRIPTIONS` in `bot/cogs/settings.py`**

```python
"session_autopilot": "Automated session confirmation and backfill (DMs roster members)",
```

- [ ] **Step 5: Run test to verify it passes**

Run: `pytest tests/test_schema_migration.py::test_session_autopilot_schema -v`
Expected: PASS

- [ ] **Step 6: Run full suite**

Run: `pytest tests/ -x -q`
Expected: All pass (no regressions)

- [ ] **Step 7: Commit**

```bash
git add bot/db/database.py bot/cogs/settings.py tests/test_schema_migration.py
git commit -m "feat(autopilot): add schema for session confirmations and backfill"
```

---

### Task 2: Session Confirmation Queries

**Files:**
- Modify: `bot/db/queries.py`
- Create: `tests/test_autopilot_queries.py`

**Interfaces:**
- Consumes: schema from Task 1
- Produces:
  - `create_session_row(db, campaign_id, session_number, date) -> int` — returns session ID, idempotent
  - `get_pending_sessions(db, guild_id, target_date) -> list[dict]` — campaigns with auto_confirm needing confirmation DMs
  - `create_confirmation(db, session_id, user_id) -> None` — insert pending confirmation
  - `update_confirmation(db, session_id, user_id, status: str) -> None` — confirmed/declined
  - `get_session_confirmations(db, session_id) -> list[dict]` — all confirmations for a session
  - `get_sessions_at_cutoff(db, guild_id) -> list[dict]` — sessions past rsvp_cutoff needing quorum check
  - `get_roster_availability(db, guild_id, campaign_id, dates: list[str]) -> dict[str, list[int]]` — roster member availability across candidate dates, checking both `availability` and `recurring_availability`
  - `create_backfill_request(db, campaign_id, user_id) -> int` — returns request ID
  - `update_backfill_request(db, request_id, status: str) -> None`
  - `get_pending_backfill_requests(db, campaign_id) -> list[dict]`

- [ ] **Step 1: Write failing tests for `create_session_row` and `get_pending_sessions`**

```python
@pytest.mark.asyncio
async def test_create_session_row_idempotent(db):
    sid1 = await queries.create_session_row(db, campaign_id=1, session_number=1, date="2026-12-20")
    sid2 = await queries.create_session_row(db, campaign_id=1, session_number=1, date="2026-12-20")
    assert sid1 == sid2

@pytest.mark.asyncio
async def test_get_pending_sessions(db):
    # Setup: guild, campaign with auto_confirm=1, lead_time_days=7
    # Date = 7 days from now
    results = await queries.get_pending_sessions(db, guild_id, target_date)
    assert len(results) == 1
    assert results[0]["campaign_id"] == campaign_id
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `pytest tests/test_autopilot_queries.py -v -k "session_row or pending_sessions"`
Expected: FAIL

- [ ] **Step 3: Implement `create_session_row` and `get_pending_sessions`**

`create_session_row`: INSERT OR IGNORE into sessions, return id via SELECT. `get_pending_sessions`: JOIN campaigns with sessions on date match, WHERE `auto_confirm=1` AND `status='active'` AND session not already confirmed/cancelled AND guild feature enabled.

- [ ] **Step 4: Run tests to verify pass**

Run: `pytest tests/test_autopilot_queries.py -v -k "session_row or pending_sessions"`
Expected: PASS

- [ ] **Step 5: Write failing tests for confirmation CRUD**

```python
@pytest.mark.asyncio
async def test_confirmation_lifecycle(db):
    await queries.create_confirmation(db, session_id=1, user_id=100)
    rows = await queries.get_session_confirmations(db, session_id=1)
    assert len(rows) == 1
    assert rows[0]["status"] == "pending"
    await queries.update_confirmation(db, session_id=1, user_id=100, status="confirmed")
    rows = await queries.get_session_confirmations(db, session_id=1)
    assert rows[0]["status"] == "confirmed"
```

- [ ] **Step 6: Implement confirmation CRUD**

Standard INSERT/UPDATE/SELECT on `session_confirmations`.

- [ ] **Step 7: Write failing test for `get_roster_availability`**

```python
@pytest.mark.asyncio
async def test_roster_availability_combines_sources(db):
    # Setup: user with recurring_availability for Friday evening
    # and explicit availability for a specific Saturday
    result = await queries.get_roster_availability(
        db, guild_id, campaign_id,
        ["2026-12-20", "2026-12-21"]  # Fri, Sat
    )
    assert user_id in result["2026-12-20"]  # from recurring
    assert user_id in result["2026-12-21"]  # from explicit
```

- [ ] **Step 8: Implement `get_roster_availability`**

Query `availability` table for explicit date matches, UNION with `recurring_availability` where weekday matches the candidate date's weekday. Filter to active roster members only via JOIN with `campaign_roster`.

- [ ] **Step 9: Write failing tests for backfill queries**

```python
@pytest.mark.asyncio
async def test_backfill_request_lifecycle(db):
    rid = await queries.create_backfill_request(db, campaign_id=1, user_id=200)
    pending = await queries.get_pending_backfill_requests(db, campaign_id=1)
    assert len(pending) == 1
    await queries.update_backfill_request(db, rid, status="accepted")
    pending = await queries.get_pending_backfill_requests(db, campaign_id=1)
    assert len(pending) == 0
```

- [ ] **Step 10: Implement backfill queries**

Standard INSERT/UPDATE/SELECT on `backfill_requests`.

- [ ] **Step 11: Run full suite**

Run: `pytest tests/ -x -q`
Expected: All pass

- [ ] **Step 12: Commit**

```bash
git add bot/db/queries.py tests/test_autopilot_queries.py
git commit -m "feat(autopilot): add session confirmation and backfill queries"
```

---

### Task 3: Persistent Views — Confirm, Reschedule, Backfill

**Files:**
- Create: `bot/cogs/autopilot.py`
- Create: `tests/test_autopilot_views.py`

**Interfaces:**
- Consumes: queries from Task 2, `create_game_event` from `bot/cogs/games.py:85`, `_next_weekday` and `_session_dates` from `bot/cogs/campaigns.py:37`
- Produces:
  - `SessionConfirmView(db)` — persistent view with Confirm/Can't buttons, keyed by `autopilot:confirm:{session_id}`
  - `RescheduleView(db)` — persistent view with alternate date buttons + Cancel, keyed by `autopilot:reschedule:{session_id}`
  - `BackfillPostView(db)` — persistent view with Request to Join button, keyed by `autopilot:backfill:{campaign_id}`
  - `BackfillApprovalView(db)` — persistent view with Accept/Decline buttons, keyed by `autopilot:approve:{request_id}`
  - `setup(bot)` cog setup function registering persistent views

- [ ] **Step 1: Write failing test for `SessionConfirmView` confirm button**

```python
@pytest.mark.asyncio
async def test_confirm_button_updates_status(db, make_interaction):
    view = SessionConfirmView(db)
    interaction = make_interaction(custom_id="autopilot:confirm:1", user_id=100)
    await view.on_confirm(interaction)
    rows = await queries.get_session_confirmations(db, session_id=1)
    assert rows[0]["status"] == "confirmed"
```

- [ ] **Step 2: Run test to verify it fails**

Run: `pytest tests/test_autopilot_views.py::test_confirm_button -v`
Expected: FAIL

- [ ] **Step 3: Implement `SessionConfirmView`**

Persistent view with two buttons. Extract `session_id` from `custom_id`. Call `queries.update_confirmation`. Respond ephemeral "Confirmed!" or "Marked as can't make it". Follow `RosterView` pattern from `bot/cogs/campaigns.py:115`.

- [ ] **Step 4: Write failing test for `RescheduleView`**

```python
@pytest.mark.asyncio
async def test_reschedule_updates_session_date(db, make_interaction):
    view = RescheduleView(db)
    interaction = make_interaction(custom_id="autopilot:reschedule:1:2026-12-21:evening")
    await view.on_reschedule(interaction)
    # Session date should be updated, confirmations reset
```

- [ ] **Step 5: Implement `RescheduleView`**

Dynamic buttons built from alternate dates. Each button's custom_id encodes `session_id:date:block`. On click: update session date, reset all confirmations to `pending`, re-DM roster. Cancel button sets session `status='cancelled'` and notifies roster.

- [ ] **Step 6: Write failing test for `BackfillPostView` and `BackfillApprovalView`**

```python
@pytest.mark.asyncio
async def test_backfill_request_creates_pending(db, make_interaction):
    view = BackfillPostView(db)
    interaction = make_interaction(custom_id="autopilot:backfill:1", user_id=200)
    await view.on_request_join(interaction)
    pending = await queries.get_pending_backfill_requests(db, campaign_id=1)
    assert len(pending) == 1

@pytest.mark.asyncio
async def test_backfill_accept_adds_to_roster(db, make_interaction):
    view = BackfillApprovalView(db)
    interaction = make_interaction(custom_id="autopilot:approve:1:accept")
    await view.on_accept(interaction)
    roster = await queries.get_roster(db, guild_id, campaign_id=1)
    assert any(r["user_id"] == 200 for r in roster)
```

- [ ] **Step 7: Implement `BackfillPostView` and `BackfillApprovalView`**

`BackfillPostView`: Request to Join + Close Posting buttons. On join: insert backfill_request, DM campaign creator with approval view. On close: delete/disable the post. `BackfillApprovalView`: Accept/Decline. Accept: `add_to_roster` (or update status to `'active'` for re-joins), notify player. Decline: update request, notify player.

- [ ] **Step 8: Register persistent views in `setup(bot)`**

```python
async def setup(bot):
    bot.add_view(SessionConfirmView(bot.db))
    bot.add_view(RescheduleView(bot.db))
    bot.add_view(BackfillPostView(bot.db))
    bot.add_view(BackfillApprovalView(bot.db))
    await bot.add_cog(AutopilotCog(bot))
```

- [ ] **Step 9: Add `"bot.cogs.autopilot"` to `cog_modules` in `bot/bot.py:26`**

- [ ] **Step 10: Run full suite**

Run: `pytest tests/ -x -q`
Expected: All pass

- [ ] **Step 11: Commit**

```bash
git add bot/cogs/autopilot.py bot/bot.py tests/test_autopilot_views.py
git commit -m "feat(autopilot): add persistent views for confirm, reschedule, backfill"
```

---

### Task 4: Scheduler Jobs — Send Confirmations and Check Quorum

**Files:**
- Modify: `bot/scheduler.py`
- Create: `tests/test_autopilot_scheduler.py`

**Interfaces:**
- Consumes: queries from Task 2, views from Task 3, `create_game_event` from `bot/cogs/games.py:85`, `_next_weekday` and `_session_dates` from `bot/cogs/campaigns.py`
- Produces:
  - `_session_confirm_send(bot)` — daily job, sends confirmation DMs for sessions at lead_time
  - `_session_confirm_check(bot)` — hourly job, checks cutoff-reached sessions for quorum, creates events or alerts DM

- [ ] **Step 1: Write failing test for `_session_confirm_send`**

```python
@pytest.mark.asyncio
async def test_session_confirm_send_creates_confirmations(bot, db):
    # Setup: active campaign with auto_confirm=1, lead_time_days=7
    # Next session date = 7 days from today
    # 3 active roster members
    await _session_confirm_send(bot)
    confirmations = await queries.get_session_confirmations(db, session_id)
    assert len(confirmations) == 3
    assert all(c["status"] == "pending" for c in confirmations)
```

- [ ] **Step 2: Run test to verify it fails**

Run: `pytest tests/test_autopilot_scheduler.py::test_session_confirm_send -v`
Expected: FAIL

- [ ] **Step 3: Implement `_session_confirm_send`**

Loop active guilds → loop campaigns with `auto_confirm=1` and `session_autopilot` feature enabled → calculate next session date from `_next_weekday` + `sessions_completed` offset → check if `lead_time_days` away → create session row → get active roster → DM each with `SessionConfirmView` → insert `session_confirmations`. Skip if already notified (confirmations exist for this session).

- [ ] **Step 4: Write failing test for `_session_confirm_check` — quorum met**

```python
@pytest.mark.asyncio
async def test_quorum_met_creates_event(bot, db):
    # Setup: session with 3/3 confirmed, cutoff reached
    await _session_confirm_check(bot)
    # Discord Event should be created (mock guild.create_scheduled_event)
    # Session status should be 'completed' or 'confirmed'
```

- [ ] **Step 5: Write failing test for `_session_confirm_check` — quorum not met**

```python
@pytest.mark.asyncio
async def test_quorum_not_met_dms_alternatives(bot, db):
    # Setup: session with 1/3 confirmed, 2 declined, cutoff reached
    await _session_confirm_check(bot)
    # DM should be sent to creator with RescheduleView
    # Alternate dates from roster availability included
```

- [ ] **Step 6: Implement `_session_confirm_check`**

Loop sessions past cutoff → count confirmed vs `player_min` → if quorum: `create_game_event`, DM creator "confirmed", update session → if not: `get_roster_availability` for nearby dates (±3 days), DM creator with `RescheduleView` showing alternatives.

- [ ] **Step 7: Register jobs in `setup_scheduler`**

```python
scheduler.add_job(
    _session_confirm_send, "cron", hour=9, minute=0,
    args=[bot], id="session_confirm_send", replace_existing=True,
)
scheduler.add_job(
    _session_confirm_check, "cron", minute=0,
    args=[bot], id="session_confirm_check", replace_existing=True,
)
```

- [ ] **Step 8: Run full suite**

Run: `pytest tests/ -x -q`
Expected: All pass

- [ ] **Step 9: Commit**

```bash
git add bot/scheduler.py tests/test_autopilot_scheduler.py
git commit -m "feat(autopilot): add scheduler jobs for confirmation send and quorum check"
```

---

### Task 5: Campaign Commands — Auto-Confirm Settings and Status

**Files:**
- Modify: `bot/cogs/campaigns.py`
- Create: `tests/test_autopilot_commands.py`

**Interfaces:**
- Consumes: queries from Task 2, `FEATURE_DESCRIPTIONS` from Task 1
- Produces:
  - `/campaign-create` gains optional `auto_confirm`, `lead_time`, `rsvp_cutoff` params
  - `/campaign-settings` new command: edit autopilot settings for existing campaign
  - `/campaign-status` gains confirmation status for next session

- [ ] **Step 1: Write failing test for `/campaign-create` with autopilot params**

```python
@pytest.mark.asyncio
async def test_campaign_create_with_autopilot(cog, interaction):
    await cog.campaign_create.callback(
        cog, interaction, title="Friday D&D",
        day=4, block="evening", auto_confirm=True,
        lead_time=5, rsvp_cutoff=12,
    )
    campaign = await queries.get_campaign(db, 1, guild_id)
    assert campaign["auto_confirm"] == 1
    assert campaign["lead_time_days"] == 5
    assert campaign["rsvp_cutoff_hours"] == 12
```

- [ ] **Step 2: Run test to verify it fails**

Run: `pytest tests/test_autopilot_commands.py::test_campaign_create_with_autopilot -v`
Expected: FAIL

- [ ] **Step 3: Add `auto_confirm`, `lead_time`, `rsvp_cutoff` params to `/campaign-create`**

Optional params with defaults (False, 7, 24). Pass through to `queries.create_campaign`. Modify `create_campaign` query to include new columns.

- [ ] **Step 4: Write failing test for `/campaign-settings`**

```python
@pytest.mark.asyncio
async def test_campaign_settings_updates(cog, interaction):
    await cog.campaign_settings.callback(
        cog, interaction, campaign_id=1, auto_confirm=True, lead_time=3,
    )
    campaign = await queries.get_campaign(db, 1, guild_id)
    assert campaign["auto_confirm"] == 1
    assert campaign["lead_time_days"] == 3
```

- [ ] **Step 5: Implement `/campaign-settings`**

New `@app_commands.command`. Requires campaign creator or admin. Updates specified fields only (partial update pattern like `update_game` in queries.py:235).

- [ ] **Step 6: Write failing test for `/campaign-status` with confirmation info**

```python
@pytest.mark.asyncio
async def test_campaign_status_shows_confirmations(cog, interaction, db):
    # Setup: campaign with session, 2 confirmed, 1 pending
    await cog.campaign_status.callback(cog, interaction, campaign_id=1)
    embed = interaction.response.send_message.call_args[1]["embed"]
    assert "2 confirmed" in embed.fields[-1].value
```

- [ ] **Step 7: Add confirmation status to `_campaign_embed` or `/campaign-status` response**

If campaign has `auto_confirm=1` and a pending/active session: query `get_session_confirmations`, add field showing "Next session: Fri 20 Dec — 2 confirmed, 1 pending, 0 declined".

- [ ] **Step 8: Run full suite**

Run: `pytest tests/ -x -q`
Expected: All pass

- [ ] **Step 9: Commit**

```bash
git add bot/cogs/campaigns.py bot/db/queries.py tests/test_autopilot_commands.py
git commit -m "feat(autopilot): add campaign autopilot settings and status display"
```

---

### Task 6: Backfill — Vacancy Detection and Advertising

**Files:**
- Modify: `bot/cogs/autopilot.py` (from Task 3)
- Modify: `bot/cogs/campaigns.py` (roster leave hook)
- Create: `tests/test_autopilot_backfill.py`

**Interfaces:**
- Consumes: queries from Task 2, views from Task 3, `get_available_users` from `bot/db/queries.py:139`, `get_campaign_tags` from `bot/db/queries.py:825`
- Produces:
  - `check_vacancy(bot, guild_id, campaign_id)` — called after roster leave, DMs creator if below min
  - `post_backfill(bot, guild_id, campaign_id)` — posts filtered vacancy in scheduling channel

- [ ] **Step 1: Write failing test for vacancy detection after roster leave**

```python
@pytest.mark.asyncio
async def test_roster_leave_triggers_vacancy_check(db, bot):
    # Setup: campaign with player_min=3, 3 roster members
    # Remove one member
    await queries.remove_from_roster(db, guild_id, campaign_id, user_id)
    await check_vacancy(bot, guild_id, campaign_id)
    # DM should be sent to creator with Advertise/Not Now buttons
```

- [ ] **Step 2: Run test to verify it fails**

Run: `pytest tests/test_autopilot_backfill.py::test_roster_leave -v`
Expected: FAIL

- [ ] **Step 3: Implement `check_vacancy`**

Get roster count, compare to `player_min`. If below: get creator user, DM with embed showing current roster count vs min, with Advertise/Not Now buttons.

- [ ] **Step 4: Write failing test for `post_backfill`**

```python
@pytest.mark.asyncio
async def test_backfill_post_mentions_matching_players(db, bot):
    # Setup: campaign on Friday evening with D&D 5e tag
    # 2 players with Friday evening availability + D&D 5e preference
    # 1 player with Friday evening availability but no matching preference
    await post_backfill(bot, guild_id, campaign_id)
    # Channel post should mention the 2 matching players, not the 3rd
```

- [ ] **Step 5: Implement `post_backfill`**

Get campaign details + tags. Get scheduling channel from guild config. Query `get_available_users` for campaign day/block. Filter to players matching at least one campaign tag (via `player_tags` table). Exclude current roster members. Post embed with `BackfillPostView`. @-mention matching players.

- [ ] **Step 6: Hook `check_vacancy` into `RosterView.on_leave` in campaigns.py**

After `remove_from_roster`, if `session_autopilot` feature enabled: call `check_vacancy`.

- [ ] **Step 7: Run full suite**

Run: `pytest tests/ -x -q`
Expected: All pass

- [ ] **Step 8: Commit**

```bash
git add bot/cogs/autopilot.py bot/cogs/campaigns.py tests/test_autopilot_backfill.py
git commit -m "feat(autopilot): add vacancy detection and backfill advertising"
```

---

### Task 7: E2E Tests and Docs Update

**Files:**
- Create: `tests/test_e2e_autopilot.py`
- Modify: `README.md`
- Modify: `CHANGELOG.md`
- Modify: `docs/explainer/index.html`

**Interfaces:**
- Consumes: all prior tasks
- Produces: E2E test coverage, updated docs per CLAUDE.md guardrail

- [ ] **Step 1: Write E2E test — full confirmation happy path**

```python
@pytest.mark.asyncio
async def test_e2e_session_confirmed(bot, db):
    # 1. Create guild, users, campaign with auto_confirm
    # 2. Add 3 roster members with Friday evening availability
    # 3. Run _session_confirm_send
    # 4. All 3 confirm
    # 5. Run _session_confirm_check
    # 6. Assert: session status updated, event creation called
```

- [ ] **Step 2: Write E2E test — quorum not met, reschedule**

```python
@pytest.mark.asyncio
async def test_e2e_quorum_not_met_reschedule(bot, db):
    # 1. Create campaign, 3 roster members, only 1 confirms
    # 2. Run _session_confirm_check at cutoff
    # 3. Assert: DM sent to creator with alternate dates
    # 4. Simulate reschedule button click
    # 5. Assert: session date updated, confirmations reset
```

- [ ] **Step 3: Write E2E test — backfill flow**

```python
@pytest.mark.asyncio
async def test_e2e_backfill_flow(bot, db):
    # 1. Campaign with 3/3 roster, player_min=3
    # 2. One player leaves
    # 3. check_vacancy fires
    # 4. DM clicks Advertise
    # 5. Matching player clicks Request to Join
    # 6. DM clicks Accept
    # 7. Assert: player on roster, roster count restored
```

- [ ] **Step 4: Run all E2E tests**

Run: `pytest tests/test_e2e_autopilot.py -v`
Expected: All pass

- [ ] **Step 5: Update `README.md`**

Add `/campaign-settings` to command table. Add "Session Autopilot" to features (collapsible). Update test count.

- [ ] **Step 6: Update `CHANGELOG.md`**

Add `[Unreleased]` section with Session Autopilot entries.

- [ ] **Step 7: Update `docs/explainer/index.html`**

Add a step to the campaign section showing the confirmation loop flow.

- [ ] **Step 8: Run full suite**

Run: `pytest tests/ -x -q`
Expected: All pass

- [ ] **Step 9: Commit**

```bash
git add tests/test_e2e_autopilot.py README.md CHANGELOG.md docs/explainer/index.html
git commit -m "feat(autopilot): add E2E tests and update docs"
```
