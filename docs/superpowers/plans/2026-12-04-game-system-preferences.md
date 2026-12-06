# Game Preferences — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Add three-dimension game preferences (System, Tone, Setting) to GameFinder, captured during `/available` flow, surfaced as DM planning metrics in aggregate views.

**Architecture:** Four new DB tables (`game_tags`, `player_tags`, `game_tag_links`, `campaign_tag_links`). Unified tag model with `category` column covers all three dimensions. Preference capture integrates into `CalendarGrid` view as a step-1 overlay with three color-coded pill rows. Existing `/windows` and `/whofree` gain per-category demand breakdowns. Games and campaigns link to tags via junction tables.

**Tech Stack:** Python 3.12+ / discord.py 2.4+ / aiosqlite / pytest

**Spec:** `docs/superpowers/specs/2026-12-04-game-system-preferences-design.md`

## Global Constraints

- All DB queries MUST include `guild_id` in WHERE clause
- Tag names: max 50 characters, stored with `COLLATE NOCASE`
- Three categories: `system`, `tone`, `setting`
- Max 50 tags per category per guild (150 total max)
- Max 25 picks per category per player (75 total max)
- Feature gated behind `game_preferences` key in `guild_features`
- `/data-delete` must clear `player_tags` rows for that user
- `delete_guild_data` must clear all four new tables

## Review Focus

1. **Empty catalog on first `/available`** — first player in a fresh guild sees three empty rows. "+ Add" must work standalone for all three categories. Test: create guild, run first-time flow with zero tags, add one per category, verify they persist and appear in correct rows.
2. **Tag deletion cascades** — removing a tag must clear all `player_tags` referencing it AND delete rows from `game_tag_links`/`campaign_tag_links`. Test: create tag, link to game, delete tag, verify game still loads and tag link is gone.
3. **Concurrent tag creation race** — two players adding "D&D 5e" in `system` category simultaneously. `UNIQUE (guild_id, category, name)` with `COLLATE NOCASE` handles it via `INSERT OR IGNORE`. Test: insert same (category, name) twice, verify one row.
4. **Same name in different categories** — "Horror" as a Tone and "Horror" as a Setting are distinct entries. `UNIQUE` constraint includes `category`. Test: create "Horror" in both categories, verify two rows.
5. **Window tag breakdown with zero preferences set** — when no players have set preferences, `/windows` shows normal output with no tag lines. Test: generate windows with zero `player_tags` rows, verify clean output without "0 no pref" clutter.

---

### Task 1: Database Schema + Migration + Query Functions

**Files:**
- Modify: `bot/db/database.py` (schema + migration v6)
- Modify: `bot/db/queries.py` (new query functions)
- Test: `tests/test_game_preferences.py`

**Interfaces:**
- Consumes: `Database` class, `ensure_guild`, `ensure_user` from queries
- Produces:
  - `create_tag(db, guild_id, category, name, created_by) -> int | None`
  - `get_tags(db, guild_id, category) -> list[dict]` (sorted by popularity)
  - `get_all_tags(db, guild_id) -> list[dict]` (all categories)
  - `delete_tag(db, guild_id, tag_id) -> None`
  - `rename_tag(db, guild_id, tag_id, new_name) -> None`
  - `set_player_tags(db, guild_id, user_id, tag_ids: list[int]) -> None`
  - `get_player_tags(db, guild_id, user_id) -> list[dict]`
  - `has_player_tags(db, guild_id, user_id) -> bool`
  - `get_window_tag_breakdown(db, guild_id, date_from, date_to) -> list[dict]`
  - `get_slot_tag_breakdown(db, guild_id, date, block) -> list[dict]`
  - `get_game_tags(db, game_id) -> list[dict]`
  - `set_game_tags(db, game_id, tag_ids: list[int]) -> None`
  - `get_campaign_tags(db, campaign_id) -> list[dict]`
  - `set_campaign_tags(db, campaign_id, tag_ids: list[int]) -> None`

- [ ] **Step 1: Write failing tests for tag CRUD**

