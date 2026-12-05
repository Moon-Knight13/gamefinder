# TTRPG Catalog + Admin Tag Management — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Add curated TTRPG catalog with admin tag seeding, input guards via rapidfuzz, and `/tags` admin commands.

**Architecture:** New `bot/utils/tag_matching.py` module loads `data/ttrpg_catalog.json` and exposes `find_tag_match()` used by all tag entry points. New `/tags` command group in `bot/cogs/tags.py` with `CatalogPickerView`. Existing `AddTagModal` and `game-create` autocomplete gain input guards. `rapidfuzz` added as dependency.

**Tech Stack:** Python 3.12+, discord.py 2.4+, aiosqlite, rapidfuzz 3.x

**Spec:** `docs/superpowers/specs/2026-12-04-ttrpg-catalog-design.md`

## Global Constraints

- All DB queries include `guild_id` in WHERE clause
- `game_tags` table: `UNIQUE (guild_id, category, name)` with `COLLATE NOCASE`
- Discord: max 5 buttons per ActionRow, 25 select options per Select
- `rapidfuzz` calls must pass `processor=utils.default_process` (case-insensitive)
- Stopwords list rejects inputs under 3 chars or common words ("the", "game", "rpg")
- Existing tests must continue passing

## Review Focus

1. **Alias collision**: two catalog entries share an alias (e.g. "pbta" on both Apocalypse World and Powered by the Apocalypse) — first-wins in index build, but test should verify deterministic behavior.
2. **Guild isolation in CatalogPickerView**: save callback must pass `guild_id` to every `create_tag` call, never leak catalog entries into wrong guild.
3. **Concurrent alias match + create_tag race**: two users type "dnd" simultaneously in un-seeded guild — both trigger auto-create of "D&D 5e". `INSERT OR IGNORE` handles it, but second caller must still get the tag ID back (fallback lookup).
4. **Catalog JSON load failure**: file missing or malformed at bot startup — module must degrade gracefully (empty catalog, log warning) not crash the bot.
5. **MAX_TAGS_PER_CATEGORY overflow**: admin seeds 50 systems, player tries `+ Add` — `create_tag` returns `None` silently. Guard should surface a message.

---

### Task 1: Tag Matching Module

**Files:**
- Create: `bot/utils/tag_matching.py`
- Create: `tests/test_tag_matching.py`
- Modify: `pyproject.toml` (add `rapidfuzz` to dependencies)

**Interfaces:**
- Consumes: `data/ttrpg_catalog.json` (already exists on disk)
- Produces:
  - `load_catalog(path: str) -> dict` — returns parsed catalog dict
  - `build_alias_index(catalog: dict) -> dict[str, str]` — maps normalized alias → canonical name
  - `get_catalog_names(catalog: dict, category: str) -> list[str]` — canonical names for a category
  - `get_default_names(catalog: dict, category: str) -> list[str]` — default names for a category
  - `find_tag_match(input_name: str, existing_tags: list[str], catalog_entries: list[str], catalog_aliases: dict[str, str]) -> tuple[str | None, float]` — returns `(canonical_name, confidence)` or `(None, 0)`
  - Constants: `MATCH_THRESHOLD = 80`, `SUGGEST_THRESHOLD = 65`, `MIN_INPUT_LENGTH = 3`, `STOPWORDS: set[str]`

- [ ] **Step 1: Add `rapidfuzz>=3.10.0` to `pyproject.toml` dependencies**

Add to the `dependencies` list in `[project]` section, after `python-dotenv`.

- [ ] **Step 2: Write failing tests in `tests/test_tag_matching.py`**

