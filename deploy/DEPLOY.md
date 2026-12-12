# Deploying Vardi on an Oracle Cloud Always Free VM

Region: **Mumbai or Hyderabad** (some .gov.in sites block foreign IPs). Ubuntu 24.04, any shape.
No inbound port is needed: the bot uses long polling and the worker only makes outgoing requests.

```bash
# 0. Packages (Ubuntu 24.04 already has Python 3.12)
sudo apt-get update && sudo apt-get install -y git curl
# optional, for scanned PDFs: sudo apt-get install -y tesseract-ocr tesseract-ocr-hin
#   (then set VARDI_OCR=1 in .env; at most 20 pages are OCR'd per PDF)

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

# 3b. Create the database and check everything (read-only; never prints secrets)
sudo -u vardi bash -c 'set -a; . ./.env; .venv/bin/vardi migrate --db $VARDI_DB && .venv/bin/vardi doctor'
#    Token + chat ids: sends one test message to the admin chat and the channel
#    (the bot must be an admin of the channel). Delete the messages afterwards.
sudo -u vardi bash -c 'set -a; . ./.env; .venv/bin/vardi telegram-test --channel'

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
Numbers for the README: `vardi latency`, `vardi usage`, `vardi eval all` (all take `--db $VARDI_DB` except eval).

## Backups

A nightly timer (03:30 IST) makes an online copy of the database while the services keep
running, checks it with `PRAGMA integrity_check`, and keeps the newest 14 in
`/var/lib/vardi/backups`.

```bash
sudo cp deploy/vardi-backup.service deploy/vardi-backup.timer /etc/systemd/system/
sudo systemctl daemon-reload && sudo systemctl enable --now vardi-backup.timer
sudo systemctl start vardi-backup && journalctl -u vardi-backup -n 5   # test it once
systemctl list-timers vardi-backup.timer
```

A copy on the same disk does not survive the loss of the VM. Copy one off the machine
now and then, either with `scp` to your laptop or to Oracle Object Storage (free tier)
with the OCI CLI. Check Oracle's current docs for the exact command.

To restore: stop the three services, copy a backup over `$VARDI_DB`, delete any
`vardi.db-wal`/`vardi.db-shm` next to it, run `vardi migrate`, and start the services.

## Optional: calendar feed over HTTPS

Needs ports 80 and 443 open (Oracle: VCN security list ingress rules, plus the
instance firewall) and a free DuckDNS name pointing at the VM's public IP.

```bash
# API on 127.0.0.1:8010 (not reachable from outside without Caddy)
sudo cp deploy/vardi-api.service /etc/systemd/system/
sudo systemctl daemon-reload && sudo systemctl enable --now vardi-api
curl -s http://127.0.0.1:8010/healthz

# Caddy for HTTPS (edit the hostname in deploy/Caddyfile first)
sudo apt-get install -y caddy
sudo cp deploy/Caddyfile /etc/caddy/Caddyfile && sudo systemctl reload caddy
sudo iptables -I INPUT -p tcp -m multiport --dports 80,443 -j ACCEPT && sudo netfilter-persistent save

# Tell the bot the public URL, then restart it
echo 'VARDI_PUBLIC_URL=https://vardi.duckdns.org' | sudo -u vardi tee -a .env
sudo systemctl restart vardi-bot
```

The Caddyfile has no access log on purpose: a private calendar path contains the
user's token. Do not add one.

## Updating

Services refuse to start on an outdated schema (instead of three of them racing to
upgrade the same file), so always run `vardi migrate` before restarting.

```bash
cd /opt/vardi
sudo -u vardi -H git pull --ff-only
sudo -u vardi -H bash -c 'UV_PYTHON_DOWNLOADS=never ~/.local/bin/uv sync --no-dev --python /usr/bin/python3.12'
sudo -u vardi bash -c 'set -a; . ./.env; .venv/bin/vardi migrate --db $VARDI_DB'   # schema changes
sudo -u vardi bash -c 'set -a; . ./.env; .venv/bin/vardi doctor'
sudo systemctl restart vardi-worker vardi-bot vardi-api
```
