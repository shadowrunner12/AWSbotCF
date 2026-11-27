#!/bin/sh
DIR=/opt/lsbot
BOT=lsbot

if [ "$(id -u)" -ne 0 ]; then
  echo "run with sudo: sudo lsbot $*"
  exit 1
fi

as_bot() { runuser -u "$BOT" -- env HOME="$DIR" "$@"; }

case "$1" in
  logs) exec journalctl -u lsbot -f -n 50 ;;
  restart) exec systemctl restart lsbot ;;
  status) exec systemctl status lsbot --no-pager ;;
  update)
    as_bot sh "$DIR/update.sh" && systemctl restart lsbot
    ;;
  *)
    as_bot "$DIR/venv/bin/python" "$DIR/manage.py" "$@"
    ;;
esac