```python
import pytest
from bot.utils.tag_matching import (
    load_catalog,
    build_alias_index,
    get_catalog_names,
    get_default_names,
    find_tag_match,
    MATCH_THRESHOLD,
    SUGGEST_THRESHOLD,
    MIN_INPUT_LENGTH,
    STOPWORDS,
)

CATALOG_PATH = "data/ttrpg_catalog.json"


def test_load_catalog_returns_three_categories():
    cat = load_catalog(CATALOG_PATH)
    assert "system" in cat
    assert "tone" in cat
    assert "setting" in cat
    assert len(cat["system"]) > 100


def test_load_catalog_missing_file_returns_empty():
    cat = load_catalog("/nonexistent/path.json")
    assert cat["system"] == []
    assert cat["tone"] == []
    assert cat["setting"] == []


def test_build_alias_index_maps_dnd():
    cat = load_catalog(CATALOG_PATH)
    index = build_alias_index(cat)
    assert index["dnd"] == "D&D 5e"
    assert index["pf2e"] == "Pathfinder 2e"
    assert index["coc"] == "Call of Cthulhu"
    assert index["d&d 5e"] == "D&D 5e"


def test_get_catalog_names():
    cat = load_catalog(CATALOG_PATH)
    names = get_catalog_names(cat, "system")
    assert "D&D 5e" in names
    assert "Pathfinder 2e" in names


def test_get_default_names():
    cat = load_catalog(CATALOG_PATH)
    defaults = get_default_names(cat, "system")
    assert "D&D 5e" in defaults
    assert len(defaults) == 10


def test_find_tag_match_exact_alias():
    cat = load_catalog(CATALOG_PATH)
    index = build_alias_index(cat)
    names = get_catalog_names(cat, "system")
    name, score = find_tag_match("dnd", [], names, index)
    assert name == "D&D 5e"
    assert score == 100


def test_find_tag_match_typo():
    cat = load_catalog(CATALOG_PATH)
    index = build_alias_index(cat)
    names = get_catalog_names(cat, "system")
    name, score = find_tag_match("Pathfidner 2e", [], names, index)
    assert name == "Pathfinder 2e"
    assert score >= SUGGEST_THRESHOLD


def test_find_tag_match_case_insensitive():
    cat = load_catalog(CATALOG_PATH)
    index = build_alias_index(cat)
    names = get_catalog_names(cat, "tone")
    name, score = find_tag_match("GRIMDARK", [], names, index)
    assert name == "Grimdark"


def test_find_tag_match_no_match_returns_none():
    cat = load_catalog(CATALOG_PATH)
    index = build_alias_index(cat)
    names = get_catalog_names(cat, "system")
    name, score = find_tag_match("Twilight 2000", [], names, index)
    assert name is None
    assert score == 0


def test_find_tag_match_stopword_rejected():
    cat = load_catalog(CATALOG_PATH)
    index = build_alias_index(cat)
    names = get_catalog_names(cat, "system")
    name, score = find_tag_match("the", [], names, index)
    assert name is None


def test_find_tag_match_short_input_rejected():
    cat = load_catalog(CATALOG_PATH)
    index = build_alias_index(cat)
    names = get_catalog_names(cat, "system")
    name, score = find_tag_match("AW", [], names, index)
    assert name is None


def test_find_tag_match_empty_input():
    name, score = find_tag_match("", [], [], {})
    assert name is None


def test_find_tag_match_existing_guild_tag_preferred():
    name, score = find_tag_match("My Custom System", ["My Custom System"], [], {})
    assert name == "My Custom System"
    assert score >= MATCH_THRESHOLD
```

- [ ] **Step 3: Run tests to verify they fail**

Run: `.venv/bin/python -m pytest tests/test_tag_matching.py -v`
Expected: FAIL with import errors

- [ ] **Step 4: Implement `bot/utils/tag_matching.py`**

Module loads catalog JSON, builds alias index, exposes `find_tag_match`. Use `rapidfuzz.process.extractOne` with `scorer=fuzz.WRatio`, `processor=utils.default_process`. Stopwords set: `{"the", "a", "an", "of", "and", "in", "on", "or", "for", "to", "is", "it", "my", "game", "rpg", "play", "this", "that", "with", "from"}`. `load_catalog` catches `FileNotFoundError`/`json.JSONDecodeError` and returns empty structure.

- [ ] **Step 5: Run tests to verify they pass**

Run: `.venv/bin/python -m pytest tests/test_tag_matching.py -v`
Expected: all PASS

- [ ] **Step 6: Commit**

```bash
git add bot/utils/tag_matching.py tests/test_tag_matching.py pyproject.toml
git commit -m "feat: add tag matching module with catalog aliases + rapidfuzz"
```

---

### Task 2: `/tags` Admin Command Group + CatalogPickerView

**Files:**
- Create: `bot/cogs/tags.py`
- Create: `tests/test_tags_admin.py`
- Modify: `bot/bot.py` (add `bot.cogs.tags` to cog loading)

