"""Panel de suscripciones (/panel/suscripciones): los avisos "Ya pagué" por verificar, activar un
plan registrando el pago, renovar, anular, ver quien vence pronto (con el WhatsApp ya redactado) y
que buzones faltan activar.

Lo protege el filtro de /panel/* (solo ADMIN_DNI con sesion por DNI). Toda accion que cambia algo
es un POST que solo se acepta desde el propio sitio. Nada se borra: anular deja el periodo en el
historial. El cobro NO se verifica aqui: el administrador revisa el pago por su cuenta y lo anota.

Tablas: sql/alter_v18_planes.sql, sql/alter_v19_suscripciones.sql y, para los avisos de pago,
sql/alter_v21_pagos.sql (se corren a mano).
"""
from __future__ import annotations

from datetime import datetime, time, timedelta
from decimal import Decimal, InvalidOperation
from urllib.parse import quote

import asyncpg
from fastapi import APIRouter, Request
from fastapi.responses import HTMLResponse, RedirectResponse

from . import alerta, club, complementos, db, identidad, pagos, planes
from . import suscripciones as S
from .panel_llaves import NO_CACHE, _mismo_sitio

router = APIRouter()
RUTA = "/panel/suscripciones"
LARGOS = {"pagador": 80, "nota": 300, "pagook_pago_id": 60, "comprobante": 40, "motivo": 200}


async def _form(request: Request) -> dict:
    f = await request.form()
    return {k: str(f.get(k) or "").strip() for k in f.keys()}


def _volver(dni: str = "", aviso: str = "", error: str = "") -> RedirectResponse:
    q = [f"dni={quote(dni)}"] if dni else []
    if aviso:
        q.append("ok=" + quote(aviso))
    if error:
        q.append("error=" + quote(error))
    return RedirectResponse(RUTA + ("?" + "&".join(q) if q else ""), 303)


async def _persona(dni: str) -> dict | None:
    """La cuenta (persona) de ese DNI con sus RUC, su plan, su historial y su buzon."""
    p = await db._pool.fetchrow("SELECT id, dni, nombre_completo, nombres, correo, whatsapp, estado, created_at "
                                "FROM personas WHERE dni = $1 AND baja_en IS NULL", dni)
    if not p:
        return None
    p = dict(p)
    p["accesos"] = [dict(r) for r in await db._pool.fetch(
        "SELECT ruc, perfil, razon_social, distrito FROM accesos WHERE persona_id = $1 AND revocado_en IS NULL "
        "ORDER BY es_principal DESC, created_at", p["id"])]
    ctx = await S._contexto()
    p["plan"] = await S.plan_de(p["id"])
    nombres = {x["codigo"]: x["nombre"].replace("{precio}", planes._num(x["precio_mensual"])) for x in ctx["datos"]["planes"]}
    hoy = S.hoy_lima()
    p["historial"] = [{**f, "plan_nombre": nombres.get(f["plan_codigo"], f["plan_codigo"]),
                       "al_dia": not f["anulado_en"] and f["inicio"] <= hoy <= f["vence"]}
                      for f in await S.filas_de(p["id"], todas=True)]
    p["buzon_plan"] = S.clientes_buzon(ctx, p["plan"]["codigo"]) if p["plan"]["estado"] != "sin_plan" else 0
    b = await db._pool.fetchrow("SELECT clientes, actualizado_en, nota FROM club_buzon WHERE persona_id = $1", p["id"])
    p["buzon"] = dict(b) if b else {"clientes": 0, "actualizado_en": None, "nota": None}
    # Lo que se activaria hoy con cada plan de pago (1 mes): fechas, precio y si queda congelado.
    p["propuestas"] = []
    for x in ctx["datos"]["planes"]:
        if Decimal(x["precio_mensual"]) > 0:
            prop = await S.proponer(p["id"], x["codigo"], 1)
            p["propuestas"].append({**prop, "nombre": nombres[x["codigo"]], "mensual_txt": planes._num(prop["precio_mensual"]),
                                    "lista_txt": planes._num(prop["precio_lista"]),
                                    "buzon": S.clientes_buzon(ctx, x["codigo"])})
    # Su aviso "Ya pagué" por verificar: rellena el formulario de activar.
    p["pago"] = None
    sol = await pagos.por_verificar(p["id"])                   # no el que todavía se está confirmando solo
    if sol and ctx["cfg"].get("_pagook") == "1":                 # si el cobro automatico ya reclamo el pago en PagoOK
        sol["pagook_pago_id"] = await db._pool.fetchval(
            "SELECT pagook_pago_id FROM club_pago_solicitud WHERE id = $1", sol["id"])
    # Complementos (app/complementos.py): los que tiene, los que valen hoy y el catálogo para activar uno a mano.
    p["catalogo"] = await complementos.catalogo()
    p["complementos"] = [{**f, "al_dia": not f["anulado_en"] and f["inicio"] <= hoy <= f["vence"]}
                         for f in await complementos.filas_de(p["id"], todas=True)]
    p["extras_hoy"] = complementos.vigentes_de(p["complementos"], hoy, ctx["gracia"])
    p["asistentes_plan"] = S.asistentes_buzon(ctx, p["plan"]["codigo"]) if p["plan"]["estado"] != "sin_plan" else None
    if sol:
        # Complementos que avisó haber pagado junto con el plan: al activar se registran con las mismas fechas.
        pedido = await complementos.de_solicitud(sol["id"])
        det = complementos.detalle(await complementos.catalogo(solo_activos=False), pedido, sol.get("meses") or 1) if pedido else []
        sol["extras_txt"] = (f"{complementos.resumen(det)} (S/ {planes._num(complementos.total(det))})" if det else "")
    if sol:
        m = sol["pagado_aprox"].astimezone(planes.LIMA)
        p["pago"] = {**sol, "plan_nombre": nombres.get(sol["plan_codigo"], sol["plan_codigo"]),
                     "medio": dict(planes.BILLETERAS).get(sol["canal"], sol["canal"]), "monto_txt": planes._num(sol["monto"]),
                     "cuando": pagos.cuando_txt(sol["pagado_aprox"], hoy), "fecha_iso": m.date().isoformat(), "hora_iso": m.strftime("%H:%M")}
    # WhatsApp ya redactado para avisarle que su plan quedo activo.
    p["wa_activo"] = ""
    if p["plan"]["estado"] == "vigente":
        primer = (p["nombres"] or p["nombre_completo"] or "").strip().split(" ")[0].title()
        p["wa_activo"] = S.enlace_whatsapp(p["whatsapp"], pagos.mensaje(
            ctx["cfg"].get("pago_activado_msg"), nombre=primer, plan=p["plan"]["nombre"], fecha=p["plan"]["vence_txt"]))
    return p


