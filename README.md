<p align="center">
  <img src="docs/assets/icon.jpeg" alt="GameFinder" width="120" height="120" style="border-radius: 16px;">
</p>

<h1 align="center">GameFinder</h1>

<p align="center">
  <strong>TTRPG scheduling intelligence for Discord</strong><br>
  Players mark availability, DMs see when enough are free, games land in windows that work.
</p>

<p align="center">
  <a href="https://discord.com/oauth2/authorize?client_id=1575837688362434724&permissions=17600776072192&integration_type=0&scope=bot+applications.commands"><img src="https://img.shields.io/badge/Add_to_Discord-5865F2?style=for-the-badge&logo=discord&logoColor=white" alt="Add to Discord"></a>
  <a href="https://moon-knight13.github.io/gamefinder/"><img src="https://img.shields.io/badge/Visual_Explainer-4285F4?style=for-the-badge&logo=googlechrome&logoColor=white" alt="Explainer"></a>
</p>

<p align="center">
  <a href="https://github.com/Moon-Knight13/gamefinder/actions/workflows/ci.yml"><img src="https://github.com/Moon-Knight13/gamefinder/actions/workflows/ci.yml/badge.svg?branch=main" alt="ci"></a>
  <a href="https://github.com/Moon-Knight13/gamefinder/actions/workflows/deploy.yml"><img src="https://github.com/Moon-Knight13/gamefinder/actions/workflows/deploy.yml/badge.svg" alt="deploy"></a>
  <a href="https://github.com/Moon-Knight13/gamefinder/actions/workflows/health.yml"><img src="https://github.com/Moon-Knight13/gamefinder/actions/workflows/health.yml/badge.svg" alt="health"></a>
  <a href="LICENSE"><img src="https://img.shields.io/badge/License-MIT-blue.svg" alt="License: MIT"></a>
  <a href="https://www.python.org/downloads/"><img src="https://img.shields.io/badge/python-3.12+-blue.svg" alt="Python 3.12+"></a>
  <a href="https://github.com/Rapptz/discord.py"><img src="https://img.shields.io/badge/discord.py-2.4+-5865F2.svg" alt="discord.py 2.4+"></a>
</p>

---

## How It Works

```
1. Players set preferences       /available step 1  (System / Tone / Setting pill toggles)
2. Players mark availability     /available step 2  (interactive calendar grid)
3. Bot aggregates insights       /windows           (ranked windows + preference demand)
4. DMs post games in best slots  Post Game button   (modal — zero friction)
5. Players RSVP                  Going / Maybe / Can't / Spectator / Waitlist
6. Quorum reached                Discord Event created, Going players DM'd
```

> **Example:** 9 players mark availability, 7 set preferences. DM runs `/windows` →
> **Fri PM, 7 free** (D&D 5e ×5 · Heroic ×4). DM posts game, bot pings the 5 matching
> players first. Quorum reached → Discord Event created automatically.

---

## Features

<details>
<summary><strong>Interactive Availability Calendar</strong></summary>

- **Components V2 weekly grid** — one-tap AM/MID/PM toggles per day, 7 days visible
- **Localized times** — Discord `<t:>` timestamps so every player sees their own timezone
- **Recurring patterns** — "every Friday evening" fills 6 months in one click
- **Custom hours** — drill into a day to set exact start/end times
- **Calendar import** — attach .ics file, bot maps free periods to blocks
- **Week navigation** — browse up to 26 weeks ahead
</details>

<details>
<summary><strong>Game Preferences (3 Dimensions)</strong></summary>

- **System** — rules you play by (D&D 5e, Pathfinder 2e, Daggerheart, etc.)
- **Tone** — vibe at the table (Heroic, Grimdark, Horror, Comedy, etc.)
- **Setting** — world or genre (High Fantasy, Sci-Fi, LOTR, Star Wars, etc.)
- **243-entry curated catalog** — grounded from 8 sources (StartPlaying, Groupfinder, RPGGeek, Wikipedia, RPG Trader)
- **Input guards** — `rapidfuzz` prevents near-duplicates ("DnD" → "D&D 5e", typo correction, alias resolution)
</details>

<details>
<summary><strong>Scheduling Intelligence</strong></summary>

- **Oneshot windows** — best single dates ranked by player count, with Post Game buttons
- **Campaign-viable slots** — same players consistently free across 3+ weeks, with preference overlap
- **Preference demand** — each window shows top system/tone/setting demand ("D&D 5e ×5 · Heroic ×4")
- **Campaign suggestions** — DMs see which systems/tones/settings their consistent players want
- **Combined view** — both in one `/windows` response so DMs see the full landscape
</details>

<details>
<summary><strong>Session Autopilot</strong></summary>

- **Automated confirmation** — bot DMs roster members before each session, tracks confirm/decline
- **Quorum check** — Discord Event created only when enough players confirm (no event spam)
- **Reschedule suggestions** — if quorum not met, DM sees alternate dates from roster availability
- **Backfill advertising** — when a player leaves, bot posts filtered vacancy to matching players
- **DM approval gate** — backfill applicants need DM approval before joining the roster
- **Configurable** — `/campaign-settings` sets lead time and RSVP cutoff per campaign
</details>

<details>
<summary><strong>Game Posting & RSVP</strong></summary>

- **Five-tier RSVP** — Going, Maybe, Can't Make It, Spectator, Waitlist
- **System/Tone/Setting tags** — games carry up to 3 tags, one per category
- **Targeted notifications** — bot @-mentions matching-preference players first, then others
- **Auto Discord Events** — created when Going reaches player cap
- **Private DMs** — Going players receive the event link to get reminders
- **Full CRUD** — create, edit, cancel, list games (filter by status)
</details>

