"""All SQL queries. Every function takes guild_id where applicable — no cross-guild leakage."""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from bot.db.database import Database


# --- Guild helpers ---


async def ensure_guild(db: Database, guild_id: int) -> None:
    await db.execute(
        "INSERT OR IGNORE INTO guilds (guild_id) VALUES (?)",
        (guild_id,),
    )


async def get_guild_config(db: Database, guild_id: int) -> dict | None:
    row = await db.fetch_one("SELECT * FROM guilds WHERE guild_id = ?", (guild_id,))
    if row is None:
        return None
    return dict(row)


async def update_guild_config(db: Database, guild_id: int, **kwargs: object) -> None:
    if not kwargs:
        return
    allowed = {
        "threshold",
        "forecast_weeks",
        "morning_start",
        "morning_end",
        "afternoon_start",
        "afternoon_end",
        "evening_start",
        "evening_end",
        "scheduling_channel_id",
        "widget_message_id",
        "widget_channel_id",
        "timezone",
    }
    filtered = {k: v for k, v in kwargs.items() if k in allowed}
    if not filtered:
        return
    sets = ", ".join(f"{k} = ?" for k in filtered)
    vals = tuple(filtered.values()) + (guild_id,)
    await db.execute(f"UPDATE guilds SET {sets} WHERE guild_id = ?", vals)


# --- User helpers ---


async def ensure_user(db: Database, user_id: int) -> None:
    await db.execute(
        "INSERT OR IGNORE INTO users (user_id) VALUES (?)",
        (user_id,),
    )


async def set_user_timezone(db: Database, user_id: int, timezone: str) -> None:
    await ensure_user(db, user_id)
    await db.execute(
        "UPDATE users SET timezone = ? WHERE user_id = ?",
        (timezone, user_id),
    )


async def get_user_timezone(db: Database, user_id: int) -> str | None:
    row = await db.fetch_one("SELECT timezone FROM users WHERE user_id = ?", (user_id,))
    if row is None:
        return None
    return row["timezone"]


# --- Availability ---


async def upsert_availability(
    db: Database, guild_id: int, user_id: int, date: str, block: str
) -> None:
    await ensure_guild(db, guild_id)
    await ensure_user(db, user_id)
    await db.execute(
        "INSERT OR IGNORE INTO availability (guild_id, user_id, date, block) VALUES (?, ?, ?, ?)",
        (guild_id, user_id, date, block),
    )


async def delete_availability(
    db: Database, guild_id: int, user_id: int, date: str, block: str
) -> None:
    await db.execute(
        "DELETE FROM availability WHERE guild_id = ? AND user_id = ? AND date = ? AND block = ?",
        (guild_id, user_id, date, block),
    )


async def get_user_availability(
    db: Database, guild_id: int, user_id: int, date_from: str, date_to: str
) -> list[dict]:
    rows = await db.fetch_all(
        "SELECT * FROM availability WHERE guild_id = ? AND user_id = ?"
        " AND date >= ? AND date <= ? ORDER BY date, block",
        (guild_id, user_id, date_from, date_to),
    )
    return [dict(r) for r in rows]


async def clear_user_availability(db: Database, guild_id: int, user_id: int) -> None:
    await db.execute(
        "DELETE FROM availability WHERE guild_id = ? AND user_id = ?",
        (guild_id, user_id),
    )


# --- Aggregation (windows/insights) ---


async def get_availability_counts(
    db: Database, guild_id: int, date_from: str, date_to: str
) -> list[dict]:
    rows = await db.fetch_all(
        """
        SELECT date, block, COUNT(DISTINCT user_id) as count
        FROM availability
        WHERE guild_id = ? AND date >= ? AND date <= ?
            AND source != 'suppressed'
        GROUP BY date, block
        ORDER BY count DESC, date, block
        """,
        (guild_id, date_from, date_to),
    )
    return [dict(r) for r in rows]


async def get_available_users(db: Database, guild_id: int, date: str, block: str) -> list[dict]:
    rows = await db.fetch_all(
        "SELECT DISTINCT user_id FROM availability"
        " WHERE guild_id = ? AND date = ? AND block = ?"
        " AND source != 'suppressed'",
        (guild_id, date, block),
    )
    return [dict(r) for r in rows]


async def count_respondents(db: Database, guild_id: int, date_from: str, date_to: str) -> int:
    row = await db.fetch_one(
        "SELECT COUNT(DISTINCT user_id) as count FROM availability"
        " WHERE guild_id = ? AND date >= ? AND date <= ?"
        " AND source != 'suppressed'",
        (guild_id, date_from, date_to),
    )
    return row["count"] if row else 0


# --- Games ---


async def create_game(
    db: Database,
    guild_id: int,
    creator_id: int,
    title: str,
    description: str,
    slot_date: str,
    slot_block: str,
    player_cap: int,
) -> int:
    await ensure_guild(db, guild_id)
    await ensure_user(db, creator_id)
    cursor = await db.execute(
        """
        INSERT INTO games (guild_id, creator_id, title, description,
            slot_date, slot_block, player_cap)
        VALUES (?, ?, ?, ?, ?, ?, ?)
        """,
        (guild_id, creator_id, title, description, slot_date, slot_block, player_cap),
    )
    return cursor.lastrowid


async def get_game(db: Database, game_id: int, guild_id: int) -> dict | None:
    row = await db.fetch_one(
        "SELECT * FROM games WHERE id = ? AND guild_id = ?",
        (game_id, guild_id),
    )
    return dict(row) if row else None


async def list_games(
    db: Database,
    guild_id: int,
    status: str | None = "open",
) -> list[dict]:
    if status:
        rows = await db.fetch_all(
            "SELECT * FROM games WHERE guild_id = ? AND status = ? ORDER BY slot_date, slot_block",
            (guild_id, status),
        )
    else:
        rows = await db.fetch_all(
            "SELECT * FROM games WHERE guild_id = ? ORDER BY slot_date, slot_block",
            (guild_id,),
        )
    return [dict(r) for r in rows]