async def _pagina(request: Request, dni: str = "", aviso: str = "", error: str = ""):
    listo = await S.hay_tablas()
    dni = identidad.solo_digitos(dni)[:8]
    persona = buscado = None
    if listo and dni:
        buscado = dni
        persona = await _persona(dni) if identidad.dni_valido(dni) else None
    return club.templates.TemplateResponse(request, "club/panel_suscripciones.html", {
        "s": await club.socio_actual(request), "inicio": club.inicio(request), "listo": listo,
        "t": await S.tablero() if listo else None, "persona": persona, "buscado": buscado,
        "alerta": await alerta.para_panel() if listo else None,
        "persona_alerta": (await alerta.uso_de([persona["id"]])).get(str(persona["id"])) if persona and listo else None,
        "pagos": await pagos.pendientes() if listo else [],
        "extras_sin_activar": await complementos.pagados_sin_activar() if listo else [],
        "pagos_listo": (await planes.cargar())["config"].get("_pagos") == "1",
        "aviso": aviso[:200], "error": error[:200], "canales": S.CANALES, "meses_max": S.MESES_MAX,
        "hoy": S.hoy_lima(), "fecha": S.fecha_larga}, headers=NO_CACHE)


@router.get(RUTA, response_class=HTMLResponse)
async def panel(request: Request, dni: str = "", ok: str = "", error: str = ""):
    return await _pagina(request, dni, ok, error)


def _decimal(v: str) -> Decimal | None:
    try:
        d = Decimal(v.replace(",", "."))
    except (InvalidOperation, AttributeError):
        return None
    return d if d.is_finite() and 0 <= d <= 100000 and d == d.quantize(Decimal("0.01")) else None


