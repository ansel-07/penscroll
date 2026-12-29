#!/usr/bin/env python3
"""
penscroll: desplazamiento (scroll) con el lápiz de una tableta gráfica, en
cualquier aplicación (también en Wayland). Es el modo "Pan" clásico de Wacom:
mantienes pulsado un botón (del lápiz o una ExpressKey) y "arrastras" la página
moviendo el lápiz. Una pulsación corta del botón hace clic central.

Uso:
    penscroll.py            arranca el demonio (lo hace el servicio de systemd)
    penscroll.py botones    muestra el nombre de cada botón al pulsarlo
    penscroll.py toggle     activa / desactiva el desplazamiento

Cómo funciona:
  - Lee el lápiz y las ExpressKeys directamente de los dispositivos (evdev).
  - Al pulsar el botón elegido, el lápiz "se retira" de GNOME (su cursor
    desaparece) y un cursor virtual (uinput) aparece justo donde estaba el
    lápiz, lo sigue y genera los eventos de rueda.
  - Al soltar, el lápiz vuelve a GNOME en su posición actual y el cursor
    virtual se aparca en la esquina inferior derecha, fuera de la vista.
  - En GNOME, si el botón es una ExpressKey, déjala sin asignar ("Application
    defined"); si es un botón del lápiz, asígnale un atajo de teclado que no
    haga nada (no clic central, derecho, atrás ni adelante).
"""

import os
import select
import signal
import subprocess
import sys
import time

import evdev
from evdev import AbsInfo, UInput
from evdev import ecodes as e

# ------------------------------- Configuración -------------------------------
BOTON = "BTN_STYLUS2"  # botón que se mantiene pulsado: una ExpressKey (BTN_0..BTN_3)
                       # o un botón del lápiz (BTN_STYLUS, BTN_STYLUS2). Ver: penscroll.py botones
BOTON_DERECHO = "BTN_STYLUS"  # botón del lápiz con el que penscroll hace clic derecho
                       # (None: desactivado). Evita un fallo de GNOME al asignar
                       # "Right Mouse Button Click" a un botón cuando el otro tiene atajo.
GANANCIA = 1.0        # rueda por píxel de movimiento (120 = un "clic" de rueda)
NATURAL = True         # True: la página sigue al lápiz, como si la arrastraras
HORIZONTAL = False     # True: también desplazamiento lateral
CLIC_CENTRAL = True    # una pulsación corta y sin mover el lápiz hace clic central
CLIC_TIEMPO = 0.6      # duración máxima (s) de esa pulsación
CLIC_MOVIMIENTO = 20   # movimiento máximo (píxeles) para que cuente como clic
SEGUIR = True          # True: el cursor sigue al lápiz mientras arrastras (sin salto al soltar)
                       # False: el cursor se queda quieto donde pulsaste
PANTALLA = (1920, 1080)  # resolución total de la pantalla (para el mapeo)
MANTENER_ASPECTO = None  # None: lo lee de GNOME; True/False: forzarlo
APARCAR_CURSOR = True  # al terminar, lleva el cursor virtual a la esquina
ACTIVO_AL_INICIO = True
NOTIFICAR = True       # notificación al activar / desactivar con toggle
# -----------------------------------------------------------------------------

PIDFILE = os.path.join(os.environ.get("XDG_RUNTIME_DIR", "/tmp"), "penscroll.pid")
ESCALA = 65535         # resolución del puntero virtual


class Estado:
    activo = ACTIVO_AL_INICIO
    cambio_pedido = False


def notificar(texto):
    if not NOTIFICAR:
        return
    try:
        subprocess.run(
            ["notify-send", "-a", "penscroll", "-t", "1200", "-i", "input-tablet",
             "-h", "string:x-canonical-private-synchronous:penscroll",
             "Scroll con lápiz", texto],
            timeout=3, check=False,
        )
    except (FileNotFoundError, subprocess.TimeoutExpired):
        pass


