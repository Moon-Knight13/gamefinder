import pytest

from bot.db import queries
from bot.utils.tag_matching import (
    build_alias_index,
    find_tag_match,
    get_catalog_names,
    get_default_names,
    load_catalog,
)

GUILD = 100
ADMIN = 200
CATALOG_PATH = "bot/data/ttrpg_catalog.json"


@pytest.fixture
async def seeded_db(db):
    await queries.ensure_guild(db, GUILD)
    await queries.ensure_user(db, ADMIN)
    return db


async def test_tags_seed_creates_defaults(seeded_db):
    cat = load_catalog(CATALOG_PATH)
    for category in ["system", "tone", "setting"]:
        for name in get_default_names(cat, category):
            await queries.create_tag(seeded_db, GUILD, category, name, ADMIN)
    systems = await queries.get_tags(seeded_db, GUILD, "system")
    assert len(systems) == 5
    names = [t["name"] for t in systems]
    assert "D&D 5e" in names


async def test_tags_seed_idempotent(seeded_db):
    cat = load_catalog(CATALOG_PATH)
    for _ in range(2):
        for category in ["system", "tone", "setting"]:
            for name in get_default_names(cat, category):
                await queries.create_tag(seeded_db, GUILD, category, name, ADMIN)
    systems = await queries.get_tags(seeded_db, GUILD, "system")
    assert len(systems) == 5


async def test_tags_add_with_guard(seeded_db):
    cat = load_catalog(CATALOG_PATH)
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
    cat = load_catalog(CATALOG_PATH)
    index = build_alias_index(cat)
    catalog_names = get_catalog_names(cat, "system")
    match, score = find_tag_match("DnD 5th Edition", [], catalog_names, index)
    assert match == "D&D 5e"
    await queries.rename_tag(seeded_db, GUILD, tid, match)
    tags = await queries.get_tags(seeded_db, GUILD, "system")
    assert tags[0]["name"] == "D&D 5e"


async def test_guild_isolation(seeded_db):
    other_guild = 999
    await queries.ensure_guild(seeded_db, other_guild)
    await queries.create_tag(seeded_db, GUILD, "system", "D&D 5e", ADMIN)
    guild_tags = await queries.get_tags(seeded_db, GUILD, "system")
    other_tags = await queries.get_tags(seeded_db, other_guild, "system")
    assert len(guild_tags) == 1
    assert len(other_tags) == 0


async def test_concurrent_create_same_alias(seeded_db):
    tid1 = await queries.create_tag(seeded_db, GUILD, "system", "D&D 5e", ADMIN)
    assert tid1 is not None
    tid2 = await queries.create_tag(seeded_db, GUILD, "system", "D&D 5e", ADMIN)
    assert tid2 is None
    tags = await queries.get_tags(seeded_db, GUILD, "system")
    match = next(t for t in tags if t["name"] == "D&D 5e")
    assert match["id"] == tid1


async def test_max_tags_overflow(seeded_db):
    from bot.db.queries import MAX_TAGS_PER_CATEGORY

    for i in range(MAX_TAGS_PER_CATEGORY):
        await queries.create_tag(seeded_db, GUILD, "system", f"System {i}", ADMIN)
    overflow = await queries.create_tag(seeded_db, GUILD, "system", "One Too Many", ADMIN)
    assert overflow is None