```python
# tests/test_game_preferences.py
import pytest
from bot.db import queries

GUILD = 1
USER_A = 100
USER_B = 101


@pytest.fixture
async def seeded_db(db):
    await queries.ensure_guild(db, GUILD)
    await queries.ensure_user(db, USER_A)
    await queries.ensure_user(db, USER_B)
    return db


async def test_create_tag(seeded_db):
    tid = await queries.create_tag(seeded_db, GUILD, "system", "D&D 5e", USER_A)
    assert tid > 0
    tags = await queries.get_tags(seeded_db, GUILD, "system")
    assert len(tags) == 1
    assert tags[0]["name"] == "D&D 5e"
    assert tags[0]["category"] == "system"


async def test_duplicate_tag_name_same_category_ignored(seeded_db):
    await queries.create_tag(seeded_db, GUILD, "system", "D&D 5e", USER_A)
    tid2 = await queries.create_tag(seeded_db, GUILD, "system", "d&d 5e", USER_B)
    assert tid2 is None
    tags = await queries.get_tags(seeded_db, GUILD, "system")
    assert len(tags) == 1


async def test_same_name_different_categories_allowed(seeded_db):
    t1 = await queries.create_tag(seeded_db, GUILD, "tone", "Horror", USER_A)
    t2 = await queries.create_tag(seeded_db, GUILD, "setting", "Horror", USER_A)
    assert t1 is not None
    assert t2 is not None
    assert t1 != t2
    tones = await queries.get_tags(seeded_db, GUILD, "tone")
    settings = await queries.get_tags(seeded_db, GUILD, "setting")
    assert len(tones) == 1
    assert len(settings) == 1


async def test_guild_isolation(seeded_db):
    await queries.ensure_guild(seeded_db, 2)
    await queries.create_tag(seeded_db, GUILD, "system", "D&D 5e", USER_A)
    await queries.create_tag(seeded_db, 2, "system", "D&D 5e", USER_A)
    g1 = await queries.get_tags(seeded_db, GUILD, "system")
    g2 = await queries.get_tags(seeded_db, 2, "system")
    assert len(g1) == 1
    assert len(g2) == 1


async def test_tags_sorted_by_popularity(seeded_db):
    t1 = await queries.create_tag(seeded_db, GUILD, "system", "Mothership", USER_A)
    t2 = await queries.create_tag(seeded_db, GUILD, "system", "D&D 5e", USER_A)
    await queries.set_player_tags(seeded_db, GUILD, USER_A, [t2])
    await queries.set_player_tags(seeded_db, GUILD, USER_B, [t2])
    tags = await queries.get_tags(seeded_db, GUILD, "system")
    assert tags[0]["name"] == "D&D 5e"
    assert tags[0]["member_count"] == 2


async def test_max_50_tags_per_category(seeded_db):
    for i in range(50):
        await queries.create_tag(seeded_db, GUILD, "system", f"System {i}", USER_A)
    result = await queries.create_tag(seeded_db, GUILD, "system", "System 50", USER_A)
    assert result is None
    # Other category still has room
    result2 = await queries.create_tag(seeded_db, GUILD, "tone", "Heroic", USER_A)
    assert result2 is not None


async def test_delete_tag_cascades(seeded_db):
    tid = await queries.create_tag(seeded_db, GUILD, "system", "D&D 5e", USER_A)
    await queries.set_player_tags(seeded_db, GUILD, USER_A, [tid])
    await queries.delete_tag(seeded_db, GUILD, tid)
    tags = await queries.get_tags(seeded_db, GUILD, "system")
    assert len(tags) == 0
    prefs = await queries.get_player_tags(seeded_db, GUILD, USER_A)
    assert len(prefs) == 0


async def test_rename_tag(seeded_db):
    tid = await queries.create_tag(seeded_db, GUILD, "system", "DnD 5e", USER_A)
    await queries.rename_tag(seeded_db, GUILD, tid, "D&D 5e")
    tags = await queries.get_tags(seeded_db, GUILD, "system")
    assert tags[0]["name"] == "D&D 5e"


async def test_get_all_tags(seeded_db):
    await queries.create_tag(seeded_db, GUILD, "system", "D&D 5e", USER_A)
    await queries.create_tag(seeded_db, GUILD, "tone", "Heroic", USER_A)
    await queries.create_tag(seeded_db, GUILD, "setting", "High Fantasy", USER_A)
    all_tags = await queries.get_all_tags(seeded_db, GUILD)
    assert len(all_tags) == 3
    categories = {t["category"] for t in all_tags}
    assert categories == {"system", "tone", "setting"}
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `pytest tests/test_game_preferences.py -v`
Expected: FAIL — functions not defined

- [ ] **Step 3: Add schema to `_SCHEMA` in `bot/db/database.py`**

Add four CREATE TABLE statements (`game_tags`, `player_tags`, `game_tag_links`, `campaign_tag_links`) after the `dm_preferences` table in the `_SCHEMA` string. Use exact SQL from spec. Add migration v6 to `_run_migrations()`: check for `game_tags` table existence, create all four tables if missing.

- [ ] **Step 4: Implement tag CRUD query functions in `bot/db/queries.py`**

Add section `# --- Game tags (preferences) ---` after the DM preferences section. Functions:
- `create_tag`: Check 50-per-category cap with `SELECT COUNT(*) ... WHERE guild_id = ? AND category = ?`. Then `INSERT OR IGNORE`. Return `lastrowid` or None if cap hit or duplicate (check `rowcount == 0`).
- `get_tags`: LEFT JOIN `player_tags`, COUNT, GROUP BY, ORDER BY `member_count DESC, name`. Filter by `category`.
- `get_all_tags`: Same join but no category filter.
- `delete_tag`: DELETE from `player_tags` WHERE `tag_id`, DELETE from `game_tag_links` WHERE `tag_id`, DELETE from `campaign_tag_links` WHERE `tag_id`, DELETE from `game_tags` WHERE `id` AND `guild_id`.
- `rename_tag`: UPDATE name WHERE id AND guild_id.

