"""
Embudo de compra de los planes: ver_plan -> click_activar -> ver_pago -> ya_pague (sql/alter_v24).

- Visitante: id ALEATORIO en la cookie club_vid (1 año, solo de este sitio). No es un dato personal; persona_id
  solo se guarda si habia sesion. Sin la tabla (falta alter_v24) no se registra nada y nada falla.
- ver_plan y click_activar los manda el navegador (portada); ver_pago y ya_pague, el servidor.
- El cuadro al intentar salir de la pagina de pago guarda cada respuesta por separado (cada pregunta se salta).
"""
from __future__ import annotations

import logging
import re
import uuid

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse

from . import db, planes

log = logging.getLogger("club.embudo")
router = APIRouter()

COOKIE_VID = "club_vid"
VID_DIAS = 365
_VID_RE = re.compile(r"^[a-f0-9]{32}$")
EVENTOS = ("ver_plan", "click_activar", "ver_pago", "ya_pague")
DEL_NAVEGADOR = ("ver_plan", "click_activar")
REPETIDO_MIN = 30                       # el mismo evento del navegador, del mismo visitante y plan, cuenta 1 vez cada 30 min
RESPUESTAS = {"frena": ("caro", "no_se", "otra", "mirando"), "clientes": ("1-10", "11-30", "31+"), "paga_otras": ("si", "no")}
_SIN_TABLA = {"aviso": False}


def visitante(request: Request) -> str | None:
    v = request.cookies.get(COOKIE_VID) or getattr(request.state, "vid", None)
    return v if v and _VID_RE.match(v) else None


async def asignar_visitante(request: Request, call_next):
    """Middleware: a toda pagina (GET, no /static ni /api) sin cookie club_vid le da un id aleatorio."""
    nuevo = None
    if request.method == "GET" and not request.url.path.startswith(("/static", "/api")) \
            and not _VID_RE.match(request.cookies.get(COOKIE_VID) or ""):
        nuevo = uuid.uuid4().hex
        request.state.vid = nuevo
    resp = await call_next(request)
    if nuevo and (resp.headers.get("content-type") or "").startswith("text/html"):
        resp.set_cookie(COOKIE_VID, nuevo, max_age=VID_DIAS * 86400, httponly=True, samesite="lax",
                        secure=request.url.scheme == "https", path="/")
    return resp


def _planes_de_pago(datos: dict) -> set[str]:
    return {p["codigo"] for p in datos["planes"] if float(p["precio_mensual"]) > 0}


async def registrar(request: Request, evento: str, plan: str | None, persona_id=None, *, dedup: bool = False) -> bool:
    """Guarda un evento. Nunca rompe la pagina: si falla, solo lo anota en el log."""
    vid = visitante(request)
    if evento not in EVENTOS or not vid or db.demo_mode() or db._pool is None:
        return False
    try:
        if dedup and await db._pool.fetchval(
                "SELECT EXISTS (SELECT 1 FROM club_embudo WHERE visitante = $1 AND evento = $2 AND plan IS NOT DISTINCT FROM $3 "
                "AND creado_en > now() - make_interval(mins => $4))", vid, evento, plan, REPETIDO_MIN):
            return False
        await db._pool.execute("INSERT INTO club_embudo (visitante, persona_id, evento, plan) VALUES ($1, $2::uuid, $3, $4)",
                               vid, str(persona_id) if persona_id else None, evento, plan)
    except Exception as e:                      # tabla sin crear (falta alter_v24) u otra falla: la pagina sigue
        if not _SIN_TABLA["aviso"]:
            log.error("embudo: no pude registrar %s (%s)", evento, e)
            _SIN_TABLA["aviso"] = True
        return False
    return True


async def _persona_id(request: Request):
    from . import club
    s = await club.socio_actual(request)
    return (s or {}).get("persona_id")


@router.post("/api/embudo")
async def api_evento(payload: dict, request: Request):
    """ver_plan / click_activar desde la portada. Plan: uno de pago que exista."""
    evento, plan = str(payload.get("evento") or ""), str(payload.get("plan") or "")
    if evento not in DEL_NAVEGADOR or plan not in _planes_de_pago(await planes.cargar()):
        return JSONResponse({"ok": False}, status_code=422)
    ok = await registrar(request, evento, plan, await _persona_id(request), dedup=True)
    return JSONResponse({"ok": True, "guardado": ok})


@router.post("/api/embudo/encuesta")
async def api_encuesta(payload: dict, request: Request):
    """Una respuesta del cuadro al intentar salir de la pagina de pago."""
    plan, pregunta, respuesta = (str(payload.get(k) or "") for k in ("plan", "pregunta", "respuesta"))
    vid = visitante(request)
    if respuesta not in RESPUESTAS.get(pregunta, ()) or plan not in _planes_de_pago(await planes.cargar()) or not vid:
        return JSONResponse({"ok": False}, status_code=422)
    if db.demo_mode() or db._pool is None:
        return JSONResponse({"ok": True, "guardado": False})
    try:
        await db._pool.execute(
            "INSERT INTO club_encuesta_salida (visitante, persona_id, plan, pregunta, respuesta) VALUES ($1, $2::uuid, $3, $4, $5)",
            vid, (str(p) if (p := await _persona_id(request)) else None), plan, pregunta, respuesta)
    except Exception as e:
        log.error("embudo: no pude guardar la respuesta (%s)", e)
        return JSONResponse({"ok": True, "guardado": False})
    return JSONResponse({"ok": True, "guardado": True})