<details>
<summary><strong>Campaigns</strong></summary>

- **Campaign creation** — recurring games with defined session count (1–52), weekly or biweekly cadence
- **Roster management** — Join, Leave, Spectate buttons (persistent across restarts)
- **Progress tracking** — visual progress bar, next session dates, roster count
- **Consistency detection** — identifies players reliably free for the same weekly slot
- **Lifecycle** — active, paused, completed states with auto-complete at session count
</details>

<details>
<summary><strong>Server Admin & Modularity</strong></summary>

- **Feature toggles** — admins enable/disable 8 features per server
- **One-command setup** — `/setup` configures scheduling channel, timezone, block hours, threshold
- **Live dashboard** — `/widget` posts a pinned stats embed that auto-updates hourly
- **DM preferences** — per-server defaults for player cap, session count, cadence
- **Data deletion** — `/data-delete` with confirmation for GDPR compliance
- **All features on by default** — zero config needed; servers opt out of what they don't want
</details>

---

## Commands

| Role | Command | What it does |
|------|---------|-------------|
| Player | `/available` | Open interactive calendar grid |
| Player | `/available-quick` | Quick-set a recurring day + block |
| Player | `/available-import` | Import from .ics calendar file |
| Player | `/timezone` | Set your timezone |
| DM | `/windows` | Ranked windows with Post Game buttons |
| DM | `/whofree` | Who's free for a specific date + block |
| DM | `/game-create` | Post a new game |
| DM | `/campaign-create` | Start a recurring campaign |
| DM | `/session-complete` | Advance a campaign session |
| DM | `/campaign-settings` | Configure autopilot (lead time, cutoff) |
| Admin | `/setup` | Configure server settings |
| Admin | `/tags seed` | Pre-populate from 243-entry TTRPG catalog |
| Admin | `/widget` | Post live stats dashboard |
| Admin | `/gf-config feature` | Toggle features on/off per server |

<details>
<summary>All commands</summary>

| Command | Description |
|---------|-------------|
| `/available` | Open interactive calendar grid |
| `/available-clear` | Clear all your availability |
| `/available-quick` | Quick-set a recurring day + block |
| `/available-import` | Import from .ics calendar file |
| `/timezone` | Set your timezone (IANA name) |
| `/data-delete` | Delete all your data (with confirmation) |
| `/windows` | See oneshot + campaign windows with Post Game buttons; campaign creation includes autopilot setup |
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
</details>

---

## Getting Started

1. **[Add GameFinder to your server](https://discord.com/oauth2/authorize?client_id=1575837688362434724&permissions=17600776072192&integration_type=0&scope=bot+applications.commands)**
2. Run `/setup` to configure timezone and scheduling channel
3. Run `/tags seed` to pre-populate game tags
4. Members run `/available` to mark when they're free
5. DMs check `/windows` — post games directly from the best slots

---

## Architecture

Single-process Python bot. No external services.

| Component | Role |
|-----------|------|
| **discord.py 2.4+** | Components V2, slash commands, persistent views, scheduled events |
| **SQLite (aiosqlite)** | WAL mode, guild-scoped queries, auto-migration |
| **APScheduler** | Stale availability purge, reminders, widget updates |
| **icalendar** | .ics calendar import |
| **rapidfuzz** | Fuzzy tag matching and alias resolution |

All times stored UTC. Displayed via Discord `<t:>` timestamps — each viewer sees their own timezone.

**Database:** 15 tables, every query scoped by `guild_id` — no cross-server data leakage.

## Deployment

Deployed on Oracle Cloud Always Free (VM.Standard.E2.1.Micro). Automated CI/CD:

| Pipeline | Trigger | What it does |
|----------|---------|-------------|
| **CI** | Every push/PR | ruff lint + 386 pytest tests |
| **CD** | GitHub release | Build Docker image → GHCR → SSH deploy |
| **Health** | Every 30 min | SSH container check, badge on this README |
| **Verify** | After deploy | Appends timestamp to release notes |

One-command provisioning: `bash deploy/provision-oci.sh` from OCI Cloud Shell.
See [`deploy/DEPLOYMENT.md`](deploy/DEPLOYMENT.md) for full guide.

## Development

```bash
git clone https://github.com/Moon-Knight13/gamefinder.git
cd gamefinder
pip install -e ".[dev]"
cp .env.example .env       # add your DISCORD_TOKEN
python -m bot              # run locally
pytest -v                  # 412 tests
ruff check .               # lint
docker compose up -d       # or run via Docker
```

412 tests: unit, E2E, BDD scenarios, stress tests (50 players, 20 concurrent games).

## Support & Feedback

Found a bug? Have a feature idea? [Open an issue](https://github.com/Moon-Knight13/gamefinder/issues/new/choose) — templates for bug reports, feature requests, and security vulnerabilities are ready to go. See [CONTRIBUTING.md](CONTRIBUTING.md) for development guidelines.

## Privacy & Security

**[Privacy Policy](docs/PRIVACY_POLICY.md)** — We store Discord user IDs, timezone preferences, and availability blocks. No message content, no emails, no tracking. Data is auto-purged and deletable on request.

**[Security Policy](SECURITY.md)** — Guild isolation enforced at the query layer. Every database query scopes by `guild_id`.

## License

MIT — see [LICENSE](LICENSE).
