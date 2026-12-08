# Windows Wizard Enhancement — Design

## Intent

DMs already discover game/campaign creation through `/windows` output buttons.
Two gaps remain: campaign creation doesn't set up autopilot (requires separate
`/campaign-settings` command), and neither modal surfaces game-preference tag
breakdown of available players. Close both gaps inside the existing flow.

## Why

Autopilot is the flagship scheduling feature but requires extra steps after
campaign creation. Folding it into the creation modal makes the happy path
one interaction. Tag breakdown helps DMs see not just *how many* players are
free but *what they want to play*.

## Goals

- Campaign modal auto-enables autopilot (opt-out toggle, default on)
- Campaign modal includes cadence selector (weekly/biweekly)
- Both modal confirmation embeds show tag breakdown of matched players
- Zero new commands — enhance existing `/windows` flow

## Non-goals

- No new `/create-game` command
- No widget "Create Game" buttons (future)
- No player selection checkboxes — notify all matching players as today
- No changes to availability queries or storage

## Anti-goals

- Don't make `/windows` output more complex or slower
- Don't break existing `GamePostModal` / `CampaignPostModal` flows

## Constraints

- Discord modals: max 5 rows of components (TextInput only)
- CampaignPostModal currently has 4 fields (title, description, sessions, max_players)
- Can add 1 more TextInput row (autopilot yes/no) — cadence needs different approach
- Select menus only work in message components, not modals
- Tag breakdown goes in the *response embed* after submit, not in the modal itself

## Approach

**Picked: A — Enhance existing modals in windows.py**

Rejected alternatives:
- B (new `/create-game` command): duplicates what `/windows` buttons do
- C (hybrid shortcut): adds complexity for same result

## Changes

### 1. CampaignPostModal enhancements (windows.py)

- Add 5th TextInput field: "Enable autopilot? (yes/no)" defaulting to "yes"
- On submit: if autopilot enabled, set `auto_confirm=1` on the campaign record
- Cadence: add to the CombinedWindowsView as a select menu *before* the modal
  opens, or use a follow-up select after modal submit. Post-modal select is
  simpler — after campaign is created, send ephemeral with cadence dropdown,
  default weekly.
- Alternative: encode cadence in modal as TextInput "Cadence (weekly/biweekly)"
  with default "weekly" — simpler, stays within modal flow.

### 2. Tag breakdown in confirmation embeds

- After game/campaign creation, the posted embed includes a "Player Preferences"
  section showing tag breakdown from `get_window_tag_breakdown()` or
  `get_slot_tag_breakdown()`.
- Format: `🎲 D&D 5e (3) · Pathfinder (1) | 🎭 Serious (2) · Casual (2)`

### 3. Documentation

- CHANGELOG: entry under [Unreleased]
- README: update `/windows` description to mention autopilot setup

## Left to builder

- Exact embed field formatting and ordering
- Error message wording for invalid cadence/autopilot input
- Whether tag breakdown section appears when no tags exist (skip it)
