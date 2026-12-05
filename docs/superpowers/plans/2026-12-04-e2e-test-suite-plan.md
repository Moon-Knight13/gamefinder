# E2E Integration Test Suite — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Build a comprehensive E2E integration test suite that exercises all 30 Discord slash command handlers through mock interactions, with fresh in-memory DB per test and full teardown.

**Architecture:** Mock Discord objects (Interaction, Guild, Channel, User) capture responses. A `CogHarness` instantiates real cogs with real `:memory:` DB. Tests call cog command handlers directly, assert on both captured response content and DB state. No live Discord connection needed.

**Tech Stack:** pytest + aiosqlite (existing), no new dependencies

**Spec:** Approved in conversation — design maps 1:1 to Issue #20 manual checklist. This plan replaces manual testing with repeatable CI coverage.

## Global Constraints

- Zero new dependencies — only pytest + existing project deps
- Every test gets isolated `:memory:` DB via `db` fixture (existing pattern)
- All DB queries MUST include `guild_id` — guild isolation verified in cross-cutting tests
- Tests must not import or depend on live Discord API
- Must coexist with existing 310 tests — no modifications to existing test files
- `app_commands.Choice` parameters must be passed as `MockChoice` objects with `.value` and `.name`

## Review Focus

1. **Commands that defer then followup** — `game-create`, `campaign-create`, `windows`, `widget`, `available-quick`, `available-import`, `calendar-sync url` all call `interaction.response.defer()` then `interaction.followup.send()`. Mock must track deferred state; calling `send_message` after `defer` is a Discord API error. Tests must verify the followup path, not the direct response path.
2. **Module-level vs class-method commands** — Tags (`tags_seed`, `tags_add`, etc.), Settings (`config_show`, `config_feature`, etc.), and Calendar (`calendar_sync_url`, etc.) are module-level functions using `interaction.client` for bot access. Games, Campaigns, Windows, Admin, Availability are class methods using `self.bot`. Harness must handle both invocation patterns.
3. **View-returning commands** — `/available`, `/tags seed`, `/available-clear`, `/data-delete`, `/windows` return `discord.ui.LayoutView` or `discord.ui.View` subclasses. Tests assert the view type and can call view callbacks separately, but do NOT test full multi-step view interaction flows.
4. **Channel posting commands** — `game-create`, `campaign-create`, `widget`, `nudge` post messages to channels (via `interaction.channel` or `guild.get_channel()`). `MockChannel.send()` must return `MockMessage` with `.id` and `.channel` attributes for the DB write-back.
5. **Calendar SSRF validation** — `calendar-sync url` with non-HTTPS URL must be rejected before any network call. Test must verify rejection happens at the validation layer, not at the fetch layer.

---

### Task 1: Mock Discord Objects

**Files:**
- Create: `tests/mock_discord.py`
- Test: `tests/test_mock_discord.py`

**Interfaces:**
- Consumes: nothing (foundation)
- Produces:
  - `MockUser(user_id: int, display_name: str) -> obj` with `.id`, `.display_name`, `.mention`
  - `MockMember(user_id: int, display_name: str) -> obj` extends MockUser with `.guild_permissions`
  - `MockChannel(channel_id: int, name: str) -> obj` with `.id`, `.name`, `.mention`, `.send()` returning `MockMessage`, `.fetch_message()`
  - `MockMessage(message_id: int, channel: MockChannel) -> obj` with `.id`, `.channel`, `.delete()`, `.pin()`
  - `MockGuild(guild_id: int, channels: dict, members: dict) -> obj` with `.id`, `.get_channel()`, `.get_member()`, `.fetch_member()`
  - `MockResponse() -> obj` with `.send_message()`, `.defer()`, `.edit_message()`, `.send_modal()`, `.is_done()` — captures kwargs in `.last_send` / `.deferred` / `.last_edit` / `.last_modal`
  - `MockFollowup() -> obj` with `.send()` — captures kwargs in `.sends: list[dict]`, returns `MockMessage` when `wait=True`
  - `MockInteraction(guild_id, user_id, bot, guild, channel) -> obj` with `.guild_id`, `.user`, `.client`, `.response`, `.followup`, `.guild`, `.channel`
  - `MockChoice(name: str, value: str | int) -> obj` with `.name`, `.value`
  - `MockAttachment(filename: str, data: bytes) -> obj` with `.filename`, `.read()`

- [ ] **Step 1: Write tests for MockResponse capture behavior**

```python
# tests/test_mock_discord.py
import pytest
from tests.mock_discord import MockResponse, MockFollowup, MockMessage, MockChannel


async def test_response_captures_send_message():
    r = MockResponse()
    await r.send_message("hello", ephemeral=True)
    assert r.last_send["content"] == "hello"
    assert r.last_send["ephemeral"] is True
    assert r.is_done()


async def test_response_defer_then_followup():
    r = MockResponse()
    f = MockFollowup()
    await r.defer(ephemeral=True)
    assert r.deferred is True
    assert r.is_done()
    await f.send("result", ephemeral=True)
    assert f.sends[0]["content"] == "result"


async def test_followup_send_wait_returns_message():
    f = MockFollowup()
    msg = await f.send("x", wait=True)
    assert isinstance(msg, MockMessage)
    assert msg.id > 0


async def test_response_edit_message():
    r = MockResponse()
    await r.edit_message(content="updated")
    assert r.last_edit["content"] == "updated"


async def test_channel_send_returns_message():
    ch = MockChannel(123, "test")
    msg = await ch.send("hello")
    assert isinstance(msg, MockMessage)
    assert msg.channel == ch
```

- [ ] **Step 2: Run tests — expect FAIL (module not found)**

Run: `pytest tests/test_mock_discord.py -v`
Expected: `ModuleNotFoundError: No module named 'tests.mock_discord'`

