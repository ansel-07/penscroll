#!/usr/bin/env bash
# Instala penscroll: dependencias, permisos y servicio de usuario.
# Uso: ./instalar.sh
set -euo pipefail

DIR="$(cd "$(dirname "$0")" && pwd)"
SCRIPT="$HOME/.local/bin/penscroll.py"
SERVICIO="$HOME/.config/systemd/user/penscroll.service"

echo "==> Instalando dependencias"
sudo apt-get install -y python3-evdev libnotify-bin

echo "==> Permisos para leer la tableta y crear el ratón virtual"
sudo usermod -aG input "$USER"
echo 'KERNEL=="uinput", GROUP="input", MODE="0660", OPTIONS+="static_node=uinput"' \
    | sudo tee /etc/udev/rules.d/99-penscroll-uinput.rules >/dev/null
echo uinput | sudo tee /etc/modules-load.d/penscroll-uinput.conf >/dev/null

echo "==> Copiando archivos"
if [[ -f "$SCRIPT" ]] && ! cmp -s "$DIR/penscroll.py" "$SCRIPT"; then
    cp "$SCRIPT" "$SCRIPT.bak"
    echo "    (tu versión anterior queda en $SCRIPT.bak)"
fi
install -Dm755 "$DIR/penscroll.py" "$SCRIPT"
install -Dm644 "$DIR/penscroll.service" "$SERVICIO"
systemctl --user daemon-reload
systemctl --user enable penscroll.service

echo
if id -nG | grep -qw input && [[ -w /dev/uinput ]]; then
    systemctl --user restart penscroll.service
    echo "Listo: penscroll está en marcha."
else
    echo "Listo. REINICIA el ordenador para que se apliquen los permisos;"
    echo "penscroll arrancará solo al iniciar sesión."
fi
echo "Configuración: $SCRIPT (después: systemctl --user restart penscroll)"
