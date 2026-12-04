"""E2E tests for catalog + tag management features discovered during live testing."""

import pytest

from bot.db import queries
from bot.utils.tag_matching import (
    MATCH_THRESHOLD,
    SUGGEST_THRESHOLD,
    build_alias_index,
    find_tag_match,
    get_catalog_names,
    get_default_names,
    load_catalog,
)

GUILD = 1
ADMIN = 100
PLAYER_A = 200
PLAYER_B = 201
CATALOG_PATH = "bot/data/ttrpg_catalog.json"


@pytest.fixture
async def seeded_guild(db):
    await queries.ensure_guild(db, GUILD)
    await queries.ensure_user(db, ADMIN)
    await queries.ensure_user(db, PLAYER_A)
    await queries.ensure_user(db, PLAYER_B)
    cat = load_catalog(CATALOG_PATH)
    for category in ["system", "tone", "setting"]:
        for name in get_default_names(cat, category):
            await queries.create_tag(db, GUILD, category, name, ADMIN)
    return db


# --- Admin seed flow ---


async def test_default_seed_creates_5_per_category(seeded_guild):
    for cat in ["system", "tone", "setting"]:
        tags = await queries.get_tags(seeded_guild, GUILD, cat)
        assert len(tags) == 5, f"{cat} should have 5 defaults, got {len(tags)}"


async def test_admin_adds_custom_tag(seeded_guild):
    tid = await queries.create_tag(seeded_guild, GUILD, "system", "My Custom RPG", ADMIN)
    assert tid is not None
    tags = await queries.get_tags(seeded_guild, GUILD, "system")
    names = [t["name"] for t in tags]
    assert "My Custom RPG" in names


async def test_admin_adds_catalog_tag_beyond_defaults(seeded_guild):
    tid = await queries.create_tag(seeded_guild, GUILD, "system", "Mothership", ADMIN)
    assert tid is not None
    tags = await queries.get_tags(seeded_guild, GUILD, "system")
    assert len(tags) == 6


# --- Input guard: alias resolution is per-category ---


async def test_witcher_alias_resolves_in_system_only():
    cat = load_catalog(CATALOG_PATH)
    sys_index = build_alias_index(cat, "system")
    set_index = build_alias_index(cat, "setting")
    name_sys, _ = find_tag_match("witcher", [], get_catalog_names(cat, "system"), sys_index)
    name_set, _ = find_tag_match("witcher", [], get_catalog_names(cat, "setting"), set_index)
    assert name_sys == "The Witcher"
    assert name_set is None or name_set != "The Witcher"


async def test_dnd_alias_resolves_in_system_not_setting():
    cat = load_catalog(CATALOG_PATH)
    sys_index = build_alias_index(cat, "system")
    set_index = build_alias_index(cat, "setting")
    name_sys, _ = find_tag_match("dnd", [], get_catalog_names(cat, "system"), sys_index)
    name_set, _ = find_tag_match("dnd", [], get_catalog_names(cat, "setting"), set_index)
    assert name_sys == "D&D 5e"
    assert name_set is None or name_set != "D&D 5e"


# --- Input guard: fuzzy matching ---


async def test_guard_exact_case_match(seeded_guild):
    cat = load_catalog(CATALOG_PATH)
    index = build_alias_index(cat, "system")
    existing = [t["name"] for t in await queries.get_tags(seeded_guild, GUILD, "system")]
    name, score = find_tag_match("d&d 5e", existing, get_catalog_names(cat, "system"), index)
    assert name == "D&D 5e"
    assert score == 100


async def test_guard_typo_close_auto_matches(seeded_guild):
    cat = load_catalog(CATALOG_PATH)
    index = build_alias_index(cat, "system")
    names = get_catalog_names(cat, "system")
    name, score = find_tag_match("Pathfidner 2e", [], names, index)
    assert name == "Pathfinder 2e"
    assert score >= MATCH_THRESHOLD


async def test_guard_novel_input_passes_through():
    cat = load_catalog(CATALOG_PATH)
    index = build_alias_index(cat, "system")
    names = get_catalog_names(cat, "system")
    name, score = find_tag_match("Crimson Throne Saga", [], names, index)
    assert name is None or score < SUGGEST_THRESHOLD


async def test_guard_stopword_rejected():
    cat = load_catalog(CATALOG_PATH)
    index = build_alias_index(cat, "system")
    names = get_catalog_names(cat, "system")
    for word in ["the", "game", "rpg"]:
        name, _ = find_tag_match(word, [], names, index)
        assert name is None, f"stopword '{word}' should not match"


async def test_guard_short_input_rejected():
    name, _ = find_tag_match("AW", [], [], {})
    assert name is None


# --- Player preference flow ---


async def test_player_sets_preferences(seeded_guild):
    tags = await queries.get_tags(seeded_guild, GUILD, "system")
    dnd = next(t for t in tags if t["name"] == "D&D 5e")
    tones = await queries.get_tags(seeded_guild, GUILD, "tone")
    heroic = next(t for t in tones if t["name"] == "Heroic")
    await queries.set_player_tags(seeded_guild, GUILD, PLAYER_A, [dnd["id"], heroic["id"]])
    prefs = await queries.get_player_tags(seeded_guild, GUILD, PLAYER_A)
    names = {p["name"] for p in prefs}
    assert names == {"D&D 5e", "Heroic"}


