# Session Autopilot — Design Spec

## Intent

DMs with active campaigns spend time chasing "can everyone make this week?" via polls and DMs. The bot already has each player's availability and the campaign schedule. Session Autopilot connects them: the bot confirms attendance automatically, creates Discord Events only when quorum is met, suggests alternate dates when it isn't, and helps fill vacancies when roster members leave.

## Why

The existing campaign system handles creation, roster join/leave, and session-complete tracking. But the recurring "is everyone coming?" loop is entirely manual. This is the highest-friction part of running a recurring campaign and the bot has all the data to automate it.

## Goals

1. DMs never ask "can everyone make it?" — the bot handles confirmation
2. Discord Events only appear when a session is confirmed (no event spam)
3. DMs stay in control — bot suggests, DM decides
4. Roster vacancies get filled from compatible players without the DM manually searching

## Non-Goals

- Auto-rescheduling without DM approval
- Public scheduling channel posts for session confirmations (that's the existing `/windows` flow)
- Changing a campaign's permanent schedule (day/block/cadence)
- Auto-accepting backfill applicants

## Anti-Goals

- Bot spamming Discord Events for unconfirmed sessions
- Bot adding players to a roster without DM consent
- Bot cancelling sessions without DM decision

## Constraints

- Existing schema: campaigns table has day_of_week, block, cadence, player_min, player_max
- Sessions table tracks per-session state (scheduled/cancelled/completed)
- Campaign roster has active/left status
- Availability is per-date per-block; recurring_availability is per-weekday per-block
- All queries must scope by guild_id
- Bot DMs require the user to share a server with the bot (guaranteed for roster members)
- Feature must be toggleable via existing `guild_features` system

## Approaches

### A. Scheduler-driven confirmation loop (recommended)

Scheduled job runs daily, checks active campaigns with `auto_confirm = true`. For campaigns whose next session is `lead_time` days away, initiates confirmation. Bot DMs roster members with confirm/can't buttons. Tracks responses in a new `session_confirmations` table. At `rsvp_cutoff` hours before session, evaluates quorum. Creates Discord Event on confirmation or alerts DM on shortfall.

**Tradeoff:** Relies on scheduler running reliably. Already proven — purge, reminders, widget all use it.

### B. Command-triggered confirmation

DM runs `/session-confirm` manually each week. Same flow, but DM remembers to trigger it.

**Tradeoff:** Defeats the purpose. DM still has to remember.

### C. Discord Event as the RSVP mechanism

Create the event immediately at lead_time, use Discord's native RSVP. Check Going count at cutoff.

**Tradeoff:** Floods server with unconfirmed events. User explicitly rejected this.

**Decision: Approach A** — scheduler-driven, DM-controlled, event only on confirmation.

## Design

### New Feature Toggle

`session_autopilot` — added to `guild_features`. Off by default (opt-in, since it DMs players).

### New Campaign Columns

```sql
ALTER TABLE campaigns ADD COLUMN auto_confirm INTEGER NOT NULL DEFAULT 0;
ALTER TABLE campaigns ADD COLUMN lead_time_days INTEGER NOT NULL DEFAULT 7;
ALTER TABLE campaigns ADD COLUMN rsvp_cutoff_hours INTEGER NOT NULL DEFAULT 24;
```

### New Table: session_confirmations

```sql
CREATE TABLE IF NOT EXISTS session_confirmations (
    session_id INTEGER NOT NULL,
    user_id INTEGER NOT NULL,
    status TEXT NOT NULL DEFAULT 'pending'
        CHECK (status IN ('pending', 'confirmed', 'declined')),
    notified_at TEXT,
    responded_at TEXT,
    PRIMARY KEY (session_id, user_id),
    FOREIGN KEY (session_id) REFERENCES sessions(id),
    FOREIGN KEY (user_id) REFERENCES users(user_id)
);
```

### New Table: backfill_requests

```sql
CREATE TABLE IF NOT EXISTS backfill_requests (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    campaign_id INTEGER NOT NULL,
    user_id INTEGER NOT NULL,
    status TEXT NOT NULL DEFAULT 'pending'
        CHECK (status IN ('pending', 'accepted', 'declined')),
    requested_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ', 'now')),
    resolved_at TEXT,
    FOREIGN KEY (campaign_id) REFERENCES campaigns(id),
    FOREIGN KEY (user_id) REFERENCES users(user_id)
);
```

### Flow: Session Confirmation Loop

```
Scheduler (daily check)
  │
  ├─ For each active campaign with auto_confirm = true:
  │   ├─ Calculate next session date from cadence
  │   ├─ Is next session lead_time_days away?
  │   │   No → skip
  │   │   Yes → create session row (if not exists), status = 'scheduled'
  │   │
  │   ├─ DM each active roster member (if not already notified):
  │   │   "Session 12 — Fri 20 Dec, Evening. Can you make it?"
  │   │   [Confirm] [Can't Make It]
  │   │   Insert session_confirmations row, status = 'pending'
  │   │
  │   ├─ Check responses at rsvp_cutoff:
  │   │   confirmed >= player_min?
  │   │   │
  │   │   Yes → Create Discord Event
  │   │       → DM the DM: "Session confirmed, N/M attending"
  │   │       → Update session status
  │   │
  │   │   No → DM the DM:
  │   │       "Only N/M confirmed for Fri. Alternatives from roster availability:"
  │   │       "• Sat PM — 4/5 available"
  │   │       "• Sun AM — 5/5 available"
  │   │       [Reschedule to Sat PM] [Reschedule to Sun AM] [Cancel Session]
  │   │
  │   │   DM picks reschedule → update session date, re-DM roster, loop restarts
  │   │   DM picks cancel → session status = 'cancelled', notify roster
```

### Flow: Backfill

```
Roster member leaves (existing button) or DM removes them
  │
  ├─ Roster count < player_min?
  │   No → continue normally
  │   Yes → DM the DM:
  │       "Roster below minimum (N/M). Advertise the open seat?"
  │       [Advertise] [Not Now]
  │
  ├─ DM clicks Advertise:
  │   Bot posts in scheduling channel (from guild config):
  │   "Campaign X needs 1 player — Fridays Evening, D&D 5e · Heroic"
  │   Only @-mentions players who:
  │     - Have availability on that day/block
  │     - Match at least one campaign tag (if tags exist)
  │     - Are not already on the roster
  │   [Request to Join] button
  │
  ├─ Player clicks Request to Join:
  │   Insert backfill_requests row, status = 'pending'
  │   DM the DM:
  │   "PlayerX wants to join Campaign Y."
  │   "Preferences: D&D 5e, Heroic, High Fantasy"
  │   "Available: Fridays Evening ✓"
  │   [Accept] [Decline]
  │
  ├─ DM accepts → add to roster, notify player, check if vacancy filled
  │   DM declines → notify player, vacancy stays open
```

### New/Modified Commands

| Command | Description |
|---------|-------------|
| `/campaign-create` | Add `auto_confirm` toggle, `lead_time`, `rsvp_cutoff` options |
| `/campaign-settings` | New: edit auto_confirm, lead_time, rsvp_cutoff for existing campaign |
| `/campaign-status` | Add: next session confirmation status (N confirmed, N pending, N declined) |
| `/gf-config feature` | Add `session_autopilot` toggle |

### Persistent Views

| View | Buttons | Where |
|------|---------|-------|
| `SessionConfirmView` | Confirm / Can't Make It | DM to roster member |
| `RescheduleView` | Alternate date buttons / Cancel Session | DM to campaign creator |
| `BackfillPostView` | Request to Join | Scheduling channel post |
| `BackfillApprovalView` | Accept / Decline | DM to campaign creator |

### Scheduler Jobs

| Job | Schedule | Action |
|-----|----------|--------|
| `session_confirm_send` | Daily 09:00 UTC | Send confirmation DMs for sessions at lead_time |
| `session_confirm_check` | Hourly | Check cutoff-reached sessions for quorum |

### Builder Check Resolutions

1. **Sessions table:** Populate it properly — one row per upcoming session. `session_confirmations` FK to `sessions.id`. Existing `sessions_completed` counter stays as the progress metric; sessions table is the detail.

2. **Alternate date availability source:** Query both `recurring_availability` (weekday patterns) and `availability` (explicit dates). Recurring first for coverage, explicit to refine. Union the results for roster member availability on candidate dates.

3. **Backfill post lifetime:** Active until vacancy filled or DM dismisses. Add "Close Posting" button on the backfill channel post. DM can choose to run below min — their call.

4. **Multiple campaigns same day/block:** Handle independently. Each campaign confirms its own roster. A player on two rosters gets two separate DMs. No conflict resolution needed.

5. **Cancelled sessions:** Do NOT count toward `sessions_completed`. Progress bar and auto-complete only advance on completed sessions.

6. **Campaign paused with pending confirmations:** Cancel all pending confirmations (set to `declined`), skip that session, don't create event. Resume picks up from next session in cadence.

7. **DM failure handling:** Log and mark confirmation as `pending` with note. Include "N unreachable" in DM's quorum report. Same pattern as `_game_reminders`.

### What's Left to the Builder

- Exact embed formatting for confirmation DMs, reschedule options, and backfill posts
- Whether `lead_time_days` and `rsvp_cutoff_hours` get DM preference defaults (like existing `default_player_cap`)