def procesar_cambio():
    if Estado.cambio_pedido:
        Estado.cambio_pedido = False
        Estado.activo = not Estado.activo
        notificar("Activado" if Estado.activo else "Desactivado")


def limitar(v, lo=0.0, hi=1.0):
    return max(lo, min(hi, v))


def mantener_aspecto(lapiz):
    if MANTENER_ASPECTO is not None:
        return MANTENER_ASPECTO
    ruta = (f"/org/gnome/desktop/peripherals/tablets/"
            f"{lapiz.info.vendor:04x}:{lapiz.info.product:04x}/")
    try:
        r = subprocess.run(
            ["gsettings", "get", f"org.gnome.desktop.peripherals.tablet:{ruta}", "keep-aspect"],
            capture_output=True, text=True, timeout=3)
        return r.stdout.strip() == "true"
    except (FileNotFoundError, subprocess.TimeoutExpired):
        return False


class Mapa:
    """Convierte coordenadas crudas del lápiz en fracciones de pantalla, igual
    que GNOME: con "Keep Aspect Ratio" se usa la parte superior izquierda de la
    tableta y el resto queda fuera (valores > 1)."""

    def __init__(self, lapiz):
        self.ax, self.ay = lapiz.absinfo(e.ABS_X), lapiz.absinfo(e.ABS_Y)
        self.fx = self.fy = 1.0
        if mantener_aspecto(lapiz):
            ancho = (self.ax.max - self.ax.min) / (self.ax.resolution or 1)
            alto = (self.ay.max - self.ay.min) / (self.ay.resolution or 1)
            r = (ancho / alto) / (PANTALLA[0] / PANTALLA[1])
            if r > 1:
                self.fx = r
            else:
                self.fy = 1 / r

    def __call__(self, rx, ry):
        tx = (rx - self.ax.min) / (self.ax.max - self.ax.min)
        ty = (ry - self.ay.min) / (self.ay.max - self.ay.min)
        return tx * self.fx, ty * self.fy


def dispositivos():
    for ruta in evdev.list_devices():
        try:
            yield evdev.InputDevice(ruta)
        except OSError:
            continue


def buscar_lapiz():
    for disp in dispositivos():
        caps = disp.capabilities()
        teclas = caps.get(e.EV_KEY, [])
        ejes = dict(caps.get(e.EV_ABS, []))
        if (e.BTN_TOOL_PEN in teclas and e.ABS_X in ejes
                and e.ABS_Y in ejes and e.ABS_PRESSURE in ejes):
            return disp
        disp.close()
    return None


def buscar_pad(lapiz=None):
    for disp in dispositivos():
        teclas = disp.capabilities().get(e.EV_KEY, [])
        mismo = lapiz is None or (disp.info.vendor == lapiz.info.vendor
                                  and disp.info.product == lapiz.info.product)
        if mismo and e.BTN_0 in teclas and e.BTN_TOOL_PEN not in teclas:
            return disp
        disp.close()
    return None


def crear_puntero_virtual():
    caps = {
        e.EV_KEY: [e.BTN_LEFT, e.BTN_RIGHT, e.BTN_MIDDLE],
        e.EV_REL: [e.REL_WHEEL, e.REL_WHEEL_HI_RES,
                   e.REL_HWHEEL, e.REL_HWHEEL_HI_RES],
        e.EV_ABS: [(e.ABS_X, AbsInfo(0, 0, ESCALA, 0, 0, 0)),
                   (e.ABS_Y, AbsInfo(0, 0, ESCALA, 0, 0, 0))],
    }
    return UInput(caps, name="penscroll (puntero virtual)")


def mover(ui, px, py):
    ui.write(e.EV_ABS, e.ABS_X, int(limitar(px) * ESCALA))
    ui.write(e.EV_ABS, e.ABS_Y, int(limitar(py) * ESCALA))


