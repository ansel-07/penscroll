# penscroll

Desplazamiento (scroll) con el lápiz de una tableta gráfica en Linux, en **cualquier aplicación** y también en **Wayland**.

Es el modo *Pan* clásico de Wacom, que en Wayland no existe: mantienes pulsado un botón del lápiz (o una ExpressKey) y, al mover el lápiz, **arrastras la página** como si la empujaras con la mano. Con esto, el lápiz puede sustituir al ratón por completo.

## Qué hace

| Acción | Resultado |
|---|---|
| Mantener el botón y mover el lápiz | Desplaza la página (la página sigue al lápiz) |
| Pulsación corta del botón, sin mover el lápiz | Clic central (abrir enlace en pestaña nueva, cerrar pestaña…) |
| Soltar el botón | El lápiz vuelve a funcionar con normalidad |

- Funciona flotando sobre la tableta o con la punta apoyada.
- Mientras arrastras, solo se ve un cursor, que sigue al lápiz. Al soltar, no hay saltos.
- No modifica nada del sistema gráfico: lee el lápiz con `evdev` y genera la rueda con un ratón virtual (`uinput`).

## Requisitos

- Linux con **GNOME** (probado en Ubuntu con Wayland).
- Una tableta Wacom reconocida por el kernel (probado con una **Wacom Intuos S, CTL-4100**). Otras tabletas con driver de kernel deberían funcionar igual.
- Python 3 y `python3-evdev` (el instalador lo instala).

## Instalación

```bash
git clone https://github.com/ansel-07/penscroll.git
cd penscroll
./instalar.sh
```

El instalador:

1. Instala `python3-evdev` y `libnotify-bin`.
2. Te añade al grupo `input` y crea una regla de udev para que ese grupo pueda usar `/dev/uinput`.
3. Copia el script a `~/.local/bin/penscroll.py` y el servicio a `~/.config/systemd/user/`.
4. Activa el servicio para que arranque solo al iniciar sesión.

La primera vez hay que **reiniciar el ordenador** para que se apliquen los permisos.

Si reinstalas sobre una versión anterior y la habías modificado, tu copia queda guardada como `~/.local/bin/penscroll.py.bak`.

## Configuración

### 1. Elegir el botón

Ejecuta el siguiente comando, acerca el lápiz a la tableta y pulsa el botón que quieras usar:

```bash
python3 ~/.local/bin/penscroll.py botones
```

Aparecerá su nombre, por ejemplo `BOTON = "BTN_STYLUS2"`. Los botones del lápiz son `BTN_STYLUS` y `BTN_STYLUS2`; las ExpressKeys, `BTN_0` a `BTN_3`.

### 2. Configurar ese botón en GNOME

GNOME recibe la pulsación del botón antes que penscroll, así que el botón no puede hacer nada visible por su cuenta.

- **Botón del lápiz:** en *Settings → Graphics Tablets*, sección del lápiz, asígnale *Assign Keystroke* con una combinación que no haga nada, como `Ctrl+Alt+Shift+P`. No le dejes clic central, derecho, atrás ni adelante. Tampoco uses `Ctrl+Alt+F1`–`F12`, que cambian de consola. Esta opción necesita GNOME 47.4 o posterior.
- **Botón de clic derecho (`BOTON_DERECHO`):** asígnale en GNOME **el mismo atajo inofensivo**, no *Right Mouse Button Click*. El clic derecho lo genera penscroll. Si en GNOME un botón tiene *Right Mouse Button Click* y el otro un atajo, GNOME acaba aplicando el atajo también al primero.
- **ExpressKey:** en *Map Buttons*, déjala en *Application defined*.
- **Xournal++:** si ese botón tenía asignada una herramienta (goma, mano…) en *Edit → Preferences → Stylus*, quítasela.

### 3. Ajustar el script

Toda la configuración está al principio de `~/.local/bin/penscroll.py`:

