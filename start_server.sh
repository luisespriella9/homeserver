#!/bin/bash
# Hace que bloodtests y homeserver arranquen solos cuando se prende la Raspberry Pi
# (y se vuelvan a levantar si se caen). Va dentro de homeserver/, al lado de bloodtests/.
# Uso:  bash start_server.sh
set -e
 
USUARIO="$(whoami)"
AQUI="$(cd "$(dirname "$0")" && pwd)"   # esta carpeta (homeserver)
PYTHON="$(command -v python3)"
# nombre del servicio  ->  carpeta donde esta su app.py
declare -A CARPETAS=(
  [bloodtests]="$(dirname "$AQUI")/bloodtests"   # carpeta hermana
  [homeserver]="$AQUI"
)
 
for nombre in "${!CARPETAS[@]}"; do
  carpeta="${CARPETAS[$nombre]}"
  if [ ! -f "$carpeta/app.py" ]; then
    echo "ERROR: no encuentro $carpeta/app.py"; exit 1
  fi
 
  sudo tee "/etc/systemd/system/$nombre.service" > /dev/null <<UNIDAD
[Unit]
Description=$nombre (Flask)
After=network-online.target
Wants=network-online.target
RequiresMountsFor=/mnt/disk
 
[Service]
User=$USUARIO
WorkingDirectory=$carpeta
ExecStart=$PYTHON app.py
Environment=PYTHONUNBUFFERED=1
Restart=always
RestartSec=5
 
[Install]
WantedBy=multi-user.target
UNIDAD
 
  sudo systemctl daemon-reload
  sudo systemctl enable "$nombre.service"
  sudo systemctl restart "$nombre.service"
done
 
echo
systemctl --no-pager --lines=0 status bloodtests homeserver | grep -E "●|Active"
echo
echo "Ver mensajes de una app:  journalctl -u bloodtests -f     (o homeserver)"
echo "Reiniciar una app:        sudo systemctl restart bloodtests"
 