- [ ] **Step 3: Implement mock objects in `tests/mock_discord.py`**

Implement all classes listed in Interfaces. Key design decisions:
- `MockResponse` tracks state: `_done` flag set by `send_message`/`defer`/`edit_message`/`send_modal`. `is_done()` returns it.
- `MockFollowup.send()` appends to `self.sends: list[dict]`. When `wait=True`, return `MockMessage` with auto-incrementing ID.
- `MockChannel.send()` returns `MockMessage` and appends to `self.sent_messages: list`.
- `MockGuild` takes `channels: dict[int, MockChannel]` and `members: dict[int, MockMember]` for lookup.
- `MockInteraction.__init__` auto-creates `MockResponse` and `MockFollowup` if not provided.
- `MockAttachment.read()` is an async method returning `self.data`.

- [ ] **Step 4: Run tests — expect PASS**

Run: `pytest tests/test_mock_discord.py -v`
Expected: all 5 tests PASS

- [ ] **Step 5: Commit**

```bash
git add tests/mock_discord.py tests/test_mock_discord.py
git commit -m "test: add mock Discord objects for E2E cog testing"
```

---

### Task 2: Cog Test Harness

**Files:**
- Create: `tests/cog_harness.py`
- Modify: `tests/conftest.py`
- Test: `tests/test_cog_harness.py`

**Interfaces:**
- Consumes: `MockInteraction`, `MockGuild`, `MockChannel`, `MockUser`, `MockChoice` from Task 1
- Produces:
  - `CogHarness` class:
    - `CogHarness.create(db: Database) -> CogHarness` (async classmethod)
    - `.db: Database` — the `:memory:` DB
    - `.bot: MockBot` — mock bot with `.db`, `.config`, `.tree`
    - `.admin: AdminCog`
    - `.availability: AvailabilityCog`
    - `.games: GamesCog`
    - `.campaigns: CampaignsCog`
    - `.windows: WindowsCog`
    - `.tags: TagsCog`
    - `.calendar: CalendarCog`
    - `.settings: SettingsCog`
    - `.interaction(guild_id: int, user_id: int, **overrides) -> MockInteraction` — factory for mock interactions
    - `.choice(name: str, value: str | int) -> MockChoice` — shorthand
    - `.setup_guild(guild_id: int, **config) -> None` — ensure guild + configure
    - `.setup_user(user_id: int, timezone: str | None) -> None` — ensure user
    - `.enable_feature(guild_id: int, feature: str) -> None` — enable feature toggle
  - `harness` fixture in conftest yielding `CogHarness` with fresh DB

- [ ] **Step 1: Write test for harness initialization and basic command flow**

```python
# tests/test_cog_harness.py
import pytest
from tests.cog_harness import CogHarness


@pytest.fixture
async def harness(db):
    return await CogHarness.create(db)


async def test_harness_has_all_cogs(harness):
    assert harness.admin is not None
    assert harness.games is not None
    assert harness.campaigns is not None
    assert harness.windows is not None
    assert harness.tags is not None
    assert harness.calendar is not None
    assert harness.settings is not None
    assert harness.availability is not None


async def test_harness_setup_command(harness):
    guild_id = 100
    inter = harness.interaction(guild_id, user_id=200)
    await harness.admin.setup.callback(harness.admin, inter, timezone="UTC")
    assert "UTC" in inter.response.last_send["content"]
    config = await harness.db.fetch_one(
        "SELECT timezone FROM guilds WHERE guild_id = ?", (guild_id,)
    )
    assert config["timezone"] == "UTC"
```

- [ ] **Step 2: Run tests — expect FAIL**

Run: `pytest tests/test_cog_harness.py -v`
Expected: `ModuleNotFoundError: No module named 'tests.cog_harness'`

- [ ] **Step 3: Implement `tests/cog_harness.py`**

Key design:
- `MockBot` dataclass with `.db: Database`, `.config: Config(token="test", dev_mode=True)`, `.tree: MagicMock()`
- `CogHarness.create()` instantiates all cog classes with the mock bot. For cogs that add command groups to `bot.tree` in `__init__` (TagsCog, CalendarCog, SettingsCog), mock `tree.add_command` and `tree.remove_command`.
- `harness.interaction()` creates `MockInteraction` with `MockGuild`, `MockChannel`, `MockUser` pre-wired. Guild has a default scheduling channel (id=999).
- For module-level command functions (tags, settings, calendar), set `interaction.client = harness.bot`.

- [ ] **Step 4: Add `harness` fixture to `tests/conftest.py`**

```python
@pytest.fixture
async def harness(db):
    from tests.cog_harness import CogHarness

    return await CogHarness.create(db)
```

- [ ] **Step 5: Run tests — expect PASS**

Run: `pytest tests/test_cog_harness.py -v`
Expected: 2 tests PASS

- [ ] **Step 6: Commit**

```bash
git add tests/cog_harness.py tests/test_cog_harness.py tests/conftest.py
git commit -m "test: add CogHarness for E2E command testing"
```

---

### Task 3: E2E Setup + Admin Tests

**Files:**
- Create: `tests/test_e2e_admin.py`
- Test: (self-contained)

**Interfaces:**
- Consumes: `CogHarness` from Task 2, `harness` fixture from conftest
- Produces: nothing (leaf tests)

Tests cover: `/setup`, `/gf-config show`, `/gf-config feature`, `/gf-prefs show`, `/gf-prefs set`, `/stats`, `/nudge`, `/data-delete`

- [ ] **Step 1: Write setup and config tests**