def inyectar_proximidad(lapiz, valor):
    """Inyecta en el dispositivo real un cambio de proximidad del lápiz, para
    que GNOME crea que se ha alejado (0) o que vuelve (1)."""
    lapiz.write(e.EV_KEY, e.BTN_TOOL_PEN, valor)
    lapiz.write(e.EV_SYN, e.SYN_REPORT, 0)


BOTONES_LAPIZ = {e.BTN_STYLUS, e.BTN_STYLUS2, getattr(e, "BTN_STYLUS3", -1)}


def empezar(lapiz, boton_lapiz, pendientes):
    """Devuelve cuántos "alejamientos" inyectados nos llegarán y hay que ignorar.
    En `pendientes` anota los valores de posición inyectados, para ignorarlos."""
    # Antes de retirarlo, lleva el cursor del lápiz a la esquina inferior
    # derecha: es donde GNOME lo recuerda y donde lo muestra un instante al
    # devolvérselo, así que ese instante queda fuera de la vista.
    for codigo in (e.ABS_X, e.ABS_Y):
        info = lapiz.absinfo(codigo)
        if info.value != info.max:
            lapiz.write(e.EV_ABS, codigo, info.max)
            pendientes[codigo] = info.max
    lapiz.write(e.EV_SYN, e.SYN_REPORT, 0)
    if boton_lapiz is not None:     # GNOME ve el botón soltado enseguida
        lapiz.write(e.EV_KEY, boton_lapiz, 0)
    inyectar_proximidad(lapiz, 0)   # GNOME oculta el cursor del lápiz
    lapiz.grab()                    # y deja de recibir sus eventos
    return 1


def valor_distinto(info, v):
    """Un valor lo bastante lejos de v como para que el kernel no lo filtre."""
    d = 2 * info.fuzz + 8
    return v - d if v + d > info.max else v + d


def terminar(lapiz, ui, sigue_cerca, rx, ry, pendientes):
    lapiz.ungrab()
    ignorar = 0
    if sigue_cerca:
        # Devuelve el lápiz a GNOME ya en su posición actual (GNOME no ha visto
        # los movimientos durante el arrastre). El kernel descarta valores
        # repetidos, así que primero se manda uno distinto y luego el real.
        lapiz.write(e.EV_KEY, e.BTN_TOOL_PEN, 0)
        for codigo, v in ((e.ABS_X, rx), (e.ABS_Y, ry)):
            otro = valor_distinto(lapiz.absinfo(codigo), v)
            lapiz.write(e.EV_ABS, codigo, otro)
            pendientes[codigo] = otro
        lapiz.write(e.EV_SYN, e.SYN_REPORT, 0)
        lapiz.write(e.EV_KEY, e.BTN_TOOL_PEN, 1)
        lapiz.write(e.EV_ABS, e.ABS_X, rx)
        lapiz.write(e.EV_ABS, e.ABS_Y, ry)
        lapiz.write(e.EV_SYN, e.SYN_REPORT, 0)
        ignorar = 1
    if APARCAR_CURSOR:
        mover(ui, 1.0, 1.0)
        ui.syn()
    return ignorar


class Rueda:
    """Acumula desplazamiento en unidades hi-res y emite también la rueda clásica."""

    def __init__(self, alta, baja):
        self.alta, self.baja = alta, baja
        self.acum, self.resto = 0.0, 0

    def mover(self, ui, cantidad):
        self.acum += cantidad
        n = int(self.acum)
        if not n:
            return False
        self.acum -= n
        ui.write(e.EV_REL, self.alta, n)
        self.resto += n
        clics = int(self.resto / 120)
        if clics:
            ui.write(e.EV_REL, self.baja, clics)
            self.resto -= clics * 120
        return True


