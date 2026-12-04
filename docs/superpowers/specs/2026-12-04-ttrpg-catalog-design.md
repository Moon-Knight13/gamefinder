# TTRPG Catalog + Admin Tag Management — Design

## Intent

Discord admins need to pre-seed game system/tone/setting tags during server setup so players see populated preference pills on first `/available`. Players can still add custom tags, but input guards prevent near-duplicate creation ("DnD" vs "D&D 5e", "witcher" vs "Witcher").

## Why

Current state: tags only created via player freetext (`AddTagModal`) or `/game-create` auto-creation. No admin setup path. Freetext produces duplicates from abbreviations, typos, and case variants. DB `COLLATE NOCASE` catches exact case dupes but not "DnD" vs "D&D 5e".

## Goals

- Admin pre-seeds guild tags from a curated TTRPG catalog during setup
- Input guards prevent near-duplicate tag creation across all entry points
- Catalog is static, shipped with bot, community-extensible
- Minimal dependencies (one library: `rapidfuzz`)

## Non-Goals

- Runtime API to external TTRPG database
- Cross-guild shared tag catalog
- Auto-merge existing duplicate tags (admin can rename/delete manually)

## Anti-Goals

- Over-engineered alias list for every entry (only abbreviation gaps need aliases)
- Replacing player `+ Add` flow — players can still create custom tags
- Changing existing DB schema (game_tags table stays as-is)

## Constraints

- All DB queries must include `guild_id` in WHERE clause
- `game_tags` table: `UNIQUE (guild_id, category, name)` with `COLLATE NOCASE`
- Discord Components V2: max 5 buttons per ActionRow, 25 select options
- Modal TextInput cannot do autocomplete (Discord limitation)

## Approaches Considered

### A: Pure rapidfuzz (no catalog)
Fuzzy match player input against existing guild tags only. No alias map.
- **Tradeoff:** 77% accuracy on chaos test. Fails all abbreviation cases ("DnD", "PF2e", "CoC"). No admin pre-seed path.
- **Rejected:** Abbreviation gap too large for TTRPG names.

### B: Large alias catalog (no fuzzy library)
Every catalog entry has exhaustive alias list. Pure normalized-key matching.
- **Tradeoff:** High maintenance. Must anticipate every variant. Misses typos.
- **Rejected:** Over-engineered. User explicitly said "don't over-engineer a huge name list."

### C: Hybrid — selective aliases + rapidfuzz ← CHOSEN
Small catalog with aliases only for entries where community abbreviation differs from canonical name (~15-20 entries). `rapidfuzz` handles typos, case, punctuation, unicode for all entries.
- **Tradeoff:** One dependency (`rapidfuzz`). Small alias maintenance.
- **Why chosen:** Chaos test proves both pieces needed. Minimal alias list. Best accuracy with least code.

## Design

### 1. Catalog File: `data/ttrpg_catalog.json`

Static JSON shipped with bot. ~80 systems, ~20 tones, ~25 settings. Sources credited: Wikipedia "List of tabletop role-playing games", RPGGeek, community knowledge.

