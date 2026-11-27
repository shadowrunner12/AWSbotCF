#!/usr/bin/env bash
set -euo pipefail

DIR=/opt/lsbot
BOT=lsbot
REPO="${LSBOT_REPO:-}"
BRANCH="${LSBOT_BRANCH:-main}"

if [ "$(id -u)" -ne 0 ]; then
  echo "run as root: curl -fsSL <url>/install.sh | sudo bash"
  exit 1
fi

if [ -z "$REPO" ]; then
  read -rp "GitHub repo URL (https://github.com/you/lsbot.git): " REPO </dev/tty
fi

as_bot() { runuser -u "$BOT" -- env HOME="$DIR" "$@"; }

echo "installing packages..."
if command -v apt-get >/dev/null 2>&1; then
  export DEBIAN_FRONTEND=noninteractive
  apt-get update -qq
  apt-get install -y -qq git curl python3 python3-venv python3-pip
elif command -v dnf >/dev/null 2>&1; then
  dnf install -y -q git curl python3 python3-pip
elif command -v yum >/dev/null 2>&1; then
  yum install -y -q git curl python3 python3-pip
else
  echo "unsupported system, need apt, dnf or yum"
  exit 1
fi

python3 -c 'import sys; sys.exit(0 if sys.version_info >= (3, 9) else 1)' \
  || { echo "python 3.9 or newer is required"; exit 1; }

id "$BOT" >/dev/null 2>&1 || \
  useradd --system --home-dir "$DIR" --no-create-home --shell /usr/sbin/nologin "$BOT"
mkdir -p "$DIR"
chown "$BOT":"$BOT" "$DIR"

if [ -d "$DIR/.git" ]; then
  as_bot git -C "$DIR" pull --ff-only
else
  as_bot env GIT_TERMINAL_PROMPT=0 git clone --branch "$BRANCH" "$REPO" "$DIR"
fi

as_bot python3 -m venv "$DIR/venv"
as_bot "$DIR/venv/bin/pip" install --no-cache-dir -q -r "$DIR/requirements.txt"

if [ ! -f "$DIR/config.json" ]; then
  as_bot "$DIR/venv/bin/python" "$DIR/manage.py" setup </dev/tty
fi

cat > /etc/systemd/system/lsbot.service <<EOF
[Unit]
Description=Lightsail IP manager bot
After=network-online.target
Wants=network-online.target

[Service]
User=$BOT
WorkingDirectory=$DIR
ExecStart=$DIR/venv/bin/python $DIR/bot.py
Restart=always
RestartSec=5
NoNewPrivileges=true
PrivateTmp=true

[Install]
WantedBy=multi-user.target
EOF

cat > /usr/local/bin/lsbot <<'EOF'
#!/bin/sh
exec sh /opt/lsbot/lsbot.sh "$@"
EOF
chmod +x /usr/local/bin/lsbot

systemctl daemon-reload
systemctl enable --now lsbot

echo
echo "done. open your bot in Telegram and send /menu"
echo "manage with: sudo lsbot [add-account | add-domain | list | update | logs]"
