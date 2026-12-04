import pytest

from bot.db import queries
from bot.utils.tag_matching import (
    MATCH_THRESHOLD,
    SUGGEST_THRESHOLD,
    build_alias_index,
    find_tag_match,
    get_catalog_names,
    load_catalog,
)

GUILD = 100
USER = 200
CATALOG_PATH = "bot/data/ttrpg_catalog.json"


@pytest.fixture
async def seeded_db(db):
    await queries.ensure_guild(db, GUILD)
    await queries.ensure_user(db, USER)
    await queries.create_tag(db, GUILD, "system", "D&D 5e", USER)
    return db


async def test_guard_prevents_dnd_duplicate(seeded_db):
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
    name, score = find_tag_match("Crimson Throne Saga", existing, catalog_names, index)
    assert name is None or score < SUGGEST_THRESHOLD


async def test_guard_auto_creates_canonical_in_unseeded_guild(db):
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
    cat = load_catalog(CATALOG_PATH)
    catalog_names = get_catalog_names(cat, "system")
    guild_tags = await queries.get_tags(seeded_db, GUILD, "system")
    guild_names = [t["name"] for t in guild_tags]
    combined = list(dict.fromkeys(guild_names + catalog_names))
    matches = [n for n in combined if "mother" in n.lower()]
    assert "Mothership" in matches


async def test_guard_typo_suggests(seeded_db):
    cat = load_catalog(CATALOG_PATH)
    index = build_alias_index(cat)
    existing = [t["name"] for t in await queries.get_tags(seeded_db, GUILD, "system")]
    catalog_names = get_catalog_names(cat, "system")
    name, score = find_tag_match("Daggerhert", existing, catalog_names, index)
    assert name == "Daggerheart"
    assert score >= MATCH_THRESHOLD
