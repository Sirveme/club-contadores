"""
Integración con alerta.pe: el plan del Club fija cuántos RUC (clientes del buzón) puede vigilar
el estudio del socio allá. Tablas: sql/alter_v25_alerta.sql.

Idea: alerta.pe guarda el cupo y sus fechas y los aplica sola. El Club solo AVISA cuando algo
cambia (activar, renovar, anular) y una vez al día reenvía el estado de todos (reconciliación).

- Llave compartida: CLUB_ALERTA_KEY (y CLUB_ALERTA_KEY_ANTERIOR mientras se rota). Cada pedido
  lleva fecha y firma HMAC-SHA256 de "fecha\\nMETODO\\nruta\\nsha256(cuerpo)"; se compara en
  tiempo constante y se rechaza con más de 5 minutos de diferencia. SIN la variable, todo esto
  está apagado: el botón no aparece, /api/alerta/* responde 404 y el buzón se anota a mano.
- Vinculación: NO es por DNI solo. /mi-plan genera un código de un solo uso (15 min; aquí se
  guarda su hash) y manda al socio a alerta.pe. Allá, al confirmar, alerta.pe lo canjea contra
  POST /api/alerta/canjear, que lo acepta solo si el DNI de la cuenta de alerta.pe es el de la
  persona del Club que generó el código.
- Avisos: cola en base (club_alerta_cola). Una fila = "esta persona cambió"; al enviar se manda
  el estado de ESE momento, con un número de versión creciente (allá se ignoran los viejos).
  Reintentos con espera creciente. El proceso corre dentro de la app, con un candado de
  Postgres para que una sola copia lo haga.
- Uso real: GET {alerta}/api/club/uso (firmado), con caché de 5 minutos en club_alerta_vinculo.

Por estas rutas no pasa ninguna Clave SOL, y los logs llevan solo ids y códigos de estado.
"""
from __future__ import annotations

import asyncio
import hashlib
import hmac
import json
import logging
import os
import secrets
import time
from datetime import datetime, timedelta

import httpx
from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse, RedirectResponse, Response

from . import db, planes

log = logging.getLogger("club.alerta")
router = APIRouter()

TOLERANCIA_FIRMA_SEG = 300
CABECERA_FECHA, CABECERA_FIRMA = "x-club-fecha", "x-club-firma"
CODIGO_MINUTOS = 15
CODIGO_INTENTOS = 5
USO_CACHE_SEG = 300
COLA_CADA_SEG = int(os.getenv("CLUB_ALERTA_COLA_SEG", "30") or 30)
ESPERA_MAX_MIN = 360                    # tope de la espera entre reintentos (6 h)
ALERTAR_INTENTOS = 3                    # desde cuántos fallos se muestra en el panel
TIMEOUT = float(os.getenv("CLUB_ALERTA_TIMEOUT", "10") or 10)
_CANDADO = "club_alerta_cola"


# =============================================================================================
# CONFIGURACION Y FIRMA (logica pura)
# =============================================================================================
def llaves() -> list[bytes]:
    """La llave vigente primero y, durante una rotación, la anterior. [] = integración apagada."""
    out = []
    for nombre in ("CLUB_ALERTA_KEY", "CLUB_ALERTA_KEY_ANTERIOR"):
        v = (os.getenv(nombre) or "").strip()
        if len(v) >= 32:                # una llave corta se ignora: mal configurada = apagada
            out.append(v.encode())
    return out


def activa() -> bool:
    return bool(llaves())


def base_alerta() -> str:
    return (os.getenv("ALERTA_BASE_URL") or "https://alerta.pe").rstrip("/")


def firmar(llave: bytes, fecha: str, metodo: str, ruta: str, cuerpo: bytes) -> str:
    base = f"{fecha}\n{metodo.upper()}\n{ruta}\n{hashlib.sha256(cuerpo or b'').hexdigest()}"
    return hmac.new(llave, base.encode(), hashlib.sha256).hexdigest()


def cabeceras_firma(metodo: str, ruta: str, cuerpo: bytes, ahora: float | None = None) -> dict:
    ks = llaves()
    if not ks:
        raise RuntimeError("CLUB_ALERTA_KEY no configurada")
    fecha = str(int(ahora if ahora is not None else time.time()))
    return {CABECERA_FECHA: fecha, CABECERA_FIRMA: firmar(ks[0], fecha, metodo, ruta, cuerpo)}


