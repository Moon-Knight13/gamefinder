# CI/CD + OCI Deployment Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Release-triggered CD pipeline that builds an ARM64 Docker image, pushes to GHCR, and deploys to an OCI free-tier instance via SSH.

**Architecture:** GitHub Actions workflow triggers on release publish. Uses docker/build-push-action with QEMU to cross-compile for ARM64. Pushes to GHCR. Deploys via SSH using appleboy/ssh-action to pull the new image and restart the container. Production compose file references the GHCR image instead of building locally.

**Tech Stack:** GitHub Actions, GHCR, Docker buildx + QEMU, SSH, docker compose

**Spec:** `docs/superpowers/specs/2026-12-04-cicd-deploy-design.md`

## Global Constraints

- All GHA action references pinned to full SHA (repo convention from existing workflows)
- No secrets in repo files — bot token lives in `.env` on host only
- Existing CI workflow (`ci.yml`) unchanged
- GHCR image: `ghcr.io/moon-knight13/gamefinder`
- Target platform: `linux/arm64`
- OCI instance: Ubuntu 22.04 Minimal aarch64, app at `/opt/gamefinder`

## Review Focus

1. **SSH key format in GitHub secret:** If the private key lacks a trailing newline, `appleboy/ssh-action` silently fails to authenticate. The first-deploy docs must note this.
2. **GHCR authentication scope:** `packages: write` permission needed in the workflow; without it the push fails with 403. The workflow must set this explicitly.
3. **Docker compose version mismatch:** OCI instance installed via `docker-compose-plugin` (v2, invoked as `docker compose`). Deploy commands must use `docker compose` not `docker-compose`.
4. **Stale container after pull:** `docker compose up -d` only recreates containers whose image changed. This is correct behavior but could surprise if compose file changed without image change. The deploy step pulls then recreates.
5. **ARM64 QEMU build time:** Cross-compiling via QEMU is slow (~3-5 min for this image). Acceptable for release-triggered deploys; would be painful for every push.

---

### Task 1: Production Docker Compose File

**Files:**
- Create: `deploy/docker-compose.prod.yml`
- Reference: `docker-compose.yml` (existing, local-build version)

**Interfaces:**
- Consumes: nothing
- Produces: `deploy/docker-compose.prod.yml` — used by Task 3 (deploy workflow) and Task 4 (first-deploy script)

- [ ] **Step 1: Create `deploy/docker-compose.prod.yml`**

Reference GHCR image instead of local build. Keep all hardening from existing `docker-compose.yml`: `no-new-privileges`, `cap_drop: ALL`, `read_only`, `tmpfs: /tmp`, resource limits. Add `image: ghcr.io/moon-knight13/gamefinder:latest`. Keep `env_file: .env`, volume `bot-data:/app/data`, `DB_PATH` env var. Add `pull_policy: always` so `docker compose up -d` always checks for newer image.

- [ ] **Step 2: Verify compose file is valid**

Run: `cd /home/chris/Documents/gamefinder && docker compose -f deploy/docker-compose.prod.yml config`
Expected: Parsed config output with no errors, image field shows GHCR path.

- [ ] **Step 3: Commit**

```bash
git add deploy/docker-compose.prod.yml
git commit -m "deploy: add production compose file with GHCR image"
```

---

### Task 2: Update Dockerfile for Multi-Stage Build

**Files:**
- Modify: `Dockerfile`

**Interfaces:**
- Consumes: nothing
- Produces: Updated `Dockerfile` — used by Task 3 (build-push-action)

- [ ] **Step 1: Add HEALTHCHECK and metadata labels to Dockerfile**

Add OCI labels (`org.opencontainers.image.source`, `org.opencontainers.image.description`) so GHCR links back to the repo. Add `HEALTHCHECK` using `python -c "import bot"` or similar lightweight check. Keep existing structure: `python:3.12-slim`, non-root `botuser`, `pip install --no-cache-dir`.

- [ ] **Step 2: Verify image builds locally**

Run: `cd /home/chris/Documents/gamefinder && docker build -t gamefinder:test .`
Expected: Build succeeds, image created.

- [ ] **Step 3: Commit**

```bash
git add Dockerfile
git commit -m "build: add OCI labels and healthcheck to Dockerfile"
```

---

### Task 3: CD Workflow

**Files:**
- Create: `.github/workflows/deploy.yml`
- Reference: `.github/workflows/ci.yml` (existing, for pattern)
- Reference: `.github/workflows/container-scan.yml` (existing, for action SHA convention)

**Interfaces:**
- Consumes: `deploy/docker-compose.prod.yml` from Task 1, `Dockerfile` from Task 2
- Produces: `.github/workflows/deploy.yml` — the CD pipeline

- [ ] **Step 1: Create `.github/workflows/deploy.yml`**

Workflow structure:
```yaml
name: deploy
on:
  release:
    types: [published]
permissions:
  contents: read
  packages: write
```

**Job 1: `build-and-push`** — runs on `ubuntu-latest`:
1. Checkout with `actions/checkout` (pinned SHA, same as ci.yml)
2. Set up QEMU with `docker/setup-qemu-action` (pinned SHA)
3. Set up Docker Buildx with `docker/setup-buildx-action` (pinned SHA)
4. Login to GHCR with `docker/login-action` (pinned SHA), using `github.actor` and `secrets.GITHUB_TOKEN`
5. Extract metadata with `docker/metadata-action` (pinned SHA) — tags: release tag + `latest`
6. Build and push with `docker/build-push-action` (pinned SHA) — platforms: `linux/arm64`, push: true