async def update_game_status(db: Database, game_id: int, guild_id: int, status: str) -> None:
    await db.execute(
        "UPDATE games SET status = ? WHERE id = ? AND guild_id = ?",
        (status, game_id, guild_id),
    )


async def set_game_event_id(db: Database, game_id: int, guild_id: int, event_id: int) -> None:
    await db.execute(
        "UPDATE games SET discord_event_id = ? WHERE id = ? AND guild_id = ?",
        (event_id, game_id, guild_id),
    )


async def set_game_message(
    db: Database, game_id: int, guild_id: int, message_id: int, channel_id: int
) -> None:
    await db.execute(
        "UPDATE games SET message_id = ?, channel_id = ? WHERE id = ? AND guild_id = ?",
        (message_id, channel_id, game_id, guild_id),
    )


async def update_game(db: Database, game_id: int, guild_id: int, **kwargs: object) -> None:
    allowed = {"title", "description", "slot_date", "slot_block", "player_cap", "status"}
    filtered = {k: v for k, v in kwargs.items() if k in allowed}
    if not filtered:
        return
    sets = ", ".join(f"{k} = ?" for k in filtered)
    vals = tuple(filtered.values()) + (game_id, guild_id)
    await db.execute(f"UPDATE games SET {sets} WHERE id = ? AND guild_id = ?", vals)


# --- RSVPs ---


async def upsert_rsvp(db: Database, guild_id: int, game_id: int, user_id: int, status: str) -> None:
    game = await db.fetch_one(
        "SELECT id FROM games WHERE id = ? AND guild_id = ?", (game_id, guild_id)
    )
    if not game:
        return
    await ensure_user(db, user_id)
    await db.execute(
        """
        INSERT INTO rsvps (game_id, user_id, status)
        VALUES (?, ?, ?)
        ON CONFLICT (game_id, user_id) DO UPDATE SET status = excluded.status,
            updated_at = strftime('%Y-%m-%dT%H:%M:%SZ', 'now')
        """,
        (game_id, user_id, status),
    )


async def get_rsvps(db: Database, guild_id: int, game_id: int) -> list[dict]:
    rows = await db.fetch_all(
        "SELECT r.* FROM rsvps r"
        " JOIN games g ON r.game_id = g.id"
        " WHERE r.game_id = ? AND g.guild_id = ?"
        " ORDER BY r.updated_at",
        (game_id, guild_id),
    )
    return [dict(r) for r in rows]


async def get_rsvp_counts(db: Database, guild_id: int, game_id: int) -> dict[str, int]:
    rows = await db.fetch_all(
        "SELECT r.status, COUNT(*) as count FROM rsvps r"
        " JOIN games g ON r.game_id = g.id"
        " WHERE r.game_id = ? AND g.guild_id = ?"
        " GROUP BY r.status",
        (game_id, guild_id),
    )
    return {row["status"]: row["count"] for row in rows}


# --- Consistency analysis (campaign viability) ---