def firma_valida(fecha: str | None, firma: str | None, metodo: str, ruta: str, cuerpo: bytes,
                 ahora: float | None = None) -> bool:
    ks = llaves()
    if not ks or not fecha or not firma or not fecha.isdigit():
        return False
    if abs((ahora if ahora is not None else time.time()) - int(fecha)) > TOLERANCIA_FIRMA_SEG:
        return False
    ok = False
    for k in ks:                         # recorre todas: mismo tiempo acierte o no la primera
        ok = hmac.compare_digest(firmar(k, fecha, metodo, ruta, cuerpo), firma.strip().lower()) or ok
    return ok


def hash_codigo(codigo: str) -> str:
    return hashlib.sha256(codigo.encode()).hexdigest()


def espera_minutos(intentos: int) -> int:
    """Espera antes del siguiente reintento: 1, 2, 4, 8... minutos, con tope de 6 horas."""
    return min(2 ** max(0, intentos - 1), ESPERA_MAX_MIN)


# =============================================================================================
# ESTADO QUE SE ENVIA
# =============================================================================================
async def _tablas() -> bool:
    if db.demo_mode() or db._pool is None:
        return False
    try:
        return bool(await db._pool.fetchval(
            "SELECT to_regclass('club_alerta_vinculo') IS NOT NULL AND to_regclass('club_alerta_cola') IS NOT NULL "
            "AND to_regclass('club_alerta_codigo') IS NOT NULL"))
    except Exception:
        return False


async def disponible() -> bool:
    """Llave configurada Y tablas creadas (alter_v25). Si falta algo, todo sigue como antes."""
    return activa() and await _tablas()


async def estado_de(persona_id) -> dict | None:
    """Lo que alerta.pe necesita saber de esta persona AHORA: plan, clientes del buzón y fechas.
    Sin plan (o pasada la gracia): 0 clientes y sin fechas."""
    from . import suscripciones
    dni = await db._pool.fetchval("SELECT dni FROM personas WHERE id = $1::uuid", str(persona_id))
    if not dni:
        return None
    mi = await suscripciones.plan_de(persona_id)
    con_plan = mi["estado"] != "sin_plan"
    ctx = await suscripciones._contexto()
    clientes = suscripciones.clientes_buzon(ctx, mi["codigo"]) if con_plan else 0
    estado = {"persona": str(persona_id), "dni": dni.strip(), "plan": mi["codigo"] if con_plan else "gratis",
              "plan_nombre": mi["nombre"] if con_plan else "Gratis", "clientes": int(clientes),
              "vence_el": mi["vence"].isoformat() if con_plan and mi["vence"] else None,
              "gracia_hasta": mi["gracia_hasta"].isoformat() if con_plan and mi["gracia_hasta"] else None}
    # Asistentes que incluye el plan (solo si el Club ya tiene ese límite cargado) y complementos
    # comprados, cada uno con sus fechas (app/complementos.py). Un alerta.pe anterior ignora ambos campos.
    asistentes = suscripciones.asistentes_buzon(ctx, mi["codigo"] if con_plan else "gratis")
    if asistentes is not None:
        estado["asistentes"] = int(asistentes) if con_plan else 0
    from . import complementos
    if await complementos.disponible():
        estado["extras"] = await complementos.para_alerta(persona_id, suscripciones.hoy_lima(), ctx["gracia"])
    return estado


async def vinculo_de(persona_id) -> dict | None:
    if not persona_id or not await _tablas():
        return None
    r = await db._pool.fetchrow("SELECT * FROM club_alerta_vinculo WHERE persona_id = $1::uuid", str(persona_id))
    return dict(r) if r else None


# =============================================================================================
# CODIGO DE UN SOLO USO  (boton «Abrir mi buzón en alerta.pe» de /mi-plan)
# =============================================================================================
async def crear_codigo(persona_id) -> str:
    """Código aleatorio (256 bits) válido CODIGO_MINUTOS. Anula los anteriores sin usar de la
    misma persona. En la base queda solo el hash."""
    codigo = secrets.token_urlsafe(32)
    async with db._pool.acquire() as con, con.transaction():
        await con.execute("DELETE FROM club_alerta_codigo WHERE persona_id = $1::uuid AND usado_en IS NULL", str(persona_id))
        await con.execute(
            "INSERT INTO club_alerta_codigo (persona_id, codigo_hash, expira_en) "
            "VALUES ($1::uuid, $2, now() + make_interval(mins => $3))", str(persona_id), hash_codigo(codigo), CODIGO_MINUTOS)
        await con.execute("DELETE FROM club_alerta_codigo WHERE expira_en < now() - interval '7 days'")   # limpieza
    return codigo