```json
{
  "_meta": {
    "version": "1.0.0",
    "sources": [
      "Wikipedia: List of tabletop role-playing games",
      "RPGGeek system/setting catalogs",
      "Community curation"
    ]
  },
  "system": [
    {"name": "D&D 5e", "aliases": ["dnd", "dnd5e", "dungeons and dragons", "5e", "fifth edition", "dnd 5e"]},
    {"name": "Pathfinder 2e", "aliases": ["pf2e", "pf2", "pathfinder"]},
    {"name": "Call of Cthulhu", "aliases": ["coc"]},
    {"name": "Blades in the Dark", "aliases": ["bitd"]},
    {"name": "Vampire: The Masquerade", "aliases": ["vtm", "vampire"]},
    {"name": "Stars Without Number", "aliases": ["swn"]},
    {"name": "Dungeon Crawl Classics", "aliases": ["dcc"]},
    {"name": "Monster of the Week", "aliases": ["motw"]},
    {"name": "Apocalypse World", "aliases": ["aw", "pbta"]},
    {"name": "FATE Core", "aliases": ["fate"]},
    {"name": "Mothership"},
    {"name": "Savage Worlds", "aliases": ["sw"]},
    {"name": "Shadowrun", "aliases": ["sr"]},
    {"name": "Cyberpunk RED", "aliases": ["cpred", "cyberpunk"]},
    {"name": "Mork Borg", "aliases": ["mörk borg"]},
    "..."
  ],
  "tone": [
    {"name": "Heroic"},
    {"name": "Grimdark"},
    {"name": "Horror"},
    {"name": "Comedy"},
    {"name": "Mystery"},
    "..."
  ],
  "setting": [
    {"name": "High Fantasy"},
    {"name": "Sci-Fi", "aliases": ["science fiction"]},
    {"name": "Cyberpunk"},
    {"name": "Post-Apocalyptic", "aliases": ["post apocalyptic", "postapoc"]},
    "..."
  ]
}
```

Entries without `aliases` key rely on rapidfuzz for typo/case matching. Only entries with community abbreviations that differ significantly from canonical name get aliases.

### 2. Tag Matching Module: `bot/utils/tag_matching.py`

Central matching logic used by all tag entry points. **Catalog protects all guilds** — alias resolution and fuzzy matching run against catalog entries even in guilds that haven't run `/tags seed`. When input matches a catalog alias but the canonical tag doesn't exist in the guild, the guard auto-creates the tag under its canonical name.

```python
from rapidfuzz import process, fuzz, utils

MATCH_THRESHOLD = 80       # auto-use existing tag
SUGGEST_THRESHOLD = 65     # "Did you mean X?" prompt

def find_tag_match(input_name, existing_tags, catalog_entries, catalog_aliases):
    """Returns (canonical_name, confidence) or (None, 0).
    
    Checks in order:
    1. Catalog alias index (exact normalized match)
    2. Fuzzy match against existing guild tags + catalog canonical names
    """
    normalized = input_name.strip().lower()
    
    # 1. Check catalog alias index (exact match on normalized)
    if normalized in catalog_aliases:
        return catalog_aliases[normalized], 100
    
    # 2. Fuzzy match against existing guild tags + catalog entries
    all_candidates = list(set(existing_tags + catalog_entries))
    if all_candidates:
        result = process.extractOne(
            input_name, all_candidates,
            scorer=fuzz.WRatio,
            score_cutoff=SUGGEST_THRESHOLD,
            processor=utils.default_process,
        )
        if result:
            return result[0], result[1]
    
    return None, 0
```

When guard returns a canonical name that doesn't exist as a guild tag, the caller auto-creates it via `create_tag` before selecting/linking it.

### 3. Guard Integration Points

**`AddTagModal.on_submit`** (availability.py):
- Before creating tag, call `find_tag_match(input, existing_guild_tags, catalog_aliases)`
- Score ≥ 80: silently use existing tag (select it in picker)
- Score 65-79: ephemeral "Did you mean **X**?" with confirm/cancel buttons
- Score < 65: allow creation

**`game_create` command** (games.py):
- Autocomplete already searches existing guild tags — add catalog names to autocomplete choices
- On submit with freetext: same guard as AddTagModal

**`/tags add` admin command**:
- Same guard. Admins also protected from creating dupes.

### 4. Admin Commands: `/tags` group

New command group in settings cog. All require `manage_guild`.

**`/tags seed`** — Opens `CatalogPickerView`:
- Same pill-toggle UI as `PreferencePickerView` but sourced from catalog JSON
- Three category sections (system/tone/setting)
- Pre-checked pills for tags already in guild
- "Save" creates `game_tags` rows for selected entries
- Can run again to add more

