# Deploying Vardi on an Oracle Cloud Always Free VM

Region: **Mumbai or Hyderabad** (some .gov.in sites block foreign IPs). Ubuntu 24.04, any shape.
No inbound port is needed: the bot uses long polling and the worker only makes outgoing requests.

```bash
# 0. Packages (Ubuntu 24.04 already has Python 3.12)
sudo apt-get update && sudo apt-get install -y git curl
# optional, for scanned PDFs: sudo apt-get install -y tesseract-ocr tesseract-ocr-hin

# 1. System user and folders. The user's home is NOT the code folder:
#    git clone needs an empty /opt/vardi.
sudo useradd --system --create-home --home-dir /home/vardi --shell /bin/bash vardi
sudo mkdir -p /opt/vardi /var/lib/vardi && sudo chown vardi:vardi /opt/vardi /var/lib/vardi
sudo timedatectl set-timezone Asia/Kolkata

# 2. Code and dependencies. Use the system Python: the services run with
#    ProtectHome=true, so a Python downloaded into /home/vardi would be unreadable.
sudo -u vardi -H git clone https://github.com/mayanksharma7804/Vardi.git /opt/vardi
sudo -u vardi -H bash -c 'curl -LsSf https://astral.sh/uv/install.sh | sh'
cd /opt/vardi
sudo -u vardi -H bash -c 'UV_PYTHON_DOWNLOADS=never ~/.local/bin/uv sync --no-dev --python /usr/bin/python3.12'

# 3. Secrets (never commit this file)
sudo -u vardi cp .env.example .env && sudo chmod 600 .env && sudo -u vardi nano .env
#    VARDI_BOT_TOKEN, VARDI_CHANNEL_ID, VARDI_ADMIN_CHAT_ID, VARDI_HEALTHCHECK_URL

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

## Updating

```bash
cd /opt/vardi
sudo -u vardi -H git pull --ff-only
sudo -u vardi -H bash -c 'UV_PYTHON_DOWNLOADS=never ~/.local/bin/uv sync --no-dev --python /usr/bin/python3.12'
sudo systemctl restart vardi-worker vardi-bot
```