**Job 2: `deploy`** — needs `build-and-push`, runs on `ubuntu-latest`:
1. SSH to OCI instance using `appleboy/ssh-action` (pinned SHA)
2. Script: `cd /opt/gamefinder && docker compose -f docker-compose.prod.yml pull && docker compose -f docker-compose.prod.yml up -d`
3. Uses secrets: `OCI_SSH_KEY`, `OCI_HOST`, `OCI_USER`

- [ ] **Step 2: Validate workflow syntax**

Run: `cd /home/chris/Documents/gamefinder && python3 -c "import yaml; yaml.safe_load(open('.github/workflows/deploy.yml'))" || echo "pip install pyyaml first"`
Expected: No YAML parse errors.

- [ ] **Step 3: Verify all action SHAs are pinned (not tags)**

Grep the file for `uses:` lines. Every one must have a 40-char SHA, no `@v4` or `@latest`.

- [ ] **Step 4: Commit**

```bash
git add .github/workflows/deploy.yml
git commit -m "ci: add release-triggered CD workflow for OCI deployment"
```

---

### Task 4: First-Deploy Script

**Files:**
- Create: `deploy/first-deploy.sh`

**Interfaces:**
- Consumes: `deploy/docker-compose.prod.yml` from Task 1
- Produces: `deploy/first-deploy.sh` — run once on fresh OCI instance

- [ ] **Step 1: Create `deploy/first-deploy.sh`**

Bash script that:
1. Checks it's running on the OCI instance (confirms `/opt/gamefinder` exists)
2. Clones the repo into `/opt/gamefinder` if not already cloned
3. Copies `deploy/docker-compose.prod.yml` to `/opt/gamefinder/docker-compose.prod.yml`
4. Prompts for Discord bot token, writes `.env` (DISCORD_TOKEN, DB_PATH, LOG_LEVEL)
5. Logs in to GHCR as anonymous (public image, no auth needed for pull)
6. Runs `docker compose -f docker-compose.prod.yml pull`
7. Runs `docker compose -f docker-compose.prod.yml up -d`
8. Waits 5 seconds, checks container is running with `docker compose ps`
9. Shows `docker compose logs --tail=20`

Script must be `set -euo pipefail`, have a usage banner, and refuse to run as root.

- [ ] **Step 2: Make executable and validate syntax**

Run: `chmod +x deploy/first-deploy.sh && bash -n deploy/first-deploy.sh`
Expected: No syntax errors.

- [ ] **Step 3: Commit**

```bash
git add deploy/first-deploy.sh
git commit -m "deploy: add first-deploy script for OCI instance setup"
```

---

### Task 5: Update Deployment Docs

**Files:**
- Modify: `deploy/DEPLOYMENT.md`
- Modify: `docs/PROJECT.md`

**Interfaces:**
- Consumes: all prior tasks
- Produces: updated documentation

- [ ] **Step 1: Update `deploy/DEPLOYMENT.md`**

Add new sections:
- **CI/CD Pipeline:** Explain release-triggered deploy flow. Reference `deploy.yml`.
- **GitHub Secrets Setup:** List `OCI_SSH_KEY`, `OCI_HOST`, `OCI_USER` with instructions for adding them in repo Settings > Secrets.
- **First Deploy:** Reference `first-deploy.sh` instead of manual clone/compose steps.
- **Creating a Release:** How to tag and create a GitHub release to trigger deploy.
- Update existing "6. Updates" section to mention CD pipeline as primary update method.

Note in SSH key section: private key must include trailing newline.

- [ ] **Step 2: Update `docs/PROJECT.md`**

Add one-liner about CD under existing Docker section: "Releases auto-deploy via GitHub Actions — see `deploy/DEPLOYMENT.md`."

- [ ] **Step 3: Commit**

```bash
git add deploy/DEPLOYMENT.md docs/PROJECT.md
git commit -m "docs: update deployment guide with CD pipeline instructions"
```

---

### Task 6: Verify Cloud-Init and End-to-End Dry Run

**Files:**
- Reference: `deploy/cloud-init.yml`
- Reference: `deploy/docker-compose.prod.yml`
- Reference: `.github/workflows/deploy.yml`

**Interfaces:**
- Consumes: all prior tasks
- Produces: verified pipeline (no new files)

- [ ] **Step 1: Verify cloud-init.yml installs docker compose plugin**

Read `deploy/cloud-init.yml`. Confirm `docker-compose-plugin` is in packages list (it uses `docker compose` v2, not standalone `docker-compose`). Confirm docker service is enabled and started.

- [ ] **Step 2: Verify deploy workflow uses `docker compose` (not `docker-compose`)**

Grep `deploy.yml` for compose commands. Must use `docker compose` (space, not hyphen).

- [ ] **Step 3: Dry-run Docker build for ARM64**

Run: `cd /home/chris/Documents/gamefinder && docker buildx create --use 2>/dev/null; docker buildx build --platform linux/arm64 --tag gamefinder:test-arm64 .`
Expected: Build completes (may need QEMU installed locally; skip if not available, the GHA runner has it).

- [ ] **Step 4: Validate complete file set**

Confirm these files exist and are non-empty:
- `deploy/docker-compose.prod.yml`
- `deploy/first-deploy.sh` (executable)
- `deploy/cloud-init.yml`
- `deploy/DEPLOYMENT.md`
- `.github/workflows/deploy.yml`
- `Dockerfile`

- [ ] **Step 5: Final commit if any fixes needed**

```bash
git add -A
git commit -m "deploy: final verification fixes"
```