```python
# tests/test_e2e_admin.py
import pytest
from bot.cogs.settings import config_show, config_feature, prefs_show, prefs_set
from tests.mock_discord import MockChoice

GUILD = 500
USER = 600


@pytest.fixture
async def ready(harness):
    await harness.setup_guild(GUILD, timezone="America/New_York")
    await harness.setup_user(USER)
    return harness


async def test_setup_configures_timezone(harness):
    inter = harness.interaction(GUILD, USER)
    await harness.admin.setup.callback(harness.admin, inter, timezone="Europe/London")
    assert "Europe/London" in inter.response.last_send["content"]


async def test_setup_rejects_bad_timezone(harness):
    inter = harness.interaction(GUILD, USER)
    await harness.admin.setup.callback(harness.admin, inter, timezone="Fake/Zone")
    assert "Unknown timezone" in inter.response.last_send["content"]


async def test_setup_rejects_bad_forecast(harness):
    inter = harness.interaction(GUILD, USER)
    await harness.admin.setup.callback(harness.admin, inter, forecast_weeks=99)
    assert "1-12" in inter.response.last_send["content"]


async def test_config_show(ready):
    inter = ready.interaction(GUILD, USER)
    await config_show.callback(inter)
    content = inter.response.last_send["content"]
    assert "Feature Toggles" in content
    assert "America/New_York" in content


async def test_config_feature_toggle(ready):
    inter = ready.interaction(GUILD, USER)
    await config_feature.callback(
        inter, name=MockChoice("games", "games"), toggle=MockChoice("on", "on")
    )
    assert "enabled" in inter.response.last_send["content"]


async def test_prefs_show(ready):
    inter = ready.interaction(GUILD, USER)
    await prefs_show.callback(inter)
    assert "DM Preferences" in inter.response.last_send["content"]


async def test_prefs_set_valid(ready):
    inter = ready.interaction(GUILD, USER)
    await prefs_set.callback(
        inter, key=MockChoice("default_player_cap", "default_player_cap"), value="6"
    )
    assert "Set **default_player_cap** to `6`" in inter.response.last_send["content"]


async def test_prefs_set_invalid_number(ready):
    inter = ready.interaction(GUILD, USER)
    await prefs_set.callback(
        inter, key=MockChoice("default_player_cap", "default_player_cap"), value="abc"
    )
    assert "must be a number" in inter.response.last_send["content"]


async def test_prefs_set_out_of_range(ready):
    inter = ready.interaction(GUILD, USER)
    await prefs_set.callback(
        inter, key=MockChoice("default_player_cap", "default_player_cap"), value="99"
    )
    assert "1-20" in inter.response.last_send["content"]


async def test_prefs_set_cadence_valid(ready):
    inter = ready.interaction(GUILD, USER)
    await prefs_set.callback(
        inter, key=MockChoice("default_cadence", "default_cadence"), value="biweekly"
    )
    assert "biweekly" in inter.response.last_send["content"]


async def test_prefs_set_cadence_invalid(ready):
    inter = ready.interaction(GUILD, USER)
    await prefs_set.callback(
        inter, key=MockChoice("default_cadence", "default_cadence"), value="monthly"
    )
    assert "weekly" in inter.response.last_send["content"]
```

- [ ] **Step 2: Write stats, nudge, data-delete tests**

```python
async def test_stats_returns_embed(ready):
    inter = ready.interaction(GUILD, USER)
    await ready.admin.stats.callback(ready.admin, inter)
    embed = inter.response.last_send.get("embed")
    assert embed is not None
    assert "Server Stats" in embed.title


async def test_nudge_posts_publicly(ready):
    inter = ready.interaction(GUILD, USER)
    await ready.admin.nudge.callback(ready.admin, inter)
    content = inter.response.last_send["content"]
    assert "/available" in content
    assert inter.response.last_send.get("ephemeral") is not True


async def test_data_delete_shows_confirmation(ready):
    inter = ready.interaction(GUILD, USER)
    await ready.admin.data_delete.callback(ready.admin, inter)
    assert "permanently delete" in inter.response.last_send["content"]
    assert inter.response.last_send.get("view") is not None
```

- [ ] **Step 3: Run tests — expect FAIL**

Run: `pytest tests/test_e2e_admin.py -v`
Expected: FAIL (tests are written against the harness, verify they fail meaningfully)

- [ ] **Step 4: Fix any mock/harness issues found during test runs**

Iterate until all tests pass. Common issues: missing attributes on mocks, `interaction.client` not set for module-level commands, embed handling in MockResponse.

- [ ] **Step 5: Run tests — expect PASS**

Run: `pytest tests/test_e2e_admin.py -v`
Expected: ~13 tests PASS

- [ ] **Step 6: Run full suite — no regressions**

Run: `pytest tests/ -q`
Expected: 310 + new tests all PASS

- [ ] **Step 7: Commit**

```bash
git add tests/test_e2e_admin.py
git commit -m "test: add E2E tests for setup, config, prefs, stats, nudge, data-delete"
```

---

### Task 4: E2E Tags Tests

**Files:**
- Create: `tests/test_e2e_tags.py`
- Test: (self-contained)

**Interfaces:**
- Consumes: `CogHarness` from Task 2, tag command functions from `bot.cogs.tags`
- Produces: nothing (leaf tests)

Tests cover: `/tags seed` (catalog picker creation), `/tags list`, `/tags add` with input guard, `/tags add` novel, `/tags remove` with cascade, `/tags rename` with input guard, guild isolation

- [ ] **Step 1: Write tag command tests**