| Opción | Por defecto | Qué hace |
|---|---|---|
| `BOTON` | `"BTN_STYLUS2"` | Botón que se mantiene pulsado para arrastrar |
| `BOTON_DERECHO` | `"BTN_STYLUS"` | Botón del lápiz con el que penscroll hace clic derecho (`None`: desactivado) |
| `GANANCIA` | `1.0` | Cuánto se desplaza la página por píxel de movimiento |
| `NATURAL` | `True` | `True`: la página sigue al lápiz. `False`: sentido contrario |
| `HORIZONTAL` | `False` | También desplazamiento lateral |
| `CLIC_CENTRAL` | `True` | Pulsación corta = clic central |
| `CLIC_TIEMPO` | `0.6` | Duración máxima (s) de una pulsación para que cuente como clic |
| `CLIC_MOVIMIENTO` | `20` | Movimiento máximo (px) para que cuente como clic |
| `SEGUIR` | `True` | El cursor sigue al lápiz mientras arrastras. `False`: se queda quieto |
| `PANTALLA` | `(1920, 1080)` | Resolución total de la pantalla |
| `MANTENER_ASPECTO` | `None` | `None`: lee *Keep Aspect Ratio* de GNOME. `True` o `False`: lo fuerza |
| `APARCAR_CURSOR` | `True` | Al soltar, lleva el cursor virtual a la esquina inferior derecha |

Después de cambiar algo:

```bash
systemctl --user restart penscroll
```

## Uso diario

El servicio arranca solo. Comandos útiles:

```bash
systemctl --user status penscroll       # ¿está en marcha?
journalctl --user -u penscroll -f       # registro (muestra qué tableta usa)
systemctl --user restart penscroll      # aplicar cambios de configuración
python3 ~/.local/bin/penscroll.py toggle  # desactivar o reactivar temporalmente
```

Si conectas o desconectas la tableta, penscroll la detecta solo.

## Solución de problemas

- **No hace nada.** Mira `journalctl --user -u penscroll -f`. Si pone *Esperando a que se conecte la tableta*, no encuentra el lápiz. Si da error de permisos, ¿has reiniciado tras instalar?
- **Al empezar a arrastrar se pega texto.** Es la selección primaria de Linux, que se pega con el clic central. Desactívala:
  - En Firefox: en `about:config`, pon `middlemouse.paste` a `false`.
  - En apps GTK: `gsettings set org.gnome.desktop.interface gtk-enable-primary-paste false`
- **Va demasiado rápido o demasiado lento.** Ajusta `GANANCIA`.
- **El clic central no se activa.** Sube `CLIC_TIEMPO` o `CLIC_MOVIMIENTO`. Si se te escapan clics al empezar a arrastrar, bájalos.
- **El cursor salta un poco al empezar a arrastrar.** Revisa `PANTALLA` y `MANTENER_ASPECTO`.

## Cómo funciona por dentro

1. penscroll lee el lápiz (y, si hace falta, las ExpressKeys) directamente de `/dev/input/event*`.
2. Al pulsar el botón:
   - Inyecta en el lápiz real una "salida de proximidad", para que GNOME oculte su cursor.
   - Inyecta la "suelta" del botón, para que GNOME no lo vea pulsado.
   - Toma el lápiz en exclusiva (`EVIOCGRAB`).
3. Mientras arrastras, un dispositivo virtual de `uinput` (puntero absoluto con rueda de alta resolución) se coloca donde está el lápiz, usando el mismo mapeo que GNOME, incluido *Keep Aspect Ratio*. Ese dispositivo genera los eventos de rueda.
4. Al soltar:
   - Libera el lápiz y se lo devuelve a GNOME en su posición actual.
   - Aparca el cursor virtual en la esquina inferior derecha.
   - Si la pulsación fue corta, envía antes un clic central.

## Seguridad

Para leer el lápiz, tu usuario pasa a estar en el grupo `input`. Eso permite que cualquier programa que ejecutes pueda leer también el teclado. En un ordenador personal es lo normal en herramientas de este tipo, pero conviene saberlo.

## Desinstalación

```bash
./desinstalar.sh             # quita el script y el servicio
./desinstalar.sh --permisos  # además, quita la regla de udev y el grupo input
```