@router.post("/mi-plan/alerta")
async def abrir_buzon(request: Request):
    """Del botón de /mi-plan. Ya vinculado: a su cartera de alerta.pe. Si no: código + a vincular."""
    from . import club, suscripciones
    s = await club.socio_actual(request)
    if not s or not s.get("persona_id"):
        return RedirectResponse(club.url_entrar("/mi-plan"), status_code=303)
    if not await disponible():
        return RedirectResponse("/mi-plan", status_code=303)
    if await vinculo_de(s["persona_id"]):
        return RedirectResponse(f"{base_alerta()}/cartera", status_code=303)
    mi = await suscripciones.plan_de(s["persona_id"])
    if mi["estado"] == "sin_plan" or not suscripciones.clientes_buzon(await suscripciones._contexto(), mi["codigo"]):
        return RedirectResponse("/mi-plan", status_code=303)            # su plan no trae buzón: nada que vincular
    codigo = await crear_codigo(s["persona_id"])
    return RedirectResponse(f"{base_alerta()}/club/conectar?c={codigo}", status_code=303,
                            headers={"Cache-Control": "no-store", "Referrer-Policy": "no-referrer"})


async def _pedido_firmado(request: Request) -> bytes | Response:
    """Sin llave: 404 (la integración no existe). Con llave: firma válida o 401."""
    if not activa():
        return Response(status_code=404)
    cuerpo = await request.body()
    ruta = request.url.path + (f"?{request.url.query}" if request.url.query else "")
    if not firma_valida(request.headers.get(CABECERA_FECHA), request.headers.get(CABECERA_FIRMA),
                        request.method, ruta, cuerpo):
        log.warning("alerta: firma inválida en %s", request.url.path)
        return Response(status_code=401)
    return cuerpo


@router.post("/api/alerta/canjear")
async def api_canjear(request: Request):
    """Lo llama alerta.pe (firmado). {codigo, dni, confirmar}. confirmar=false solo mira; true lo
    gasta (un solo uso) y deja el vínculo. Se acepta solo si `dni` (el de la cuenta de alerta.pe
    que confirma) es el de la persona del Club dueña del código."""
    cuerpo = await _pedido_firmado(request)
    if isinstance(cuerpo, Response):
        return cuerpo
    if not await _tablas():
        return JSONResponse({"ok": False, "motivo": "codigo"}, status_code=404)
    try:
        d = json.loads(cuerpo or b"{}")
    except ValueError:
        return JSONResponse({"ok": False, "motivo": "codigo"}, status_code=422)
    codigo, dni, confirmar = str(d.get("codigo") or ""), str(d.get("dni") or "").strip(), bool(d.get("confirmar"))
    no = lambda motivo, status=409: JSONResponse({"ok": False, "motivo": motivo}, status_code=status,   # noqa: E731
                                                 headers={"Cache-Control": "no-store"})
    async with db._pool.acquire() as con, con.transaction():
        fila = await con.fetchrow(
            "SELECT c.id, c.persona_id, c.usado_en, c.expira_en < now() AS vencido, c.intentos, p.dni "
            "FROM club_alerta_codigo c JOIN personas p ON p.id = c.persona_id WHERE c.codigo_hash = $1 FOR UPDATE OF c",
            hash_codigo(codigo))
        if not fila:
            return no("codigo", 404)
        if fila["usado_en"] is not None:
            return no("usado")
        if fila["vencido"]:
            return no("vencido")
        if fila["intentos"] >= CODIGO_INTENTOS:
            return no("codigo")
        if not dni or not hmac.compare_digest(dni, (fila["dni"] or "").strip()):
            await con.execute("UPDATE club_alerta_codigo SET intentos = intentos + 1 WHERE id = $1", fila["id"])
            log.warning("alerta: canje rechazado, el DNI no coincide (código %s)", fila["id"])
            # La transacción NO se deshace: el intento fallido queda contado.
            return no("dni")
        version = 0
        if confirmar:
            await con.execute("UPDATE club_alerta_codigo SET usado_en = now() WHERE id = $1", fila["id"])
            version = await con.fetchval("SELECT nextval('club_alerta_version_seq')")
            await con.execute(
                "INSERT INTO club_alerta_vinculo (persona_id, version, enviado_version, enviado_en) VALUES ($1, $2, $2, now()) "
                "ON CONFLICT (persona_id) DO UPDATE SET version = EXCLUDED.version, enviado_version = EXCLUDED.version, "
                "enviado_en = now()", fila["persona_id"], version)
    estado = await estado_de(fila["persona_id"])
    if confirmar:
        log.info("alerta: persona %s vinculada (versión %s)", str(fila["persona_id"])[:8], version)
    return JSONResponse({"ok": True, **estado, "version": version}, headers={"Cache-Control": "no-store"})