**Interfaces:**
- Consumes:
  - `bot/utils/tag_matching.py`: `load_catalog`, `build_alias_index`, `get_catalog_names`, `get_default_names`, `find_tag_match`
  - `bot/db/queries.py`: `create_tag(db, guild_id, category, name, created_by) -> int | None`, `get_tags(db, guild_id, category) -> list[dict]`, `get_all_tags(db, guild_id) -> list[dict]`, `delete_tag(db, guild_id, tag_id) -> None`, `rename_tag(db, guild_id, tag_id, new_name) -> None`
- Produces:
  - `tags_group`: `app_commands.Group` named `"tags"` with `manage_guild` permission
  - Commands: `tags seed`, `tags list`, `tags add`, `tags remove`, `tags rename`
  - `CatalogPickerView(db, guild_id, user_id, catalog) -> discord.ui.LayoutView`

- [ ] **Step 1: Write failing tests in `tests/test_tags_admin.py`**

```python
import pytest
from bot.db import queries

GUILD = 100
ADMIN = 200


@pytest.fixture
async def seeded_db(db):
    await queries.ensure_guild(db, GUILD)
    await queries.ensure_user(db, ADMIN)
    return db


async def test_tags_seed_creates_defaults(seeded_db):
    """Simulates what /tags seed save does with defaults."""
    from bot.utils.tag_matching import load_catalog, get_default_names

    cat = load_catalog("data/ttrpg_catalog.json")
    for category in ["system", "tone", "setting"]:
        for name in get_default_names(cat, category):
            await queries.create_tag(seeded_db, GUILD, category, name, ADMIN)
    systems = await queries.get_tags(seeded_db, GUILD, "system")
    assert len(systems) == 10
    names = [t["name"] for t in systems]
    assert "D&D 5e" in names


async def test_tags_seed_idempotent(seeded_db):
    """Running seed twice doesn't duplicate tags."""
    from bot.utils.tag_matching import load_catalog, get_default_names

    cat = load_catalog("data/ttrpg_catalog.json")
    for _ in range(2):
        for category in ["system", "tone", "setting"]:
            for name in get_default_names(cat, category):
                await queries.create_tag(seeded_db, GUILD, category, name, ADMIN)
    systems = await queries.get_tags(seeded_db, GUILD, "system")
    assert len(systems) == 10


async def test_tags_add_with_guard(seeded_db):
    """Input guard normalizes 'dnd' to 'D&D 5e'."""
    from bot.utils.tag_matching import (
        load_catalog,
        build_alias_index,
        get_catalog_names,
        find_tag_match,
    )

    cat = load_catalog("data/ttrpg_catalog.json")
    index = build_alias_index(cat)
    existing = [t["name"] for t in await queries.get_tags(seeded_db, GUILD, "system")]
    catalog_names = get_catalog_names(cat, "system")
    name, score = find_tag_match("dnd", existing, catalog_names, index)
    assert name == "D&D 5e"
    tid = await queries.create_tag(seeded_db, GUILD, "system", name, ADMIN)
    assert tid is not None
    tags = await queries.get_tags(seeded_db, GUILD, "system")
    assert any(t["name"] == "D&D 5e" for t in tags)


async def test_tags_remove_cascades(seeded_db):
    tid = await queries.create_tag(seeded_db, GUILD, "system", "Test System", ADMIN)
    await queries.set_player_tags(seeded_db, GUILD, ADMIN, [tid])
    player_tags = await queries.get_player_tags(seeded_db, GUILD, ADMIN)
    assert len(player_tags) == 1
    await queries.delete_tag(seeded_db, GUILD, tid)
    player_tags = await queries.get_player_tags(seeded_db, GUILD, ADMIN)
    assert len(player_tags) == 0


async def test_tags_rename_with_guard(seeded_db):
    tid = await queries.create_tag(seeded_db, GUILD, "system", "DnD", ADMIN)
    from bot.utils.tag_matching import (
        load_catalog,
        build_alias_index,
        get_catalog_names,
        find_tag_match,
    )

    cat = load_catalog("data/ttrpg_catalog.json")
    index = build_alias_index(cat)
    catalog_names = get_catalog_names(cat, "system")
    match, score = find_tag_match("DnD 5th Edition", [], catalog_names, index)
    assert match == "D&D 5e"
    await queries.rename_tag(seeded_db, GUILD, tid, match)
    tags = await queries.get_tags(seeded_db, GUILD, "system")
    assert tags[0]["name"] == "D&D 5e"


async def test_guild_isolation(seeded_db):
    """Tags seeded in GUILD don't appear in other guild."""
    OTHER = 999
    await queries.ensure_guild(seeded_db, OTHER)
    await queries.create_tag(seeded_db, GUILD, "system", "D&D 5e", ADMIN)
    guild_tags = await queries.get_tags(seeded_db, GUILD, "system")
    other_tags = await queries.get_tags(seeded_db, OTHER, "system")
    assert len(guild_tags) == 1
    assert len(other_tags) == 0


async def test_concurrent_create_same_alias(seeded_db):
    """Two callers resolve 'dnd' to 'D&D 5e' and both create_tag. Second gets None (INSERT OR IGNORE) but can still look up the tag."""
    tid1 = await queries.create_tag(seeded_db, GUILD, "system", "D&D 5e", ADMIN)
    assert tid1 is not None
    tid2 = await queries.create_tag(seeded_db, GUILD, "system", "D&D 5e", ADMIN)
    assert tid2 is None  # INSERT OR IGNORE
    tags = await queries.get_tags(seeded_db, GUILD, "system")
    match = next(t for t in tags if t["name"] == "D&D 5e")
    assert match["id"] == tid1


async def test_max_tags_overflow(seeded_db):
    """create_tag returns None when MAX_TAGS_PER_CATEGORY reached."""
    from bot.db.queries import MAX_TAGS_PER_CATEGORY

    for i in range(MAX_TAGS_PER_CATEGORY):
        await queries.create_tag(seeded_db, GUILD, "system", f"System {i}", ADMIN)
    overflow = await queries.create_tag(seeded_db, GUILD, "system", "One Too Many", ADMIN)
    assert overflow is None
```