async def get_consistent_players(
    db: Database,
    guild_id: int,
    date_from: str,
    date_to: str,
    min_weeks: int = 3,
) -> list[dict]:
    """Find slots where the same players appear across multiple weeks.

    Returns list of {weekday, block, consistent_count, total_weeks, players}
    sorted by consistent_count descending.
    """
    # Use (strftime('%w') + 6) % 7 to convert Sun=0 to Mon=0 convention
    rows = await db.fetch_all(
        """
        SELECT user_id, block,
               (CAST(strftime('%w', date) AS INTEGER) + 6) % 7 as weekday,
               COUNT(DISTINCT date) as week_count
        FROM availability
        WHERE guild_id = ? AND date >= ? AND date <= ?
        GROUP BY user_id, block, weekday
        HAVING week_count >= ?
        ORDER BY weekday, block
        """,
        (guild_id, date_from, date_to, min_weeks),
    )

    # Group by (weekday, block)
    slots: dict[tuple[int, str], list[int]] = {}
    for r in rows:
        key = (r["weekday"], r["block"])
        if key not in slots:
            slots[key] = []
        slots[key].append(r["user_id"])

    # Calculate total weeks in range
    from datetime import date as dt_date

    d_from = dt_date.fromisoformat(date_from)
    d_to = dt_date.fromisoformat(date_to)
    total_weeks = max(1, (d_to - d_from).days // 7)

    result = []
    for (weekday, block), player_ids in slots.items():
        result.append(
            {
                "weekday": weekday,
                "block": block,
                "consistent_count": len(player_ids),
                "total_weeks": total_weeks,
                "players": player_ids,
            }
        )

    result.sort(key=lambda x: x["consistent_count"], reverse=True)
    return result


# --- Recurring availability ---


async def set_recurring(
    db: Database,
    guild_id: int,
    user_id: int,
    weekday: int,
    block: str,
    custom_start: int | None = None,
    custom_end: int | None = None,
) -> None:
    await ensure_guild(db, guild_id)
    await ensure_user(db, user_id)
    await db.execute(
        """INSERT OR REPLACE INTO recurring_availability
           (guild_id, user_id, weekday, block, custom_start, custom_end)
           VALUES (?, ?, ?, ?, ?, ?)""",
        (guild_id, user_id, weekday, block, custom_start, custom_end),
    )


async def delete_recurring(
    db: Database,
    guild_id: int,
    user_id: int,
    weekday: int,
    block: str,
) -> None:
    await db.execute(
        "DELETE FROM recurring_availability"
        " WHERE guild_id = ? AND user_id = ? AND weekday = ? AND block = ?",
        (guild_id, user_id, weekday, block),
    )


async def get_user_recurring(
    db: Database,
    guild_id: int,
    user_id: int,
) -> list[dict]:
    rows = await db.fetch_all(
        "SELECT * FROM recurring_availability WHERE guild_id = ? AND user_id = ?",
        (guild_id, user_id),
    )
    return [dict(r) for r in rows]


async def clear_user_recurring(db: Database, guild_id: int, user_id: int) -> None:
    await db.execute(
        "DELETE FROM recurring_availability WHERE guild_id = ? AND user_id = ?",
        (guild_id, user_id),
    )


# --- Campaigns ---


async def create_campaign(
    db: Database,
    guild_id: int,
    creator_id: int,
    title: str,
    description: str,
    day_of_week: int,
    block: str,
    session_count: int,
    cadence: str = "weekly",
    player_min: int = 3,
    player_max: int = 6,
) -> int:
    await ensure_guild(db, guild_id)
    await ensure_user(db, creator_id)
    cursor = await db.execute(
        """INSERT INTO campaigns (guild_id, creator_id, title, description,
            day_of_week, block, cadence, session_count, player_min, player_max)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
        (
            guild_id,
            creator_id,
            title,
            description,
            day_of_week,
            block,
            cadence,
            session_count,
            player_min,
            player_max,
        ),
    )
    return cursor.lastrowid


async def get_campaign(db: Database, campaign_id: int, guild_id: int) -> dict | None:
    row = await db.fetch_one(
        "SELECT * FROM campaigns WHERE id = ? AND guild_id = ?",
        (campaign_id, guild_id),
    )
    return dict(row) if row else None


async def list_campaigns(db: Database, guild_id: int, status: str = "active") -> list[dict]:
    rows = await db.fetch_all(
        "SELECT * FROM campaigns WHERE guild_id = ? AND status = ? ORDER BY started_at DESC",
        (guild_id, status),
    )
    return [dict(r) for r in rows]


async def update_campaign(db: Database, campaign_id: int, guild_id: int, **kwargs: object) -> None:
    allowed = {
        "title",
        "description",
        "status",
        "sessions_completed",
        "player_min",
        "player_max",
        "session_count",
        "message_id",
        "channel_id",
    }
    filtered = {k: v for k, v in kwargs.items() if k in allowed}
    if not filtered:
        return
    sets = ", ".join(f"{k} = ?" for k in filtered)
    vals = tuple(filtered.values()) + (campaign_id, guild_id)
    await db.execute(f"UPDATE campaigns SET {sets} WHERE id = ? AND guild_id = ?", vals)


async def add_to_roster(db: Database, guild_id: int, campaign_id: int, user_id: int) -> bool:
    """Add user to roster. Returns False if roster full or campaign not in guild."""
    row = await db.fetch_one(
        "SELECT player_max FROM campaigns WHERE id = ? AND guild_id = ?",
        (campaign_id, guild_id),
    )
    if not row:
        return False
    await ensure_user(db, user_id)
    roster = await db.fetch_one(
        "SELECT COUNT(*) as count FROM campaign_roster WHERE campaign_id = ? AND status = 'active'",
        (campaign_id,),
    )
    if roster and roster["count"] >= row["player_max"]:
        return False
    await db.execute(
        "INSERT INTO campaign_roster (campaign_id, user_id, status)"
        " VALUES (?, ?, 'active')"
        " ON CONFLICT (campaign_id, user_id)"
        " DO UPDATE SET status = 'active'",
        (campaign_id, user_id),
    )
    return True


async def remove_from_roster(db: Database, guild_id: int, campaign_id: int, user_id: int) -> None:
    await db.execute(
        "UPDATE campaign_roster SET status = 'left'"
        " WHERE campaign_id = ? AND user_id = ?"
        " AND EXISTS (SELECT 1 FROM campaigns WHERE id = ? AND guild_id = ?)",
        (campaign_id, user_id, campaign_id, guild_id),
    )


async def get_roster(db: Database, guild_id: int, campaign_id: int) -> list[dict]:
    rows = await db.fetch_all(
        "SELECT cr.* FROM campaign_roster cr"
        " JOIN campaigns c ON cr.campaign_id = c.id"
        " WHERE cr.campaign_id = ? AND c.guild_id = ? AND cr.status = 'active'"
        " ORDER BY cr.joined_at",
        (campaign_id, guild_id),
    )
    return [dict(r) for r in rows]


# --- Admin / data management ---


VALID_FEATURES = frozenset(
    {
        "availability",
        "games",
        "campaigns",
        "widget",
        "reminders",
        "game_day_pings",
        "auto_events",
        "player_pings",
        "game_preferences",
        "session_autopilot",
    }
)

FEATURES_OFF_BY_DEFAULT = frozenset({"session_autopilot"})

VALID_DM_PREF_KEYS = frozenset(
    {
        "default_player_cap",
        "default_session_count",
        "default_player_min",
        "default_player_max",
        "default_cadence",
    }
)

DM_PREF_DEFAULTS: dict[str, str] = {
    "default_player_cap": "5",
    "default_session_count": "8",
    "default_player_min": "3",
    "default_player_max": "6",
    "default_cadence": "weekly",
}


# --- Guild features ---


async def is_feature_enabled(db: Database, guild_id: int, feature: str) -> bool:
    if feature not in VALID_FEATURES:
        return True
    row = await db.fetch_one(
        "SELECT enabled FROM guild_features WHERE guild_id = ? AND feature = ?",
        (guild_id, feature),
    )
    if row is None:
        return feature not in FEATURES_OFF_BY_DEFAULT
    return bool(row["enabled"])


async def set_feature(db: Database, guild_id: int, feature: str, enabled: bool) -> None:
    await ensure_guild(db, guild_id)
    await db.execute(
        """INSERT INTO guild_features (guild_id, feature, enabled)
           VALUES (?, ?, ?)
           ON CONFLICT (guild_id, feature) DO UPDATE SET
               enabled = excluded.enabled,
               updated_at = strftime('%Y-%m-%dT%H:%M:%SZ', 'now')""",
        (guild_id, feature, int(enabled)),
    )


async def get_all_features(db: Database, guild_id: int) -> dict[str, bool]:
    rows = await db.fetch_all(
        "SELECT feature, enabled FROM guild_features WHERE guild_id = ?",
        (guild_id,),
    )
    stored = {r["feature"]: bool(r["enabled"]) for r in rows}
    return {f: stored.get(f, f not in FEATURES_OFF_BY_DEFAULT) for f in sorted(VALID_FEATURES)}


# --- DM preferences ---


async def get_dm_pref(db: Database, guild_id: int, user_id: int, key: str) -> str | None:
    row = await db.fetch_one(
        "SELECT value FROM dm_preferences WHERE guild_id = ? AND user_id = ? AND key = ?",
        (guild_id, user_id, key),
    )
    if row is None:
        return DM_PREF_DEFAULTS.get(key)
    return row["value"]


async def set_dm_pref(db: Database, guild_id: int, user_id: int, key: str, value: str) -> None:
    await ensure_guild(db, guild_id)
    await ensure_user(db, user_id)
    await db.execute(
        """INSERT INTO dm_preferences (guild_id, user_id, key, value)
           VALUES (?, ?, ?, ?)
           ON CONFLICT (guild_id, user_id, key) DO UPDATE SET
               value = excluded.value,
               updated_at = strftime('%Y-%m-%dT%H:%M:%SZ', 'now')""",
        (guild_id, user_id, key, value),
    )


async def get_all_dm_prefs(db: Database, guild_id: int, user_id: int) -> dict[str, str]:
    rows = await db.fetch_all(
        "SELECT key, value FROM dm_preferences WHERE guild_id = ? AND user_id = ?",
        (guild_id, user_id),
    )
    stored = {r["key"]: r["value"] for r in rows}
    return {k: stored.get(k, v) for k, v in DM_PREF_DEFAULTS.items()}


# --- Game tags (preferences) ---

TAG_CATEGORIES = frozenset({"system", "tone", "setting"})
MAX_TAGS_PER_CATEGORY = 50
MAX_PICKS_PER_CATEGORY = 25


async def create_tag(
    db: Database, guild_id: int, category: str, name: str, created_by: int
) -> int | None:
    await ensure_guild(db, guild_id)
    await ensure_user(db, created_by)
    name = name.strip()[:50]
    if not name or category not in TAG_CATEGORIES:
        return None
    count = await db.fetch_one(
        "SELECT COUNT(*) as c FROM game_tags WHERE guild_id = ? AND category = ?",
        (guild_id, category),
    )
    if count and count["c"] >= MAX_TAGS_PER_CATEGORY:
        return None
    cursor = await db.execute(
        "INSERT OR IGNORE INTO game_tags (guild_id, category, name, created_by)"
        " VALUES (?, ?, ?, ?)",
        (guild_id, category, name, created_by),
    )
    if cursor.rowcount == 0:
        return None
    return cursor.lastrowid


async def get_tags(db: Database, guild_id: int, category: str) -> list[dict]:
    rows = await db.fetch_all(
        """
        SELECT gt.id, gt.name, gt.category, COUNT(pt.user_id) AS member_count
        FROM game_tags gt
        LEFT JOIN player_tags pt ON gt.id = pt.tag_id
        WHERE gt.guild_id = ? AND gt.category = ?
        GROUP BY gt.id
        ORDER BY member_count DESC, gt.name
        """,
        (guild_id, category),
    )
    return [dict(r) for r in rows]


async def get_all_tags(db: Database, guild_id: int) -> list[dict]:
    rows = await db.fetch_all(
        """
        SELECT gt.id, gt.name, gt.category, COUNT(pt.user_id) AS member_count
        FROM game_tags gt
        LEFT JOIN player_tags pt ON gt.id = pt.tag_id
        WHERE gt.guild_id = ?
        GROUP BY gt.id
        ORDER BY gt.category, member_count DESC, gt.name
        """,
        (guild_id,),
    )
    return [dict(r) for r in rows]


async def delete_tag(db: Database, guild_id: int, tag_id: int) -> None:
    await db.execute(
        "DELETE FROM player_tags WHERE tag_id = ? AND guild_id = ?", (tag_id, guild_id)
    )
    await db.execute("DELETE FROM game_tag_links WHERE tag_id = ?", (tag_id,))
    await db.execute("DELETE FROM campaign_tag_links WHERE tag_id = ?", (tag_id,))
    await db.execute("DELETE FROM game_tags WHERE id = ? AND guild_id = ?", (tag_id, guild_id))


async def rename_tag(db: Database, guild_id: int, tag_id: int, new_name: str) -> None:
    new_name = new_name.strip()[:50]
    if not new_name:
        return
    await db.execute(
        "UPDATE game_tags SET name = ? WHERE id = ? AND guild_id = ?",
        (new_name, tag_id, guild_id),
    )


async def set_player_tags(db: Database, guild_id: int, user_id: int, tag_ids: list[int]) -> None:
    await ensure_guild(db, guild_id)
    await ensure_user(db, user_id)
    await db.execute(
        "DELETE FROM player_tags WHERE guild_id = ? AND user_id = ?",
        (guild_id, user_id),
    )
    if not tag_ids:
        return
    tag_rows = await db.fetch_all(
        "SELECT id, category FROM game_tags WHERE id IN ({}) AND guild_id = ?".format(
            ",".join("?" for _ in tag_ids)
        ),
        tuple(tag_ids) + (guild_id,),
    )
    by_category: dict[str, list[int]] = {}
    for r in tag_rows:
        by_category.setdefault(r["category"], []).append(r["id"])
    inserts = []
    for cat_ids in by_category.values():
        for tid in cat_ids[:MAX_PICKS_PER_CATEGORY]:
            inserts.append((guild_id, user_id, tid))
    if inserts:
        await db.execute_many(
            "INSERT OR IGNORE INTO player_tags (guild_id, user_id, tag_id) VALUES (?, ?, ?)",
            inserts,
        )


async def get_player_tags(db: Database, guild_id: int, user_id: int) -> list[dict]:
    rows = await db.fetch_all(
        """
        SELECT gt.id, gt.name, gt.category
        FROM player_tags pt
        JOIN game_tags gt ON pt.tag_id = gt.id
        WHERE pt.guild_id = ? AND pt.user_id = ?
        ORDER BY gt.category, gt.name
        """,
        (guild_id, user_id),
    )
    return [dict(r) for r in rows]


async def has_player_tags(db: Database, guild_id: int, user_id: int) -> bool:
    row = await db.fetch_one(
        "SELECT COUNT(*) as c FROM player_tags WHERE guild_id = ? AND user_id = ?",
        (guild_id, user_id),
    )
    return bool(row and row["c"] > 0)


async def get_window_tag_breakdown(
    db: Database, guild_id: int, date_from: str, date_to: str
) -> list[dict]:
    rows = await db.fetch_all(
        """
        SELECT a.date, a.block, a.user_id, gt.name AS tag_name, gt.category
        FROM availability a
        LEFT JOIN player_tags pt ON a.guild_id = pt.guild_id AND a.user_id = pt.user_id
        LEFT JOIN game_tags gt ON pt.tag_id = gt.id
        WHERE a.guild_id = ? AND a.date >= ? AND a.date <= ?
        """,
        (guild_id, date_from, date_to),
    )
    return [dict(r) for r in rows]


async def get_slot_tag_breakdown(db: Database, guild_id: int, date: str, block: str) -> list[dict]:
    rows = await db.fetch_all(
        """
        SELECT a.user_id, gt.name AS tag_name, gt.category
        FROM availability a
        LEFT JOIN player_tags pt ON a.guild_id = pt.guild_id AND a.user_id = pt.user_id
        LEFT JOIN game_tags gt ON pt.tag_id = gt.id
        WHERE a.guild_id = ? AND a.date = ? AND a.block = ?
        """,
        (guild_id, date, block),
    )
    return [dict(r) for r in rows]


async def get_game_tags(db: Database, game_id: int, guild_id: int = 0) -> list[dict]:
    query = """
        SELECT gt.id, gt.name, gt.category
        FROM game_tag_links gtl
        JOIN game_tags gt ON gtl.tag_id = gt.id
        WHERE gtl.game_id = ?
    """
    params: tuple = (game_id,)
    if guild_id:
        query += " AND gt.guild_id = ?"
        params += (guild_id,)
    query += " ORDER BY gt.category, gt.name"
    rows = await db.fetch_all(query, params)
    return [dict(r) for r in rows]


async def set_game_tags(db: Database, game_id: int, tag_ids: list[int], guild_id: int) -> None:
    await db.execute("DELETE FROM game_tag_links WHERE game_id = ?", (game_id,))
    if not tag_ids:
        return
    query = "SELECT id, category FROM game_tags WHERE id IN ({}) AND guild_id = ?".format(
        ",".join("?" for _ in tag_ids)
    )
    params = tuple(tag_ids) + (guild_id,)
    tag_rows = await db.fetch_all(query, params)
    seen_categories: set[str] = set()
    inserts = []
    for r in tag_rows:
        if r["category"] not in seen_categories:
            seen_categories.add(r["category"])
            inserts.append((game_id, r["id"]))
    if inserts:
        await db.execute_many(
            "INSERT OR IGNORE INTO game_tag_links (game_id, tag_id) VALUES (?, ?)",
            inserts,
        )


async def get_campaign_tags(db: Database, campaign_id: int) -> list[dict]:
    rows = await db.fetch_all(
        """
        SELECT gt.id, gt.name, gt.category
        FROM campaign_tag_links ctl
        JOIN game_tags gt ON ctl.tag_id = gt.id
        WHERE ctl.campaign_id = ?
        ORDER BY gt.category, gt.name
        """,
        (campaign_id,),
    )
    return [dict(r) for r in rows]


async def set_campaign_tags(
    db: Database, campaign_id: int, tag_ids: list[int], guild_id: int
) -> None:
    await db.execute("DELETE FROM campaign_tag_links WHERE campaign_id = ?", (campaign_id,))
    if not tag_ids:
        return
    query = "SELECT id, category FROM game_tags WHERE id IN ({}) AND guild_id = ?".format(
        ",".join("?" for _ in tag_ids)
    )
    params = tuple(tag_ids) + (guild_id,)
    tag_rows = await db.fetch_all(query, params)
    seen_categories: set[str] = set()
    inserts = []
    for r in tag_rows:
        if r["category"] not in seen_categories:
            seen_categories.add(r["category"])
            inserts.append((campaign_id, r["id"]))
    if inserts:
        await db.execute_many(
            "INSERT OR IGNORE INTO campaign_tag_links (campaign_id, tag_id) VALUES (?, ?)",
            inserts,
        )


# --- Admin / data management ---


async def delete_user_data(db: Database, user_id: int) -> None:
    await db.execute("DELETE FROM player_tags WHERE user_id = ?", (user_id,))
    await db.execute("DELETE FROM rsvps WHERE user_id = ?", (user_id,))
    await db.execute("DELETE FROM availability WHERE user_id = ?", (user_id,))
    await db.execute("DELETE FROM recurring_availability WHERE user_id = ?", (user_id,))
    await db.execute("DELETE FROM campaign_roster WHERE user_id = ?", (user_id,))
    await db.execute("DELETE FROM dm_preferences WHERE user_id = ?", (user_id,))
    await db.execute("DELETE FROM users WHERE user_id = ?", (user_id,))


async def delete_guild_data(db: Database, guild_id: int) -> None:
    game_ids = await db.fetch_all("SELECT id FROM games WHERE guild_id = ?", (guild_id,))
    for row in game_ids:
        await db.execute("DELETE FROM rsvps WHERE game_id = ?", (row["id"],))

    campaign_ids = await db.fetch_all("SELECT id FROM campaigns WHERE guild_id = ?", (guild_id,))
    for row in campaign_ids:
        session_ids = await db.fetch_all(
            "SELECT id FROM sessions WHERE campaign_id = ?", (row["id"],)
        )
        for s in session_ids:
            await db.execute("DELETE FROM session_confirmations WHERE session_id = ?", (s["id"],))
        await db.execute("DELETE FROM sessions WHERE campaign_id = ?", (row["id"],))
        await db.execute("DELETE FROM campaign_roster WHERE campaign_id = ?", (row["id"],))
        await db.execute("DELETE FROM backfill_requests WHERE campaign_id = ?", (row["id"],))

    game_tag_ids = await db.fetch_all("SELECT id FROM game_tags WHERE guild_id = ?", (guild_id,))
    for row in game_tag_ids:
        await db.execute("DELETE FROM game_tag_links WHERE tag_id = ?", (row["id"],))
        await db.execute("DELETE FROM campaign_tag_links WHERE tag_id = ?", (row["id"],))
    await db.execute("DELETE FROM player_tags WHERE guild_id = ?", (guild_id,))
    await db.execute("DELETE FROM game_tags WHERE guild_id = ?", (guild_id,))

    await db.execute("DELETE FROM games WHERE guild_id = ?", (guild_id,))
    await db.execute("DELETE FROM campaigns WHERE guild_id = ?", (guild_id,))
    await db.execute("DELETE FROM availability WHERE guild_id = ?", (guild_id,))
    await db.execute("DELETE FROM guild_features WHERE guild_id = ?", (guild_id,))
    await db.execute("DELETE FROM dm_preferences WHERE guild_id = ?", (guild_id,))
    await db.execute("DELETE FROM guilds WHERE guild_id = ?", (guild_id,))


async def purge_stale_availability(db: Database, guild_id: int, before_date: str) -> int:
    cursor = await db.execute(
        "DELETE FROM availability WHERE guild_id = ? AND date < ?",
        (guild_id, before_date),
    )
    return cursor.rowcount


async def get_guild_stats(db: Database, guild_id: int, date_from: str, date_to: str) -> dict:
    respondents = await count_respondents(db, guild_id, date_from, date_to)
    top_windows = await get_availability_counts(db, guild_id, date_from, date_to)
    games = await db.fetch_one(
        "SELECT COUNT(*) as count FROM games WHERE guild_id = ? AND created_at >= ?",
        (guild_id, date_from),
    )
    return {
        "respondents": respondents,
        "top_windows": top_windows[:3],
        "games_count": games["count"] if games else 0,
    }


# --- Calendar subscriptions ---


async def upsert_availability_with_source(
    db: Database,
    guild_id: int,
    user_id: int,
    date: str,
    block: str,
    source: str = "manual",
) -> None:
    await ensure_guild(db, guild_id)
    await ensure_user(db, user_id)
    await db.execute(
        "INSERT INTO availability (guild_id, user_id, date, block, source)"
        " VALUES (?, ?, ?, ?, ?)"
        " ON CONFLICT (guild_id, user_id, date, block)"
        " DO UPDATE SET source = excluded.source",
        (guild_id, user_id, date, block, source),
    )


async def delete_calendar_availability(
    db: Database, guild_id: int, user_id: int, date: str, block: str
) -> None:
    await db.execute(
        "DELETE FROM availability"
        " WHERE guild_id = ? AND user_id = ? AND date = ? AND block = ?"
        " AND source = 'calendar'",
        (guild_id, user_id, date, block),
    )


async def get_availability_source(
    db: Database, guild_id: int, user_id: int, date: str, block: str
) -> str | None:
    row = await db.fetch_one(
        "SELECT source FROM availability"
        " WHERE guild_id = ? AND user_id = ? AND date = ? AND block = ?",
        (guild_id, user_id, date, block),
    )
    return row["source"] if row else None


async def upsert_subscription(db: Database, guild_id: int, user_id: int, url: str) -> None:
    await ensure_guild(db, guild_id)
    await ensure_user(db, user_id)
    await db.execute(
        "INSERT INTO calendar_subscriptions (guild_id, user_id, url)"
        " VALUES (?, ?, ?)"
        " ON CONFLICT (guild_id, user_id)"
        " DO UPDATE SET url = excluded.url, enabled = 1,"
        " last_error = NULL",
        (guild_id, user_id, url),
    )


async def get_subscription(db: Database, guild_id: int, user_id: int) -> dict | None:
    row = await db.fetch_one(
        "SELECT * FROM calendar_subscriptions WHERE guild_id = ? AND user_id = ?",
        (guild_id, user_id),
    )
    return dict(row) if row else None


async def get_all_enabled_subscriptions(db: Database) -> list[dict]:
    rows = await db.fetch_all("SELECT * FROM calendar_subscriptions WHERE enabled = 1")
    return [dict(r) for r in rows]


async def disable_subscription(db: Database, guild_id: int, user_id: int) -> None:
    await db.execute(
        "UPDATE calendar_subscriptions SET enabled = 0 WHERE guild_id = ? AND user_id = ?",
        (guild_id, user_id),
    )


async def update_subscription_status(
    db: Database,
    guild_id: int,
    user_id: int,
    last_sync: str | None,
    last_error: str | None,
) -> None:
    await db.execute(
        "UPDATE calendar_subscriptions"
        " SET last_sync = ?, last_error = ?"
        " WHERE guild_id = ? AND user_id = ?",
        (last_sync, last_error, guild_id, user_id),
    )


# --- Session autopilot ---


async def create_session_row(
    db: Database,
    campaign_id: int,
    session_number: int,
    date: str,
    guild_id: int = 0,
) -> int:
    if guild_id:
        campaign = await db.fetch_one(
            "SELECT id FROM campaigns WHERE id = ? AND guild_id = ?",
            (campaign_id, guild_id),
        )
        if not campaign:
            return 0
    await db.execute(
        "INSERT OR IGNORE INTO sessions (campaign_id, session_number, date) VALUES (?, ?, ?)",
        (campaign_id, session_number, date),
    )
    row = await db.fetch_one(
        "SELECT id FROM sessions WHERE campaign_id = ? AND session_number = ?",
        (campaign_id, session_number),
    )
    return row["id"]


async def get_pending_sessions(db: Database, guild_id: int, target_date: str) -> list[dict]:
    rows = await db.fetch_all(
        "SELECT s.id AS session_id, s.campaign_id, s.session_number,"
        " s.date, c.creator_id, c.title, c.block, c.player_min,"
        " c.player_max, c.rsvp_cutoff_hours"
        " FROM sessions s"
        " JOIN campaigns c ON s.campaign_id = c.id"
        " WHERE c.guild_id = ? AND c.auto_confirm = 1"
        " AND c.status = 'active' AND s.date = ?"
        " AND s.status = 'scheduled'"
        " AND NOT EXISTS ("
        "   SELECT 1 FROM session_confirmations sc"
        "   WHERE sc.session_id = s.id"
        " )",
        (guild_id, target_date),
    )
    return [dict(r) for r in rows]


async def create_confirmation(db: Database, session_id: int, user_id: int) -> None:
    import datetime

    now = datetime.datetime.now(datetime.UTC).isoformat()
    await db.execute(
        "INSERT OR IGNORE INTO session_confirmations"
        " (session_id, user_id, status, notified_at)"
        " VALUES (?, ?, 'pending', ?)",
        (session_id, user_id, now),
    )


async def update_confirmation(db: Database, session_id: int, user_id: int, status: str) -> None:
    import datetime

    now = datetime.datetime.now(datetime.UTC).isoformat()
    await db.execute(
        "UPDATE session_confirmations"
        " SET status = ?, responded_at = ?"
        " WHERE session_id = ? AND user_id = ?",
        (status, now, session_id, user_id),
    )


async def get_session_confirmations(
    db: Database,
    session_id: int,
    guild_id: int = 0,
) -> list[dict]:
    if guild_id:
        rows = await db.fetch_all(
            "SELECT sc.* FROM session_confirmations sc"
            " JOIN sessions s ON sc.session_id = s.id"
            " JOIN campaigns c ON s.campaign_id = c.id"
            " WHERE sc.session_id = ? AND c.guild_id = ?",
            (session_id, guild_id),
        )
    else:
        rows = await db.fetch_all(
            "SELECT * FROM session_confirmations WHERE session_id = ?",
            (session_id,),
        )
    return [dict(r) for r in rows]


async def get_sessions_at_cutoff(db: Database, guild_id: int) -> list[dict]:
    rows = await db.fetch_all(
        "SELECT s.id AS session_id, s.campaign_id, s.session_number,"
        " s.date, c.creator_id, c.title, c.block, c.player_min,"
        " c.player_max, c.rsvp_cutoff_hours, c.guild_id"
        " FROM sessions s"
        " JOIN campaigns c ON s.campaign_id = c.id"
        " WHERE c.guild_id = ? AND c.auto_confirm = 1"
        " AND c.status = 'active' AND s.status = 'scheduled'"
        " AND s.evaluated = 0",
        (guild_id,),
    )
    return [dict(r) for r in rows]


async def get_roster_availability(
    db: Database,
    guild_id: int,
    campaign_id: int,
    dates: list[str],
) -> dict[str, list[int]]:
    import datetime as dt

    result: dict[str, list[int]] = {d: [] for d in dates}
    roster = await get_roster(db, guild_id, campaign_id)
    active_ids = {r["user_id"] for r in roster if r["status"] == "active"}
    if not active_ids:
        return result

    placeholders = ",".join("?" for _ in active_ids)

    for date_str in dates:
        found: set[int] = set()
        explicit = await db.fetch_all(
            f"SELECT DISTINCT user_id FROM availability"
            f" WHERE guild_id = ? AND date = ? AND user_id IN ({placeholders})"
            f" AND source != 'suppressed'",
            (guild_id, date_str, *active_ids),
        )
        found.update(r["user_id"] for r in explicit)

        weekday = dt.date.fromisoformat(date_str).weekday()
        recurring = await db.fetch_all(
            f"SELECT DISTINCT user_id FROM recurring_availability"
            f" WHERE guild_id = ? AND weekday = ? AND user_id IN ({placeholders})",
            (guild_id, weekday, *active_ids),
        )
        found.update(r["user_id"] for r in recurring)

        result[date_str] = sorted(found)

    return result


async def update_campaign_autopilot(
    db: Database,
    campaign_id: int,
    guild_id: int,
    auto_confirm: int | None = None,
    lead_time_days: int | None = None,
    rsvp_cutoff_hours: int | None = None,
) -> str | None:
    """Update autopilot settings. Returns error message on validation failure."""
    err = "Lead time must exceed cutoff (lead * 24h > cutoff)."
    if (
        lead_time_days is not None
        and rsvp_cutoff_hours is not None
        and lead_time_days * 24 <= rsvp_cutoff_hours
    ):
        return err
    if lead_time_days is not None and rsvp_cutoff_hours is None:
        campaign = await get_campaign(db, campaign_id, guild_id)
        if campaign and lead_time_days * 24 <= campaign["rsvp_cutoff_hours"]:
            return err
    if rsvp_cutoff_hours is not None and lead_time_days is None:
        campaign = await get_campaign(db, campaign_id, guild_id)
        if campaign and campaign["lead_time_days"] * 24 <= rsvp_cutoff_hours:
            return err
    updates = {}
    if auto_confirm is not None:
        updates["auto_confirm"] = auto_confirm
    if lead_time_days is not None:
        updates["lead_time_days"] = lead_time_days
    if rsvp_cutoff_hours is not None:
        updates["rsvp_cutoff_hours"] = rsvp_cutoff_hours
    if not updates:
        return None
    set_clause = ", ".join(f"{k} = ?" for k in updates)
    values = list(updates.values()) + [campaign_id, guild_id]
    await db.execute(
        f"UPDATE campaigns SET {set_clause} WHERE id = ? AND guild_id = ?",
        values,
    )
    return None


async def create_backfill_request(
    db: Database, campaign_id: int, user_id: int, guild_id: int = 0
) -> int:
    if guild_id:
        campaign = await db.fetch_one(
            "SELECT id FROM campaigns WHERE id = ? AND guild_id = ?",
            (campaign_id, guild_id),
        )
        if not campaign:
            return 0
    cursor = await db.execute(
        "INSERT INTO backfill_requests (campaign_id, user_id) VALUES (?, ?)",
        (campaign_id, user_id),
    )
    return cursor.lastrowid


async def update_backfill_request(db: Database, request_id: int, status: str) -> None:
    import datetime

    now = datetime.datetime.now(datetime.UTC).isoformat()
    await db.execute(
        "UPDATE backfill_requests SET status = ?, resolved_at = ? WHERE id = ?",
        (status, now, request_id),
    )


async def get_pending_backfill_requests(
    db: Database, campaign_id: int, guild_id: int = 0
) -> list[dict]:
    if guild_id:
        rows = await db.fetch_all(
            "SELECT br.* FROM backfill_requests br"
            " JOIN campaigns c ON br.campaign_id = c.id"
            " WHERE br.campaign_id = ? AND br.status = 'pending'"
            " AND c.guild_id = ?",
            (campaign_id, guild_id),
        )
    else:
        rows = await db.fetch_all(
            "SELECT * FROM backfill_requests WHERE campaign_id = ? AND status = 'pending'",
            (campaign_id,),
        )
    return [dict(r) for r in rows]


# --- Reschedule polls ---


async def create_reschedule_poll(
    db: Database,
    session_id: int,
    guild_id: int,
    initiated_by: int,
    deadline: str,
    dates: list[dict],
) -> int:
    cursor = await db.execute(
        "INSERT INTO reschedule_polls (session_id, guild_id, initiated_by, deadline)"
        " VALUES (?, ?, ?, ?)",
        (session_id, guild_id, initiated_by, deadline),
    )
    poll_id = cursor.lastrowid
    for d in dates:
        await db.execute(
            "INSERT INTO reschedule_poll_dates (poll_id, date, block) VALUES (?, ?, ?)",
            (poll_id, d["date"], d["block"]),
        )
    return poll_id


async def get_reschedule_poll(db: Database, poll_id: int, guild_id: int) -> dict | None:
    row = await db.fetch_one(
        "SELECT * FROM reschedule_polls WHERE id = ? AND guild_id = ?",
        (poll_id, guild_id),
    )
    return dict(row) if row else None


async def get_active_poll_for_session(
    db: Database, session_id: int, guild_id: int
) -> dict | None:
    row = await db.fetch_one(
        "SELECT * FROM reschedule_polls"
        " WHERE session_id = ? AND guild_id = ? AND status = 'collecting'",
        (session_id, guild_id),
    )
    return dict(row) if row else None


async def record_poll_response(
    db: Database,
    poll_id: int,
    user_id: int,
    date: str,
    available: bool,
    guild_id: int,
) -> bool:
    poll = await get_reschedule_poll(db, poll_id, guild_id)
    if not poll or poll["status"] != "collecting":
        return False
    import datetime as dt

    now = dt.datetime.now(dt.UTC).isoformat()
    await db.execute(
        "INSERT OR REPLACE INTO reschedule_poll_responses"
        " (poll_id, user_id, date, available, responded_at)"
        " VALUES (?, ?, ?, ?, ?)",
        (poll_id, user_id, date, int(available), now),
    )
    return True


async def get_poll_responses(db: Database, poll_id: int, guild_id: int) -> list[dict]:
    rows = await db.fetch_all(
        "SELECT r.* FROM reschedule_poll_responses r"
        " JOIN reschedule_polls p ON r.poll_id = p.id"
        " WHERE r.poll_id = ? AND p.guild_id = ?",
        (poll_id, guild_id),
    )
    return [dict(r) for r in rows]


async def get_poll_summary(
    db: Database, poll_id: int, guild_id: int
) -> dict[str, dict]:
    dates_rows = await db.fetch_all(
        "SELECT d.date FROM reschedule_poll_dates d"
        " JOIN reschedule_polls p ON d.poll_id = p.id"
        " WHERE d.poll_id = ? AND p.guild_id = ?",
        (poll_id, guild_id),
    )
    result: dict[str, dict] = {}
    for dr in dates_rows:
        date_str = dr["date"]
        responses = await db.fetch_all(
            "SELECT r.user_id, r.available FROM reschedule_poll_responses r"
            " JOIN reschedule_polls p ON r.poll_id = p.id"
            " WHERE r.poll_id = ? AND r.date = ? AND p.guild_id = ?",
            (poll_id, date_str, guild_id),
        )
        available_users = [r["user_id"] for r in responses if r["available"]]
        result[date_str] = {
            "available": len(available_users),
            "total": len(responses),
            "users": available_users,
        }
    return result


async def resolve_poll(
    db: Database, poll_id: int, guild_id: int, chosen_date: str
) -> None:
    poll = await get_reschedule_poll(db, poll_id, guild_id)
    if not poll or poll["status"] not in ("collecting", "expired"):
        return
    await db.execute(
        "UPDATE reschedule_polls SET status = 'resolved' WHERE id = ? AND guild_id = ?",
        (poll_id, guild_id),
    )
    await db.execute(
        "UPDATE sessions SET date = ?, status = 'scheduled', evaluated = 0 WHERE id = ?",
        (chosen_date, poll["session_id"]),
    )


async def cancel_poll(db: Database, poll_id: int, guild_id: int) -> None:
    poll = await get_reschedule_poll(db, poll_id, guild_id)
    if not poll:
        return
    await db.execute(
        "UPDATE reschedule_polls SET status = 'cancelled' WHERE id = ? AND guild_id = ?",
        (poll_id, guild_id),
    )
    await db.execute(
        "UPDATE sessions SET status = 'scheduled' WHERE id = ?",
        (poll["session_id"],),
    )


async def extend_poll_deadline(
    db: Database, poll_id: int, guild_id: int, hours: int
) -> str:
    import datetime as dt

    poll = await get_reschedule_poll(db, poll_id, guild_id)
    if not poll:
        return ""
    old_deadline = dt.datetime.fromisoformat(poll["deadline"])
    new_deadline = old_deadline + dt.timedelta(hours=hours)
    new_str = new_deadline.isoformat()
    await db.execute(
        "UPDATE reschedule_polls SET deadline = ?, status = 'collecting'"
        " WHERE id = ? AND guild_id = ?",
        (new_str, poll_id, guild_id),
    )
    return new_str


async def get_expired_polls(db: Database, guild_id: int) -> list[dict]:
    import datetime as dt

    now = dt.datetime.now(dt.UTC).isoformat()
    rows = await db.fetch_all(
        "SELECT rp.*, s.campaign_id, c.creator_id, c.title, s.session_number"
        " FROM reschedule_polls rp"
        " JOIN sessions s ON rp.session_id = s.id"
        " JOIN campaigns c ON s.campaign_id = c.id"
        " WHERE rp.guild_id = ? AND rp.status = 'collecting' AND rp.deadline < ?",
        (guild_id, now),
    )
    return [dict(r) for r in rows]