# =============================================================================================
# COLA DE AVISOS
# =============================================================================================
async def encolar(persona_id, motivo: str) -> bool:
    """Anota que hay que avisar a alerta.pe de esta persona. Solo si está vinculada (si no, allá
    no hay nada que actualizar). Nunca lanza: activar un plan no puede fallar por esto."""
    try:
        if not persona_id or not await disponible():
            return False
        async with db._pool.acquire() as con, con.transaction():
            v = await con.fetchval(
                "UPDATE club_alerta_vinculo SET version = nextval('club_alerta_version_seq') "
                "WHERE persona_id = $1::uuid RETURNING version", str(persona_id))
            if v is None:
                return False
            await con.execute("INSERT INTO club_alerta_cola (persona_id, motivo) VALUES ($1::uuid, $2)",
                              str(persona_id), motivo[:20])
        return True
    except Exception as e:
        log.error("alerta: no pude encolar el aviso (%s)", type(e).__name__)
        return False


async def _enviar(persona_id, version: int, cliente: httpx.AsyncClient) -> tuple[str, dict | None]:
    """Manda el estado ACTUAL de la persona. -> ('ok' | 'reintentar' | 'descartar', uso)."""
    estado = await estado_de(persona_id)
    if not estado:
        return "descartar", None
    ruta = "/api/club/cupo"
    cuerpo = json.dumps({**estado, "version": version}).encode()
    try:
        r = await cliente.post(base_alerta() + ruta, content=cuerpo,
                               headers={"Content-Type": "application/json", **cabeceras_firma("POST", ruta, cuerpo)})
    except Exception as e:
        return f"reintentar:red:{type(e).__name__}"[:60], None
    if r.status_code == 200:
        try:
            return "ok", (r.json() or {}).get("uso")
        except ValueError:
            return "ok", None
    if r.status_code == 404:                     # allá ya no está vinculado: no tiene sentido insistir
        return "descartar:no_vinculado", None
    if r.status_code == 409:                     # el DNI del dueño allá no es el de esta persona
        return "descartar:dni", None
    return f"reintentar:{r.status_code}", None


