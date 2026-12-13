"""
Tope de intentos por IP y por documento (DNI o RUC), para que nadie pruebe a la fuerza en el
registro con DNI (/api/id/registro) ni en el reingreso con RUC y correo (/api/club/reingresar).

Cada puerta lleva dos cuentas en una ventana de 15 minutos: una por IP y otra por documento. Al
llegar al tope de cualquiera, la puerta responde "espera" sin procesar nada mas. La cuenta por
documento frena a quien cambia de IP; la cuenta por IP, a quien cambia de documento.

Vive en la memoria del servidor (como el tope del paso 1 del ingreso): no necesita tablas. Se
reinicia con cada despliegue y cada replica lleva la suya; hoy el Club corre en un solo proceso.

La IP sale de app/red.py (X-Real-IP de Railway; nunca X-Forwarded-For).
"""
from __future__ import annotations

import time
from collections import deque

VENTANA_MIN = 15
MAX_CLAVES = 20000                       # memoria acotada: pasado esto se sueltan las cuentas mas viejas


def _reloj() -> float:                   # aparte para que los ensayos puedan adelantar el tiempo
    return time.monotonic()


class Tope:
    """Cuenta sucesos por clave en una ventana movil. `lleno` = ya llego al maximo."""

    def __init__(self, maximo: int, ventana_s: float = VENTANA_MIN * 60, reloj=None):
        self.maximo, self.ventana_s = maximo, ventana_s
        self._reloj = reloj or (lambda: _reloj())
        self._t: dict[str, deque] = {}

    def _vivos(self, clave: str, ahora: float):
        d = self._t.get(clave)
        if d is None:
            return None
        while d and ahora - d[0] >= self.ventana_s:
            d.popleft()
        if not d:
            del self._t[clave]
            return None
        return d

    def lleno(self, clave: str | None) -> bool:
        if not clave:
            return False
        d = self._vivos(clave, self._reloj())
        return d is not None and len(d) >= self.maximo

    def anotar(self, clave: str | None) -> None:
        if not clave:
            return
        ahora = self._reloj()
        d = self._vivos(clave, ahora)
        if d is None:
            if len(self._t) >= MAX_CLAVES:
                self._podar(ahora)
            d = self._t[clave] = deque()
        d.append(ahora)

    def _podar(self, ahora: float) -> None:
        for k in list(self._t):
            self._vivos(k, ahora)
        if len(self._t) >= MAX_CLAVES:                      # siguen todas vivas: fuera la mitad mas antigua
            for k in sorted(self._t, key=lambda k: self._t[k][-1])[:len(self._t) // 2]:
                del self._t[k]

    def vaciar(self) -> None:
        self._t.clear()


class Puerta:
    """Los dos topes de una puerta: por IP y por documento."""

    def __init__(self, por_ip: int, por_doc: int, reloj=None):
        self.ip, self.doc = Tope(por_ip, reloj=reloj), Tope(por_doc, reloj=reloj)

    def llena(self, ip: str | None, doc: str | None) -> bool:
        return self.ip.lleno(ip) or self.doc.lleno(doc)

    def anotar(self, ip: str | None, doc: str | None) -> None:
        self.ip.anotar(ip)
        self.doc.anotar(doc)

    def vaciar(self) -> None:
        self.ip.vaciar()
        self.doc.vaciar()


# Registro con DNI: cuenta TODOS los intentos (cada uno puede costar una consulta a RENIEC).
# Por IP son 30: varias personas pueden registrarse a la vez desde una misma red (un evento, una oficina).
REGISTRO = Puerta(por_ip=30, por_doc=5)
# Reingreso con RUC + correo: cuenta solo los fallidos (adivinar el correo de un RUC).
REINGRESO = Puerta(por_ip=10, por_doc=5)


def mensaje(whatsapp: str) -> str:
    w = "".join(c for c in str(whatsapp or "") if c.isdigit())
    wa = f", o escríbenos al {w[:3]} {w[3:6]} {w[6:]}" if len(w) == 9 else ""
    return f"Hiciste varios intentos seguidos. Espera {VENTANA_MIN} minutos y vuelve a intentarlo{wa}."