- [ ] **Step 5: Run tests to verify they pass**

Run: `pytest tests/test_game_preferences.py -v`
Expected: all PASS

- [ ] **Step 6: Write failing tests for player tag preferences**

```python
async def test_set_and_get_player_tags(seeded_db):
    s1 = await queries.create_tag(seeded_db, GUILD, "system", "D&D 5e", USER_A)
    t1 = await queries.create_tag(seeded_db, GUILD, "tone", "Heroic", USER_A)
    await queries.set_player_tags(seeded_db, GUILD, USER_A, [s1, t1])
    prefs = await queries.get_player_tags(seeded_db, GUILD, USER_A)
    names = {p["name"] for p in prefs}
    assert names == {"D&D 5e", "Heroic"}
    categories = {p["category"] for p in prefs}
    assert categories == {"system", "tone"}


async def test_set_player_tags_replaces_all(seeded_db):
    s1 = await queries.create_tag(seeded_db, GUILD, "system", "D&D 5e", USER_A)
    s2 = await queries.create_tag(seeded_db, GUILD, "system", "Daggerheart", USER_A)
    t1 = await queries.create_tag(seeded_db, GUILD, "tone", "Heroic", USER_A)
    await queries.set_player_tags(seeded_db, GUILD, USER_A, [s1, s2, t1])
    await queries.set_player_tags(seeded_db, GUILD, USER_A, [s2])
    prefs = await queries.get_player_tags(seeded_db, GUILD, USER_A)
    assert len(prefs) == 1
    assert prefs[0]["name"] == "Daggerheart"


async def test_has_player_tags(seeded_db):
    assert not await queries.has_player_tags(seeded_db, GUILD, USER_A)
    s1 = await queries.create_tag(seeded_db, GUILD, "system", "D&D 5e", USER_A)
    await queries.set_player_tags(seeded_db, GUILD, USER_A, [s1])
    assert await queries.has_player_tags(seeded_db, GUILD, USER_A)


async def test_max_25_picks_per_category(seeded_db):
    ids = []
    for i in range(30):
        tid = await queries.create_tag(seeded_db, GUILD, "system", f"System {i}", USER_A)
        if tid:
            ids.append(tid)
    await queries.set_player_tags(seeded_db, GUILD, USER_A, ids)
    prefs = await queries.get_player_tags(seeded_db, GUILD, USER_A)
    system_prefs = [p for p in prefs if p["category"] == "system"]
    assert len(system_prefs) == 25
```

- [ ] **Step 7: Implement `set_player_tags`, `get_player_tags`, `has_player_tags` in queries.py**

- `set_player_tags`: DELETE all existing for (guild_id, user_id), then INSERT batch. Enforce 25-per-category cap: group `tag_ids` by category (look up each tag), take first 25 per category.
- `get_player_tags`: SELECT with JOIN on `game_tags` for name and category, ordered by category then name.
- `has_player_tags`: `SELECT COUNT(*) > 0`.

- [ ] **Step 8: Run, verify pass**

Run: `pytest tests/test_game_preferences.py -v`
Expected: all PASS

- [ ] **Step 9: Write failing tests for window/slot breakdown queries**