async def procesar_cola(limite: int = 20, cliente: httpx.AsyncClient | None = None) -> dict:
    """Envía los avisos pendientes cuya hora llegó. Una persona = un envío (su estado actual),
    aunque tenga varias filas. -> {'enviados', 'reintentos', 'descartados'}."""
    res = {"enviados": 0, "reintentos": 0, "descartados": 0}
    if not await disponible():
        return res
    filas = await db._pool.fetch(
        "SELECT persona_id, max(id) AS hasta, max(intentos) AS intentos FROM club_alerta_cola "
        "WHERE enviado_en IS NULL AND proximo_intento <= now() GROUP BY persona_id ORDER BY min(id) LIMIT $1", limite)
    if not filas:
        return res
    propio = cliente is None
    cliente = cliente or httpx.AsyncClient(timeout=TIMEOUT)
    try:
        for f in filas:
            version = await db._pool.fetchval("SELECT version FROM club_alerta_vinculo WHERE persona_id = $1", f["persona_id"])
            if version is None:
                resultado, uso = "descartar:sin_vinculo", None
            else:
                resultado, uso = await _enviar(f["persona_id"], version, cliente)
            accion, _, detalle = resultado.partition(":")
            if accion == "ok":
                await db._pool.execute(
                    "UPDATE club_alerta_cola SET enviado_en = now(), ultimo_error = NULL "
                    "WHERE persona_id = $1 AND enviado_en IS NULL AND id <= $2", f["persona_id"], f["hasta"])
                await db._pool.execute(
                    "UPDATE club_alerta_vinculo SET enviado_version = $2, enviado_en = now(), "
                    "uso = COALESCE($3::jsonb, uso), uso_en = CASE WHEN $3::jsonb IS NULL THEN uso_en ELSE now() END "
                    "WHERE persona_id = $1", f["persona_id"], version, json.dumps(uso) if uso else None)
                res["enviados"] += 1
            elif accion == "descartar":
                await db._pool.execute(
                    "UPDATE club_alerta_cola SET enviado_en = now(), ultimo_error = $3 "
                    "WHERE persona_id = $1 AND enviado_en IS NULL AND id <= $2", f["persona_id"], f["hasta"], detalle or "descartado")
                log.warning("alerta: aviso descartado (%s) para la persona %s", detalle, str(f["persona_id"])[:8])
                res["descartados"] += 1
            else:
                n = f["intentos"] + 1
                await db._pool.execute(
                    "UPDATE club_alerta_cola SET intentos = $3, ultimo_error = $4, "
                    "proximo_intento = now() + make_interval(mins => $5) "
                    "WHERE persona_id = $1 AND enviado_en IS NULL AND id <= $2",
                    f["persona_id"], f["hasta"], n, detalle[:60], espera_minutos(n))
                res["reintentos"] += 1
    finally:
        if propio:
            await cliente.aclose()
    return res


async def reconciliar_diario(ahora: datetime | None = None) -> int:
    """Una vez al día (hora de Lima) encola a TODOS los vinculados: si un aviso se perdió, se
    corrige solo. (alerta.pe igual aplica la gracia con la fecha que ya tiene guardada.)"""
    if not await disponible():
        return 0
    hoy = (ahora or datetime.now(planes.LIMA)).date().isoformat()
    async with db._pool.acquire() as con, con.transaction():
        previo = await con.fetchval("SELECT valor FROM club_alerta_estado WHERE clave = 'reconciliado_el' FOR UPDATE")
        if previo == hoy:
            return 0
        await con.execute(
            "INSERT INTO club_alerta_estado (clave, valor) VALUES ('reconciliado_el', $1) "
            "ON CONFLICT (clave) DO UPDATE SET valor = EXCLUDED.valor, actualizado_en = now()", hoy)
        n = await con.fetchval(
            "WITH v AS (UPDATE club_alerta_vinculo SET version = nextval('club_alerta_version_seq') RETURNING persona_id), "
            "i AS (INSERT INTO club_alerta_cola (persona_id, motivo) SELECT persona_id, 'diario' FROM v RETURNING 1) "
            "SELECT count(*) FROM i")
    return int(n or 0)


async def una_pasada() -> dict:
    """Reconciliación del día + cola. Con candado de Postgres: una sola copia de la app lo hace."""
    if not await disponible():
        return {}
    async with db._pool.acquire() as con:
        if not await con.fetchval("SELECT pg_try_advisory_lock(hashtext($1))", _CANDADO):
            return {"ocupado": True}
        try:
            encolados = await reconciliar_diario()
            return {"diario": encolados, **await procesar_cola()}
        finally:
            await con.execute("SELECT pg_advisory_unlock(hashtext($1))", _CANDADO)


async def bucle() -> None:
    """Corre mientras viva la app (main.lifespan). Un fallo se anota y se sigue."""
    while True:
        try:
            await una_pasada()
        except asyncio.CancelledError:
            raise
        except Exception as e:
            log.error("alerta: la pasada de la cola falló (%s)", type(e).__name__)
        await asyncio.sleep(COLA_CADA_SEG)