def bucle(lapiz, pad, ui):
    mapa = Mapa(lapiz)
    codigo_boton = e.ecodes[BOTON]
    codigo_derecho = e.ecodes[BOTON_DERECHO] if BOTON_DERECHO else None
    en_lapiz = codigo_boton in BOTONES_LAPIZ
    origen = lapiz if en_lapiz else pad
    rx, ry = lapiz.absinfo(e.ABS_X).value, lapiz.absinfo(e.ABS_Y).value
    cerca = e.BTN_TOOL_PEN in lapiz.active_keys()
    boton = codigo_boton in origen.active_keys()
    arrastrando = False
    ignorar = 0                            # "alejamientos" inyectados por nosotros
    ignorar_boton = 0                      # sueltas del botón inyectadas por nosotros
    pendientes = {}                        # posiciones inyectadas por nosotros
    fds = [lapiz.fd] + ([] if en_lapiz else [pad.fd])
    previo = (0.0, 0.0)
    vertical = Rueda(e.REL_WHEEL_HI_RES, e.REL_WHEEL)
    lateral = Rueda(e.REL_HWHEEL_HI_RES, e.REL_HWHEEL)
    signo = 1 if NATURAL else -1

    try:
        while True:
            listos, _, _ = select.select(fds, [], [], 0.2)
            for disp in (lapiz, pad):
                if disp is None or disp.fd not in listos:
                    continue
                try:
                    for ev in disp.read():
                        if disp is origen and ev.type == e.EV_KEY and ev.code == codigo_boton:
                            if ev.value == 0 and ignorar_boton:
                                ignorar_boton -= 1
                                continue
                            boton = bool(ev.value)
                        elif disp is pad:
                            pass
                        elif ev.type == e.EV_ABS:
                            if pendientes.get(ev.code) == ev.value:
                                del pendientes[ev.code]
                                continue
                            if ev.code == e.ABS_X:
                                rx = ev.value
                            elif ev.code == e.ABS_Y:
                                ry = ev.value
                        elif ev.type == e.EV_KEY and ev.code == codigo_derecho:
                            # Clic derecho con el puntero virtual, donde está el lápiz.
                            if ev.value == 1:
                                if not arrastrando:
                                    mover(ui, *mapa(rx, ry))
                                ui.write(e.EV_KEY, e.BTN_RIGHT, 1)
                                ui.syn()
                            elif ev.value == 0:
                                ui.write(e.EV_KEY, e.BTN_RIGHT, 0)
                                ui.syn()
                                if APARCAR_CURSOR and not arrastrando:
                                    mover(ui, 1.0, 1.0)
                                    ui.syn()
                        elif ev.type == e.EV_KEY and ev.code == e.BTN_TOOL_PEN:
                            if ev.value == 0 and ignorar:
                                ignorar -= 1
                                continue
                            cerca = bool(ev.value)
                except BlockingIOError:
                    pass  # nada que leer; si se desconecta, OSError sale fuera

            procesar_cambio()
            quiere = Estado.activo and boton and cerca

            if quiere and not arrastrando:
                ignorar += empezar(lapiz, codigo_boton if en_lapiz else None, pendientes)
                if en_lapiz:
                    ignorar_boton += 1
                arrastrando = True
                inicio, recorrido = time.monotonic(), 0.0
                previo = mapa(rx, ry)
                mover(ui, *previo)         # el cursor aparece donde estaba el lápiz
                ui.syn()
                vertical.acum = lateral.acum = 0.0
                continue
            if not quiere:
                if arrastrando:
                    if (CLIC_CENTRAL and not boton and cerca
                            and time.monotonic() - inicio <= CLIC_TIEMPO
                            and recorrido <= CLIC_MOVIMIENTO):
                        mover(ui, *mapa(rx, ry))   # clic central donde está el lápiz
                        ui.write(e.EV_KEY, e.BTN_MIDDLE, 1)
                        ui.syn()
                        ui.write(e.EV_KEY, e.BTN_MIDDLE, 0)
                        ui.syn()
                    ignorar += terminar(lapiz, ui, cerca, rx, ry, pendientes)
                    arrastrando = False
                continue

            sx, sy = mapa(rx, ry)
            dx = (sx - previo[0]) * PANTALLA[0]
            dy = (sy - previo[1]) * PANTALLA[1]
            previo = (sx, sy)
            recorrido += abs(dx) + abs(dy)
            if SEGUIR and (dx or dy):
                mover(ui, sx, sy)
            hubo = vertical.mover(ui, signo * dy * GANANCIA)
            if HORIZONTAL:
                hubo |= lateral.mover(ui, -signo * dx * GANANCIA)
            if hubo or (SEGUIR and (dx or dy)):
                ui.syn()
    finally:
        if arrastrando:
            try:
                terminar(lapiz, ui, cerca, rx, ry, pendientes)
            except OSError:
                pass


