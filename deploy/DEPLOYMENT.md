# GameFinder Deployment Guide — Oracle Cloud Free Tier

## Prerequisites

- OCI account (free tier or Pay-As-You-Go for termination protection)
- SSH key pair generated locally
- GitHub repo cloned

## 1. Create OCI Instance

**Console → Compute → Create Instance:**

| Setting | Value |
|---|---|
| Shape | VM.Standard.A1.Flex (ARM) |
| OCPUs | 1 (free tier allows up to 4) |
| Memory | 6 GB (free tier allows up to 24 GB) |
| Image | Canonical Ubuntu 22.04 Minimal aarch64 |
| Boot volume | 50 GB (free tier allows up to 200 GB) |
| SSH key | Upload your public key |

**Advanced → Initialization script:** paste contents of `deploy/cloud-init.yml`

> **Tip:** Free tier instances can be hard to provision (capacity). Keep
> retrying or use the OCI CLI with `--wait-for-state RUNNING`.

## 2. Configure Security List (Network)

**Console → Networking → Virtual Cloud Networks → Security Lists:**

### Ingress Rules

| Source | Protocol | Dest Port | Description |
|---|---|---|---|
| Your IP/32 | TCP | 22 | SSH from your IP only |

**Remove** the default "0.0.0.0/0 → port 22" rule that OCI creates.

### Egress Rules

| Destination | Protocol | Dest Port | Description |
|---|---|---|---|
| 0.0.0.0/0 | TCP | 443 | Discord API (gateway + REST) |
| 0.0.0.0/0 | TCP | 80 | Package updates |

Default "allow all egress" is acceptable — bot needs outbound HTTPS.

## 3. First SSH + Verify Cloud-Init

```bash
ssh ubuntu@<instance-public-ip>

# Verify cloud-init completed
sudo cloud-init status --wait
# Should show: status: done

# Verify hardening
sudo ufw status          # active, SSH only
sudo fail2ban-client status sshd  # enabled
sudo sshd -T | grep passwordauthentication  # no
docker --version         # installed
```

## 4. First Deploy

Run the automated first-deploy script:

```bash
ssh ubuntu@<instance-public-ip>
cd /opt/gamefinder
git clone https://github.com/Moon-Knight13/gamefinder.git .
bash deploy/first-deploy.sh
```

The script will:
1. Copy `deploy/docker-compose.prod.yml` into place
2. Prompt for your Discord bot token and create `.env`
3. Pull the latest image from GHCR
4. Start the bot and show logs

Verify you see "GameFinder ready as ..." in the output.

## 5. CI/CD Pipeline

Deployments are automated via GitHub Actions. The pipeline:

1. **CI** (every push/PR): lint with ruff, run pytest (386 tests)
2. **CD** (on GitHub release): build ARM64 Docker image, push to GHCR, SSH to OCI instance and restart

The CD workflow lives in `.github/workflows/deploy.yml`.

### GitHub Secrets Setup

Go to **repo Settings → Secrets and variables → Actions → New repository secret** and add:

| Secret | Value |
|---|---|
| `OCI_SSH_KEY` | Private SSH key for the OCI instance (must include trailing newline) |
| `OCI_HOST` | Public IP of the OCI instance |
| `OCI_USER` | `ubuntu` |

> **Important:** When pasting `OCI_SSH_KEY`, ensure the private key ends with
> a newline character. Without it, `appleboy/ssh-action` will fail to authenticate.

> **Security:** After creating the instance, get its SSH host key fingerprint
> (`ssh-keygen -lf /etc/ssh/ssh_host_ed25519_key.pub` on the instance) and add
> it as the `fingerprint` input to the `appleboy/ssh-action` step in
> `deploy.yml` to prevent MITM attacks on first connection.

### Creating a Release (triggers deploy)

```bash
git tag v1.0.0
git push origin v1.0.0
```

Then go to **GitHub → Releases → Draft a new release**, select the tag, and publish.
Publishing the release triggers the CD workflow automatically.

## 6. Updates

**Preferred: release-triggered CD** (see above). Create a GitHub release
and the pipeline handles building, pushing, and deploying.

**Manual fallback** (if CD is not configured yet):

```bash
ssh ubuntu@<instance-public-ip>
cd /opt/gamefinder
docker compose -f docker-compose.prod.yml pull
docker compose -f docker-compose.prod.yml up -d
```

## 7. Backups

SQLite DB lives in Docker volume `bot-data`. Back up daily:

```bash
# Add to crontab: crontab -e
0 4 * * * docker compose -f /opt/gamefinder/docker-compose.prod.yml exec -T gamefinder \
  sqlite3 /app/data/gamefinder.db ".backup /app/data/backup-$(date +\%Y\%m\%d).db"
```

For OCI block volume backups (~$2/mo): Console → Block Storage → Boot
Volumes → Create Backup.

## 8. Monitoring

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
