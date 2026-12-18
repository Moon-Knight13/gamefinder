# Changelog

All notable changes to GameFinder are documented here.
Format follows [Keep a Changelog](https://keepachangelog.com/).

## [Unreleased]

### Added
- **DM-Initiated Reschedule** — campaign DMs can reschedule sessions via button
  - Reschedule button on pre-session confirmation DM (campaign creators only)
  - Per-date availability poll sent to roster members via DM
  - Availability summary with quorum status for DM decision
  - Extend deadline, try different dates, and cancel options
  - Configurable reschedule deadline per campaign (default 24h)
  - `reschedule_polls`, `reschedule_poll_dates`, `reschedule_poll_responses` tables
  - Session status `rescheduling` guards against quorum check interference

### Fixed
- Autopilot `sessions_completed` now auto-increments after quorum evaluation
- Scheduler `_session_confirm_check` staggered to `:30` to avoid race with `:00` send

### Added (earlier)
- **Session Autopilot** — automated campaign session confirmation loop
  - Scheduler DMs roster members before each session for confirm/decline
  - Discord Event created only when quorum confirmed (no event spam)
  - Reschedule suggestions with alternate dates from roster availability
  - Backfill advertising to scheduling channel for roster vacancies
  - DM approval gate for backfill applicants
- `/campaign-settings` command — configure auto_confirm, lead_time, rsvp_cutoff
- `/campaign-status` now shows next session confirmation counts
- `session_autopilot` feature toggle (off by default, opt-in)
- `session_confirmations` and `backfill_requests` database tables
- Campaign creation from `/windows` now includes autopilot toggle and cadence selection
- Game and campaign confirmation embeds show player preference tag breakdown

## [0.2.0] — 2026-12-06

### Added
- `/help` command with getting started guide and links to bug reports
- Bot presence status: "Watching /windows | /available"
- Health check workflow (30-min cron, badge on README)
- Deploy-verified release labels (timestamp appended to release notes)
- Idempotent OCI provisioning script (`deploy/provision-oci.sh`)
- CONTRIBUTING.md with development guidelines
- "Add to Discord" button and visual explainer link in README
- GitHub repo description, homepage URL, and topic tags
- Bug report link in error messages

### Fixed
- Cloud-init installs Docker from official APT repo (Ubuntu 22.04 default repos lack docker-ce)
- First-deploy falls back to local build when GHCR image doesn't exist
- OAuth2 invite link with correct permissions (View Channels, Manage Messages, Manage Events)
- Ruff added to pre-commit hooks (prevents recurring CI lint failures)
- Stale branches and issues cleaned up

### Changed
- README restructured as live bot repo (not self-host template)
- Deployment docs rewritten around provision script
- Explainer page updated with Deployment & Operations section

## [0.1.0] — 2026-12-04

### Added
- Initial release
- Interactive availability calendar (Components V2)
- Game preferences (system/tone/setting, 243-entry TTRPG catalog)
- Scheduling intelligence (`/windows` with oneshot + campaign windows)
- Game posting and five-tier RSVP
- Campaign system with roster management and progress tracking
- Per-guild feature toggles (8 features)
- Server admin tools (`/setup`, `/widget`, `/nudge`, `/stats`)
- Calendar sync (`.ics` import and URL subscription)
- CI/CD pipeline (GitHub Actions → GHCR → OCI deploy)
- 386 tests (unit, E2E, BDD, stress)