def ya_en_marcha():
    try:
        pid = int(open(PIDFILE).read())
        os.kill(pid, 0)
        return pid != os.getpid()
    except (FileNotFoundError, ValueError, ProcessLookupError, PermissionError):
        return False


def demonio():
    if ya_en_marcha():
        sys.exit("penscroll ya está en marcha")

    def pedir_cambio(*_):
        Estado.cambio_pedido = True

    signal.signal(signal.SIGUSR1, pedir_cambio)
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))
    with open(PIDFILE, "w") as f:
        f.write(str(os.getpid()))

    ui = crear_puntero_virtual()
    avisado = False
    try:
        while True:
            necesita_pad = e.ecodes[BOTON] not in BOTONES_LAPIZ
            lapiz = buscar_lapiz()
            pad = buscar_pad(lapiz) if lapiz and necesita_pad else None
            if lapiz is None or (necesita_pad and pad is None):
                for d in (lapiz, pad):
                    if d:
                        d.close()
                if not avisado:
                    print("Esperando a que se conecte la tableta...", flush=True)
                    avisado = True
                procesar_cambio()
                time.sleep(1)
                continue
            print(f"Usando: {lapiz.name} ({lapiz.path}), botón {BOTON}", flush=True)
            avisado = False
            try:
                bucle(lapiz, pad, ui)
            except OSError:
                print("Tableta desconectada", flush=True)
            finally:
                for d in (lapiz, pad):
                    try:
                        if d:
                            d.close()
                    except OSError:
                        pass
    finally:
        ui.close()
        try:
            os.remove(PIDFILE)
        except FileNotFoundError:
            pass


def mostrar_botones():
    lapiz = buscar_lapiz()
    pad = buscar_pad(lapiz) if lapiz else None
    disps = [d for d in (lapiz, pad) if d]
    if not disps:
        sys.exit("No encuentro la tableta. ¿Está conectada?")
    interesan = BOTONES_LAPIZ | {e.BTN_0, e.BTN_1, e.BTN_2, e.BTN_3}
    print("Pulsa una ExpressKey o un botón del lápiz (con el lápiz cerca). Ctrl+C para salir")
    try:
        while True:
            listos, _, _ = select.select([d.fd for d in disps], [], [])
            for d in disps:
                if d.fd not in listos:
                    continue
                for ev in d.read():
                    if ev.type == e.EV_KEY and ev.value == 1 and ev.code in interesan:
                        nombre = e.BTN.get(ev.code, ev.code)
                        if isinstance(nombre, (list, tuple)):
                            nombre = next((n for n in nombre if n[4:].isdigit()), nombre[0])
                        print(f'  BOTON = "{nombre}"')
    except KeyboardInterrupt:
        pass


def toggle():
    try:
        pid = int(open(PIDFILE).read())
        os.kill(pid, signal.SIGUSR1)
    except (FileNotFoundError, ValueError, ProcessLookupError):
        notificar("No está en marcha (systemctl --user start penscroll)")
        sys.exit(1)


if __name__ == "__main__":
    orden = sys.argv[1] if len(sys.argv) > 1 else None
    if orden == "toggle":
        toggle()
    elif orden == "botones":
        mostrar_botones()
    elif orden:
        sys.exit(__doc__)
    else:
        demonio()
