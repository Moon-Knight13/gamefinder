# CI/CD + OCI Deployment — Design

## Intent

Automate deployment of GameFinder Discord bot to an Oracle Cloud free-tier
ARM instance. Push code to main runs CI (lint + test). Create a GitHub
release to build an ARM64 Docker image, push it to GHCR, and deploy it to
the OCI instance via SSH.

**Why:** Manual SSH-and-pull deploys are error-prone and don't scale to
multiple contributors. Release-triggered CD gives explicit control over
what ships.

## Goals

- Release-triggered CD: tag a release, bot deploys automatically
- ARM64 Docker image on GHCR for the OCI free-tier Ampere instance
- One-shot first-deploy script for fresh OCI instances
- Hardened production compose file (GHCR image, not local build)

## Non-Goals

- Terraform/IaC (single free-tier instance, Console provisioning is fine)
- Blue-green or zero-downtime deploy (single bot, brief restart acceptable)
- Monitoring stack (docker compose logs + OCI Console for now)
- Multi-environment (no staging — single production instance)

## Anti-Goals

- Building Docker images on the ARM instance itself (slow, wastes resources)
- Storing secrets in repo files
- Opening inbound ports beyond SSH

## Constraints

- OCI free-tier ARM: VM.Standard.A1.Flex, 1 OCPU, 6 GB RAM
- GHCR free for public repos
- Existing CI must keep working unchanged
- Cloud-init.yml already handles instance hardening
- Bot token stays in `.env` on host only, never in image or repo

## Approaches Considered

1. **GHCR + SSH deploy (chosen):** Build in GHA with buildx for ARM64,
   push to GHCR, SSH to instance and `docker compose pull + up -d`.
   Fast builds off-instance, standard pattern, explicit release trigger.

2. **SSH + git pull + local build:** SSH to instance, git pull, docker
   compose build + up. Simple but slow — 1 OCPU ARM compiles for minutes.

3. **Watchtower polling:** Instance runs watchtower watching GHCR for
   new images. No SSH from GHA needed but adds container complexity,
   polling delay, less control over deploy timing.

**Decision:** Approach 1. Keeps build load off the tiny instance, uses
standard GHA tooling, release trigger gives explicit deploy control.

## Parts Decided

- **Registry:** GHCR (`ghcr.io/moon-knight13/gamefinder`)
- **Trigger:** GitHub release publish event
- **Image tags:** release version (`v1.2.3`) + `latest`
- **Build:** `docker/build-push-action` with QEMU for `linux/arm64`
- **Deploy:** `appleboy/ssh-action` runs docker compose pull + up
- **Secrets:** `OCI_SSH_KEY`, `OCI_HOST`, `OCI_USER` in GitHub repo secrets
- **Prod compose:** `deploy/docker-compose.prod.yml` references GHCR image

## Left to Builder

- Exact GHA action versions (pin to SHA per repo convention)
- Health check details in compose (if any)
- Whether first-deploy.sh clones repo or just creates compose + env