```python
# tests/test_e2e_tags.py
import pytest
from bot.cogs.tags import tags_seed, tags_list, tags_add, tags_remove, tags_rename
from bot.db import queries
from tests.mock_discord import MockChoice

GUILD = 500
ADMIN = 600


@pytest.fixture
async def ready(harness):
    await harness.setup_guild(GUILD)
    await harness.setup_user(ADMIN)
    return harness


async def test_tags_seed_returns_picker_view(ready):
    inter = ready.interaction(GUILD, ADMIN)
    await tags_seed.callback(inter)
    assert inter.response.last_send.get("view") is not None
    assert inter.response.last_send.get("ephemeral") is True


async def test_tags_list_empty(ready):
    inter = ready.interaction(GUILD, ADMIN)
    await tags_list.callback(inter)
    assert "No tags" in inter.response.last_send["content"]


async def test_tags_add_input_guard_resolves(ready):
    # Seed a tag first
    await queries.create_tag(ready.db, GUILD, "system", "D&D 5e", ADMIN)
    inter = ready.interaction(GUILD, ADMIN)
    await tags_add.callback(inter, category=MockChoice("System", "system"), name="dnd")
    content = inter.response.last_send["content"]
    # Should match to "D&D 5e" and say it already exists
    assert "D&D 5e" in content


async def test_tags_add_novel_tag(ready):
    inter = ready.interaction(GUILD, ADMIN)
    await tags_add.callback(inter, category=MockChoice("System", "system"), name="My Custom System")
    assert "My Custom System" in inter.response.last_send["content"]
    tags = await queries.get_tags(ready.db, GUILD, "system")
    assert any(t["name"] == "My Custom System" for t in tags)


async def test_tags_add_empty_name_rejected(ready):
    inter = ready.interaction(GUILD, ADMIN)
    await tags_add.callback(inter, category=MockChoice("System", "system"), name="")
    assert "empty" in inter.response.last_send["content"].lower()


async def test_tags_remove_cascades(ready):
    tid = await queries.create_tag(ready.db, GUILD, "system", "Test System", ADMIN)
    await queries.set_player_tags(ready.db, GUILD, ADMIN, [tid])
    inter = ready.interaction(GUILD, ADMIN)
    await tags_remove.callback(inter, tag_id=tid)
    assert "Removed" in inter.response.last_send["content"]
    tags = await queries.get_tags(ready.db, GUILD, "system")
    assert len(tags) == 0
    ptags = await queries.get_player_tags(ready.db, GUILD, ADMIN)
    assert len(ptags) == 0


async def test_tags_remove_not_found(ready):
    inter = ready.interaction(GUILD, ADMIN)
    await tags_remove.callback(inter, tag_id=99999)
    assert "not found" in inter.response.last_send["content"].lower()


async def test_tags_rename_with_guard(ready):
    tid = await queries.create_tag(ready.db, GUILD, "system", "DnD", ADMIN)
    inter = ready.interaction(GUILD, ADMIN)
    await tags_rename.callback(inter, tag_id=tid, name="DnD 5th Edition")
    content = inter.response.last_send["content"]
    assert "D&D 5e" in content
    tags = await queries.get_tags(ready.db, GUILD, "system")
    assert tags[0]["name"] == "D&D 5e"


async def test_tags_rename_empty_rejected(ready):
    tid = await queries.create_tag(ready.db, GUILD, "system", "Test", ADMIN)
    inter = ready.interaction(GUILD, ADMIN)
    await tags_rename.callback(inter, tag_id=tid, name="  ")
    assert "empty" in inter.response.last_send["content"].lower()


async def test_tags_list_grouped(ready):
    await queries.create_tag(ready.db, GUILD, "system", "D&D 5e", ADMIN)
    await queries.create_tag(ready.db, GUILD, "tone", "Heroic", ADMIN)
    await queries.create_tag(ready.db, GUILD, "setting", "High Fantasy", ADMIN)
    inter = ready.interaction(GUILD, ADMIN)
    await tags_list.callback(inter)
    content = inter.response.last_send["content"]
    assert "D&D 5e" in content
    assert "Heroic" in content
    assert "High Fantasy" in content


async def test_tags_guild_isolation(ready):
    other_guild = 999
    await harness.setup_guild(other_guild)
    await queries.create_tag(ready.db, GUILD, "system", "D&D 5e", ADMIN)
    inter = ready.interaction(other_guild, ADMIN)
    await tags_list.callback(inter)
    assert "No tags" in inter.response.last_send["content"]
```

- [ ] **Step 2: Run tests — expect FAIL then iterate to PASS**

Run: `pytest tests/test_e2e_tags.py -v`

- [ ] **Step 3: Run full suite — no regressions**

Run: `pytest tests/ -q`

- [ ] **Step 4: Commit**

```bash
git add tests/test_e2e_tags.py
git commit -m "test: add E2E tests for /tags commands with input guard coverage"
```

---

### Task 5: E2E Availability Tests

**Files:**
- Create: `tests/test_e2e_availability.py`
- Test: (self-contained)

**Interfaces:**
- Consumes: `CogHarness` from Task 2
- Produces: nothing (leaf tests)

Tests cover: `/available` first time (prefs picker), `/available` returning (calendar grid), `/available-quick`, `/available-clear`, `/available-import`, feature gate

- [ ] **Step 1: Write availability tests**