async def test_player_prefs_prompted_flag(seeded_guild):
    prompted = await queries.get_dm_pref(seeded_guild, GUILD, PLAYER_A, "prefs_prompted")
    assert prompted is None
    await queries.set_dm_pref(seeded_guild, GUILD, PLAYER_A, "prefs_prompted", "1")
    prompted = await queries.get_dm_pref(seeded_guild, GUILD, PLAYER_A, "prefs_prompted")
    assert prompted == "1"


async def test_player_can_change_preferences(seeded_guild):
    tags = await queries.get_tags(seeded_guild, GUILD, "system")
    dnd = next(t for t in tags if t["name"] == "D&D 5e")
    coc = next(t for t in tags if t["name"] == "Call of Cthulhu")
    await queries.set_player_tags(seeded_guild, GUILD, PLAYER_A, [dnd["id"]])
    await queries.set_player_tags(seeded_guild, GUILD, PLAYER_A, [coc["id"]])
    prefs = await queries.get_player_tags(seeded_guild, GUILD, PLAYER_A)
    assert len(prefs) == 1
    assert prefs[0]["name"] == "Call of Cthulhu"


# --- DM visibility: preferences show in windows/whofree ---


async def test_window_tag_breakdown_with_seeded_tags(seeded_guild):
    tags = await queries.get_tags(seeded_guild, GUILD, "system")
    dnd = next(t for t in tags if t["name"] == "D&D 5e")
    coc = next(t for t in tags if t["name"] == "Call of Cthulhu")
    await queries.set_player_tags(seeded_guild, GUILD, PLAYER_A, [dnd["id"]])
    await queries.set_player_tags(seeded_guild, GUILD, PLAYER_B, [coc["id"]])
    await queries.upsert_availability(seeded_guild, GUILD, PLAYER_A, "2027-01-15", "evening")
    await queries.upsert_availability(seeded_guild, GUILD, PLAYER_B, "2027-01-15", "evening")
    breakdown = await queries.get_window_tag_breakdown(
        seeded_guild, GUILD, "2027-01-15", "2027-01-15"
    )
    tagged = [r for r in breakdown if r["tag_name"] is not None]
    assert len(tagged) == 2
    names = {r["tag_name"] for r in tagged}
    assert names == {"D&D 5e", "Call of Cthulhu"}


async def test_slot_demand_with_mixed_prefs(seeded_guild):
    from bot.cogs.windows import format_slot_demand

    tags = await queries.get_tags(seeded_guild, GUILD, "system")
    dnd = next(t for t in tags if t["name"] == "D&D 5e")
    await queries.set_player_tags(seeded_guild, GUILD, PLAYER_A, [dnd["id"]])
    await queries.set_player_tags(seeded_guild, GUILD, PLAYER_B, [])
    await queries.upsert_availability(seeded_guild, GUILD, PLAYER_A, "2027-01-15", "evening")
    await queries.upsert_availability(seeded_guild, GUILD, PLAYER_B, "2027-01-15", "evening")
    slot = await queries.get_slot_tag_breakdown(seeded_guild, GUILD, "2027-01-15", "evening")
    demand = format_slot_demand(slot)
    assert demand["system"][0] == ("D&D 5e", 1)
    assert demand["no_pref"] == 1


# --- Game create with catalog guard ---


async def test_game_create_tag_resolution_uses_guard(seeded_guild):
    cat = load_catalog(CATALOG_PATH)
    index = build_alias_index(cat, "system")
    name, score = find_tag_match("dnd", [], get_catalog_names(cat, "system"), index)
    assert name == "D&D 5e"
    tags = await queries.get_tags(seeded_guild, GUILD, "system")
    match = next((t for t in tags if t["name"].lower() == name.lower()), None)
    assert match is not None
    game_id = await queries.create_game(
        seeded_guild, GUILD, PLAYER_A, "Test Game", "desc", "2027-01-15", "evening", 5
    )
    await queries.set_game_tags(seeded_guild, game_id, [match["id"]], GUILD)
    game_tags = await queries.get_game_tags(seeded_guild, game_id)
    assert game_tags[0]["name"] == "D&D 5e"


# --- Catalog integrity ---


def test_defaults_subset_of_catalog():
    cat = load_catalog(CATALOG_PATH)
    for category in ["system", "tone", "setting"]:
        defaults = set(get_default_names(cat, category))
        catalog = set(get_catalog_names(cat, category))
        missing = defaults - catalog
        assert not missing, f"Defaults not in catalog for {category}: {missing}"


def test_per_category_alias_indices_independent():
    cat = load_catalog(CATALOG_PATH)
    sys_idx = build_alias_index(cat, "system")
    tone_idx = build_alias_index(cat, "tone")
    set_idx = build_alias_index(cat, "setting")
    assert "dnd" in sys_idx
    assert "dnd" not in tone_idx
    assert "dnd" not in set_idx
    assert "grimdark" not in sys_idx
    assert "grimdark" in tone_idx