```python
async def test_get_window_tag_breakdown(seeded_db):
    s1 = await queries.create_tag(seeded_db, GUILD, "system", "D&D 5e", USER_A)
    t1 = await queries.create_tag(seeded_db, GUILD, "tone", "Heroic", USER_A)
    await queries.set_player_tags(seeded_db, GUILD, USER_A, [s1, t1])
    await queries.set_player_tags(seeded_db, GUILD, USER_B, [])  # no pref
    await queries.upsert_availability(seeded_db, GUILD, USER_A, "2026-12-13", "evening")
    await queries.upsert_availability(seeded_db, GUILD, USER_B, "2026-12-13", "evening")
    breakdown = await queries.get_window_tag_breakdown(seeded_db, GUILD, "2026-12-13", "2026-12-13")
    # Rows: {date, block, user_id, tag_name (or None), category (or None)}
    tagged = [r for r in breakdown if r["tag_name"] is not None]
    no_pref = [r for r in breakdown if r["tag_name"] is None]
    assert len(tagged) == 2  # USER_A: D&D 5e + Heroic
    assert len(no_pref) == 1  # USER_B
    categories = {r["category"] for r in tagged}
    assert categories == {"system", "tone"}


async def test_get_slot_tag_breakdown(seeded_db):
    s1 = await queries.create_tag(seeded_db, GUILD, "system", "D&D 5e", USER_A)
    t1 = await queries.create_tag(seeded_db, GUILD, "tone", "Heroic", USER_A)
    w1 = await queries.create_tag(seeded_db, GUILD, "setting", "High Fantasy", USER_A)
    await queries.set_player_tags(seeded_db, GUILD, USER_A, [s1, t1, w1])
    await queries.upsert_availability(seeded_db, GUILD, USER_A, "2026-12-13", "evening")
    slot = await queries.get_slot_tag_breakdown(seeded_db, GUILD, "2026-12-13", "evening")
    assert len(slot) == 3  # USER_A: 3 tags across 3 categories
    names = {r["tag_name"] for r in slot}
    assert names == {"D&D 5e", "Heroic", "High Fantasy"}
```

- [ ] **Step 10: Implement `get_window_tag_breakdown` and `get_slot_tag_breakdown` in queries.py**

`get_window_tag_breakdown`: JOIN `availability` LEFT JOIN `player_tags` LEFT JOIN `game_tags`. Return rows of `{date, block, user_id, tag_name, category}`. `tag_name` and `category` are NULL for players with no preferences.

`get_slot_tag_breakdown`: Same join but filtered to single (date, block).

- [ ] **Step 11: Write failing tests for game/campaign tag links**

```python
async def test_set_and_get_game_tags(seeded_db):
    s1 = await queries.create_tag(seeded_db, GUILD, "system", "D&D 5e", USER_A)
    t1 = await queries.create_tag(seeded_db, GUILD, "tone", "Heroic", USER_A)
    game_id = await queries.create_game(
        seeded_db, GUILD, USER_A, "Test", "desc", "2026-12-13", "evening", 5
    )
    await queries.set_game_tags(seeded_db, game_id, [s1, t1])
    tags = await queries.get_game_tags(seeded_db, game_id)
    names = {t["name"] for t in tags}
    assert names == {"D&D 5e", "Heroic"}


async def test_set_and_get_campaign_tags(seeded_db):
    s1 = await queries.create_tag(seeded_db, GUILD, "system", "Daggerheart", USER_A)
    w1 = await queries.create_tag(seeded_db, GUILD, "setting", "High Fantasy", USER_A)
    cid = await queries.create_campaign(
        seeded_db, GUILD, USER_A, "Test Campaign", "desc", 5, "evening", 8
    )
    await queries.set_campaign_tags(seeded_db, cid, [s1, w1])
    tags = await queries.get_campaign_tags(seeded_db, cid)
    names = {t["name"] for t in tags}
    assert names == {"Daggerheart", "High Fantasy"}


async def test_delete_tag_clears_game_link(seeded_db):
    s1 = await queries.create_tag(seeded_db, GUILD, "system", "D&D 5e", USER_A)
    game_id = await queries.create_game(
        seeded_db, GUILD, USER_A, "Test", "desc", "2026-12-13", "evening", 5
    )
    await queries.set_game_tags(seeded_db, game_id, [s1])
    await queries.delete_tag(seeded_db, GUILD, s1)
    tags = await queries.get_game_tags(seeded_db, game_id)
    assert len(tags) == 0
    game = await queries.get_game(seeded_db, game_id, GUILD)
    assert game is not None  # game still exists
```

- [ ] **Step 12: Implement `get_game_tags`, `set_game_tags`, `get_campaign_tags`, `set_campaign_tags` in queries.py**

- `set_game_tags`: DELETE existing links for game_id, INSERT new links. Max 1 tag per category per game — group by category, take first per category.
- `get_game_tags`: SELECT from `game_tag_links` JOIN `game_tags`.
- `set_campaign_tags` / `get_campaign_tags`: Same pattern for `campaign_tag_links`.

- [ ] **Step 13: Run full test file, verify pass**

Run: `pytest tests/test_game_preferences.py -v`
Expected: all PASS

- [ ] **Step 14: Add cleanup to `delete_user_data` and `delete_guild_data` in queries.py**

