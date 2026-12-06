# GameFinder

[![ci](https://github.com/Moon-Knight13/gamefinder/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/Moon-Knight13/gamefinder/actions/workflows/ci.yml)
[![deploy](https://github.com/Moon-Knight13/gamefinder/actions/workflows/deploy.yml/badge.svg)](https://github.com/Moon-Knight13/gamefinder/actions/workflows/deploy.yml)
[![health](https://github.com/Moon-Knight13/gamefinder/actions/workflows/health.yml/badge.svg)](https://github.com/Moon-Knight13/gamefinder/actions/workflows/health.yml)
[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)
[![Python 3.12+](https://img.shields.io/badge/python-3.12+-blue.svg)](https://www.python.org/downloads/)
[![discord.py 2.4+](https://img.shields.io/badge/discord.py-2.4+-5865F2.svg)](https://github.com/Rapptz/discord.py)

**A Discord bot that turns "when is everyone free?" into actual games.**

DMs post games and hope players show up. GameFinder flips this: players mark
broad availability, the bot shows DMs when enough players are free, and games
land in windows that actually work. Availability intelligence, not guesswork.

Built with Discord's Components V2 for a native, interactive calendar
experience — no web links, no external tools, everything inside Discord.

**[See the visual explainer →](https://moon-knight13.github.io/gamefinder/)**

## How It Works

```
1. Players set preferences       /available step 1  (System / Tone / Setting pill toggles)
2. Players mark availability     /available step 2  (interactive calendar grid)
3. Bot aggregates insights       /windows           (ranked windows + preference demand)
4. DMs post games in best slots  Post Game button   (modal — zero friction)
5. Players RSVP                  Going / Maybe / Can't / Spectator / Waitlist
6. Quorum reached                Discord Event created, Going players DM'd
```

### E2E Example

> **9 members** set availability. **7 set preferences** (2 skip = open to anything).
>
> DM runs `/windows` and sees:
> - **Fri 20 Dec, PM — 7 free:** D&D 5e ×5 · Daggerheart ×3 · Heroic ×4 · High Fantasy ×5
> - **Sat 21 Dec, PM — 6 free:** Mothership ×2 · Horror ×3 · Sci-Fi ×3
> - **Campaign: Every Fri, PM — 5 stable:** 4 want D&D · 3 want Heroic · full table possible
>
> DM decides: "Friday PM is a D&D Heroic High Fantasy crowd. I'll run that campaign."
> Posts game tagged `D&D 5e · Heroic · High Fantasy`. Bot pings the 5 matching players first, then 2 others free.
>
> **[See the full interactive walkthrough →](docs/demo/index.html)**

## Features

### Interactive Availability Calendar
- **Components V2 weekly grid** — one-tap AM/MID/PM toggles per day, 7 days visible
- **Localized times** — Discord `<t:>` timestamps so every player sees their own timezone
- **Recurring patterns** — "every Friday evening" fills 6 months in one click
- **Custom hours** — drill into a day to set exact start/end times
- **Calendar import** — attach .ics file, bot maps free periods to blocks
- **Week navigation** — browse up to 26 weeks ahead

### Game Preferences (3 Dimensions)
- **System** — rules you play by (D&D 5e, Pathfinder 2e, Daggerheart, etc.)
- **Tone** — vibe at the table (Heroic, Grimdark, Horror, Comedy, etc.)
- **Setting** — world or genre (High Fantasy, Sci-Fi, LOTR, Star Wars, etc.)
- **Captured during `/available`** — multi-select dropdowns on first visit, skipped on return
- **243-entry curated catalog** — grounded from 8 sources (StartPlaying, Groupfinder, RPGGeek, Wikipedia, RPG Trader)
- **Admin catalog seeding** — `/tags seed` pre-populates server tags from catalog with top-5 defaults per category
- **Input guards** — `rapidfuzz` prevents near-duplicates ("DnD" → "D&D 5e", typo correction, alias resolution)
- **DM planning metric** — DMs see aggregate demand across all three dimensions

### Scheduling Intelligence
- **Oneshot windows** — best single dates ranked by player count, with Post Game buttons
- **Campaign-viable slots** — same players consistently free across 3+ weeks, with preference overlap ("Every Fri PM: 5 stable — 4 want D&D, 3 want Heroic, full table possible")
- **Campaign suggestions** — DMs see which systems/tones/settings their consistent players want, so they can design a campaign the group is asking for
- **Preference demand** — each window shows top system/tone/setting demand ("D&D 5e ×5 · Heroic ×4 · High Fantasy ×5")
- **Combined view** — both in one `/windows` response so DMs see the full landscape
- **Matchmaking language** — "9 players could fill your table" with one-click game posting

### Game Posting & RSVP
- **Five-tier RSVP** — Going, Maybe, Can't Make It, Spectator, Waitlist
- **System/Tone/Setting tags** — games carry up to 3 tags, one per category
- **Targeted notifications** — bot @-mentions matching-preference players first, then others
- **Auto Discord Events** — created when Going reaches player cap
- **Private DMs** — Going players receive the event link to get reminders
- **Full CRUD** — create, edit, cancel, list games (filter by status)

### Campaigns
- **Campaign creation** — recurring games with defined session count (1–52), weekly or biweekly cadence
- **Roster management** — Join, Leave, Spectate buttons (persistent across restarts)
- **Progress tracking** — visual progress bar, next session dates, roster count, `/session-complete` advances it
- **Consistency detection** — identifies players reliably free for the same weekly slot
- **Lifecycle** — active, paused, completed states with auto-complete at session count

### Per-Guild Modularity
- **Feature toggles** — admins enable/disable 8 features per server: availability, games, campaigns, widget, reminders, game_day_pings, auto_events, player_pings
- **`@require_feature` gate** — disabled features return a friendly message pointing to `/gf-config`, not an error
- **DM preferences** — per-server defaults for player cap, session count, min/max players, cadence
- **All features on by default** — zero config needed; servers opt out of what they don't want

### Server Admin
- **One-command setup** — `/setup` configures scheduling channel, timezone, block hours, threshold, forecast window (1–12 weeks)
- **Live dashboard** — `/widget` posts a pinned stats embed that auto-updates hourly (games, campaigns, top windows)
- **Nudge** — prompt members who haven't submitted availability
- **Stats** — response rate, top windows, games posted
- **Data deletion** — `/data-delete` with confirmation for GDPR compliance
- **Dev tools** — `/simulate-rsvp` and `/simulate-roster` for testing (gated behind `DEV_MODE`)

## Commands

### Players
| Command | Description |
|---------|-------------|
| `/available` | Open interactive calendar grid |
| `/available-clear` | Clear all your availability |
| `/available-quick` | Quick-set a recurring day + block |
| `/available-import` | Import from .ics calendar file |
| `/timezone` | Set your timezone (IANA name) |
| `/data-delete` | Delete all your data (with confirmation) |

### Dungeon Masters
| Command | Description |
|---------|-------------|
| `/windows` | See oneshot + campaign windows with Post Game buttons |
| `/whofree` | List who's free for a specific date + block |
| `/game-create` | Post a new game (or use Post Game button from `/windows`) |
| `/game-edit` | Edit a game you created |
| `/game-cancel` | Cancel a game and notify RSVP'd players |
| `/games` | List games (filter: open, full, cancelled, all) |
| `/campaign-create` | Start a recurring campaign (weekly/biweekly, 1–52 sessions) |
| `/campaigns` | List active campaigns |
| `/campaign-status` | View campaign details and roster |
| `/campaign-pause` | Pause or resume a campaign |
| `/campaign-end` | End a campaign with final stats |
| `/session-complete` | Mark a campaign session done (auto-completes at count) |

### Admin
| Command | Description |
|---------|-------------|
| `/setup` | Configure server settings |
| `/tags seed` | Pre-populate game tags from curated TTRPG catalog (243 entries) |
| `/tags list` | View all tags on this server with player counts |
| `/tags add` | Add a tag (from catalog or custom, with fuzzy input guard) |
| `/tags remove` | Remove a tag (cascades through player/game links) |
| `/tags rename` | Rename a tag (with duplicate guard) |
| `/widget` | Post a live stats dashboard that auto-updates hourly |
| `/nudge` | Prompt members to submit availability |
| `/stats` | View server scheduling stats |
| `/gf-config show` | View all feature toggles and server settings |
| `/gf-config feature` | Enable or disable a feature for this server |
| `/gf-prefs show` | View your DM preferences for this server |
| `/gf-prefs set` | Set a DM preference (player cap, session count, cadence, etc.) |

## Quick Start

1. **Invite the bot** to your Discord server (invite link TBD)
2. Run `/setup` to configure timezone and scheduling channel
3. Run `/tags seed` to pre-populate game system/tone/setting tags
4. Members run `/available` to mark when they're free
5. DMs check `/windows` — post games directly from the best windows

## Self-Hosting

### Prerequisites
- Python 3.12+
- A Discord bot token ([create one here](https://discord.com/developers/applications))

### Docker (recommended)

```bash
git clone https://github.com/Moon-Knight13/gamefinder.git
cd gamefinder
cp .env.example .env
# Edit .env — add your DISCORD_TOKEN
docker compose up -d
```

The image is also available on GHCR:

```bash
docker pull ghcr.io/moon-knight13/gamefinder:latest
```

### Local

```bash
git clone https://github.com/Moon-Knight13/gamefinder.git
cd gamefinder
pip install -e ".[dev]"
cp .env.example .env
# Edit .env — add your DISCORD_TOKEN
python -m bot
```

### Discord Bot Setup

1. Create app at https://discord.com/developers/applications
2. Bot page: Reset Token, save to `.env` as `DISCORD_TOKEN`
3. OAuth2 scopes: `applications.commands` + `bot`
4. Bot permissions: Send Messages, Embed Links, Create Events, Manage Threads
5. Use Install Link to invite to your server

### Environment Variables

| Variable | Required | Default | Description |
|----------|----------|---------|-------------|
| `DISCORD_TOKEN` | Yes | — | Bot token from Discord Developer Portal |
| `DISCORD_MCP_TOKEN` | No | — | Token for MCP Discord integration (dev only) |
| `DB_PATH` | No | `data/gamefinder.db` | SQLite database path |
| `LOG_LEVEL` | No | `INFO` | Logging level |
| `DEV_MODE` | No | `false` | Enable dev commands (`/simulate-*`) |

## Development

```bash
pip install -e ".[dev]"
pytest -v          # 386 tests
ruff check .       # lint
```

### Testing

386 tests covering:
- **Unit tests** — database queries, RSVP logic, availability CRUD, feature gates, settings
- **E2E tests** — 76 end-to-end tests covering all cog handlers, cross-cutting concerns, calendar sync
- **BDD scenarios** — full user story flows (player, DM, game, quorum)
- **Stress tests** — 50 players, 20 concurrent games, 30 simultaneous updates
- **Test factory** — `tests/factory.py` generates realistic TTRPG scenarios with configurable party archetypes

## Architecture

Single-process Python bot. No external services.

- **discord.py 2.4+** — Components V2 (LayoutView, Container, Section), slash commands, persistent views, scheduled events
- **SQLite (aiosqlite)** — WAL mode, guild-scoped queries, auto-migration
- **APScheduler** — auto-purge stale availability, 24h game reminders, session-day pings, hourly widget updates
- **icalendar** — .ics calendar import
- **rapidfuzz** — fuzzy string matching for tag deduplication and alias resolution

All times stored UTC. Displayed via Discord `<t:>` timestamps — each viewer
sees their own timezone automatically.

### Database Schema

13 tables: `guilds`, `users`, `availability`, `recurring_availability`, `games`,
`rsvps`, `campaigns`, `campaign_roster`, `sessions`, `guild_features`,
`dm_preferences`, `game_tags`, `player_tags`, `game_tag_links`, `campaign_tag_links`.
Every query scopes by `guild_id` — no cross-server data leakage.

### Deployment

Target: Oracle Cloud Always Free (VM.Standard.E2.1.Micro, amd64). Docker
Compose with volume-mounted SQLite. Bot connects outbound to Discord
gateway — no exposed ports, no web server, no domain needed.

**CI/CD pipeline:**
1. **CI** (every push/PR) — ruff lint + 386 pytest tests
2. **CD** (on GitHub release) — build Docker image, push to GHCR, SSH deploy to OCI
3. **Health** (every 30 min) — SSH health check with GitHub Actions badge
4. **Verify** — successful deploy appends timestamp to release notes

**One-command provisioning:** `bash deploy/provision-oci.sh` from OCI Cloud
Shell creates all infrastructure idempotently. See `deploy/DEPLOYMENT.md`.

## Privacy

See [docs/PRIVACY_POLICY.md](docs/PRIVACY_POLICY.md). In short: we store
Discord user IDs, timezone preferences, and availability blocks. No message
content, no emails, no tracking. Data is auto-purged and deletable on request.

## Security

See [SECURITY.md](SECURITY.md). Guild isolation is enforced at the query
layer — every database query scopes by `guild_id`.

## License

MIT — see [LICENSE](LICENSE).
