# Windows Wizard Enhancement — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Enhance the existing `/windows` campaign creation modal with autopilot toggle and cadence field, and add tag breakdown to both game and campaign confirmation embeds.

**Architecture:** Modify `CampaignPostModal` in `bot/cogs/windows.py` to add a 5th TextInput for autopilot (yes/no, default "yes") and pass cadence through the modal. After campaign creation, call `update_campaign_autopilot` to enable autopilot when toggled. Add tag breakdown section to both `GamePostModal` and `CampaignPostModal` confirmation embeds using existing `get_slot_tag_breakdown` / `get_window_tag_breakdown`.

**Tech Stack:** Python, discord.py, aiosqlite

**Spec:** `docs/superpowers/specs/2026-12-08-windows-wizard-enhance-design.md`

## Global Constraints

- All DB queries MUST include `guild_id` in WHERE clause
- Discord modals: max 5 TextInput rows
- `session_autopilot` feature must be enabled for autopilot to function at runtime
- Never place credentials or tokens in repository files

## Review Focus

1. **Autopilot toggle with feature disabled:** DM sets autopilot=yes in modal but `session_autopilot` feature is off for guild. Expected: campaign created with `auto_confirm=1` stored, but autopilot won't fire until feature enabled. Confirmation embed should note this.
2. **Invalid cadence input:** DM types "monthly" or garbage in cadence field. Expected: fall back to "weekly", not error.
3. **Tag breakdown with no tags:** Guild has `game_preferences` feature disabled or no players have tags. Expected: tag section omitted from embed, not empty section.
4. **Campaign modal at max fields:** Modal already has 4 fields, adding autopilot makes 5 (Discord max). If cadence is a 6th field, modal rejects. Expected: cadence encoded in autopilot field or handled differently.
5. **Empty player list for pings:** No consistent players match the slot. Expected: skip ping message, don't send empty mention.

---

### Task 1: Add autopilot + cadence fields to CampaignPostModal

**Files:**
- Modify: `bot/cogs/windows.py:554-678` (CampaignPostModal class)
- Test: `tests/test_windows.py`

**Interfaces:**
- Consumes: `queries.create_campaign(...)` (existing, already accepts `cadence` param), `queries.update_campaign_autopilot(...)` (existing)
- Produces: Enhanced `CampaignPostModal` that sets `auto_confirm=1` and chosen cadence on campaign creation

- [ ] **Step 1: Write failing test — autopilot enabled by default from modal**

```python
async def test_campaign_modal_enables_autopilot(db):
    """Campaign created via modal should have auto_confirm=1 by default."""
    await queries.ensure_guild(db, 1)
    campaign_id = await queries.create_campaign(
        db, guild_id=1, creator_id=100, title="Test",
        description="", day_of_week=4, block="evening",
        session_count=8, cadence="weekly", player_min=3, player_max=6,
    )
    err = await queries.update_campaign_autopilot(db, campaign_id, 1, auto_confirm=1)
    assert err is None
    campaign = await queries.get_campaign(db, campaign_id, 1)
    assert campaign["auto_confirm"] == 1
```

- [ ] **Step 2: Run test to verify it passes** (this tests existing query works — baseline)

Run: `python -m pytest tests/test_windows.py::test_campaign_modal_enables_autopilot -v`
Expected: PASS (existing functions work)

- [ ] **Step 3: Write failing test — cadence passed through modal**

```python
async def test_campaign_modal_cadence(db):
    """Campaign created with biweekly cadence stores correctly."""
    await queries.ensure_guild(db, 1)
    campaign_id = await queries.create_campaign(
        db, guild_id=1, creator_id=100, title="Biweekly Game",
        description="", day_of_week=2, block="afternoon",
        session_count=12, cadence="biweekly", player_min=3, player_max=5,
    )
    campaign = await queries.get_campaign(db, campaign_id, 1)
    assert campaign["cadence"] == "biweekly"
```

- [ ] **Step 4: Run test to verify it passes** (baseline — `create_campaign` already accepts cadence)

Run: `python -m pytest tests/test_windows.py::test_campaign_modal_cadence -v`
Expected: PASS

- [ ] **Step 5: Add autopilot and cadence fields to CampaignPostModal**

In `bot/cogs/windows.py`, add a 5th TextInput to `CampaignPostModal`:

```python
autopilot = discord.ui.TextInput(
    label="Autopilot + Cadence (yes weekly / no / yes biweekly)",
    placeholder="yes weekly",
    default="yes weekly",
    max_length=20,
    required=False,
)
```

This combines autopilot toggle and cadence into one field (keeping within 5-field Discord modal limit). Parse in `on_submit`: split value, first word is yes/no for autopilot, second word (if present) is cadence. Default: autopilot=yes, cadence=weekly.

- [ ] **Step 6: Update `on_submit` to enable autopilot and set cadence**

In `CampaignPostModal.on_submit`:
1. Parse `self.autopilot.value` — extract autopilot boolean and cadence string
2. Pass `cadence` to `queries.create_campaign(...)` call (already accepts it, currently hardcoded as default "weekly")
3. After campaign creation, if autopilot enabled: call `queries.update_campaign_autopilot(db, campaign_id, guild_id, auto_confirm=1)`
4. Add autopilot status line to the confirmation followup message

- [ ] **Step 7: Write test — autopilot parse logic**

```python
def test_parse_autopilot_field():
    """Parse combined autopilot+cadence field value."""
    from bot.cogs.windows import _parse_autopilot_field
    assert _parse_autopilot_field("yes weekly") == (True, "weekly")
    assert _parse_autopilot_field("yes biweekly") == (True, "biweekly")
    assert _parse_autopilot_field("no") == (False, "weekly")
    assert _parse_autopilot_field("yes") == (True, "weekly")
    assert _parse_autopilot_field("garbage") == (True, "weekly")  # safe default
    assert _parse_autopilot_field("") == (True, "weekly")
```