Add `await db.execute("DELETE FROM player_tags WHERE user_id = ?", (user_id,))` to `delete_user_data`. Add cleanup of `game_tag_links`, `campaign_tag_links`, `player_tags`, `game_tags` to `delete_guild_data`.

- [ ] **Step 15: Add `game_preferences` to `VALID_FEATURES` and `FEATURE_DESCRIPTIONS`**

In `queries.py`, add `"game_preferences"` to `VALID_FEATURES`. In `settings.py`, add `"game_preferences": "Game preferences — system, tone, and setting tags (/available step 1, tags on games)"` to `FEATURE_DESCRIPTIONS`.

- [ ] **Step 16: Commit**

```bash
git add bot/db/database.py bot/db/queries.py bot/cogs/settings.py tests/test_game_preferences.py
git commit -m "feat: game preferences — schema, queries, and tests (3-dimension tags)"
```

---

### Task 2: Preference Pill UI in `/available` Flow

**Files:**
- Modify: `bot/cogs/availability.py` (integrate preference step into CalendarGrid)
- Test: `tests/test_game_preferences.py` (add UI-logic tests)

**Interfaces:**
- Consumes: `queries.get_tags`, `queries.set_player_tags`, `queries.has_player_tags`, `queries.get_player_tags`, `queries.is_feature_enabled`, `queries.create_tag`, `queries.set_dm_pref`, `queries.get_dm_pref`
- Produces: `PreferencePickerView` (discord.py LayoutView) used by `CalendarGrid` on first visit

- [ ] **Step 1: Write failing test for first-visit detection**

```python
async def test_first_visit_detection(seeded_db):
    has = await queries.has_player_tags(seeded_db, GUILD, USER_A)
    prompted = await queries.get_dm_pref(seeded_db, GUILD, USER_A, "prefs_prompted")
    assert not has
    assert prompted is None  # None = never prompted
```

- [ ] **Step 2: Run, verify pass (contract test using existing functions)**

Run: `pytest tests/test_game_preferences.py::test_first_visit_detection -v`
Expected: PASS

- [ ] **Step 3: Implement `PreferencePickerView` in `bot/cogs/availability.py`**

New class `PreferencePickerView(discord.ui.LayoutView)`:
- `__init__(self, db, guild_id, user_id, on_done_callback)` — callback transitions to CalendarGrid
- `build()`: check `is_feature_enabled("game_preferences")`. If disabled, call callback immediately. Otherwise fetch `get_tags` for each category. Render three labeled sections:
  - System row: label with blue dot, pill buttons `ButtonStyle.primary` for selected / `ButtonStyle.secondary` for unselected
  - Tone row: label with emoji prefix (pink not available as ButtonStyle, so use `ButtonStyle.secondary` with pink emoji indicator)
  - Setting row: label with emoji prefix, same button approach
  - Max 5 buttons per ActionRow, max 5 ActionRows per message. With 3 label rows + pills, may need pagination if >~15 total pills. Use separate ActionRows per category, up to 5 pills per row.
- Add "Next: Set Availability", "+ Add" (opens Modal), and "Skip" buttons in final ActionRow.
- Button callback: toggle tag in internal `selected: set[int]`, re-build view.
- "Next" callback: call `set_player_tags` + `set_dm_pref("prefs_prompted", "1")`, then invoke `on_done_callback`.
- "Skip" callback: call `set_dm_pref("prefs_prompted", "1")`, invoke `on_done_callback`.
- `AddTagModal(discord.ui.Modal)`: Select for category (system/tone/setting) + TextInput for name (max 50 chars). On submit: `create_tag`, add to selected, re-build.

- [ ] **Step 4: Modify `AvailabilityCog.available` command to check first-visit**

At start of `/available` handler, after guild/user ensure:
1. Check `is_feature_enabled(db, guild_id, "game_preferences")`
2. If enabled, check `get_dm_pref(db, guild_id, user_id, "prefs_prompted")`
3. If not prompted: show `PreferencePickerView` with callback that builds and shows `CalendarGrid`
4. If prompted: show `CalendarGrid` directly

- [ ] **Step 5: Add "Edit preferences" button to `CalendarGrid.build()` for returning players**

Add a secondary-style button labeled "Edit preferences" to the last ActionRow. On click: show `PreferencePickerView` with callback that re-renders CalendarGrid.

- [ ] **Step 6: Add footer line to CalendarGrid showing selected tags**

In `CalendarGrid.build()`, after loading data, fetch `get_player_tags`. If non-empty, format as color-coded tag labels in footer text. Use emoji prefixes to indicate category since embed footers don't support colored formatting: system tags plain, tone tags with a prefix, setting tags with a prefix. Keep compact.