- [ ] **Step 2: Run tests to verify they pass (integration validation)**

Run: `.venv/bin/python -m pytest tests/test_tags_admin.py -v`
Expected: PASS — these exercise existing `queries` + Task 1's `tag_matching`, validating the integration before building the cog.

- [ ] **Step 3: Implement `bot/cogs/tags.py`**

New cog file. Structure:

- `tags_group = app_commands.Group(name="tags", description="Manage game preference tags", default_permissions=discord.Permissions(manage_guild=True))`
- `tags seed` command: defers, opens `CatalogPickerView` as ephemeral message
- `tags list` command: calls `get_all_tags`, formats grouped by category with member counts
- `tags add` command: params `category` (choices: system/tone/setting) + `name` (str). Runs `find_tag_match` guard. If match ≥ 80 and exists in guild, reports "already exists as X". If match ≥ 80 and not in guild, creates canonical name. If 65-79, asks "Did you mean X?". If < 65, creates raw input.
- `tags remove` command: param `tag_id` (int). Calls `delete_tag`.
- `tags rename` command: params `tag_id` (int) + `name` (str). Runs guard on new name, calls `rename_tag`.

`CatalogPickerView`:
- Paginated per category. Discord limit: 5 buttons per ActionRow. Show up to 25 items per category page (5 rows of 5).
- For 127 systems: show paginated with Prev/Next per category, or use a Select menu instead of buttons for large categories.
- **Decision for builder:** Use `discord.ui.Select` (multi-select, max 25 options per Select) for each category. Simpler than button pagination. One Select per category with `min_values=0, max_values=25`. Three Selects + Save/Cancel.
- On first open with zero guild tags: pre-select defaults from `_meta.defaults`.
- On open with existing guild tags: pre-select those.
- Save: for each selected name not already a guild tag, call `create_tag`. For each deselected name that IS a guild tag, call `delete_tag`.

- [ ] **Step 4: Register cog in `bot/bot.py`**

Add `"bot.cogs.tags"` to the cog extensions list.

- [ ] **Step 5: Run all tests**

Run: `.venv/bin/python -m pytest tests/ -v -k "not test_config_missing_token"`
Expected: all PASS

- [ ] **Step 6: Commit**

```bash
git add bot/cogs/tags.py tests/test_tags_admin.py bot/bot.py
git commit -m "feat: add /tags admin command group with catalog picker"
```

---

### Task 3: Input Guards in AddTagModal and game-create

**Files:**
- Modify: `bot/cogs/availability.py:634-675` (AddTagModal.on_submit)
- Modify: `bot/cogs/games.py:345-364` (game_create tag resolution)
- Modify: `bot/cogs/games.py:427-458` (autocomplete methods)
- Create: `tests/test_input_guards.py`