# =============================================================================================
# USO REAL (panel y /mi-plan)
# =============================================================================================
async def uso_de(personas: list, max_edad_seg: int = USO_CACHE_SEG) -> dict[str, dict]:
    """{persona_id: uso} de las personas VINCULADAS de la lista, leído de alerta.pe con caché.
    Cada uso trae 'viejo': True si no se pudo refrescar y se muestra el último conocido."""
    ids = [str(p) for p in personas if p]
    if not ids or not await disponible():
        return {}
    filas = await db._pool.fetch(
        "SELECT persona_id::text AS pid, uso, uso_en, vinculado_en, "
        "COALESCE(uso_en < now() - make_interval(secs => $2), true) AS vencido "
        "FROM club_alerta_vinculo WHERE persona_id = ANY($1::uuid[])", ids, max_edad_seg)
    out = {f["pid"]: {**(json.loads(f["uso"]) if f["uso"] else {}), "viejo": bool(f["vencido"]),
                      "sin_dato": f["uso"] is None} for f in filas}
    pedir = [f["pid"] for f in filas if f["vencido"]]
    for i in range(0, len(pedir), 100):
        lote = pedir[i:i + 100]
        ruta = "/api/club/uso?personas=" + ",".join(lote)
        try:
            async with httpx.AsyncClient(timeout=TIMEOUT) as c:
                r = await c.get(base_alerta() + ruta, headers=cabeceras_firma("GET", ruta, b""))
            if r.status_code != 200:
                raise RuntimeError(str(r.status_code))
            nuevos = (r.json() or {}).get("uso") or {}
        except Exception as e:
            log.warning("alerta: no pude leer el uso (%s)", type(e).__name__)
            continue
        for pid in lote:
            u = nuevos.get(pid)
            if u is None:                        # allá ya no figura vinculado
                out[pid] = {**out.get(pid, {}), "viejo": True, "no_vinculado_alla": True}
                continue
            await db._pool.execute("UPDATE club_alerta_vinculo SET uso = $2::jsonb, uso_en = now() WHERE persona_id = $1::uuid",
                                   pid, json.dumps(u))
            out[pid] = {**u, "viejo": False, "sin_dato": False}
    return out


async def atascados() -> list[dict]:
    """Avisos que llevan ALERTAR_INTENTOS fallos o más (para el panel)."""
    if not await disponible():
        return []
    return [dict(r) for r in await db._pool.fetch(
        "SELECT p.dni, COALESCE(p.nombre_completo, p.nombres, '') AS nombre, max(c.intentos) AS intentos, "
        "max(c.ultimo_error) AS error, min(c.creado_en) AS desde, min(c.proximo_intento) AS proximo "
        "FROM club_alerta_cola c JOIN personas p ON p.id = c.persona_id "
        "WHERE c.enviado_en IS NULL AND c.intentos >= $1 GROUP BY p.dni, p.nombre_completo, p.nombres ORDER BY min(c.id)",
        ALERTAR_INTENTOS)]


async def para_panel() -> dict | None:
    """Para /panel/suscripciones: vinculados con su uso real, avisos pendientes y atascados.
    None = integración apagada (el panel queda como antes)."""
    if not await disponible():
        return None
    filas = [dict(r) for r in await db._pool.fetch(
        "SELECT v.persona_id::text AS pid, p.dni, COALESCE(p.nombre_completo, p.nombres, '') AS nombre, v.vinculado_en, "
        "v.version, v.enviado_version, v.enviado_en FROM club_alerta_vinculo v JOIN personas p ON p.id = v.persona_id "
        "ORDER BY v.vinculado_en DESC LIMIT 300")]
    usos = await uso_de([f["pid"] for f in filas])
    for f in filas:
        f["vinculado_dia"] = f["vinculado_en"].astimezone(planes.LIMA).date()    # día de Lima, no el de UTC
        f["uso"] = usos.get(f["pid"]) or {}
        f["al_dia"] = f["enviado_version"] is not None and f["enviado_version"] >= f["version"]
    pendientes = await db._pool.fetchval("SELECT count(DISTINCT persona_id) FROM club_alerta_cola WHERE enviado_en IS NULL")
    return {"vinculados": filas, "pendientes": int(pendientes or 0), "atascados": await atascados(), "url": base_alerta()}


async def para_mi_plan(persona_id, clientes_plan: int) -> dict | None:
    """Lo que pinta /mi-plan en el bloque del buzón. None = integración apagada (texto de antes)."""
    if not persona_id or not await disponible():
        return None
    v = await vinculo_de(persona_id)
    uso = (await uso_de([persona_id])).get(str(persona_id)) if v else None
    return {"vinculado": v is not None, "uso": uso, "clientes_plan": clientes_plan, "url": base_alerta()}
