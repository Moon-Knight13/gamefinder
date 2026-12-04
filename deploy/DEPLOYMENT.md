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

## 4. Deploy Bot

```bash
ssh ubuntu@<instance-public-ip>
cd /opt/gamefinder

# Clone repo
git clone https://github.com/Moon-Knight13/gamefinder.git .

# Create .env (NEVER commit this)
cat > .env << 'EOF'
DISCORD_TOKEN=your-bot-token-here
DB_PATH=/app/data/gamefinder.db
LOG_LEVEL=INFO
EOF

# Start
docker compose up -d

# Verify
docker compose logs -f --tail=50
# Should see: "GameFinder ready as ..."
```

## 5. Backups

SQLite DB lives in Docker volume `bot-data`. Back up daily:

```bash
# Add to crontab: crontab -e
0 4 * * * docker compose -f /opt/gamefinder/docker-compose.yml exec -T gamefinder \
  sqlite3 /app/data/gamefinder.db ".backup /app/data/backup-$(date +\%Y\%m\%d).db"
```

For OCI block volume backups (~$2/mo): Console → Block Storage → Boot
Volumes → Create Backup.

## 6. Updates

```bash
cd /opt/gamefinder
git pull
docker compose build
docker compose up -d
```

## 7. Monitoring

```bash
# Bot logs
docker compose logs -f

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