def _pagado_en(fecha: str, hora: str) -> tuple[datetime | None, str | None]:
    """Fecha (y hora aproximada) del pago, en hora de Lima. -> (momento o None, error)."""
    if not fecha:
        return None, None
    d = S.fecha_o_none(fecha)
    if not d:
        return None, "La fecha del pago no es válida."
    try:
        h = time.fromisoformat(hora) if hora else time(12, 0)
    except ValueError:
        return None, "La hora del pago no es válida."
    momento = datetime.combine(d, h, tzinfo=planes.LIMA)
    if momento > datetime.now(planes.LIMA) + timedelta(hours=1):
        return None, "La fecha del pago está en el futuro."
    return momento, None


@router.post(RUTA + "/activar", response_class=HTMLResponse)
async def activar(request: Request):
    if not _mismo_sitio(request):
        return HTMLResponse("Acción no permitida.", status_code=403, headers=NO_CACHE)
    if not await S.hay_tablas():
        return _volver(error="Faltan las tablas de suscripciones.")
    f = await _form(request)
    dni = identidad.solo_digitos(f.get("dni"))[:8]
    p = await db._pool.fetchrow("SELECT id FROM personas WHERE dni = $1 AND baja_en IS NULL", dni)
    if not p:
        return _volver(dni, error="No encontramos una cuenta con ese DNI.")
    plan = f.get("plan", "")
    meses = int(f["meses"]) if f.get("meses", "").isdigit() else 0
    pagado, err = _pagado_en(f.get("pagado_fecha", ""), f.get("pagado_hora", ""))
    canal = f.get("canal", "")
    errores = [err] if err else []
    if not 1 <= meses <= S.MESES_MAX:
        errores.append(f"Los meses van de 1 a {S.MESES_MAX}.")
    if canal not in S.CANALES:
        errores.append("Elige el medio de pago.")
    prop = await S.proponer(p["id"], plan, meses, pagado.astimezone(planes.LIMA).date() if pagado else None) if not errores else None
    if not errores and not prop:
        errores.append("Elige un plan de pago.")
    cobrado = _decimal(f["precio_cobrado"]) if f.get("precio_cobrado") else (prop["total"] if prop else None)
    if cobrado is None:
        errores.append("El monto cobrado es un número con hasta dos decimales (por ejemplo 15 o 15.00).")
    for k, n in LARGOS.items():
        if len(f.get(k, "")) > n:
            errores.append(f"El campo «{k}» admite hasta {n} caracteres.")
    if canal != "cortesia" and not errores and not pagado:
        errores.append("Anota la fecha del pago.")
    # Si su aviso "Ya pagué" traía complementos (pagados junto con el plan), se activan con las mismas fechas
    # y el monto se reparte: al plan le queda lo cobrado menos lo de los complementos.
    det_extras = []
    if not errores and f.get("solicitud_id", "").isdigit():
        pedido = await complementos.de_solicitud(int(f["solicitud_id"]))
        if pedido:
            det_extras = complementos.detalle(await complementos.catalogo(solo_activos=False), pedido, meses)
            if cobrado < complementos.total(det_extras):
                errores.append(f"El monto cobrado no cubre los complementos de su aviso (S/ {planes._num(complementos.total(det_extras))}).")
            else:
                cobrado -= complementos.total(det_extras)
    if errores:
        return _volver(dni, error=" ".join(errores))
    admin = await identidad.persona_actual(request)
    try:
        prop = await S.activar(p["id"], plan, meses, precio_cobrado=cobrado, canal=canal, pagado_en=pagado,
                               pagador=f.get("pagador", ""), nota=f.get("nota", ""), pagook_pago_id=f.get("pagook_pago_id", ""),
                               comprobante=f.get("comprobante", ""), admin_id=admin["id"] if admin else None)
    except asyncpg.UniqueViolationError:                       # un pago de PagoOK activa UNA sola suscripcion
        return _volver(dni, error="Ese pago de PagoOK ya activó otro plan. Revisa el código de pago.")
    if not prop:
        return _volver(dni, error="No se pudo activar: revisa el plan y los meses.")
    # Si se activo a partir de su aviso "Ya pagué", el aviso queda cerrado y enlazado al periodo.
    cerrado = False
    if f.get("solicitud_id", "").isdigit():
        cerrado = await pagos.marcar(int(f["solicitud_id"]), "activado", admin["id"] if admin else None,
                                     persona_id=p["id"], suscripcion_id=prop["id"])
    extras_txt = ""
    if det_extras:
        try:
            await complementos.activar(p["id"], det_extras, inicio=prop["inicio"], vence=prop["vence"], meses=meses, origen="con_plan",
                                       suscripcion_id=prop["id"], canal=canal, pagado_en=pagado, pagador=f.get("pagador", ""),
                                       nota="Pagado junto con el plan", pagook_pago_id=f.get("pagook_pago_id", ""),
                                       admin_id=admin["id"] if admin else None)
            await S._avisar_alerta(p["id"], "complemento")
            extras_txt = f" Complementos activados: {complementos.resumen(det_extras)}."
        except Exception:
            planes.log.exception("panel: plan activado pero no pude registrar sus complementos")
            extras_txt = " OJO: no se pudieron registrar sus complementos; actívalos abajo, en «Activar complemento»."
    hecho = {"alta": "Plan activado", "renovacion": "Plan renovado", "cambio": "Plan cambiado"}[prop["tipo"]]
    return _volver(dni, aviso=f"{hecho}: del {S.fecha_larga(prop['inicio'])} al {S.fecha_larga(prop['vence'])}." + extras_txt
                   + (f" Precio congelado: S/ {planes._num(prop['precio_congelado'])} al mes." if prop["precio_congelado"] is not None else "")
                   + (" Su aviso de pago quedó cerrado." if cerrado else ""))