**Interfaces:**
- Consumes:
  - `bot/utils/tag_matching.py`: `load_catalog`, `build_alias_index`, `get_catalog_names`, `find_tag_match`, `MATCH_THRESHOLD`, `SUGGEST_THRESHOLD`
  - `bot/db/queries.py`: `create_tag`, `get_tags`
- Produces: modified `AddTagModal.on_submit` with guard logic, modified `game_create` tag resolution, enhanced autocomplete with catalog entries

- [ ] **Step 1: Write failing tests in `tests/test_input_guards.py`**

```python
import pytest
from bot.db import queries
from bot.utils.tag_matching import (
    load_catalog,
    build_alias_index,
    get_catalog_names,
    find_tag_match,
    MATCH_THRESHOLD,
    SUGGEST_THRESHOLD,
)

GUILD = 100
USER = 200
CATALOG_PATH = "data/ttrpg_catalog.json"


@pytest.fixture
async def seeded_db(db):
    await queries.ensure_guild(db, GUILD)
    await queries.ensure_user(db, USER)
    await queries.create_tag(db, GUILD, "system", "D&D 5e", USER)
    return db


async def test_guard_prevents_dnd_duplicate(seeded_db):
    """Typing 'DnD' when 'D&D 5e' exists should match, not create new."""
    cat = load_catalog(CATALOG_PATH)
    index = build_alias_index(cat)
    existing = [t["name"] for t in await queries.get_tags(seeded_db, GUILD, "system")]
    catalog_names = get_catalog_names(cat, "system")
    name, score = find_tag_match("DnD", existing, catalog_names, index)
    assert name == "D&D 5e"
    assert score >= MATCH_THRESHOLD


async def test_guard_allows_novel_input(seeded_db):
    cat = load_catalog(CATALOG_PATH)
    index = build_alias_index(cat)
    existing = [t["name"] for t in await queries.get_tags(seeded_db, GUILD, "system")]
    catalog_names = get_catalog_names(cat, "system")
    name, score = find_tag_match("My Homebrew System", existing, catalog_names, index)
    assert name is None or score < SUGGEST_THRESHOLD


async def test_guard_auto_creates_canonical_in_unseeded_guild(db):
    """Alias match in guild with no tags should return canonical name."""
    await queries.ensure_guild(db, GUILD)
    await queries.ensure_user(db, USER)
    cat = load_catalog(CATALOG_PATH)
    index = build_alias_index(cat)
    catalog_names = get_catalog_names(cat, "system")
    name, score = find_tag_match("pf2e", [], catalog_names, index)
    assert name == "Pathfinder 2e"
    assert score == 100
    tid = await queries.create_tag(db, GUILD, "system", name, USER)
    assert tid is not None


async def test_autocomplete_includes_catalog_entries(seeded_db):
    """Autocomplete should return catalog entries even when not in guild tags."""
    cat = load_catalog(CATALOG_PATH)
    catalog_names = get_catalog_names(cat, "system")
    guild_tags = await queries.get_tags(seeded_db, GUILD, "system")
    guild_names = [t["name"] for t in guild_tags]
    combined = list(dict.fromkeys(guild_names + catalog_names))
    matches = [n for n in combined if "mother" in n.lower()]
    assert "Mothership" in matches


async def test_guard_typo_suggests(seeded_db):
    """Typo should get a suggestion, not auto-match."""
    cat = load_catalog(CATALOG_PATH)
    index = build_alias_index(cat)
    existing = [t["name"] for t in await queries.get_tags(seeded_db, GUILD, "system")]
    catalog_names = get_catalog_names(cat, "system")
    name, score = find_tag_match("Daggerhert", existing, catalog_names, index)
    assert name == "Daggerheart"
    assert SUGGEST_THRESHOLD <= score < MATCH_THRESHOLD
```

- [ ] **Step 2: Run tests to verify they fail/pass**

Run: `.venv/bin/python -m pytest tests/test_input_guards.py -v`
Expected: PASS (these use existing queries + tag_matching)

- [ ] **Step 3: Modify `AddTagModal.on_submit` in `bot/cogs/availability.py:648-675`**