```python
# tests/test_e2e_availability.py
import datetime
import pytest
from bot.db import queries
from bot.cogs.availability import CalendarGrid, PreferencePickerView

GUILD = 500
USER = 600


@pytest.fixture
async def ready(harness):
    await harness.setup_guild(GUILD)
    await harness.setup_user(USER)
    await harness.enable_feature(GUILD, "availability")
    await harness.enable_feature(GUILD, "game_preferences")
    return harness


async def test_available_first_time_shows_prefs(ready):
    inter = ready.interaction(GUILD, USER)
    await ready.availability.available.callback(ready.availability, inter)
    view = inter.response.last_send.get("view")
    assert view is not None
    assert isinstance(view, PreferencePickerView)


async def test_available_returning_shows_calendar(ready):
    await queries.set_dm_pref(ready.db, GUILD, USER, "prefs_prompted", "1")
    inter = ready.interaction(GUILD, USER)
    await ready.availability.available.callback(ready.availability, inter)
    view = inter.response.last_send.get("view")
    assert isinstance(view, CalendarGrid)


async def test_available_quick_sets_recurring(ready):
    from tests.mock_discord import MockChoice

    inter = ready.interaction(GUILD, USER)
    day = MockChoice("Monday", "0")
    block = MockChoice("PM (Evening)", "evening")
    await ready.availability.available_quick.callback(
        ready.availability, inter, day=day, block=block, weeks=2
    )
    content = inter.followup.sends[0]["content"]
    assert "Monday" in content
    today = datetime.date.today()
    rows = await ready.db.fetch_all(
        "SELECT * FROM availability WHERE guild_id = ? AND user_id = ?",
        (GUILD, USER),
    )
    assert len(rows) >= 1


async def test_available_clear_shows_confirmation(ready):
    inter = ready.interaction(GUILD, USER)
    await ready.availability.available_clear.callback(ready.availability, inter)
    assert "cannot be undone" in inter.response.last_send["content"].lower()
    assert inter.response.last_send.get("view") is not None


async def test_available_feature_gate(harness):
    guild = 501
    await harness.setup_guild(guild)
    await harness.setup_user(USER)
    # availability NOT enabled
    inter = harness.interaction(guild, USER)
    await harness.availability.available.callback(harness.availability, inter)
    assert "disabled" in inter.response.last_send["content"].lower()
```

- [ ] **Step 2: Run tests — iterate to PASS**

Run: `pytest tests/test_e2e_availability.py -v`

- [ ] **Step 3: Run full suite**

Run: `pytest tests/ -q`

- [ ] **Step 4: Commit**

```bash
git add tests/test_e2e_availability.py
git commit -m "test: add E2E tests for /available commands and feature gates"
```

---

### Task 6: E2E Calendar Sync Tests

**Files:**
- Create: `tests/test_e2e_calendar_cmds.py`
- Test: (self-contained)

**Interfaces:**
- Consumes: `CogHarness` from Task 2, calendar command functions from `bot.cogs.calendar`
- Produces: nothing (leaf tests)

Tests cover: `/calendar-sync url` (with mock fetch), `/calendar-sync stop`, `/calendar-sync status`, SSRF rejection, subscription state in DB

- [ ] **Step 1: Write calendar command tests**

```python
# tests/test_e2e_calendar_cmds.py
import pytest
from unittest.mock import AsyncMock, patch
from bot.cogs.calendar import calendar_sync_url, calendar_sync_stop, calendar_sync_status
from bot.db import queries

GUILD = 500
USER = 600

ICS_SAMPLE = b"""BEGIN:VCALENDAR
VERSION:2.0
BEGIN:VEVENT
DTSTART:20261205T100000Z
DTEND:20261205T120000Z
SUMMARY:Meeting
END:VEVENT
END:VCALENDAR"""


@pytest.fixture
async def ready(harness):
    await harness.setup_guild(GUILD, timezone="UTC")
    await harness.setup_user(USER)
    return harness


async def test_calendar_url_rejects_http(ready):
    inter = ready.interaction(GUILD, USER)
    await calendar_sync_url.callback(inter, url="http://evil.com/cal.ics")
    assert "https://" in inter.response.last_send["content"]


async def test_calendar_url_rejects_non_url(ready):
    inter = ready.interaction(GUILD, USER)
    await calendar_sync_url.callback(inter, url="not-a-url")
    assert "https://" in inter.response.last_send["content"]


@patch("bot.cogs.calendar.fetch_ics", new_callable=AsyncMock, return_value=ICS_SAMPLE)
async def test_calendar_url_success(mock_fetch, ready):
    inter = ready.interaction(GUILD, USER)
    await calendar_sync_url.callback(inter, url="https://example.com/cal.ics")
    assert inter.response.deferred is True
    content = inter.followup.sends[0]["content"]
    assert "Calendar synced" in content
    sub = await queries.get_subscription(ready.db, GUILD, USER)
    assert sub is not None
    assert sub["enabled"] == 1


async def test_calendar_stop_no_subscription(ready):
    inter = ready.interaction(GUILD, USER)
    await calendar_sync_stop.callback(inter)
    assert "No active" in inter.response.last_send["content"]


@patch("bot.cogs.calendar.fetch_ics", new_callable=AsyncMock, return_value=ICS_SAMPLE)
async def test_calendar_stop_active(mock_fetch, ready):
    # Subscribe first
    inter1 = ready.interaction(GUILD, USER)
    await calendar_sync_url.callback(inter1, url="https://example.com/cal.ics")
    # Stop
    inter2 = ready.interaction(GUILD, USER)
    await calendar_sync_stop.callback(inter2)
    assert "paused" in inter2.response.last_send["content"].lower()
    sub = await queries.get_subscription(ready.db, GUILD, USER)
    assert sub["enabled"] == 0


async def test_calendar_status_no_sub(ready):
    inter = ready.interaction(GUILD, USER)
    await calendar_sync_status.callback(inter)
    assert "No calendar subscription" in inter.response.last_send["content"]


@patch("bot.cogs.calendar.fetch_ics", new_callable=AsyncMock, return_value=ICS_SAMPLE)
async def test_calendar_status_active(mock_fetch, ready):
    inter1 = ready.interaction(GUILD, USER)
    await calendar_sync_url.callback(inter1, url="https://example.com/cal.ics")
    inter2 = ready.interaction(GUILD, USER)
    await calendar_sync_status.callback(inter2)
    content = inter2.response.last_send["content"]
    assert "Active" in content
```

- [ ] **Step 2: Run tests — iterate to PASS**

Run: `pytest tests/test_e2e_calendar_cmds.py -v`

- [ ] **Step 3: Commit**

```bash
git add tests/test_e2e_calendar_cmds.py
git commit -m "test: add E2E tests for /calendar-sync commands with SSRF coverage"
```

---

### Task 7: E2E Windows Tests

**Files:**
- Create: `tests/test_e2e_windows.py`
- Test: (self-contained)

