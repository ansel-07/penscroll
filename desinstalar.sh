#!/usr/bin/env bash
# Desinstala penscroll. Los permisos del grupo input se quitan solo si se pide:
#   ./desinstalar.sh --permisos
set -euo pipefail

echo "==> Parando y quitando el servicio"
systemctl --user disable --now penscroll.service 2>/dev/null || true
rm -f "$HOME/.config/systemd/user/penscroll.service"
systemctl --user daemon-reload
rm -f "$HOME/.local/bin/penscroll.py"

if [[ "${1:-}" == "--permisos" ]]; then
    echo "==> Quitando permisos"
    sudo rm -f /etc/udev/rules.d/99-penscroll-uinput.rules \
               /etc/modules-load.d/penscroll-uinput.conf
    sudo gpasswd -d "$USER" input || true
    echo "Reinicia para que se apliquen."
fi
echo "Listo."
