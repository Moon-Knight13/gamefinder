#!/usr/bin/env bash
set -euo pipefail

REPO_URL="https://github.com/Moon-Knight13/gamefinder.git"
APP_DIR="/opt/gamefinder"

echo "=== GameFinder First Deploy ==="
echo ""

if [[ "$(id -u)" -eq 0 ]]; then
    echo "ERROR: Do not run as root. Run as the ubuntu user instead."
    exit 1
fi

if [[ ! -d "$APP_DIR" ]]; then
    echo "ERROR: $APP_DIR does not exist. Run cloud-init first (see DEPLOYMENT.md)."
    exit 1
fi

cd "$APP_DIR"

if [[ ! -f "docker-compose.prod.yml" ]]; then
    if [[ -d ".git" ]]; then
        echo "Repo already cloned. Pulling latest..."
        git pull
    else
        echo "Cloning repo..."
        git clone "$REPO_URL" .
    fi
    cp deploy/docker-compose.prod.yml docker-compose.prod.yml
    echo "Copied production compose file."
fi

if [[ ! -f ".env" ]]; then
    echo ""
    echo "No .env found. Creating one now."
    umask 077
    read -rp "Enter your Discord bot token: " token
    if [[ -z "$token" ]]; then
        echo "ERROR: Token cannot be empty."
        exit 1
    fi
    cat > .env << EOF
DISCORD_TOKEN=${token}
DB_PATH=/app/data/gamefinder.db
LOG_LEVEL=INFO
EOF
    chmod 600 .env
    echo "Created .env (permissions: 600)"
else
    echo ".env already exists, skipping."
fi

echo ""
echo "Pulling image from GHCR..."
if docker compose -f docker-compose.prod.yml pull 2>/dev/null; then
    echo "Starting bot from GHCR image..."
    docker compose -f docker-compose.prod.yml up -d
else
    echo "GHCR pull failed (image may not exist yet). Building locally..."
    echo "WARNING: Local build on 1GB instance may be slow or OOM. Consider building in CI first."
    docker compose -f docker-compose.prod.yml up -d --build
    echo "NOTE: First GitHub release will push to GHCR. Future deploys will pull from there."
fi

echo ""
echo "Waiting 5 seconds for container to start..."
sleep 5

echo ""
echo "=== Container Status ==="
docker compose -f docker-compose.prod.yml ps

echo ""
echo "=== Recent Logs ==="
docker compose -f docker-compose.prod.yml logs --tail=20

echo ""
echo "Done. Bot should be running. Check logs above for 'GameFinder ready'."