**Interfaces:**
- Consumes: `CogHarness` from Task 2, `Factory` from `tests/factory.py`
- Produces: nothing (leaf tests)

Tests cover: `/windows` (deferred + view), `/whofree` with per-player tags, `/whofree` empty slot, feature gate

- [ ] **Step 1: Write windows tests**

```python
# tests/test_e2e_windows.py
import datetime
import pytest
from bot.db import queries
from tests.factory import Factory
from tests.mock_discord import MockChoice

GUILD = 500
USER = 600


@pytest.fixture
async def ready(harness):
    await harness.setup_guild(GUILD)
    await harness.setup_user(USER)
    await harness.enable_feature(GUILD, "availability")
    return harness


async def test_windows_returns_view(ready):
    f = Factory(ready.db, GUILD)
    await f.setup_guild(threshold=2)
    party = await f.create_party(size=4)
    await f.fill_availability(party, weeks=3)
    inter = ready.interaction(GUILD, USER)
    await ready.windows.windows.callback(ready.windows, inter)
    assert inter.response.deferred is True
    assert len(inter.followup.sends) == 1
    assert inter.followup.sends[0].get("view") is not None


async def test_whofree_with_data(ready):
    tomorrow = (datetime.date.today() + datetime.timedelta(days=1)).isoformat()
    await queries.upsert_availability(ready.db, GUILD, USER, tomorrow, "evening")
    inter = ready.interaction(GUILD, USER)
    await ready.windows.whofree.callback(
        ready.windows, inter, day=tomorrow, block=MockChoice("Evening", "evening")
    )
    content = inter.response.last_send["content"]
    assert "1 available" in content


async def test_whofree_empty(ready):
    inter = ready.interaction(GUILD, USER)
    await ready.windows.whofree.callback(
        ready.windows, inter, day="2026-12-20", block=MockChoice("Morning", "morning")
    )
    assert "Nobody" in inter.response.last_send["content"]


async def test_windows_feature_gate(harness):
    guild = 502
    await harness.setup_guild(guild)
    inter = harness.interaction(guild, USER)
    await harness.windows.windows.callback(harness.windows, inter)
    assert "disabled" in inter.response.last_send["content"].lower()
```

- [ ] **Step 2: Run tests — iterate to PASS**

Run: `pytest tests/test_e2e_windows.py -v`

- [ ] **Step 3: Commit**

```bash
git add tests/test_e2e_windows.py
git commit -m "test: add E2E tests for /windows and /whofree"
```

---

### Task 8: E2E Games Tests

**Files:**
- Create: `tests/test_e2e_games.py`
- Test: (self-contained)

**Interfaces:**
- Consumes: `CogHarness` from Task 2
- Produces: nothing (leaf tests)

Tests cover: `/game-create` (with tags, input guard), `/games` list, `/game-cancel` (creator check), `/game-edit`, feature gate, invalid date rejection

- [ ] **Step 1: Write games tests**

```python
# tests/test_e2e_games.py
import datetime
import pytest
from bot.db import queries
from tests.mock_discord import MockChoice

GUILD = 500
USER = 600
OTHER = 601


@pytest.fixture
async def ready(harness):
    await harness.setup_guild(GUILD)
    await harness.setup_user(USER)
    await harness.setup_user(OTHER)
    await harness.enable_feature(GUILD, "games")
    return harness


async def test_game_create_basic(ready):
    date = (datetime.date.today() + datetime.timedelta(days=3)).isoformat()
    inter = ready.interaction(GUILD, USER)
    await ready.games.game_create.callback(
        ready.games,
        inter,
        title="Test Game",
        description="Fun times",
        date=date,
        block=MockChoice("Evening", "evening"),
        player_cap=5,
    )
    assert inter.response.deferred is True
    games = await queries.list_games(ready.db, GUILD)
    assert len(games) == 1
    assert games[0]["title"] == "Test Game"


async def test_game_create_invalid_date(ready):
    inter = ready.interaction(GUILD, USER)
    await ready.games.game_create.callback(
        ready.games,
        inter,
        title="Bad",
        description="X",
        date="not-a-date",
        block=MockChoice("Evening", "evening"),
    )
    assert "YYYY-MM-DD" in inter.response.last_send["content"]


async def test_game_create_with_tag_guard(ready):
    await queries.create_tag(ready.db, GUILD, "system", "D&D 5e", USER)
    date = (datetime.date.today() + datetime.timedelta(days=3)).isoformat()
    inter = ready.interaction(GUILD, USER)
    await ready.games.game_create.callback(
        ready.games,
        inter,
        title="DnD Night",
        description="Roll dice",
        date=date,
        block=MockChoice("Evening", "evening"),
        system="dnd",
    )
    game_tags = await queries.get_game_tags(ready.db, 1, GUILD)
    tag_names = [t["name"] for t in game_tags]
    assert "D&D 5e" in tag_names


async def test_games_list_empty(ready):
    inter = ready.interaction(GUILD, USER)
    await ready.games.games_list.callback(ready.games, inter)
    assert "No open games" in inter.response.last_send["content"]


async def test_games_list_with_games(ready):
    date = (datetime.date.today() + datetime.timedelta(days=3)).isoformat()
    inter1 = ready.interaction(GUILD, USER)
    await ready.games.game_create.callback(
        ready.games,
        inter1,
        title="Listed Game",
        description="X",
        date=date,
        block=MockChoice("Evening", "evening"),
    )
    inter2 = ready.interaction(GUILD, USER)
    await ready.games.games_list.callback(ready.games, inter2)
    assert "Listed Game" in inter2.response.last_send["content"]


async def test_game_cancel_by_creator(ready):
    date = (datetime.date.today() + datetime.timedelta(days=3)).isoformat()
    inter1 = ready.interaction(GUILD, USER)
    await ready.games.game_create.callback(
        ready.games,
        inter1,
        title="To Cancel",
        description="X",
        date=date,
        block=MockChoice("Evening", "evening"),
    )
    games = await queries.list_games(ready.db, GUILD)
    gid = games[0]["id"]
    inter2 = ready.interaction(GUILD, USER)
    await ready.games.game_cancel.callback(ready.games, inter2, game_id=gid)
    assert "cancelled" in inter2.response.last_send["content"].lower()
    game = await queries.get_game(ready.db, gid, GUILD)
    assert game["status"] == "cancelled"


async def test_game_cancel_by_non_creator(ready):
    date = (datetime.date.today() + datetime.timedelta(days=3)).isoformat()
    inter1 = ready.interaction(GUILD, USER)
    await ready.games.game_create.callback(
        ready.games,
        inter1,
        title="Not Yours",
        description="X",
        date=date,
        block=MockChoice("Evening", "evening"),
    )
    games = await queries.list_games(ready.db, GUILD)
    gid = games[0]["id"]
    inter2 = ready.interaction(GUILD, OTHER)
    await ready.games.game_cancel.callback(ready.games, inter2, game_id=gid)
    assert "Only the creator" in inter2.response.last_send["content"]


async def test_game_cancel_not_found(ready):
    inter = ready.interaction(GUILD, USER)
    await ready.games.game_cancel.callback(ready.games, inter, game_id=99999)
    assert "not found" in inter.response.last_send["content"].lower()


async def test_games_feature_gate(harness):
    guild = 503
    await harness.setup_guild(guild)
    inter = harness.interaction(guild, USER)
    await harness.games.games_list.callback(harness.games, inter)
    assert "disabled" in inter.response.last_send["content"].lower()
```

