# DM-Initiated Session Reschedule

**Issue:** #37
**Status:** Approved

## Intent

Long-running campaigns need frequent rescheduling. Currently this means
back-and-forth Discord messages — confusing for everyone and exactly the
coordination gamefinder should automate. The DM should be able to initiate a
reschedule from their existing pre-session DM and have the bot handle the
party communication.

## Goals

- DM triggers reschedule from the pre-session confirmation DM (button, not slash command)
- DM suggests alternative dates based on their own availability
- Bot polls all active roster members with per-date confirm/decline buttons
- Bot summarises responses to DM after deadline or all responded
- DM picks final date or confirms cancellation
- Roster notified of outcome

## Non-goals

- Slash command for reschedule (button-only for now, command can come later)
- Recurring reschedule rules or auto-suggestion (DM always picks the dates)
- Player-initiated reschedule (DM authority only)

## Anti-goals

- Auto-cancelling without DM confirmation — the bot should never cancel a session
  without explicit DM approval
- Spamming players with repeated polls — one poll per reschedule attempt

## Constraints

- All DB queries must include `guild_id` in WHERE clause
- Views must use `custom_id` with `timeout=None` for persistence across bot restarts
- Session IDs extracted from embed footer (existing pattern via `_extract_session_id`)
- Feature-gated behind `session_autopilot` (existing feature flag)

## Approaches

### A) Extend existing SessionConfirmView + RescheduleView (Recommended)

Add a "Reschedule" button to `SessionConfirmView` (DM's pre-session embed).
New `ReschedulePollView` for players, new `RescheduleResultView` for DM.
Reuse `get_roster_availability` for date suggestions. New `reschedule_polls`
table tracks poll state. Scheduler job checks poll deadlines.

**Pros:** builds on existing patterns, minimal new infrastructure, familiar UX.
**Cons:** autopilot.py grows larger (already ~600 lines).

### B) Separate RescheduleCog

New cog with its own views, slash commands, and scheduler jobs.

**Pros:** clean separation. **Cons:** duplicates patterns from autopilot,
splits related campaign logic across two cogs, more files to maintain.

### C) Slash command only

`/session-reschedule <campaign_id>` triggers the flow.

**Pros:** simple. **Cons:** worse UX — DM must remember command and campaign ID.
Button in existing DM is much more discoverable.

**Chosen: A** — extends existing patterns, best UX, operator confirmed button approach.

## Design

### Session Status Guard

When a reschedule poll is open, the session status changes to `'rescheduling'`.
This prevents `_session_confirm_check` from evaluating the session (it only
queries `status = 'scheduled'`). If the poll is cancelled without picking a
date, status reverts to `'scheduled'` and `evaluated` stays `0` so the normal
quorum check resumes.

Requires widening the CHECK constraint on `sessions.status`:
```sql
CHECK (status IN ('scheduled', 'rescheduling', 'cancelled', 'completed'))
```

### Coexistence with Existing RescheduleView

The existing quick-pick `RescheduleView` (shown on quorum failure) survives
unchanged. Different use case: quorum fails → DM picks nearby date immediately.
The new poll flow is for DM-initiated rescheduling where party input is needed.

### DB Changes

**New table: `reschedule_polls`**

```sql
CREATE TABLE IF NOT EXISTS reschedule_polls (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    session_id INTEGER NOT NULL,
    guild_id INTEGER NOT NULL,
    initiated_by INTEGER NOT NULL,
    status TEXT NOT NULL DEFAULT 'collecting'
        CHECK (status IN ('collecting', 'resolved', 'expired', 'cancelled')),
    deadline TEXT NOT NULL,
    created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ', 'now')),
    FOREIGN KEY (session_id) REFERENCES sessions(id),
    FOREIGN KEY (guild_id) REFERENCES guilds(guild_id)
);
```

**New table: `reschedule_poll_dates`**

```sql
CREATE TABLE IF NOT EXISTS reschedule_poll_dates (
    poll_id INTEGER NOT NULL,
    date TEXT NOT NULL,
    block TEXT NOT NULL,
    PRIMARY KEY (poll_id, date),
    FOREIGN KEY (poll_id) REFERENCES reschedule_polls(id)
);
```

**New table: `reschedule_poll_responses`**

```sql
CREATE TABLE IF NOT EXISTS reschedule_poll_responses (
    poll_id INTEGER NOT NULL,
    user_id INTEGER NOT NULL,
    date TEXT NOT NULL,
    available INTEGER NOT NULL DEFAULT 0,
    responded_at TEXT,
    PRIMARY KEY (poll_id, user_id, date),
    FOREIGN KEY (poll_id) REFERENCES reschedule_polls(id),
    FOREIGN KEY (user_id) REFERENCES users(user_id)
);
```

**Alter campaigns table:**

```sql
ALTER TABLE campaigns ADD COLUMN reschedule_deadline_hours INTEGER NOT NULL DEFAULT 24
```

### New Views (in `bot/cogs/autopilot.py`)

1. **`RescheduleInitView`** — shown to DM after tapping Reschedule button.
   Displays DM's available dates (from `get_roster_availability` or
   `availability` table), lets DM toggle dates on/off, then "Send Poll".
   Uses dynamic buttons with `custom_id=f"resched:date:{poll_id}:{date}"`.

