#!/usr/bin/env bash
set -euo pipefail
cd -- "$(dirname -- "$0")"
[[ ${EUID} -eq 0 ]] || { echo 'Запустите sudo bash install.sh'; exit 1; }
/usr/bin/python3 -c 'import sys; assert sys.version_info >= (3,10), "Нужен Python 3.10+"; from zoneinfo import ZoneInfo; ZoneInfo("Europe/Moscow")'
[[ -d /run/systemd/system ]] || { echo 'Нужен работающий systemd'; exit 1; }
[[ -s .env ]] || { echo 'Сначала запустите python3 setup.py'; exit 1; }
target=/opt/oil-training-bot-v2
[[ ! -e "$target" && ! -e /etc/systemd/system/oil-training-bot-v2.service ]] || {
  echo 'Установка v2 уже существует. Остановлено для сохранения данных.'; exit 1;
}
# Validate the source package before touching installed files.
check_python=python3
[[ ! -x .venv/bin/python ]] || check_python=.venv/bin/python
"$check_python" app.py --check
"$check_python" -m unittest discover -s tests -v
id oil-training-v2 >/dev/null 2>&1 || useradd --system --home-dir "$target" --shell /usr/sbin/nologin oil-training-v2
install -d -m 750 "$target"
cp -R trainer content assets tests app.py requirements.txt "$target/"
install -m 600 .env "$target/.env"
install -d -m 700 "$target/data"
/usr/bin/python3 -m venv "$target/.venv"
"$target/.venv/bin/python" -m pip install -r "$target/requirements.txt"
chown -R oil-training-v2:oil-training-v2 "$target"
cat > /etc/systemd/system/oil-training-bot-v2.service <<'UNIT'
[Unit]
Description=Department oil training bot v2
Wants=network-online.target
After=network-online.target
[Service]
Type=simple
User=oil-training-v2
Group=oil-training-v2
WorkingDirectory=/opt/oil-training-bot-v2
ExecStart=/opt/oil-training-bot-v2/.venv/bin/python /opt/oil-training-bot-v2/app.py
Restart=on-failure
RestartSec=5
UMask=0077
NoNewPrivileges=true
PrivateTmp=true
ProtectHome=true
ProtectSystem=strict
ReadWritePaths=/opt/oil-training-bot-v2/data /opt/oil-training-bot-v2/assets
[Install]
WantedBy=multi-user.target
UNIT
systemctl daemon-reload
systemctl enable --now oil-training-bot-v2
systemctl status oil-training-bot-v2 --no-pager
