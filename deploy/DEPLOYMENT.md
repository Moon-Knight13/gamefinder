# GameFinder Deployment Guide — Oracle Cloud Free Tier

## Prerequisites

- OCI account (free tier or Pay-As-You-Go for termination protection)
- GitHub repo access

## 1. Provision OCI Instance (automated)

From OCI Cloud Shell:

```bash
git clone https://github.com/Moon-Knight13/gamefinder.git
cd gamefinder
bash deploy/provision-oci.sh
```

The script creates all infrastructure idempotently (safe to re-run):
- Compartment, VCN, internet gateway, route table, security list, subnet
- SSH key (RSA-4096, FIPS-safe for Cloud Shell)
- VM.Standard.E2.1.Micro instance with cloud-init hardening
- Security list restricts SSH to your current IP

On completion it prints:
- SSH command to connect
- GitHub secrets to add (OCI_SSH_KEY, OCI_HOST, OCI_USER)
- Next steps

## 2. GitHub Secrets

Add the three secrets printed by the provision script:

**repo Settings → Secrets and variables → Actions → New repository secret**

| Secret | Value |
|---|---|
| `OCI_SSH_KEY` | Private SSH key (must include trailing newline) |
| `OCI_HOST` | Public IP of the OCI instance |
| `OCI_USER` | `ubuntu` |

## 3. First Deploy

SSH to the instance (command printed by provision script), then:

```bash
cd /opt/gamefinder
git clone https://github.com/Moon-Knight13/gamefinder.git .
bash deploy/first-deploy.sh
```

The script will:
1. Copy `deploy/docker-compose.prod.yml` into place
2. Prompt for your Discord bot token and create `.env`
3. Pull from GHCR (or build locally if no image exists yet)
4. Start the bot and show logs

Verify you see "GameFinder ready as ..." in the output.

## 4. CI/CD Pipeline

Deployments are automated via GitHub Actions. The pipeline:

1. **CI** (every push/PR): lint with ruff, run pytest (386 tests)
2. **CD** (on GitHub release): build amd64 Docker image, push to GHCR, SSH to OCI instance and restart
3. **Verify**: after successful deploy, appends "Deploy verified" timestamp to release notes

The CD workflow lives in `.github/workflows/deploy.yml`.

### Creating a Release (triggers deploy)

```bash
git tag v1.0.0
git push origin v1.0.0
```

Then go to **GitHub → Releases → Draft a new release**, select the tag, and publish.
Publishing the release triggers the CD workflow automatically.

## 5. Updates

**Preferred: release-triggered CD** (see above). Create a GitHub release
and the pipeline handles building, pushing, and deploying.

**Manual fallback** (if CD is not configured yet):

```bash
ssh ubuntu@<instance-public-ip>
cd /opt/gamefinder
docker compose -f docker-compose.prod.yml pull
docker compose -f docker-compose.prod.yml up -d
```

## 6. Backups

SQLite DB lives in Docker volume `bot-data`. Back up daily:

```bash
# Add to crontab: crontab -e
0 4 * * * docker compose -f /opt/gamefinder/docker-compose.prod.yml exec -T gamefinder \
  sqlite3 /app/data/gamefinder.db ".backup /app/data/backup-$(date +\%Y\%m\%d).db"
```

For OCI block volume backups (~$2/mo): Console → Block Storage → Boot
Volumes → Create Backup.

## 7. Monitoring

```bash
# Bot logs
docker compose -f docker-compose.prod.yml logs -f

# System resources
htop

# Fail2ban status
sudo fail2ban-client status sshd

# Firewall status
sudo ufw status verbose

# Disk usage
df -h
```

## Security Checklist

- [ ] SSH key-only auth (no passwords)
- [ ] Security List restricts SSH to your IP
- [ ] Default ingress rule removed
- [ ] fail2ban running
- [ ] UFW enabled, SSH only
- [ ] Unattended security upgrades enabled
- [ ] Docker container runs as non-root
- [ ] Container has no-new-privileges, cap_drop ALL
- [ ] `.env` with token is NOT in git
- [ ] Pay-As-You-Go account (prevents free tier termination)
- [ ] GitHub secrets configured (OCI_SSH_KEY, OCI_HOST, OCI_USER)
- [ ] CD pipeline tested with a release