@router.post(RUTA + "/pago-rechazar", response_class=HTMLResponse)
async def pago_rechazar(request: Request):
    """Cierra un aviso "Ya pagué" que no se pudo verificar. El socio ve el motivo y puede avisar otra vez."""
    if not _mismo_sitio(request):
        return HTMLResponse("Acción no permitida.", status_code=403, headers=NO_CACHE)
    f = await _form(request)
    dni = identidad.solo_digitos(f.get("dni"))[:8]
    motivo = f.get("motivo", "")[:LARGOS["motivo"]]
    if not f.get("id", "").isdigit():
        return _volver(dni, error="No encontramos ese aviso de pago.")
    if len(motivo) < 4:
        return _volver(dni, error="Escribe el motivo del rechazo: el socio lo verá en su pantalla.")
    admin = await identidad.persona_actual(request)
    ok = await pagos.marcar(int(f["id"]), "rechazado", admin["id"] if admin else None, motivo=motivo)
    return _volver(dni, aviso="Aviso de pago rechazado. El socio verá el motivo y puede avisar otra vez." if ok else "",
                   error="" if ok else "Ese aviso ya estaba cerrado o no existe.")


@router.post(RUTA + "/anular", response_class=HTMLResponse)
async def anular(request: Request):
    if not _mismo_sitio(request):
        return HTMLResponse("Acción no permitida.", status_code=403, headers=NO_CACHE)
    f = await _form(request)
    dni = identidad.solo_digitos(f.get("dni"))[:8]
    motivo = f.get("motivo", "")[:LARGOS["motivo"]]
    if not f.get("id", "").isdigit() or not await S.hay_tablas():
        return _volver(dni, error="No encontramos ese periodo.")
    if len(motivo) < 4:
        return _volver(dni, error="Escribe el motivo de la anulación (queda en el historial).")
    admin = await identidad.persona_actual(request)
    ok = await S.anular(int(f["id"]), admin["id"] if admin else None, motivo)
    return _volver(dni, aviso="Periodo anulado. El acceso se recalculó." if ok else "",
                   error="" if ok else "Ese periodo ya estaba anulado o no existe.")


@router.post(RUTA + "/buzon", response_class=HTMLResponse)
async def buzon(request: Request):
    if not _mismo_sitio(request):
        return HTMLResponse("Acción no permitida.", status_code=403, headers=NO_CACHE)
    f = await _form(request)
    dni = identidad.solo_digitos(f.get("dni"))[:8]
    if not await S.hay_tablas():
        return _volver(dni, error="Faltan las tablas de suscripciones.")
    p = await db._pool.fetchrow("SELECT id FROM personas WHERE dni = $1 AND baja_en IS NULL", dni)
    if not p or not f.get("clientes", "").isdigit() or int(f["clientes"]) > 1000:
        return _volver(dni, error="Indica cuántos clientes quedaron activados en el buzón.")
    admin = await identidad.persona_actual(request)
    await S.marcar_buzon(p["id"], int(f["clientes"]), admin["id"] if admin else None, f.get("nota", "")[:LARGOS["nota"]])
    n = int(f["clientes"])
    return _volver(dni, aviso=f"Buzón anotado: {n} cliente(s) activado(s)." if n else "Buzón anotado como retirado.")


