"""
/ideas "Pide una herramienta" (sql/alter_v24: club_sugerencias, club_votos).

- Cualquier cuenta (persona con DNI) sugiere; cada persona vota una vez por idea ("Yo también la quiero").
- Ranking por votos. No se muestra quien sugirio (solo la idea y su fecha).
- El administrador (ADMIN_DNI) cambia el estado: nueva / en desarrollo / disponible, u 'oculta' para retirar
  spam o repetidas (no se muestra).
- Topes: 3 ideas por persona al dia; titulo 5-120 caracteres, detalle hasta 600.
"""
from __future__ import annotations

import logging
import re

from fastapi import APIRouter, Request
from fastapi.responses import HTMLResponse, JSONResponse

from . import db

log = logging.getLogger("club.ideas")
router = APIRouter()

ESTADOS = {"nueva": "Nueva", "en_desarrollo": "En desarrollo", "disponible": "Disponible", "oculta": "Oculta"}
POR_DIA = 3
TX = {
    "titulo": "Pide una herramienta",
    "linea": "Las más pedidas las desarrollamos y las recibes sin costo adicional.",
    "nueva_t": "¿Qué herramienta te ahorraría tiempo?",
    "ph_titulo": "Ej.: Avisarme cuando un cliente cambie a no habido",
    "ph_detalle": "Cuéntanos para qué la usarías (opcional)",
    "enviar": "Enviar mi idea",
    "votar": "Yo también la quiero",
    "votado": "Ya la pediste ✓",
    "votos": "{n} la quieren",
    "voto_1": "1 la quiere",
    "entrar": "Entra a tu cuenta para sugerir y votar",
    "vacio": "Aún no hay ideas. Sé el primero en pedir una.",
    "volver": "Volver al Club",
    "e_titulo": "Escribe tu idea en 5 a 120 caracteres.",
    "e_detalle": "El detalle admite hasta 600 caracteres.",
    "e_tope": "Ya enviaste 3 ideas hoy. Mañana puedes enviar más.",
    "e_sesion": "Entra a tu cuenta para sugerir y votar.",
    "e_cerrado": "Las ideas aún no están abiertas.",
    "e_falla": "No pudimos guardar. Inténtalo otra vez.",
    "gracias": "¡Gracias! Tu idea ya está en la lista.",
}


def _limpio(v, n: int) -> str:
    return re.sub(r"\s+", " ", str(v or "")).strip()[:n + 1]


async def _hay_tablas() -> bool:
    if db.demo_mode() or db._pool is None:
        return False
    try:
        return bool(await db._pool.fetchval(
            "SELECT to_regclass('club_sugerencias') IS NOT NULL AND to_regclass('club_votos') IS NOT NULL"))
    except Exception:
        return False


async def _quien(request: Request) -> tuple[dict | None, bool]:
    """(socio con persona_id o None, es_admin)."""
    from . import club
    s = await club.socio_actual(request)
    if not s or not s.get("persona_id"):
        return None, False
    return s, bool(s.get("admin"))


async def lista(persona_id=None, admin: bool = False) -> list[dict]:
    rows = await db._pool.fetch(
        """SELECT s.id, s.titulo, s.detalle, s.estado, s.creado_en, count(v.persona_id) AS votos,
                  bool_or(v.persona_id = $1::uuid) AS mio
             FROM club_sugerencias s LEFT JOIN club_votos v ON v.sugerencia_id = s.id
            WHERE $2 OR s.estado <> 'oculta'
            GROUP BY s.id
            ORDER BY (s.estado = 'oculta'), count(v.persona_id) DESC, s.creado_en""",
        str(persona_id) if persona_id else None, admin)
    return [dict(r, mio=bool(r["mio"])) for r in rows]


