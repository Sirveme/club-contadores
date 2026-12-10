"""
Cobro automatico de los planes con PagoOK (https://pagook.pro/api/v1), como en MITA.

El socio elige plan y escribe "Apellidos y Nombres" del titular de su Yape/Plin; al pulsar "Ya pague", el Club
busca en PagoOK un pago por el MONTO ESPERADO, recibido en los ultimos segundos (PAGOOK_VENTANA_SEG, 120 por
defecto) y a nombre de esa persona. Con UNA sola coincidencia, reclama ese pago (atomico en PagoOK) y activa el
plan sin que nadie intervenga. Con 0 o con 2 o mas coincidencias (o si PagoOK no responde), no se activa nada:
el aviso queda en la cola manual de /panel/suscripciones, como siempre.

Arriba, logica pura sin red ni base (se prueba sola): normalizar y emparejar nombres, y elegir el pago.
Abajo, el cliente HTTP y el orquestador.

Reglas que NO se pueden saltar:
- La llave (PAGOOK_API_KEY) vive solo en el servidor; no se escribe en logs ni se manda al navegador.
- PagoOK responde 200 si el MISMO reclamante repite el reclamo de un pago. Por eso la unicidad de
  "un pago, una sola activacion" la garantiza ESTA base: club_pago_solicitud.pagook_pago_id es UNICO
  (sql/alter_v22_pagook.sql) y se reserva ANTES de reclamar.
- El monto exacto y el nombre son los dos candados; el monto es el del plan que el Club mostro (con su precio
  congelado), nunca uno que mande el navegador.
- Esta llave debe ser PROPIA del Club (no la de alerta.pe): si comparten llave, un pago reclamado por alerta.pe
  parecera "reclamado por mi" aqui. Ver docs/COBRO-PAGOOK.md.
"""
from __future__ import annotations

import asyncio
import logging
import os
import re
import unicodedata
from datetime import datetime, timedelta, timezone
from decimal import Decimal

import httpx

log = logging.getLogger("club.pagook")

BASE_URL = os.getenv("PAGOOK_BASE_URL", "https://pagook.pro/api/v1").rstrip("/")
TIMEOUT = float(os.getenv("PAGOOK_TIMEOUT", "8") or 8)
VENTANA_SEG = int(os.getenv("PAGOOK_VENTANA_SEG", "120") or 120)       # cuanto atras se busca el pago
ADELANTO_SEG = 30                                                       # tolerancia por relojes distintos
REINTENTOS = int(os.getenv("PAGOOK_REINTENTOS", "3") or 3)             # el aviso del banco puede tardar unos segundos
ESPERA_SEG = float(os.getenv("PAGOOK_ESPERA_SEG", "3") or 3)
ABIERTO = os.getenv("CLUB_PAGOOK_ABIERTO", "1").strip() == "1"          # 0 = todo va a la cola manual
UTC = timezone.utc


# =============================================================================================
# LOGICA PURA
# =============================================================================================
_RUIDO = re.compile(r"[^a-z\s]")
_PARTICULAS = {"de", "del", "la", "las", "los", "y", "e"}


def tokens(nombre) -> list[str]:
    """'  DUILIO César  Restuccia-Eslava ' -> ['duilio','cesar','restuccia','eslava']. Sin tildes ni mayusculas
    ni signos; las particulas (de, del, la...) no cuentan; un asterisco o puntos suspensivos quedan como marca de
    nombre truncado ('Duil*')."""
    t = unicodedata.normalize("NFD", str(nombre or "")).encode("ascii", "ignore").decode().lower()
    t = t.replace("*", "* ").replace("…", "* ").replace("-", " ")
    out = []
    for w in t.split():
        trunc = w.endswith("*")
        w = _RUIDO.sub("", w)
        if not w or w in _PARTICULAS:
            continue
        out.append(w + ("*" if trunc else ""))
    return out


def _coincide(corto: str, completo: str) -> bool:
    """Un token de PagoOK contra uno del titular declarado: igual, inicial ('R' o 'R.') o truncado ('Restu*')."""
    if corto.endswith("*"):
        base = corto[:-1]
        return len(base) >= 2 and completo.startswith(base)
    if len(corto) == 1:
        return completo.startswith(corto)
    return corto == completo


def nombres_coinciden(declarado, de_pagook) -> bool:
    """True si el nombre que escribio el socio y el que muestra PagoOK son la MISMA persona.

    Tolerante: sin tildes ni mayusculas, orden indistinto ('Restuccia Eslava Duilio Cesar' = 'Duilio Restuccia'),
    y el lado mas corto puede traer solo nombre + primer apellido (Yape) o iniciales/truncados. Exige que TODAS las
    palabras del lado mas corto aparezcan en el otro y que sean al menos dos: un solo nombre no identifica a nadie."""
    a, b = tokens(declarado), tokens(de_pagook)
    if len(a) < 2 or len(b) < 2:
        return False
    corto, largo = (a, b) if len(a) <= len(b) else (b, a)
    libres = list(largo)
    for t in corto:
        hallado = next((x for x in libres if _coincide(t, x) or _coincide(x, t)), None)
        if hallado is None:
            return False
        libres.remove(hallado)                  # cada palabra del otro lado se usa una sola vez
    return True


def a_decimal(v) -> Decimal | None:
    try:
        return Decimal(str(v)).quantize(Decimal("0.01"))
    except Exception:
        return None