@router.post(RUTA + "/complemento", response_class=HTMLResponse)
async def complemento_activar(request: Request):
    """Activa a mano un complemento suelto (clientes o asistentes extra), con la fecha de vencimiento que
    ponga el administrador. Empieza hoy. Exige que el socio tenga un plan con buzón vigente o en gracia."""
    if not _mismo_sitio(request):
        return HTMLResponse("Acción no permitida.", status_code=403, headers=NO_CACHE)
    f = await _form(request)
    dni = identidad.solo_digitos(f.get("dni"))[:8]
    if not await S.hay_tablas() or not await complementos.disponible():
        return _volver(dni, error="Faltan las tablas de complementos (sql/alter_v26_complementos.sql).")
    p = await db._pool.fetchrow("SELECT id FROM personas WHERE dni = $1 AND baja_en IS NULL", dni)
    if not p:
        return _volver(dni, error="No encontramos una cuenta con ese DNI.")
    cat = {c["codigo"]: c for c in await complementos.catalogo(solo_activos=False)}
    c = cat.get(f.get("complemento", ""))
    cantidad = int(f["cantidad"]) if f.get("cantidad", "").isdigit() else 0
    vence, hoy = S.fecha_o_none(f.get("vence")), S.hoy_lima()
    cobrado = _decimal(f["precio_cobrado"]) if f.get("precio_cobrado") else Decimal(0)
    errores = []
    if not c:
        errores.append("Elige el complemento.")
    if not 1 <= cantidad <= complementos.CANTIDAD_MAX:
        errores.append(f"La cantidad va de 1 a {complementos.CANTIDAD_MAX}.")
    if not vence or vence < hoy:
        errores.append("La fecha de vencimiento debe ser hoy o posterior.")
    elif vence > hoy + timedelta(days=366 * 3):
        errores.append("La fecha de vencimiento no puede pasar de 3 años.")
    if cobrado is None:
        errores.append("El monto cobrado es un número con hasta dos decimales (o vacío si es cortesía).")
    if len(f.get("nota", "")) > LARGOS["nota"]:
        errores.append(f"La nota admite hasta {LARGOS['nota']} caracteres.")
    mi = await S.plan_de(p["id"])
    if mi["estado"] == "sin_plan" or not S.clientes_buzon(await S._contexto(), mi["codigo"]):
        errores.append("El socio no tiene un plan con buzón vigente: el complemento no tendría efecto.")
    if errores:
        return _volver(dni, error=" ".join(errores))
    admin = await identidad.persona_actual(request)
    det = [{"codigo": c["codigo"], "tipo": c["tipo"], "cantidad": cantidad,
            "nombre": c["nombre"] if cantidad == 1 else c["nombre_plural"], "monto": cobrado}]
    await complementos.activar(p["id"], det, inicio=hoy, vence=vence, meses=None, origen="manual",
                               nota=f.get("nota", ""), admin_id=admin["id"] if admin else None)
    await S._avisar_alerta(p["id"], "complemento")
    return _volver(dni, aviso=f"Complemento activado: {complementos.resumen(det)}, de hoy al {S.fecha_larga(vence)}.")


@router.post(RUTA + "/complemento-anular", response_class=HTMLResponse)
async def complemento_anular(request: Request):
    if not _mismo_sitio(request):
        return HTMLResponse("Acción no permitida.", status_code=403, headers=NO_CACHE)
    f = await _form(request)
    dni = identidad.solo_digitos(f.get("dni"))[:8]
    motivo = f.get("motivo", "")[:LARGOS["motivo"]]
    if not f.get("id", "").isdigit() or not await complementos.disponible():
        return _volver(dni, error="No encontramos ese complemento.")
    if len(motivo) < 4:
        return _volver(dni, error="Escribe el motivo de la anulación (queda en el historial).")
    admin = await identidad.persona_actual(request)
    persona_id = await complementos.anular(int(f["id"]), admin["id"] if admin else None, motivo)
    if persona_id is not None:
        await S._avisar_alerta(persona_id, "complemento")
    return _volver(dni, aviso="Complemento anulado. El límite en alerta.pe se recalcula solo." if persona_id is not None else "",
                   error="" if persona_id is not None else "Ese complemento ya estaba anulado o no existe.")