- [ ] **Step 2: Run tests — iterate to PASS**

Run: `pytest tests/test_e2e_games.py -v`

- [ ] **Step 3: Commit**

```bash
git add tests/test_e2e_games.py
git commit -m "test: add E2E tests for /game-create, /games, /game-cancel, /game-edit"
```

---

### Task 9: E2E Campaigns Tests

**Files:**
- Create: `tests/test_e2e_campaigns.py`
- Test: (self-contained)

**Interfaces:**
- Consumes: `CogHarness` from Task 2
- Produces: nothing (leaf tests)

Tests cover: `/campaign-create`, `/campaigns` list, `/campaign-status`, `/campaign-pause`, `/campaign-end`, feature gate, validation

- [ ] **Step 1: Write campaign tests**

```python
# tests/test_e2e_campaigns.py
import pytest
from bot.db import queries
from tests.mock_discord import MockChoice

GUILD = 500
USER = 600


@pytest.fixture
async def ready(harness):
    await harness.setup_guild(GUILD)
    await harness.setup_user(USER)
    await harness.enable_feature(GUILD, "campaigns")
    return harness


async def _create_campaign(harness, guild=GUILD, user=USER):
    inter = harness.interaction(guild, user)
    await harness.campaigns.campaign_create.callback(
        harness.campaigns,
        inter,
        title="Strahd",
        description="Gothic horror",
        day=MockChoice("Friday", 4),
        block=MockChoice("Evening", "evening"),
        sessions=8,
    )
    return inter


async def test_campaign_create(ready):
    inter = await _create_campaign(ready)
    assert inter.response.deferred is True
    campaigns = await queries.list_campaigns(ready.db, GUILD)
    assert len(campaigns) == 1
    assert campaigns[0]["title"] == "Strahd"


async def test_campaign_create_bad_sessions(ready):
    inter = ready.interaction(GUILD, USER)
    await ready.campaigns.campaign_create.callback(
        ready.campaigns,
        inter,
        title="Bad",
        description="X",
        day=MockChoice("Friday", 4),
        block=MockChoice("Evening", "evening"),
        sessions=99,
    )
    assert "1-" in inter.response.last_send["content"]


async def test_campaign_create_bad_player_range(ready):
    inter = ready.interaction(GUILD, USER)
    await ready.campaigns.campaign_create.callback(
        ready.campaigns,
        inter,
        title="Bad",
        description="X",
        day=MockChoice("Friday", 4),
        block=MockChoice("Evening", "evening"),
        sessions=8,
        player_min=10,
        player_max=5,
    )
    assert "Invalid" in inter.response.last_send["content"]


async def test_campaigns_list(ready):
    await _create_campaign(ready)
    inter = ready.interaction(GUILD, USER)
    await ready.campaigns.campaigns_list.callback(ready.campaigns, inter)
    assert "Strahd" in inter.response.last_send["content"]


async def test_campaigns_list_empty(ready):
    inter = ready.interaction(GUILD, USER)
    await ready.campaigns.campaigns_list.callback(ready.campaigns, inter)
    assert "No active" in inter.response.last_send["content"]


async def test_campaign_status(ready):
    await _create_campaign(ready)
    campaigns = await queries.list_campaigns(ready.db, GUILD)
    cid = campaigns[0]["id"]
    inter = ready.interaction(GUILD, USER)
    await ready.campaigns.campaign_status.callback(ready.campaigns, inter, campaign_id=cid)
    # Returns embed
    assert inter.response.last_send.get("embed") is not None or "Strahd" in str(
        inter.response.last_send
    )


async def test_campaign_status_not_found(ready):
    inter = ready.interaction(GUILD, USER)
    await ready.campaigns.campaign_status.callback(ready.campaigns, inter, campaign_id=99999)
    assert "not found" in inter.response.last_send["content"].lower()


async def test_campaign_pause(ready):
    await _create_campaign(ready)
    campaigns = await queries.list_campaigns(ready.db, GUILD)
    cid = campaigns[0]["id"]
    inter = ready.interaction(GUILD, USER)
    await ready.campaigns.campaign_pause.callback(ready.campaigns, inter, campaign_id=cid)
    content = inter.response.last_send["content"]
    assert "pause" in content.lower() or "resume" in content.lower()


async def test_campaigns_feature_gate(harness):
    guild = 504
    await harness.setup_guild(guild)
    inter = harness.interaction(guild, USER)
    await harness.campaigns.campaigns_list.callback(harness.campaigns, inter)
    assert "disabled" in inter.response.last_send["content"].lower()
```

