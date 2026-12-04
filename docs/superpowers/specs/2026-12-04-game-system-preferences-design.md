# Game Preferences — Design Spec

**Date:** 2026-12-04
**Status:** Approved (2026-12-04), revised for 3-dimension model
**Mockup:** [GameFinder Preferences](https://claude.ai/artifact/CHRqx3Bj1zoS15ew8JhDtk)

## Problem Statement

DMs know *when* players are free but not *what* they want to play. A DM can't
tell whether the 9 people free Friday PM want D&D or Daggerheart, prefer heroic
or grimdark tone, or crave high fantasy or sci-fi. Players have no way to signal
demand across any of these dimensions.

## Intent

Add three-dimension game preferences to GameFinder — **System** (rules),
**Tone** (vibe), and **Setting** (world/genre) — so DMs see demand alongside
availability. This is a **DM planning metric**: bot shows aggregate data, DM
makes their own decisions about what to prep.

Captured during the existing `/available` flow — no new command for players to
discover, no extra friction on return visits.

### Who benefits

- **DMs:** See what players want across three dimensions before committing to a
  game. "Friday PM: 5 want D&D, 4 want Heroic tone, 4 want High Fantasy."
  Informed session design.
- **Players:** Signal what they enjoy. More likely to see games they want posted.
- **Server admins:** See community preferences. Curate catalogs per category.

## Goals

1. Capture preferences with minimal player effort — three rows of pill toggles
   during first `/available` run, skipped on subsequent visits
2. Surface demand across all three dimensions in `/windows` and `/whofree`
3. Games and campaigns carry optional tags (one per category), notifications
   prioritize matching players
4. Guild-scoped catalogs grow organically from player input, admin can curate
5. No new slash commands for players — integrated into existing flow

## Non-goals

- Weighted preferences (want vs willing tiers) — single toggle, can layer later
- Experience level tracking
- Cross-guild preference sharing
- Recommendation engine / matchmaking — this is a planning metric, not a filter

## Anti-goals

- Requiring players to run a separate command
- Making the availability flow slower for returning players
- Forcing DMs to tag games (all three dimensions are optional on game posting)
- Filtering or gating notifications based on preferences (everyone free gets
  pinged, priority order changes)

## Three Dimensions

### System (rules you play by)
Examples: D&D 5e, Pathfinder 2e, Daggerheart, Mothership, Blades in the Dark,
LANCER, Fate Core, Shadowdark, Dungeon World, Mork Borg

### Tone (vibe at the table)
Examples: Grimdark, Heroic, Horror, Comedy, Mystery/Intrigue, RP-Heavy,
Combat-Heavy, Rules-Light, Sandbox, Political

### Setting (world or genre)
Examples: High Fantasy, Sci-Fi, LOTR, Star Wars, Witcher, Warhammer,
Post-Apocalyptic, Urban Fantasy, Steampunk, Western

Pop culture worlds and genres mix naturally in the same list. Players pick what
resonates without worrying about taxonomy.

## Approach

### Considered alternatives

1. **Separate `/preferences` command.** Player-initiated. Discovery problem —
   players won't find it. Lower adoption rate. Rejected.

2. **Admin-pushed poll.** Admin posts a poll, players react. Good for initial
   capture but doesn't persist or integrate with availability data. Rejected as
   primary mechanism, but admin catalog management kept.

3. **Integrated into `/available` flow (chosen).** First-time `/available` shows
   three labeled pill rows before calendar grid. Return visits skip straight to
   calendar with "Edit preferences" button. Zero discovery friction. Piggybacks
   on existing habit.

4. **Single-dimension (systems only).** Original v1 design. Operator feedback:
   tone and setting are equally important for DM planning. Expanded to three
   dimensions.

Chosen approach: **#3 + #4 expansion**. Three color-coded pill rows in one
screen, captured where the player already is.

## Design

### Player flow

**First `/available` run (preferences not yet set):**
1. Bot shows step indicator: (1) Prefs → (2) Calendar
2. Three labeled pill rows, color-coded:
   - **System** (blue) — rules you play by
   - **Tone** (pink) — vibe at the table
   - **Setting** (gold) — world or genre
3. Each row shows guild's catalog for that category, sorted by adoption.
4. Player taps pills on/off across any combination. Can add new entries via
   "+ Add" button (opens Modal with category dropdown + name field).
5. "Skip" goes straight to calendar (player treated as "open to anything").
6. "Next" saves preferences and transitions to calendar grid.

**Subsequent `/available` runs:**
1. Skip straight to calendar grid (identical to current behavior).
2. Footer shows color-coded tags as confirmation.
3. Small "Edit preferences" button available, right-aligned, low emphasis.
4. Tapping "Edit preferences" shows pill view inline.

**Preference semantics:**
- Toggled on = "I want this"
- No preferences set = "happy to play anything" — shown as separate "no pref"
  count in DM views, never inflates specific tag counts. DMs use tag counts as a
  planning metric: what to prep based on actual player demand.
- Preferences are guild-scoped — same player can have different picks per server

### DM flow

**`/windows` gains preference breakdown per window:**
Shows top 2 tags per category as color-coded tags under each window:
```
Fri 20 Dec, PM    7 free
  D&D 5e ×5  Daggerheart ×3  Heroic ×4  Grimdark ×2  High Fantasy ×5  LOTR ×2
```

**"Filter by preference" button** on `/windows`:
- Opens select menu with all tags across categories
- Re-renders showing only players who want that tag + no-pref players
- Adjusted counts

**`/whofree` shows per-player tags and demand bars:**
- Each player's preferred tags as inline color-coded tags
- Three demand bar charts (one per category), color-coded
- "Post Game" button

**Game/campaign posting:**
- `game_create` and `campaign_create` gain three optional autocomplete parameters:
  `system`, `tone`, `setting` (each autocompletes from guild catalog for that
  category)
- "Post Game" from `/windows` or `/whofree` can pre-fill tags
- Game embed shows up to 3 color-coded tags prominently
- Notification footer: "Notified 5 matching players + 2 others free"

**Notification priority:**
1. Players who match ANY of the game's tags AND are available
2. Players with no preferences AND are available
3. Remaining available players

### Admin flow

**`/setup` gains Game Preferences section:**
- Three sub-sections (System, Tone, Setting) each showing catalog entries +
  member counts
- Select menu to pick a tag within a category
- Rename, Remove, Merge Duplicates actions (per category)
- Remove requires confirmation (clears from all player preferences)
- Merge detects near-matches via normalization within same category

### Feature gate

Controlled by existing `guild_features` system. Feature key: `game_preferences`.
Default: enabled. Admin can disable via `/setup` if server doesn't need it.
When disabled, `/available` skips step 1 entirely, no preference tags shown.

## Database Changes

### New tables

```sql
CREATE TABLE IF NOT EXISTS game_tags (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    guild_id INTEGER NOT NULL,
    category TEXT NOT NULL CHECK (category IN ('system', 'tone', 'setting')),
    name TEXT NOT NULL COLLATE NOCASE,
    created_by INTEGER NOT NULL,
    created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ', 'now')),
    UNIQUE (guild_id, category, name),
    FOREIGN KEY (guild_id) REFERENCES guilds(guild_id),
    FOREIGN KEY (created_by) REFERENCES users(user_id)
);

CREATE TABLE IF NOT EXISTS player_tags (
    guild_id INTEGER NOT NULL,
    user_id INTEGER NOT NULL,
    tag_id INTEGER NOT NULL,
    created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ', 'now')),
    PRIMARY KEY (guild_id, user_id, tag_id),
    FOREIGN KEY (guild_id) REFERENCES guilds(guild_id),
    FOREIGN KEY (user_id) REFERENCES users(user_id),
    FOREIGN KEY (tag_id) REFERENCES game_tags(id)
);

CREATE TABLE IF NOT EXISTS game_tag_links (
    game_id INTEGER NOT NULL,
    tag_id INTEGER NOT NULL,
    PRIMARY KEY (game_id, tag_id),
    FOREIGN KEY (game_id) REFERENCES games(id),
    FOREIGN KEY (tag_id) REFERENCES game_tags(id)
);

CREATE TABLE IF NOT EXISTS campaign_tag_links (
    campaign_id INTEGER NOT NULL,
    tag_id INTEGER NOT NULL,
    PRIMARY KEY (campaign_id, tag_id),
    FOREIGN KEY (campaign_id) REFERENCES campaigns(id),
    FOREIGN KEY (tag_id) REFERENCES game_tags(id)
);
```

### No ALTER TABLEs needed

Games and campaigns link to tags via junction tables. No columns added to
existing tables.

### Key queries

**Get guild's tag catalog for a category (sorted by popularity):**
```sql
SELECT gt.id, gt.name, gt.category, COUNT(pt.user_id) AS member_count
FROM game_tags gt
LEFT JOIN player_tags pt ON gt.id = pt.tag_id
WHERE gt.guild_id = ? AND gt.category = ?
GROUP BY gt.id
ORDER BY member_count DESC, gt.name
```

**Get player's preferred tags for a guild:**
```sql
SELECT gt.id, gt.name, gt.category
FROM player_tags pt
JOIN game_tags gt ON pt.tag_id = gt.id
WHERE pt.guild_id = ? AND pt.user_id = ?
ORDER BY gt.category, gt.name
```

**Window query with tag breakdown** (extends existing aggregation):
```sql
SELECT a.date, a.block, a.user_id, gt.name AS tag_name, gt.category
FROM availability a
LEFT JOIN player_tags pt ON a.guild_id = pt.guild_id AND a.user_id = pt.user_id
LEFT JOIN game_tags gt ON pt.tag_id = gt.id
WHERE a.guild_id = ? AND a.date BETWEEN ? AND ?
```
Aggregation in Python — group by (date, block), count tags per category per
window, rank by popularity within each category.

**Get tags for a game:**
```sql
SELECT gt.id, gt.name, gt.category
FROM game_tag_links gtl
JOIN game_tags gt ON gtl.tag_id = gt.id
WHERE gtl.game_id = ?
```

**Check if player has set any preferences (first-visit detection):**
```sql
SELECT COUNT(*) FROM player_tags WHERE guild_id = ? AND user_id = ?
```
To distinguish "never prompted" from "skipped", use existing `dm_preferences`
table: key `prefs_prompted`, value `1`.

### Migration (v6)

Added via `_run_migrations()` pattern. Check for `game_tags` table existence,
create all four new tables if missing.

## Security

- All queries scope by `guild_id` — existing pattern, no cross-guild leakage
- Tag names are user input — sanitize for embed display (discord.py handles
  markdown escaping)
- Catalog max: 50 tags per category per guild (prevent spam)
- Player max: 25 picks per category per guild (sanity limit)
- Admin-only: rename, remove, merge require `manage_guild` permission
- `/data-delete` must clear `player_tags` rows for that user
- `delete_guild_data` must clear `game_tags`, `player_tags`, `game_tag_links`,
  `campaign_tag_links`

## What's Left to the Builder

- Exact discord.py Components V2 implementation for three-row pill toggle grid
  (Button components in ActionRows, color-styled per category)
- Near-match algorithm for "Merge duplicates" (normalization within category)
- Whether to show preference breakdown in widget auto-update embed
- Pagination if a category has >25 tags (two pages or select menu fallback)
- "+ Add" modal: category dropdown + name TextInput (max 50 chars)
- Test factory updates — `factory.py` gains tag preference generation
- Color mapping: ButtonStyle choices for three categories (blue = blurple
  primary, pink and gold may need emoji prefixes since discord.py has limited
  button colors)