def hora_pago(p: dict) -> datetime | None:
    """PagoOK entrega `hora` en UTC sin zona ('2026-12-10T14:03:21'): la devolvemos con zona."""
    h = str(p.get("hora") or "")
    if not h:
        return None
    try:
        d = datetime.fromisoformat(h.replace("Z", "+00:00"))
    except ValueError:
        return None
    return d if d.tzinfo else d.replace(tzinfo=UTC)


def elegir(pagos: list[dict], *, monto: Decimal, titular: str, ahora: datetime,
           ventana: int = VENTANA_SEG) -> tuple[str, list[dict]]:
    """De los pagos que devolvio PagoOK, los que sirven para ESTE socio, con el veredicto:
       'uno'     exactamente un pago: monto exacto, dentro de la ventana y a nombre del titular -> se reclama.
       'ninguno' ninguno cumple -> cola manual.
       'varios'  dos o mas cumplen (o un mismo nombre pago dos veces el mismo monto) -> cola manual: no se adivina."""
    desde, hasta = ahora - timedelta(seconds=ventana), ahora + timedelta(seconds=ADELANTO_SEG)
    buenos = []
    for p in pagos:
        m = a_decimal(p.get("monto"))
        h = hora_pago(p)
        if m is None or h is None or m != monto.quantize(Decimal("0.01")) or not (desde <= h <= hasta):
            continue
        if p.get("banco") not in (None, "yape", "plin"):     # solo billeteras: una transferencia no se reclama sola
            continue
        if nombres_coinciden(titular, p.get("nombre")):
            buenos.append(p)
    return ("ninguno" if not buenos else "uno" if len(buenos) == 1 else "varios"), buenos


# =============================================================================================
# CLIENTE (backend a backend)
# =============================================================================================
def configurado() -> bool:
    return ABIERTO and bool(os.getenv("PAGOOK_API_KEY", "").strip())


def _headers() -> dict:
    return {"X-API-Key": os.getenv("PAGOOK_API_KEY", "").strip(), "Accept": "application/json"}


def _naive_utc(d: datetime) -> str:
    return d.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%S")


async def listar(monto: Decimal, desde: datetime, hasta: datetime, cliente: httpx.AsyncClient | None = None) -> dict:
    """GET /pagos del monto y la ventana. -> {ok, pagos} | {ok False, error}. Nunca lanza."""
    if not configurado():
        return {"ok": False, "error": "sin_llave"}
    params = {"monto": f"{monto:.2f}", "desde": _naive_utc(desde), "hasta": _naive_utc(hasta), "limit": 50}
    try:
        async with (cliente or httpx.AsyncClient(timeout=TIMEOUT)) as c:
            r = await c.get(f"{BASE_URL}/pagos", params=params, headers=_headers())
        if r.status_code != 200:
            log.warning("pagook listar: HTTP %s", r.status_code)
            return {"ok": False, "error": f"http_{r.status_code}"}
        return {"ok": True, "pagos": list(r.json().get("pagos") or [])}
    except httpx.TimeoutException:
        return {"ok": False, "error": "timeout"}
    except Exception as e:                                   # red caida, JSON raro: nunca con la llave ni con datos
        log.warning("pagook listar: %s", type(e).__name__)
        return {"ok": False, "error": "red"}


async def reclamar(pago_id, cliente: httpx.AsyncClient | None = None) -> dict:
    """POST /pagos/{id}/reclamar. -> {ok True} | {ok False, ya_reclamado True} | {ok False, error}. Nunca lanza."""
    if not configurado():
        return {"ok": False, "error": "sin_llave"}
    try:
        async with (cliente or httpx.AsyncClient(timeout=TIMEOUT)) as c:
            r = await c.post(f"{BASE_URL}/pagos/{pago_id}/reclamar", headers=_headers())
        if r.status_code == 200:
            return {"ok": True}
        if r.status_code in (404, 409):
            return {"ok": False, "ya_reclamado": r.status_code == 409, "error": f"http_{r.status_code}"}
        log.warning("pagook reclamar: HTTP %s", r.status_code)
        return {"ok": False, "error": f"http_{r.status_code}"}
    except httpx.TimeoutException:
        return {"ok": False, "error": "timeout"}
    except Exception as e:
        log.warning("pagook reclamar: %s", type(e).__name__)
        return {"ok": False, "error": "red"}


async def buscar(monto: Decimal, titular: str, *, ahora_fn=lambda: datetime.now(UTC), dormir=asyncio.sleep,
                 listar_fn=None) -> tuple[str, list[dict], str]:
    """Busca el pago del socio, con unos reintentos porque el aviso del banco puede tardar segundos.
    -> (veredicto, pagos, motivo). motivo: '' | 'sin_llave' | 'timeout' | 'red' | 'http_xxx'."""
    listar_fn = listar_fn or listar
    motivo = ""
    for intento in range(max(1, REINTENTOS)):
        ahora = ahora_fn()
        r = await listar_fn(monto, ahora - timedelta(seconds=VENTANA_SEG + ADELANTO_SEG), ahora + timedelta(seconds=ADELANTO_SEG))
        if r["ok"]:
            veredicto, buenos = elegir(r["pagos"], monto=monto, titular=titular, ahora=ahora)
            if veredicto != "ninguno":
                return veredicto, buenos, ""
            motivo = ""
        else:
            motivo = r["error"]
            if motivo == "sin_llave":
                break
        if intento + 1 < max(1, REINTENTOS):
            await dormir(ESPERA_SEG)
    return "ninguno", [], motivo