**`/tags list`** — Shows all guild tags with member counts:
- Grouped by category
- Shows who created each tag
- Includes "X members" count

**`/tags add category:<cat> name:<name>`** — Manually add a tag:
- Runs through input guard before creating
- Useful for tags not in catalog

**`/tags remove id:<id>`** — Remove a tag:
- Cascades through player_tags, game_tag_links, campaign_tag_links
- Uses existing `delete_tag` query

**`/tags rename id:<id> name:<new_name>`** — Rename a tag:
- Runs through input guard on new name
- Uses existing `rename_tag` query

### 5. CatalogPickerView

Admin-only LayoutView, similar structure to PreferencePickerView:

```
🎲 Seed Game Tags from Catalog
Pick tags for your server. Players will see these as options.

**🎲 System**
[✓ D&D 5e] [✓ Pathfinder 2e] [Call of Cthulhu] [FATE Core] [Mothership]
[Blades in the Dark] [Savage Worlds] [Shadowrun] ...

**🎭 Tone**  
[✓ Heroic] [Grimdark] [Horror] [Comedy] ...

**🌍 Setting**
[✓ High Fantasy] [Sci-Fi] [Cyberpunk] ...

[Save (8 selected)] [Cancel]
```

Discord limit: 5 buttons per ActionRow, so categories with >5 entries span multiple rows. Max 25 items visible per category (paginate if needed, but catalog should stay under this for each category's most popular entries). Full catalog accessible via `/tags add` for less common entries.

### 6. Files Changed

| File | Change |
|------|--------|
| `data/ttrpg_catalog.json` | **NEW** — curated catalog |
| `bot/utils/tag_matching.py` | **NEW** — matching logic |
| `bot/cogs/settings.py` | Add `/tags` command group |
| `bot/cogs/availability.py` | Guard in `AddTagModal`, catalog in autocomplete |
| `bot/cogs/games.py` | Guard in `game_create`, catalog in autocomplete |
| `pyproject.toml` | Add `rapidfuzz` dependency |
| `tests/test_tag_matching.py` | **NEW** — chaos test as proper test suite |
| `tests/test_tags_admin.py` | **NEW** — admin command tests |

### 7. Defaults in Admin Picker

When admin runs `/tags seed` and guild has zero `game_tags` rows, the `CatalogPickerView` pre-checks top 10 defaults per category. Admin adjusts (add/remove from full 243 + custom add) then saves.

- 10 systems: D&D 5e, Pathfinder 2e, Daggerheart, VtM, CoC, Cyberpunk RED, BitD, Savage Worlds, Mothership, FATE Core
- 10 tones: Heroic, Grimdark, Horror, Comedy, Gritty, Mystery, Epic, Cozy, Cinematic, Atmospheric
- 10 settings: High Fantasy, Sci-Fi, Dark Fantasy, Cyberpunk, Post-Apocalyptic, Urban Fantasy, Space Opera, Steampunk, Modern, Homebrew

If guild already has tags, picker shows those as checked instead of defaults. No auto-population on player actions — admin controls what players see.

### 8. Builder's Calls

- **Command naming**: `/tags` (no prefix — matches existing `setup`, `available`, `windows` pattern)
- **MAX_TAGS_PER_CATEGORY**: stays at 50. Builder adds ephemeral warning when guild nears limit during seed/add.
- **Catalog scope**: protects ALL guilds, not just seeded ones. Alias resolution and fuzzy matching run against catalog even without `/tags seed`.
- **Auto-create on alias match**: when input matches catalog alias but canonical tag doesn't exist in guild, auto-create the canonical tag.

### 8. What's Left to the Builder

- Exact list of catalog entries (curate from Wikipedia + community sources)
- Pagination UX if any category exceeds 25 entries in picker
- Whether `/tags seed` should show ALL catalog entries or a "popular" subset with search
- Error messages and ephemeral feedback copy