2. **`ReschedulePollView`** — sent as DM to each roster member. Per-date
   confirm buttons + "Neither" button. `custom_id=f"resched:vote:{poll_id}:{date}"`.

3. **`RescheduleResultView`** — sent to DM after deadline or all responded.
   Shows availability matrix. Buttons: "Confirm {date}" for each date meeting
   quorum, "Confirm Anyway" for best below-quorum, "Extend 24h", "Try Different
   Dates", "Cancel Session".

4. **`RescheduleTimeoutView`** — variant of ResultView when deadline reached
   with insufficient responses. Same buttons plus explicit "Cancel This Session?"
   confirmation.

### Modified Views

- **`SessionConfirmView`**: add third button "Reschedule" (yellow, emoji 📅).
  Only shown when the confirming user is the campaign creator (check
  `creator_id` from embed footer session ID lookup). Non-creators see
  existing Confirm/Can't buttons only.

### New Scheduler Job

**`_reschedule_poll_check`** — runs at minute=30 (same schedule as
`_session_confirm_check`). For each guild:
1. Query `reschedule_polls` where `status = 'collecting'` and `deadline < now`
2. For each expired poll: set `status = 'expired'`, DM creator with
   `RescheduleTimeoutView`

Can share the existing `:30` job or be a separate job at `:45` to avoid
contention.

### New Query Functions (in `bot/db/queries.py`)

- `create_reschedule_poll(db, session_id, guild_id, initiated_by, deadline, dates)`
- `get_reschedule_poll(db, poll_id, guild_id)`
- `record_poll_response(db, poll_id, user_id, date, available)`
- `get_poll_responses(db, poll_id, guild_id)`
- `get_poll_summary(db, poll_id, guild_id)` — returns per-date counts
- `resolve_poll(db, poll_id, chosen_date)` — sets status, updates session
- `cancel_poll(db, poll_id)` — sets status to cancelled
- `extend_poll_deadline(db, poll_id, hours)`

### Flow Detail

**DM initiates:**
1. DM taps "Reschedule" on pre-session embed
2. Bot queries DM's availability for ±7 days around session date
3. Bot sends `RescheduleInitView` as ephemeral followup: date buttons + "Send Poll"
4. DM selects dates, taps "Send Poll"
5. Bot creates `reschedule_poll` row + `reschedule_poll_dates` rows
6. Bot DMs each active roster member with `ReschedulePollView`
7. Bot confirms to DM: "Poll sent to N members, deadline: {time}"

**Players respond:**
1. Player taps per-date buttons (toggles available/unavailable)
2. Bot records in `reschedule_poll_responses`
3. Embed updates to show player's current selections
4. If all roster members have responded, bot immediately sends results to DM

**Results:**
1. After all responded OR deadline reached, bot sends `RescheduleResultView` to DM
2. DM picks a date → bot updates session date, notifies roster, updates Discord event
3. DM picks "Extend 24h" → deadline extended, poll stays open
4. DM picks "Try Different Dates" → old poll cancelled, new `RescheduleInitView`
5. DM picks "Cancel Session" → session cancelled, `sessions_completed` incremented, roster notified

### What's left to the builder

- Exact button styling and emoji choices (mockup is reference, not spec)
- Error handling edge cases (bot restart mid-poll, deleted messages)
- Whether "Extend 24h" has a max extension count (suggest: 3 max)
- Whether to add `/campaign-settings reschedule_deadline` command or just
  use the existing AutopilotSettingsView pattern