Before the existing `create_tag` call, add guard logic:
1. Load catalog (cache on module level or on cog)
2. Get existing guild tags for the category
3. Call `find_tag_match(name, existing_names, catalog_names, alias_index)`
4. If score ≥ `MATCH_THRESHOLD`: use matched name. Look up or create tag with canonical name. Add to `selected`.
5. If `SUGGEST_THRESHOLD` ≤ score < `MATCH_THRESHOLD`: send ephemeral "Did you mean **{name}**?" and return (don't create).
6. If score < `SUGGEST_THRESHOLD`: proceed with original create logic.

The catalog and alias index should be loaded once at module level in `tag_matching.py` (via a `_CATALOG` / `_ALIAS_INDEX` module-level cache with a `get_catalog()` / `get_alias_index()` accessor).

- [ ] **Step 4: Modify `game_create` tag resolution in `bot/cogs/games.py:345-364`**

Replace the existing case-insensitive match loop with `find_tag_match` guard:
```python
for cat, val in [("system", system), ("tone", tone), ("setting", setting)]:
    if val:
        existing = [t["name"] for t in await queries.get_tags(self.bot.db, guild_id, cat)]
        match_name, score = find_tag_match(val, existing, catalog_names[cat], alias_index)
        if match_name and score >= MATCH_THRESHOLD:
            val = match_name
        # then existing create-or-lookup logic with val
```

- [ ] **Step 5: Enhance autocomplete methods in `bot/cogs/games.py:427-458`**

Each autocomplete method (`system_autocomplete`, `tone_autocomplete`, `setting_autocomplete`) should combine guild tags + catalog names, deduplicate, then filter. Guild tags first (they have member counts), catalog entries after.

- [ ] **Step 6: Run full test suite**

Run: `.venv/bin/python -m pytest tests/ -v -k "not test_config_missing_token"`
Expected: all PASS

- [ ] **Step 7: Commit**

```bash
git add bot/cogs/availability.py bot/cogs/games.py tests/test_input_guards.py
git commit -m "feat: add input guards to AddTagModal and game-create"
```

---

### Task 4: Integration Test + Cleanup

**Files:**
- Create: `tests/test_catalog_integration.py`
- Modify: `data/ttrpg_catalog.json` (if any validation issues found)

**Interfaces:**
- Consumes: all prior tasks
- Produces: integration test coverage, validated catalog

- [ ] **Step 1: Write catalog validation test**

```python
import json
import pytest
from bot.utils.tag_matching import load_catalog, build_alias_index


def test_catalog_json_valid():
    cat = load_catalog("data/ttrpg_catalog.json")
    assert len(cat["system"]) > 100
    assert len(cat["tone"]) > 30
    assert len(cat["setting"]) > 50


def test_catalog_no_duplicate_aliases():
    cat = load_catalog("data/ttrpg_catalog.json")
    seen = {}
    for category in ["system", "tone", "setting"]:
        for entry in cat[category]:
            if not isinstance(entry, dict):
                continue
            canonical = entry["name"]
            key = canonical.strip().lower()
            if key in seen:
                pytest.fail(f"Duplicate canonical: '{canonical}' vs '{seen[key]}' in {category}")
            seen[key] = canonical
            for alias in entry.get("aliases", []):
                akey = alias.strip().lower()
                if akey in seen:
                    pytest.fail(f"Duplicate alias: '{alias}' ({canonical}) vs '{seen[akey]}'")
                seen[akey] = canonical


def test_catalog_defaults_exist_in_entries():
    with open("data/ttrpg_catalog.json") as f:
        raw = json.load(f)
    defaults = raw["_meta"]["defaults"]
    for category in ["system", "tone", "setting"]:
        entry_names = {e["name"] for e in raw[category] if isinstance(e, dict)}
        for name in defaults[category]:
            assert name in entry_names, f"Default '{name}' not found in {category} entries"


def test_catalog_all_entries_have_name():
    with open("data/ttrpg_catalog.json") as f:
        raw = json.load(f)
    for category in ["system", "tone", "setting"]:
        for i, entry in enumerate(raw[category]):
            assert isinstance(entry, dict), f"{category}[{i}] is not a dict"
            assert "name" in entry, f"{category}[{i}] missing 'name'"
            assert entry["name"].strip(), f"{category}[{i}] has empty name"
```

- [ ] **Step 2: Run validation tests**

Run: `.venv/bin/python -m pytest tests/test_catalog_integration.py -v`
Expected: PASS. If duplicate alias found, fix catalog JSON and re-run.

- [ ] **Step 3: Run full test suite**

Run: `.venv/bin/python -m pytest tests/ -v -k "not test_config_missing_token"`
Expected: all PASS

- [ ] **Step 4: Commit**

```bash
git add tests/test_catalog_integration.py
git commit -m "test: add catalog validation and integration tests"
```

---
