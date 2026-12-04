import pytest

from bot.cogs.admin import find_near_duplicates
from bot.cogs.games import sort_notification_targets
from bot.cogs.windows import format_slot_demand, format_tag_breakdown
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
    await queries.create_tag(seeded_db, GUILD, "system", "Mothership", USER_A)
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


async def test_get_window_tag_breakdown(seeded_db):
    s1 = await queries.create_tag(seeded_db, GUILD, "system", "D&D 5e", USER_A)
    t1 = await queries.create_tag(seeded_db, GUILD, "tone", "Heroic", USER_A)
    await queries.set_player_tags(seeded_db, GUILD, USER_A, [s1, t1])
    await queries.set_player_tags(seeded_db, GUILD, USER_B, [])
    await queries.upsert_availability(seeded_db, GUILD, USER_A, "2026-12-13", "evening")
    await queries.upsert_availability(seeded_db, GUILD, USER_B, "2026-12-13", "evening")
    breakdown = await queries.get_window_tag_breakdown(
        seeded_db, GUILD, "2026-12-13", "2026-12-13"
    )
    tagged = [r for r in breakdown if r["tag_name"] is not None]
    no_pref = [r for r in breakdown if r["tag_name"] is None]
    assert len(tagged) == 2
    assert len(no_pref) == 1
    categories = {r["category"] for r in tagged}
    assert categories == {"system", "tone"}


async def test_get_slot_tag_breakdown(seeded_db):
    s1 = await queries.create_tag(seeded_db, GUILD, "system", "D&D 5e", USER_A)
    t1 = await queries.create_tag(seeded_db, GUILD, "tone", "Heroic", USER_A)
    w1 = await queries.create_tag(seeded_db, GUILD, "setting", "High Fantasy", USER_A)
    await queries.set_player_tags(seeded_db, GUILD, USER_A, [s1, t1, w1])
    await queries.upsert_availability(seeded_db, GUILD, USER_A, "2026-12-13", "evening")
    slot = await queries.get_slot_tag_breakdown(seeded_db, GUILD, "2026-12-13", "evening")
    assert len(slot) == 3
    names = {r["tag_name"] for r in slot}
    assert names == {"D&D 5e", "Heroic", "High Fantasy"}


async def test_set_and_get_game_tags(seeded_db):
    s1 = await queries.create_tag(seeded_db, GUILD, "system", "D&D 5e", USER_A)
    t1 = await queries.create_tag(seeded_db, GUILD, "tone", "Heroic", USER_A)
    game_id = await queries.create_game(
        seeded_db, GUILD, USER_A, "Test", "desc", "2026-12-13", "evening", 5
    )
    await queries.set_game_tags(seeded_db, game_id, [s1, t1], GUILD)
    tags = await queries.get_game_tags(seeded_db, game_id, GUILD)
    names = {t["name"] for t in tags}
    assert names == {"D&D 5e", "Heroic"}


async def test_set_and_get_campaign_tags(seeded_db):
    s1 = await queries.create_tag(seeded_db, GUILD, "system", "Daggerheart", USER_A)
    w1 = await queries.create_tag(seeded_db, GUILD, "setting", "High Fantasy", USER_A)
    cid = await queries.create_campaign(
        seeded_db, GUILD, USER_A, "Test Campaign", "desc", 5, "evening", 8
    )
    await queries.set_campaign_tags(seeded_db, cid, [s1, w1], GUILD)
    tags = await queries.get_campaign_tags(seeded_db, cid)
    names = {t["name"] for t in tags}
    assert names == {"Daggerheart", "High Fantasy"}


async def test_delete_tag_clears_game_link(seeded_db):
    s1 = await queries.create_tag(seeded_db, GUILD, "system", "D&D 5e", USER_A)
    game_id = await queries.create_game(
        seeded_db, GUILD, USER_A, "Test", "desc", "2026-12-13", "evening", 5
    )
    await queries.set_game_tags(seeded_db, game_id, [s1], GUILD)
    await queries.delete_tag(seeded_db, GUILD, s1)
    tags = await queries.get_game_tags(seeded_db, game_id, GUILD)
    assert len(tags) == 0
    game = await queries.get_game(seeded_db, game_id, GUILD)
    assert game is not None


async def test_first_visit_detection(seeded_db):
    has = await queries.has_player_tags(seeded_db, GUILD, USER_A)
    prompted = await queries.get_dm_pref(seeded_db, GUILD, USER_A, "prefs_prompted")
    assert not has
    assert prompted is None


# --- Formatting functions (Task 3) ---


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


# --- Notification priority (Task 4) ---


async def test_notification_priority(seeded_db):
    s1 = await queries.create_tag(seeded_db, GUILD, "system", "D&D 5e", USER_A)
    t1 = await queries.create_tag(seeded_db, GUILD, "tone", "Heroic", USER_A)
    await queries.set_player_tags(seeded_db, GUILD, USER_A, [s1, t1])
    await queries.set_player_tags(seeded_db, GUILD, USER_B, [])
    available = [USER_A, USER_B]
    ordered = await sort_notification_targets(seeded_db, GUILD, available, [s1, t1])
    assert ordered[0] == USER_A
    assert ordered[1] == USER_B


async def test_notification_no_tags(seeded_db):
    available = [USER_A, USER_B]
    ordered = await sort_notification_targets(seeded_db, GUILD, available, [])
    assert ordered == [USER_A, USER_B]


# --- Admin catalog (Task 5) ---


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
    assert len(dupes) == 0


def test_no_false_positives():
    tags = [
        {"id": 1, "name": "D&D 5e", "category": "system"},
        {"id": 2, "name": "Pathfinder 2e", "category": "system"},
    ]
    dupes = find_near_duplicates(tags)
    assert len(dupes) == 0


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