- [ ] **Step 8: Implement `_parse_autopilot_field` in windows.py**

```python
def _parse_autopilot_field(value: str) -> tuple[bool, str]:
```

Split on whitespace. First token: "no" means False, anything else True. Second token: "biweekly" means biweekly, else "weekly". Return `(autopilot_enabled, cadence)`.

- [ ] **Step 9: Run all tests**

Run: `python -m pytest tests/test_windows.py -v`
Expected: all PASS

- [ ] **Step 10: Commit**

```bash
git add bot/cogs/windows.py tests/test_windows.py
git commit -m "feat(windows): add autopilot + cadence to campaign creation modal"
```

---

### Task 2: Add tag breakdown to confirmation embeds

**Files:**
- Modify: `bot/cogs/windows.py:264-351` (GamePostModal.on_submit), `bot/cogs/windows.py:592-678` (CampaignPostModal.on_submit)
- Test: `tests/test_windows.py`

**Interfaces:**
- Consumes: `queries.get_slot_tag_breakdown(db, guild_id, date, block)` (existing), `queries.is_feature_enabled(db, guild_id, "game_preferences")` (existing), `format_tag_breakdown(rows)` (existing in windows.py line 36)
- Produces: Confirmation embeds with tag breakdown field when `game_preferences` feature enabled and tags exist

- [ ] **Step 1: Write failing test — tag breakdown formatting**

```python
async def test_tag_breakdown_in_embed(db):
    """Tag breakdown should format correctly for embed display."""
    from bot.cogs.windows import format_tag_breakdown
    rows = [
        {"user_id": 1, "tag_name": "D&D 5e", "category": "system"},
        {"user_id": 2, "tag_name": "D&D 5e", "category": "system"},
        {"user_id": 3, "tag_name": "Pathfinder", "category": "system"},
        {"user_id": 1, "tag_name": "Serious", "category": "tone"},
    ]
    result = format_tag_breakdown(rows)
    assert "D&D 5e ×2" in result
    assert "Pathfinder ×1" in result
    assert "Serious ×1" in result
```

- [ ] **Step 2: Run test to verify it passes** (existing function should work)

Run: `python -m pytest tests/test_windows.py::test_tag_breakdown_in_embed -v`
Expected: PASS (baseline — format_tag_breakdown already exists)

- [ ] **Step 3: Write test — empty tags produce empty string**

```python
async def test_tag_breakdown_empty():
    from bot.cogs.windows import format_tag_breakdown
    assert format_tag_breakdown([]) == ""
    assert format_tag_breakdown([{"user_id": 1, "tag_name": None, "category": None}]) == ""
```

- [ ] **Step 4: Run test**

Run: `python -m pytest tests/test_windows.py::test_tag_breakdown_empty -v`
Expected: PASS

- [ ] **Step 5: Add tag breakdown to GamePostModal.on_submit**

In `GamePostModal.on_submit`, after building the embed and before sending:
1. Check `is_feature_enabled(db, guild_id, "game_preferences")`
2. If enabled, call `get_slot_tag_breakdown(db, guild_id, self.date_str, self.block)`
3. Format with `format_tag_breakdown(rows)`
4. If non-empty, add embed field: `embed.add_field(name="Player Preferences", value=tag_line, inline=False)`

- [ ] **Step 6: Add tag breakdown to CampaignPostModal.on_submit**

Same pattern. For campaigns, use `get_slot_tag_breakdown` with a sample date for the weekday+block. Compute sample date from `self.weekday` (next occurrence), pass to `get_slot_tag_breakdown`.

- [ ] **Step 7: Run full test suite**

Run: `python -m pytest tests/test_windows.py -v`
Expected: all PASS

- [ ] **Step 8: Commit**

```bash
git add bot/cogs/windows.py tests/test_windows.py
git commit -m "feat(windows): add tag breakdown to game/campaign confirmation embeds"
```

---

### Task 3: Documentation + review focus tests

**Files:**
- Modify: `CHANGELOG.md`, `README.md`
- Test: `tests/test_windows.py`

**Interfaces:**
- Consumes: all changes from Tasks 1-2
- Produces: docs updates, edge case tests from Review Focus

- [ ] **Step 1: Write test — autopilot toggle "no" skips auto_confirm**

```python
def test_parse_autopilot_no():
    from bot.cogs.windows import _parse_autopilot_field
    enabled, cadence = _parse_autopilot_field("no")
    assert enabled is False
    assert cadence == "weekly"
```

- [ ] **Step 2: Write test — invalid cadence falls back to weekly**

```python
def test_parse_autopilot_invalid_cadence():
    from bot.cogs.windows import _parse_autopilot_field
    enabled, cadence = _parse_autopilot_field("yes monthly")
    assert enabled is True
    assert cadence == "weekly"
```

- [ ] **Step 3: Run tests**

Run: `python -m pytest tests/test_windows.py -v`
Expected: all PASS

- [ ] **Step 4: Update CHANGELOG.md**

Under `[Unreleased]` section, add:
```
### Added
- Campaign creation from `/windows` now includes autopilot toggle and cadence selection
- Game and campaign confirmation embeds show player preference tag breakdown
```

- [ ] **Step 5: Update README.md**

Update `/windows` command description to mention autopilot setup capability.

- [ ] **Step 6: Run full test suite**

Run: `python -m pytest --tb=short -q`
Expected: all tests PASS

- [ ] **Step 7: Commit**

```bash
git add CHANGELOG.md README.md tests/test_windows.py
git commit -m "docs: update changelog and readme for windows wizard enhancements"
```