- [ ] **Step 7: Run existing availability tests to verify no regressions**

Run: `pytest tests/test_availability.py -v`
Expected: all PASS

- [ ] **Step 8: Commit**

```bash
git add bot/cogs/availability.py tests/test_game_preferences.py
git commit -m "feat: 3-dimension preference pills in /available flow"
```

---

### Task 3: Surface Tag Demand in `/windows` and `/whofree`

**Files:**
- Modify: `bot/cogs/windows.py` (add tag breakdown to both views)
- Test: `tests/test_game_preferences.py` (add aggregation formatting tests)

**Interfaces:**
- Consumes: `queries.get_window_tag_breakdown`, `queries.get_slot_tag_breakdown`, `queries.is_feature_enabled`
- Produces:
  - `format_tag_breakdown(rows: list[dict], top_n: int = 2) -> str` — formats top N tags per category
  - `format_slot_demand(rows: list[dict]) -> dict[str, list[tuple[str, int]]]` — returns per-category sorted counts
  - Updated `/windows` and `/whofree` embed output with tag demand

- [ ] **Step 1: Write tests for tag breakdown formatting**

```python
from bot.cogs.windows import format_tag_breakdown, format_slot_demand


def test_format_tag_breakdown_basic():
    rows = [
        {"user_id": 1, "tag_name": "D&D 5e", "category": "system"},
        {"user_id": 2, "tag_name": "D&D 5e", "category": "system"},
        {"user_id": 1, "tag_name": "Heroic", "category": "tone"},
        {"user_id": 3, "tag_name": None, "category": None},
    ]
    result = format_tag_breakdown(rows)
    assert "D&D 5e ×2" in result
    assert "Heroic ×1" in result


def test_format_tag_breakdown_empty():
    result = format_tag_breakdown([])
    assert result == ""


def test_format_tag_breakdown_all_no_pref():
    rows = [
        {"user_id": 1, "tag_name": None, "category": None},
        {"user_id": 2, "tag_name": None, "category": None},
    ]
    result = format_tag_breakdown(rows)
    assert result == ""


def test_format_slot_demand():
    rows = [
        {"user_id": 1, "tag_name": "D&D 5e", "category": "system"},
        {"user_id": 2, "tag_name": "D&D 5e", "category": "system"},
        {"user_id": 3, "tag_name": "Daggerheart", "category": "system"},
        {"user_id": 1, "tag_name": "Heroic", "category": "tone"},
        {"user_id": 2, "tag_name": "Heroic", "category": "tone"},
        {"user_id": 3, "tag_name": "Horror", "category": "tone"},
        {"user_id": 1, "tag_name": "High Fantasy", "category": "setting"},
        {"user_id": 4, "tag_name": None, "category": None},
    ]
    demand = format_slot_demand(rows)
    assert demand["system"][0] == ("D&D 5e", 2)
    assert demand["system"][1] == ("Daggerheart", 1)
    assert demand["tone"][0] == ("Heroic", 2)
    assert demand["setting"][0] == ("High Fantasy", 1)
    assert demand["no_pref"] == 1
```

- [ ] **Step 2: Run, verify fail**

Run: `pytest tests/test_game_preferences.py -k format_tag -v`
Expected: FAIL — functions not defined

- [ ] **Step 3: Implement `format_tag_breakdown` and `format_slot_demand` in `bot/cogs/windows.py`**

`format_tag_breakdown(rows, top_n=2) -> str`:
- Count distinct `user_id` per `(category, tag_name)`, deduplicate.
- If all rows have `tag_name is None`, return "".
- Pick top N per category by count. Format as space-separated color-indicator tags: `"D&D 5e ×5  Daggerheart ×3  Heroic ×4  High Fantasy ×5"`.
- No "no pref" count in this compact format (windows view).

`format_slot_demand(rows) -> dict`:
- Group by category. Count distinct users per tag within each category.
- Return `{"system": [(name, count), ...], "tone": [...], "setting": [...], "no_pref": int}`.
- Each list sorted by count descending.

- [ ] **Step 4: Run formatting tests, verify pass**

Run: `pytest tests/test_game_preferences.py -k "format_tag or format_slot" -v`
Expected: all PASS

- [ ] **Step 5: Integrate into `WindowsView.build()` in windows.py**

After building each window row, if `game_preferences` feature enabled:
1. Call `get_window_tag_breakdown(db, guild_id, date_from, date_to)` once at view build time.
2. Group by `(date, block)`, pass each group to `format_tag_breakdown(group, top_n=2)`.
3. Under each window line, add a row of tag indicators using the breakdown string.
4. Add "Filter by preference" button (secondary style). On click: show Select menu of guild tags across all categories, re-render windows filtered to players who have that tag (or no pref).

