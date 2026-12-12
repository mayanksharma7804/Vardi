# Deploying Vardi on an Oracle Cloud Always Free VM

Region: **Mumbai or Hyderabad** (some .gov.in sites block foreign IPs). Ubuntu 24.04, any shape.

```bash
# 1. System user and folders
sudo useradd --system --create-home --home-dir /opt/vardi vardi
sudo mkdir -p /var/lib/vardi && sudo chown vardi:vardi /var/lib/vardi
sudo timedatectl set-timezone Asia/Kolkata

# 2. Code and dependencies
sudo -u vardi git clone https://github.com/mayanksharma7804/Vardi.git /opt/vardi
cd /opt/vardi && sudo -u vardi bash -c 'curl -LsSf https://astral.sh/uv/install.sh | sh && ~/.local/bin/uv sync --no-dev'

# 3. Secrets (never commit this file)
sudo -u vardi cp .env.example .env && sudo -u vardi nano .env   # bot token, channel, admin chat

# 4. First run: baseline (stores current notices, sends nothing)
sudo -u vardi bash -c 'set -a; . ./.env; .venv/bin/vardi run --once --db $VARDI_DB'
sudo -u vardi bash -c 'set -a; . ./.env; .venv/bin/vardi status --db $VARDI_DB'

# 5. Start the worker
sudo cp deploy/vardi-worker.service /etc/systemd/system/
sudo systemctl daemon-reload && sudo systemctl enable --now vardi-worker
journalctl -u vardi-worker -f

# 6. Start the bot (same database; long polling, so no port is opened)
sudo cp deploy/vardi-bot.service /etc/systemd/system/
sudo systemctl daemon-reload && sudo systemctl enable --now vardi-bot
journalctl -u vardi-bot -f
```

The worker and the bot share one SQLite file in WAL mode. Only one bot process may
poll a token at a time (Telegram rejects a second `getUpdates` caller).

Check health: `vardi status`, the admin Telegram chat, and healthchecks.io.