- [ ] **Step 2: Run tests — iterate to PASS**

Run: `pytest tests/test_e2e_campaigns.py -v`

- [ ] **Step 3: Commit**

```bash
git add tests/test_e2e_campaigns.py
git commit -m "test: add E2E tests for /campaign commands"
```

---

### Task 10: E2E Cross-Cutting Tests

**Files:**
- Create: `tests/test_e2e_crosscutting.py`
- Test: (self-contained)

**Interfaces:**
- Consumes: `CogHarness` from Task 2, all cog command functions
- Produces: nothing (leaf tests)

Tests cover: guild isolation across all data types, feature gate enforcement on every gated command, input guard edge cases (stopwords, short input)

- [ ] **Step 1: Write guild isolation tests**

```python
# tests/test_e2e_crosscutting.py
import datetime
import pytest
from bot.cogs.tags import tags_list, tags_add
from bot.cogs.calendar import calendar_sync_status
from bot.db import queries
from tests.mock_discord import MockChoice

GUILD_A = 500
GUILD_B = 501
USER = 600


@pytest.fixture
async def isolated(harness):
    await harness.setup_guild(GUILD_A)
    await harness.setup_guild(GUILD_B)
    await harness.setup_user(USER)
    await harness.enable_feature(GUILD_A, "availability")
    await harness.enable_feature(GUILD_A, "games")
    await harness.enable_feature(GUILD_A, "campaigns")
    await harness.enable_feature(GUILD_B, "availability")
    await harness.enable_feature(GUILD_B, "games")
    return harness


async def test_tags_isolated(isolated):
    await queries.create_tag(isolated.db, GUILD_A, "system", "D&D 5e", USER)
    inter_a = isolated.interaction(GUILD_A, USER)
    await tags_list.callback(inter_a)
    assert "D&D 5e" in inter_a.response.last_send["content"]
    inter_b = isolated.interaction(GUILD_B, USER)
    await tags_list.callback(inter_b)
    assert "No tags" in inter_b.response.last_send["content"]


async def test_availability_isolated(isolated):
    tomorrow = (datetime.date.today() + datetime.timedelta(days=1)).isoformat()
    await queries.upsert_availability(isolated.db, GUILD_A, USER, tomorrow, "evening")
    inter = isolated.interaction(GUILD_B, USER)
    await isolated.windows.whofree.callback(
        isolated.windows,
        inter,
        day=tomorrow,
        block=MockChoice("Evening", "evening"),
    )
    assert "Nobody" in inter.response.last_send["content"]


async def test_games_isolated(isolated):
    date = (datetime.date.today() + datetime.timedelta(days=3)).isoformat()
    inter1 = isolated.interaction(GUILD_A, USER)
    await isolated.games.game_create.callback(
        isolated.games,
        inter1,
        title="Guild A Game",
        description="X",
        date=date,
        block=MockChoice("Evening", "evening"),
    )
    inter2 = isolated.interaction(GUILD_B, USER)
    await isolated.games.games_list.callback(isolated.games, inter2)
    assert "No open games" in inter2.response.last_send["content"]


async def test_calendar_sub_isolated(isolated):
    await queries.upsert_subscription(isolated.db, GUILD_A, USER, "https://example.com/cal.ics")
    inter = isolated.interaction(GUILD_B, USER)
    await calendar_sync_status.callback(inter)
    assert "No calendar subscription" in inter.response.last_send["content"]
```

- [ ] **Step 2: Write feature gate exhaustive tests**

```python
async def test_all_gated_commands_reject_when_disabled(harness):
    guild = 505
    await harness.setup_guild(guild)
    await harness.setup_user(USER)
    # No features enabled — all gated commands should reject

    gated = [
        (harness.availability, "available"),
        (harness.availability, "available_clear"),
        (harness.windows, "windows"),
        (harness.games, "games_list"),
    ]
    for cog, cmd_name in gated:
        cmd = getattr(cog, cmd_name)
        inter = harness.interaction(guild, USER)
        await cmd.callback(cog, inter)
        assert "disabled" in inter.response.last_send["content"].lower(), (
            f"/{cmd_name} should reject when feature disabled"
        )
```

- [ ] **Step 3: Run tests — iterate to PASS**

Run: `pytest tests/test_e2e_crosscutting.py -v`

- [ ] **Step 4: Run FULL suite — final regression check**

Run: `pytest tests/ -q`
Expected: 310 original + all new E2E tests PASS, zero failures

- [ ] **Step 5: Commit**

```bash
git add tests/test_e2e_crosscutting.py
git commit -m "test: add E2E cross-cutting tests for guild isolation and feature gates"
```

---

### Task 11: Final Verification + Cleanup

**Files:**
- Modify: any test files needing fixups discovered during full run
- No new files

**Interfaces:**
- Consumes: all previous tasks
- Produces: green full suite ready for CI

- [ ] **Step 1: Run full test suite**

Run: `pytest tests/ -v --tb=short`
Expected: all tests PASS

- [ ] **Step 2: Run with coverage (if available)**

Run: `pytest tests/ -q --co | wc -l`
Report total test count (target: 310 original + ~80-120 new E2E tests)

- [ ] **Step 3: Verify no import or dependency issues**

Run: `python -c "from tests.mock_discord import MockInteraction; from tests.cog_harness import CogHarness; print('OK')"`

- [ ] **Step 4: Final commit if any fixups needed**

```bash
git add -u tests/
git commit -m "test: finalize E2E test suite — full command coverage"
```