- [ ] **Step 6: Integrate into `/whofree` output**

In the whofree command handler, if `game_preferences` feature enabled:
1. Call `get_slot_tag_breakdown(db, guild_id, date, block)`.
2. Add inline tags after each player name in the player list (abbreviated: "D&D", "Hero", "HiFan").
3. Add three demand bar sections using `format_slot_demand` — one per category, labeled with category indicator dot/emoji.
4. Add "Post Game" button.

- [ ] **Step 7: Run existing windows tests for regression check**

Run: `pytest tests/test_windows.py -v`
Expected: all PASS

- [ ] **Step 8: Commit**

```bash
git add bot/cogs/windows.py tests/test_game_preferences.py
git commit -m "feat: 3-dimension tag demand in /windows and /whofree"
```

---

### Task 4: Tags on Games + Campaigns + Targeted Notifications

**Files:**
- Modify: `bot/cogs/games.py` (tag autocomplete on game creation, targeted notifications)
- Modify: `bot/cogs/campaigns.py` (tag autocomplete on campaign creation)
- Test: `tests/test_game_preferences.py`

**Interfaces:**
- Consumes: `queries.get_tags`, `queries.get_player_tags`, `queries.get_available_users`, `queries.set_game_tags`, `queries.get_game_tags`, `queries.set_campaign_tags`
- Produces: Updated game/campaign creation with optional tag autocomplete, `sort_notification_targets` function

- [ ] **Step 1: Write failing test for notification priority ordering**

```python
from bot.cogs.games import sort_notification_targets


async def test_notification_priority(seeded_db):
    s1 = await queries.create_tag(seeded_db, GUILD, "system", "D&D 5e", USER_A)
    t1 = await queries.create_tag(seeded_db, GUILD, "tone", "Heroic", USER_A)
    await queries.set_player_tags(seeded_db, GUILD, USER_A, [s1, t1])  # wants D&D + Heroic
    await queries.set_player_tags(seeded_db, GUILD, USER_B, [])  # no pref
    available = [USER_A, USER_B]
    ordered = await sort_notification_targets(seeded_db, GUILD, available, [s1, t1])
    assert ordered[0] == USER_A  # matches tags = first
    assert ordered[1] == USER_B  # no pref = second


async def test_notification_no_tags(seeded_db):
    available = [USER_A, USER_B]
    ordered = await sort_notification_targets(seeded_db, GUILD, available, [])
    assert ordered == [USER_A, USER_B]  # no game tags = unchanged order
```

- [ ] **Step 2: Run, verify fail**

Run: `pytest tests/test_game_preferences.py::test_notification_priority -v`
Expected: FAIL — function not defined

- [ ] **Step 3: Implement `sort_notification_targets` in `bot/cogs/games.py`**

`async def sort_notification_targets(db, guild_id, user_ids: list[int], game_tag_ids: list[int]) -> list[int]`:
- If `game_tag_ids` is empty, return `user_ids` unchanged.
- Fetch player_tags for each user. Partition: (1) has ANY overlap with game_tag_ids, (2) has no preferences at all, (3) has preferences but no overlap. Return concatenated.

- [ ] **Step 4: Run, verify pass**

Run: `pytest tests/test_game_preferences.py -k notification -v`
Expected: all PASS

- [ ] **Step 5: Integrate tags into game creation flow in games.py**

Add three optional autocomplete parameters to `/game-create`: `system`, `tone`, `setting`. Each autocompletes from `get_tags(db, guild_id, category)`. After creating game, call `set_game_tags` with selected tag IDs. In game embed: show up to 3 color-coded tags. In notification: use `sort_notification_targets` with game's tag IDs. Footer: "Notified N matching + M others."

- [ ] **Step 6: Integrate tags into campaign creation in campaigns.py**

Same pattern: three optional autocomplete parameters on `/campaign-create`. After creating campaign, call `set_campaign_tags`. Show tags in campaign embed.

- [ ] **Step 7: Run all game and campaign tests**

Run: `pytest tests/test_games.py tests/test_game_preferences.py -v`
Expected: all PASS

- [ ] **Step 8: Commit**

```bash
git add bot/cogs/games.py bot/cogs/campaigns.py tests/test_game_preferences.py
git commit -m "feat: 3-dimension tags on games/campaigns + targeted notifications"
```

---

### Task 5: Admin Catalog Management + Factory + Docs