@router.get("/ideas", response_class=HTMLResponse)
async def pagina(request: Request):
    from . import club
    s, admin = await _quien(request)
    abierto = await _hay_tablas()
    ideas = await lista(s["persona_id"] if s else None, admin) if abierto else []
    return club.templates.TemplateResponse(request, "club/ideas.html", {
        "s": s, "admin": admin, "inicio": club.inicio(request), "tx": TX, "estados": ESTADOS, "abierto": abierto,
        "ideas": ideas, "entrar": club.url_entrar("/ideas")}, headers={"Cache-Control": "no-store"})


@router.post("/api/ideas")
async def api_sugerir(payload: dict, request: Request):
    s, _ = await _quien(request)
    if not s:
        return JSONResponse({"ok": False, "error": TX["e_sesion"]}, status_code=401)
    if not await _hay_tablas():
        return JSONResponse({"ok": False, "error": TX["e_cerrado"]}, status_code=409)
    titulo, detalle = _limpio(payload.get("titulo"), 120), _limpio(payload.get("detalle"), 600)
    if not 5 <= len(titulo) <= 120:
        return JSONResponse({"ok": False, "error": TX["e_titulo"]}, status_code=422)
    if len(detalle) > 600:
        return JSONResponse({"ok": False, "error": TX["e_detalle"]}, status_code=422)
    pid = str(s["persona_id"])
    try:
        async with db._pool.acquire() as con, con.transaction():
            await con.execute("SELECT pg_advisory_xact_lock(hashtext('ideas:' || $1))", pid)
            if await con.fetchval("SELECT count(*) FROM club_sugerencias WHERE persona_id = $1::uuid "
                                  "AND creado_en > now() - interval '1 day'", pid) >= POR_DIA:
                return JSONResponse({"ok": False, "error": TX["e_tope"]}, status_code=429)
            nueva = await con.fetchval("INSERT INTO club_sugerencias (persona_id, titulo, detalle) VALUES ($1::uuid, $2, $3) "
                                       "RETURNING id", pid, titulo, detalle or None)
            await con.execute("INSERT INTO club_votos (sugerencia_id, persona_id) VALUES ($1, $2::uuid) ON CONFLICT DO NOTHING",
                              nueva, pid)                 # quien la pide, ya la quiere
    except Exception:
        log.exception("ideas: no pude guardar la sugerencia")
        return JSONResponse({"ok": False, "error": TX["e_falla"]}, status_code=500)
    return JSONResponse({"ok": True, "id": nueva, "mensaje": TX["gracias"]})


@router.post("/api/ideas/{sid}/voto")
async def api_votar(sid: int, request: Request):
    s, _ = await _quien(request)
    if not s:
        return JSONResponse({"ok": False, "error": TX["e_sesion"]}, status_code=401)
    if not await _hay_tablas():
        return JSONResponse({"ok": False, "error": TX["e_cerrado"]}, status_code=409)
    existe = await db._pool.fetchval("SELECT estado FROM club_sugerencias WHERE id = $1", sid)
    if not existe or existe == "oculta":
        return JSONResponse({"ok": False, "error": "Esa idea no existe."}, status_code=404)
    await db._pool.execute("INSERT INTO club_votos (sugerencia_id, persona_id) VALUES ($1, $2::uuid) ON CONFLICT DO NOTHING",
                           sid, str(s["persona_id"]))
    votos = await db._pool.fetchval("SELECT count(*) FROM club_votos WHERE sugerencia_id = $1", sid)
    return JSONResponse({"ok": True, "votos": votos})


@router.post("/api/ideas/{sid}/estado")
async def api_estado(sid: int, payload: dict, request: Request):
    s, admin = await _quien(request)
    if not admin:
        return JSONResponse({"ok": False, "error": "Solo el administrador."}, status_code=403)
    estado = str(payload.get("estado") or "")
    if estado not in ESTADOS:
        return JSONResponse({"ok": False, "error": "Estado no válido."}, status_code=422)
    r = await db._pool.execute("UPDATE club_sugerencias SET estado = $2, estado_en = now(), estado_por = $3::uuid WHERE id = $1",
                               sid, estado, str(s["persona_id"]))
    return JSONResponse({"ok": r.endswith(" 1")})