**Files:**
- Modify: `bot/cogs/admin.py` (add catalog management per category)
- Modify: `tests/factory.py` (add tag preference generation)
- Modify: `README.md` (document new feature)
- Modify: `docs/explainer/index.html` (sync with README per CLAUDE.md guardrail)
- Test: `tests/test_game_preferences.py`

**Interfaces:**
- Consumes: `queries.get_tags`, `queries.delete_tag`, `queries.rename_tag`
- Produces: Admin UI for per-category catalog management, test factory with tag support

- [ ] **Step 1: Write test for merge-duplicate logic**

```python
from bot.cogs.admin import find_near_duplicates


def test_find_near_duplicates():
    tags = [
        {"id": 1, "name": "D&D 5e", "category": "system"},
        {"id": 2, "name": "DnD 5e", "category": "system"},
        {"id": 3, "name": "Pathfinder 2e", "category": "system"},
    ]
    dupes = find_near_duplicates(tags)
    assert len(dupes) == 1
    assert {dupes[0][0]["id"], dupes[0][1]["id"]} == {1, 2}


def test_no_cross_category_duplicates():
    tags = [
        {"id": 1, "name": "Horror", "category": "tone"},
        {"id": 2, "name": "Horror", "category": "setting"},
    ]
    dupes = find_near_duplicates(tags)
    assert len(dupes) == 0  # different categories = not duplicates


def test_no_false_positives():
    tags = [
        {"id": 1, "name": "D&D 5e", "category": "system"},
        {"id": 2, "name": "Pathfinder 2e", "category": "system"},
    ]
    dupes = find_near_duplicates(tags)
    assert len(dupes) == 0
```

- [ ] **Step 2: Run, verify fail**

Run: `pytest tests/test_game_preferences.py::test_find_near_duplicates -v`
Expected: FAIL

- [ ] **Step 3: Implement `find_near_duplicates` in `bot/cogs/admin.py`**

Pure function `find_near_duplicates(tags: list[dict]) -> list[tuple[dict, dict]]`:
- Normalize: lowercase, strip `&`/`'`/`-`/spaces, replace "and" with "".
- Compare all pairs WITHIN same category only.
- Return list of (tag_a, tag_b) tuples where normalized forms match.

- [ ] **Step 4: Run, verify pass**

Run: `pytest tests/test_game_preferences.py -k near_duplicate -v`
Expected: all PASS

- [ ] **Step 5: Add catalog management UI to admin.py**

Add to existing admin command structure. Views per category:
- List tags with counts for selected category (using `get_tags(db, guild_id, category)`)
- Category selector (system/tone/setting)
- Select menu to pick a tag within selected category
- "Rename" button opens Modal
- "Remove" button with confirmation
- "Merge duplicates" runs `find_near_duplicates` on selected category, shows results, admin picks canonical name. Merge: re-assign `player_tags` from loser to winner, delete loser.

- [ ] **Step 6: Add tag preference support to test factory**

Add to `Factory` in `tests/factory.py`:
- `TTRPG_SYSTEMS = ["D&D 5e", "Pathfinder 2e", "Daggerheart", "Call of Cthulhu", "Blades in the Dark", "Mothership"]`
- `TTRPG_TONES = ["Heroic", "Grimdark", "Horror", "Comedy", "Mystery", "RP-Heavy"]`
- `TTRPG_SETTINGS = ["High Fantasy", "Sci-Fi", "LOTR", "Star Wars", "Post-Apocalyptic", "Urban Fantasy"]`
- Add `preferred_tags: dict[str, list[str]]` field on `MockPlayer` with keys "system", "tone", "setting"
- `create_player` gains optional `preferred_tags` parameter
- `setup_tags(systems, tones, settings) -> dict[str, dict[str, int]]`: creates tags in all categories, returns nested map `{category: {name: id}}`
- `fill_preferences(players, tag_map)`: assigns preferences based on player's `preferred_tags`

- [ ] **Step 7: Update README.md**

Add "Game Preferences" section under Features. Describe three dimensions (System, Tone, Setting). Note captured during `/available`, not a separate command. Update command table.

- [ ] **Step 8: Update explainer page**

Update `docs/explainer/index.html` to reflect new feature per CLAUDE.md guardrail.

- [ ] **Step 9: Run full test suite**

Run: `pytest -v`
Expected: all PASS

- [ ] **Step 10: Run linting**

Run: `ruff check .`
Expected: 0 errors

- [ ] **Step 11: Commit**

```bash
git add bot/cogs/admin.py tests/factory.py tests/test_game_preferences.py README.md docs/explainer/index.html
git commit -m "feat: admin catalog management, factory support, docs (3-dimension preferences)"
```
