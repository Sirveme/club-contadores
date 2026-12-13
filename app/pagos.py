"""
Pantalla de pago de los planes ("Quiero este plan") y avisos "Ya pagué".

- /plan/{codigo}: el monto de un mes (con su precio congelado si le toca), el Yape y el Plin
  (numeros y titulares de club_config) y las instrucciones.
- Formulario "Ya pagué": con que billetera pago, el nombre del titular de esa billetera tal como
  aparece en SU app, y el dia y la hora aproximada. Crea una fila 'pendiente' en
  club_pago_solicitud (sql/alter_v21_pagos.sql). Un socio tiene, como maximo, un aviso pendiente.
- Cobro automatico (app/pagook.py): al pulsar "Ya pague" se busca en PagoOK un pago del monto exacto, de los
  ultimos segundos y a nombre del titular. Con UNA coincidencia se reclama (un pago, una sola activacion) y el
  plan queda activo sin intervencion. Sin coincidencia, con varias o si PagoOK no responde, el aviso queda
  'pendiente' y el administrador lo verifica en su billetera y lo activa o rechaza desde /panel/suscripciones.

Arriba, logica pura (sin base) para poder probarla; abajo, lectura, escritura y pantallas.
"""
from __future__ import annotations

from datetime import date, datetime, time, timedelta
from decimal import Decimal

import asyncpg
from fastapi import APIRouter, Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse

from . import db, pagook, planes, suscripciones

router = APIRouter()
ESTADOS = ("pendiente", "activado", "rechazado")
RECHAZO_VISIBLE_DIAS = 14              # cuanto tiempo ve el socio el aviso de que su pago no se pudo verificar
TOLERANCIA_FUTURO = timedelta(minutes=15)

# Textos fijos de la pantalla (montos, numeros y titulares salen de la base).
TX = {
    "tipo": {"alta": "Activar plan", "renovacion": "Renovar plan", "cambio": "Cambiar de plan"},
    "paga": "Paga S/ {monto} por {medios}",
    "a_nombre": "A nombre de {titular}",
    "abreviado": "En {billetera} lo verás abreviado: {nombre}",
    "copiar": "Copiar número",
    "copiado": "Copiado",
    "pasos": ("Abre tu {medios} y envía S/ {monto} al número de arriba.",
              "Antes de confirmar, revisa que el nombre sea ese.",
              "Vuelve a esta página y avísanos con «Ya pagué»."),
    "cubre_alta": "Cubre un mes desde el día en que se activa.",
    "cubre_alta_anual": "Cubre 12 meses desde el día en que se activa.",
    "cubre_completar": "Tu plan pasa a vencer el {vence}: 12 meses desde que entraste.",
    "completar_hasta": "Esta oferta vale hasta el {hasta}.",
    "completar_tipo": "Completa tu año",
    "una_vez": "una sola vez",
    "al_anio": "al año",
    "mensual": "Mensual",
    "anual": "Anual",
    "ahorras": "ahorras {n} meses",
    "e_oferta": "Esa oferta ya no está disponible.",
    # Complementos: clientes y asistentes extra, pagados junto con el plan (app/complementos.py)
    "x_titulo": "Suma a tu plan",
    "x_tienes": "Tienes {n} {que}: los mantenemos si renuevas con ellos.",
    "x_tienes_uno": "Tienes {n} {que}: lo mantenemos si renuevas con él.",
    "x_ayuda": "Se pagan junto con tu plan, en un solo pago, y duran lo mismo que este periodo.",
    "x_cada_mes": "S/ {precio} al mes cada uno",
    "x_cada_anio": "S/ {precio} al año cada uno",
    "x_actualizar": "Actualizar total",
    "x_plan": "Plan S/ {monto}",
    "x_total": "Total: S/ {total}",
    "x_error": "Revisa las cantidades: van de 0 a {max}.",
    "e_extras": "No pudimos sumar esos complementos. Revisa las cantidades e inténtalo otra vez.",
    "sumamos": "Cada mes sumamos herramientas: las que más pide la comunidad y las que exigen los cambios de normas tributarias.",
    "pide": "Pide una herramienta",
    # Cuadro al intentar salir (una vez por visita; cada pregunta se puede saltar)
    "s_titulo": "Antes de irte, ¿nos ayudas con 3 toques?",
    "s_frena": "¿Qué te frena?",
    "s_frena_op": [("caro", "Es caro"), ("no_se", "Aún no sé si me sirve"), ("otra", "Uso otra herramienta"), ("mirando", "Solo estoy mirando")],
    "s_clientes": "¿Cuántos clientes tienes?",
    "s_clientes_op": [("1-10", "1-10"), ("11-30", "11-30"), ("31+", "31 o más")],
    "s_paga": "¿Ya pagas otras herramientas para tu trabajo?",
    "s_paga_op": [("si", "Sí"), ("no", "No")],
    "s_saltar": "Saltar",
    "s_gracias": "Gracias. Lo tomamos en cuenta.",
    "s_caro": "¿Y si pagas el año? {plan}: S/ {anual} por 12 meses. Ahorras {n} meses.",
    "s_caro_boton": "Ver el anual",
    "s_grande": "Con 31 clientes o más te conviene el plan {plan}: {para}.",
    "s_grande_boton": "Ver el plan {plan}",
    "s_cerrar": "Cerrar",
    "cubre_renovacion": "Tu plan vence el {vence}. Con este pago pasa al {nuevo}.",
    "congelado": "Precio congelado: renuevas a S/ {precio} al mes mientras mantengas tu suscripción.",
    "ya_pague": "Ya pagué",
    "con_que": "¿Con qué pagaste?",
    "titular": "Apellidos y nombres del titular de la billetera",
    "titular_ayuda": "Escríbelos como aparecen en {medios}. Con ese nombre ubicamos tu pago al instante.",
    "titular_ejemplo": "Ej.: Pérez García Juan",
    "cuando": "¿Cuándo pagaste?",
    "hoy": "Hoy", "ayer": "Ayer",
    "hora": "Hora aproximada",
    "enviar": "Ya pagué S/ {monto}",
    "enviando": "Enviando…",
    "despues": "Si tu pago llegó, tu plan se activa al instante. Si no lo encontramos, lo verificamos nosotros.",
    "buscando": "Buscando tu pago…",
    "activado": "¡Listo! Tu plan {plan} está activo hasta el {fecha}.",
    "activado_det": "Encontramos tu pago de S/ {monto} por {medio}.",
    # Aviso recibido
    "recibido": "Recibimos tu aviso de pago",
    "recibido_det": "S/ {monto} por {medio} · titular: {pagador} · {cuando}",
    "recibido_linea": "Tu plan {plan} se activa cuando verifiquemos el pago en nuestra cuenta. No tienes que hacer nada más: lo verás en Mi plan.",
    "recibido_wa": "¿Algún dato está mal? Escríbenos",
    "recibido_wa_msg": "Hola, avisé un pago del plan {plan} del Club de Contadores y quiero corregir un dato.",
    "rechazado": "No pudimos verificar el pago que nos avisaste el {fecha}.",
    "rechazado_motivo": "Motivo: {motivo}.",
    "rechazado_sigue": "Revisa los datos y avísanos otra vez.",
    "rechazado_wa": "O escríbenos por WhatsApp",
    "ver_mi_plan": "Ver mi plan",
    "volver": "Volver al Club",
    # Errores al enviar
    "e_sesion": "Ingresa al Club para avisar tu pago.",
    "e_cerrado": "Por ahora no podemos recibir tu aviso aquí. Escríbenos por WhatsApp.",
    "e_plan": "Ese plan no está disponible.",
    "e_medio": "Elige con qué pagaste.",
    "e_titular": "Escribe el nombre del titular de la billetera, tal como aparece en la app.",
    "e_dia": "Indica si pagaste hoy o ayer.",
    "e_hora": "Indica la hora aproximada del pago (por ejemplo 10:30).",
    "e_futuro": "Esa hora todavía no llega. Revisa el día y la hora.",
    "e_pendiente": "Ya tenemos un aviso tuyo en verificación.",
    "e_plan_mayor": "Ya tienes un plan que incluye este.",
    "e_falla": "No pudimos registrar tu aviso. Inténtalo otra vez.",
}


# =============================================================================================
# LOGICA PURA
# =============================================================================================
def nombre_titular(v) -> str:
    """El nombre tal como lo escribio, sin espacios de mas. '' si no parece un nombre
    (menos de 3 caracteres, mas de 80, sin letras o con saltos de linea)."""
    crudo = str(v or "")
    if any(ord(c) < 32 for c in crudo):
        return ""
    s = " ".join(crudo.split())
    return s if 3 <= len(s) <= 80 and sum(c.isalpha() for c in s) >= 2 else ""


def momento_pago(dia: str, hora: str, ahora: datetime) -> tuple[datetime | None, str | None]:
    """('hoy' | 'ayer', 'HH:MM') -> momento en hora de Lima. Error: dia | hora | futuro."""
    if dia not in ("hoy", "ayer"):
        return None, "dia"
    try:
        h = time.fromisoformat((hora or "").strip()).replace(tzinfo=None)
    except ValueError:
        return None, "hora"
    d = ahora.astimezone(planes.LIMA).date() - timedelta(days=1 if dia == "ayer" else 0)
    m = datetime.combine(d, h, tzinfo=planes.LIMA)
    if m > ahora + TOLERANCIA_FUTURO:
        return None, "futuro"
    return m, None


def cuando_txt(m: datetime, hoy: date) -> str:
    """'hoy a las 10:30 a. m.' / 'ayer a las 9:05 p. m.' / '6 de diciembre a las 4:00 p. m.'"""
    m = m.astimezone(planes.LIMA)
    hora = f"{m.hour % 12 or 12}:{m.minute:02d} {'a. m.' if m.hour < 12 else 'p. m.'}"
    dias = (hoy - m.date()).days
    dia = "hoy" if dias == 0 else "ayer" if dias == 1 else f"el {m.day} de {suscripciones.MESES_ES[m.month]}"
    return f"{dia} a las {hora}"


def medios_txt(bills: list[dict], articulo: str = "") -> str:
    """'Yape o Plin' / 'Yape'. Con articulo: 'tu Yape o tu Plin'."""
    return " o ".join((articulo + " " if articulo else "") + b["nombre"] for b in bills)


def rechazo_visible(sol: dict | None, ahora: datetime) -> bool:
    return bool(sol and sol["estado"] == "rechazado" and sol["resuelto_en"]
                and ahora - sol["resuelto_en"] <= timedelta(days=RECHAZO_VISIBLE_DIAS))


def mensaje(plantilla: str | None, **valores) -> str:
    out = plantilla or ""
    for k, v in valores.items():
        out = out.replace("{" + k + "}", str(v))
    return out


# =============================================================================================
# LECTURA Y ESCRITURA
# =============================================================================================
_COLS = ("id, persona_id, plan_codigo, meses, monto, canal, pagador, pagado_aprox, estado, creado_en, resuelto_en, "
         "resuelto_por, suscripcion_id, motivo")

# Pagina de gracias (/mi-plan) tambien para la cola manual: el socio la ve UNA vez, la primera que entra
# despues de que su aviso quedo 'activado'. La cookie guarda el id del aviso ya celebrado.
COOKIE_CELEBRADO = "club_celebrado"
CELEBRAR_DIAS = 14


async def ultima_de(persona_id) -> dict | None:
    """El aviso mas reciente de la persona (en cualquier estado), o None."""
    if db.demo_mode() or db._pool is None or not persona_id:
        return None
    try:
        r = await db._pool.fetchrow(f"SELECT {_COLS} FROM club_pago_solicitud WHERE persona_id = $1::uuid "
                                    "ORDER BY (estado = 'pendiente') DESC, creado_en DESC, id DESC LIMIT 1", str(persona_id))
    except Exception as e:                      # tabla sin crear: nadie tiene avisos
        planes.log.error("pagos: no pude leer club_pago_solicitud (%s)", e)
        return None
    return dict(r) if r else None


async def por_celebrar(persona_id, visto: str | None) -> dict | None:
    """El aviso activado hace CELEBRAR_DIAS o menos que el socio aun no vio celebrado, o None."""
    sol = await ultima_de(persona_id)
    if not sol or sol["estado"] != "activado" or not sol["resuelto_en"] or str(sol["id"]) == (visto or ""):
        return None
    return sol if datetime.now(planes.LIMA) - sol["resuelto_en"] <= timedelta(days=CELEBRAR_DIAS) else None


async def pendiente_de(persona_id) -> dict | None:
    s = await ultima_de(persona_id)
    return s if s and s["estado"] == "pendiente" else None


async def crear(persona_id, plan: str, monto: Decimal, canal: str, pagador: str, pagado_aprox: datetime,
                meses: int = 1) -> bool:
    """Registra el aviso. False si la persona ya tiene uno pendiente."""
    try:
        await db._pool.execute(
            "INSERT INTO club_pago_solicitud (persona_id, plan_codigo, meses, monto, canal, pagador, pagado_aprox) "
            "VALUES ($1::uuid, $2, $7, $3, $4, $5, $6)", str(persona_id), plan, monto, canal, pagador, pagado_aprox, meses)
    except asyncpg.UniqueViolationError:
        return False
    return True


async def marcar(solicitud_id: int, estado: str, admin_id, *, persona_id=None, suscripcion_id: int | None = None,
                 motivo: str = "") -> bool:
    """Cierra un aviso pendiente como 'activado' o 'rechazado'. Solo desde el panel."""
    r = await db._pool.execute(
        "UPDATE club_pago_solicitud SET estado = $2, resuelto_en = now(), resuelto_por = $3::uuid, suscripcion_id = $4, motivo = $5 "
        "WHERE id = $1 AND estado = 'pendiente' AND ($6::uuid IS NULL OR persona_id = $6::uuid)",
        solicitud_id, estado, str(admin_id) if admin_id else None, suscripcion_id, motivo or None,
        str(persona_id) if persona_id else None)
    return r.endswith(" 1")


async def pendientes() -> list[dict]:
    """Para el panel: avisos por verificar, el mas antiguo primero, con el socio y su WhatsApp ya redactado."""
    datos = await planes.cargar()
    cfg = datos["config"]
    if cfg.get("_pagos") == "0" or db._pool is None:
        return []
    nombres = {p["codigo"]: p["nombre"].replace("{precio}", planes._num(p["precio_mensual"])) for p in datos["planes"]}
    medios = dict(planes.BILLETERAS)
    hoy = suscripciones.hoy_lima()
    out = []
    for r in await db._pool.fetch(
            f"SELECT {', '.join('q.' + c for c in _COLS.split(', '))}{', q.pagook_pago_id' if cfg.get('_pagook') == '1' else ''}, "
            "p.dni, p.nombre_completo, p.nombres, p.whatsapp "
            "FROM club_pago_solicitud q JOIN personas p ON p.id = q.persona_id WHERE q.estado = 'pendiente' ORDER BY q.creado_en, q.id"):
        d = dict(r)
        d.update(plan_nombre=nombres.get(d["plan_codigo"], d["plan_codigo"]), medio=medios.get(d["canal"], d["canal"]),
                 monto_txt=planes._num(d["monto"]), cuando=cuando_txt(d["pagado_aprox"], hoy), aviso=cuando_txt(d["creado_en"], hoy),
                 nombre=d["nombre_completo"] or d["nombres"] or "")
        primer = (d["nombres"] or d["nombre_completo"] or "").strip().split(" ")[0].title()
        d["wa"] = suscripciones.enlace_whatsapp(d["whatsapp"], mensaje(
            cfg.get("pago_consulta_msg"), nombre=primer, plan=d["plan_nombre"], monto=d["monto_txt"], medio=d["medio"]))
        out.append(d)
    return out


# =============================================================================================
# PANTALLAS
# =============================================================================================
def _plan_de_pago(datos: dict, codigo: str) -> dict | None:
    return next((p for p in datos["planes"] if p["codigo"] == codigo and Decimal(str(p["precio_mensual"])) > 0), None)


async def _ya_lo_incluye(persona_id, datos: dict, codigo: str) -> bool:
    """True si la persona tiene hoy un plan MAS ALTO que este (pagarlo no le sumaria nada)."""
    mio = await suscripciones.plan_de(persona_id)
    orden = {p["codigo"]: p["orden"] for p in datos["planes"]}
    return mio["estado"] != "sin_plan" and orden.get(mio["codigo"], 0) > orden.get(codigo, 0)


@router.get("/plan/{codigo}", response_class=HTMLResponse)
async def pagina(request: Request, codigo: str):
    from . import club
    datos = await planes.cargar()
    cfg = datos["config"]
    p = _plan_de_pago(datos, codigo)
    if not p:
        return RedirectResponse(club.inicio(request), status_code=303)
    if not planes.pago_abierto(cfg):            # sin pantalla de pago: el portal ofrece el WhatsApp
        return RedirectResponse(club.url_portal(request, codigo), status_code=303)
    s = await club.socio_actual(request)
    if not s:
        return RedirectResponse(club.url_entrar(f"/plan/{codigo}"), status_code=303)
    if not s.get("persona_id"):                 # socio antiguo sin cuenta con DNI: el plan va con la persona
        return RedirectResponse("/activar", status_code=303)
    if await _ya_lo_incluye(s["persona_id"], datos, codigo):
        return RedirectResponse("/mi-plan", status_code=303)
    if (await por_celebrar(s["persona_id"], request.cookies.get(COOKIE_CELEBRADO))
            and (await suscripciones.plan_de(s["persona_id"]))["estado"] == "vigente"):
        return RedirectResponse("/mi-plan", status_code=303)       # lo activo la cola manual: primero, las gracias

    periodo = request.query_params.get("periodo", "mensual")
    prop, oferta = await propuesta(s["persona_id"], codigo, periodo)
    if not prop:                                 # periodo que no existe o "completar" fuera de plazo: al mensual
        return RedirectResponse(f"/plan/{codigo}", status_code=303)
    from . import embudo
    await embudo.registrar(request, "ver_pago", codigo, s["persona_id"])

    ahora, hoy = datetime.now(planes.LIMA), suscripciones.hoy_lima()
    nombres = {x["codigo"]: x["nombre"].replace("{precio}", planes._num(x["precio_mensual"])) for x in datos["planes"]}
    medios = dict(planes.BILLETERAS)
    bills = planes.billeteras(cfg)
    sol = await ultima_de(s["persona_id"])
    pendiente = rechazado = None
    if sol and sol["estado"] == "pendiente":
        pendiente = {"plan": nombres.get(sol["plan_codigo"], sol["plan_codigo"]), "plan_codigo": sol["plan_codigo"],
                     "monto": planes._num(sol["monto"]), "medio": medios.get(sol["canal"], sol["canal"]),
                     "pagador": sol["pagador"], "cuando": cuando_txt(sol["pagado_aprox"], hoy)}
        pendiente["wa"] = suscripciones.enlace_whatsapp(cfg.get("whatsapp_club"), TX["recibido_wa_msg"].format(plan=pendiente["plan"]))
    elif rechazo_visible(sol, ahora):
        rechazado = {"fecha": suscripciones.fecha_larga(sol["creado_en"].astimezone(planes.LIMA).date()), "motivo": (sol["motivo"] or "").rstrip(". ")}
    # Complementos (clientes y asistentes extra, app/complementos.py): se pagan JUNTO con el plan, en un
    # solo monto que calcula el servidor. Solo con un plan que trae buzón, en mensual o anual.
    from . import complementos
    extras, tienes, pedidas = None, [], False
    ctx = await suscripciones._contexto()
    if periodo in ("mensual", "anual") and suscripciones.clientes_buzon(ctx, codigo):
        pedido_url = dict(request.query_params)
        pedidas = any(c in pedido_url for c in complementos.CAMPOS)          # el socio ya eligió cantidades (aunque sean 0)
        if prop["tipo"] == "renovacion":
            # Al renovar se precarga lo que ya tiene vigente y termina con este periodo (no los sueltos que lo
            # superan); puede editarlo hasta 0 y ve el total antes de pagar.
            vig = await complementos.renovables(s["persona_id"], hoy, ctx["gracia"], prop["anterior"]["vence"])
            tienes = [TX["x_tienes_uno" if n == 1 else "x_tienes"].format(n=n, que=f"{tipo} extra" if n == 1 else f"{tipo}s extra")
                      for tipo, n in (("cliente", vig["cliente"]), ("asistente", vig["asistente"])) if n]
            if not pedidas:
                pedido_url.update({"clientes": min(vig["cliente"], complementos.CANTIDAD_MAX),
                                   "asistentes": min(vig["asistente"], complementos.CANTIDAD_MAX)})
        extras = await complementos.para_pago(pedido_url, prop["meses"])
    # En los enlaces Mensual / Anual viajan las cantidades elegidas, también los ceros (para no volver a precargar).
    q_extras = ("&".join(f"{o['campo']}={o['cantidad']}" for o in extras["opciones"] if o["cantidad"] or pedidas)
                if extras else "")
    monto = planes._num(prop["total"] + (extras["total"] if extras else 0))
    actual = prop["anterior"]
    if periodo == "completar":
        cubre = TX["cubre_completar"].format(vence=suscripciones.fecha_larga(oferta["vence"]))
        unidad = TX["una_vez"]
    elif prop["tipo"] == "renovacion":
        cubre = TX["cubre_renovacion"].format(vence=suscripciones.fecha_larga(actual["vence"]), nuevo=suscripciones.fecha_larga(prop["vence"]))
        unidad = TX["al_anio"] if periodo == "anual" else planes.TEXTOS["al_mes"]
    else:
        cubre = TX["cubre_alta_anual" if periodo == "anual" else "cubre_alta"]
        unidad = TX["al_anio"] if periodo == "anual" else planes.TEXTOS["al_mes"]
    # Selector Mensual / Anual (solo si el plan ofrece anual; no en "completar" ni con un aviso pendiente)
    selector = None
    if periodo != "completar" and prop.get("anual") is not None:
        mensual = prop["precio_mensual"]
        selector = {"actual": periodo, "mensual": {"precio": planes._num(mensual), "url": f"/plan/{codigo}" + (f"?{q_extras}" if q_extras else "")},
                    "anual": {"precio": planes._num(prop["anual"]), "url": f"/plan/{codigo}?periodo=anual" + (f"&{q_extras}" if q_extras else ""),
                              "ahorras": TX["ahorras"].format(n=ahorro_meses(mensual, prop["anual"]))}}
    # Para el cuadro de salida: el anual de este plan ("Es caro") y el plan mas grande ("31 o mas" clientes).
    anual_salida = None
    prop_anual = prop if periodo == "anual" else (await suscripciones.proponer(s["persona_id"], codigo, 12))
    if periodo != "anual" and prop_anual and prop_anual.get("anual") is not None:
        anual_salida = {"plan": nombres[codigo], "anual": planes._num(prop_anual["anual"]),
                        "n": ahorro_meses(prop_anual["precio_mensual"], prop_anual["anual"]), "url": f"/plan/{codigo}?periodo=anual"}
    mayor = max((x for x in datos["planes"] if Decimal(str(x["precio_mensual"])) > 0), key=lambda x: x["orden"], default=None)
    grande = None
    if mayor and mayor["codigo"] != codigo:
        grande = {"plan": nombres[mayor["codigo"]], "para": (mayor.get("para_que") or "").strip().lower(),
                  "url": f"{club.inicio(request)}#plan-{mayor['codigo']}"}
    return club.templates.TemplateResponse(request, "club/pago.html", {
        "s": s, "inicio": club.inicio(request), "tx": TX, "plan": {
            "codigo": codigo, "nombre": nombres[codigo], "titular": p["titular"].replace("{precio}", planes._num(p["precio_mensual"])),
            "precio": planes._num(prop["total"]), "lista": planes._num(prop["precio_lista"])},
        "extras": ({**extras, "tienes": tienes, "total_txt": planes._num(extras["total"]),
                    "detalle": [{**d, "monto_txt": planes._num(d["monto"])} for d in extras["detalle"]]} if extras else None),
        "tipo": "completar" if periodo == "completar" else prop["tipo"], "periodo": periodo, "unidad": unidad,
        "selector": selector, "oferta_hasta": hora_larga(oferta["hasta"]) if oferta else "",
        "monto": monto, "bills": bills, "titular": planes.titular_pago(cfg, bills), "medios": medios_txt(bills), "tu_medios": medios_txt(bills, "tu"),
        "un_numero": len({b["numero"] for b in bills}) == 1, "cubre": cubre,
        "congelado": TX["congelado"].format(precio=planes._num(prop["precio_congelado"])) if prop["precio_congelado"] is not None else "",
        "pendiente": pendiente, "rechazado": rechazado, "al_mes": planes.TEXTOS["al_mes"],
        "wa_club": suscripciones.enlace_whatsapp(cfg.get("whatsapp_club"), planes.TEXTOS["wa_msg"].format(plan=nombres[codigo])),
        "hora_ahora": ahora.strftime("%H:%M"), "salida": {"anual": anual_salida, "grande": grande},
    }, headers={"Cache-Control": "no-store"})


def ahorro_meses(mensual, anual) -> int:
    """Cuantos meses se ahorra el anual frente a 12 mensuales (5 y 50 -> 2)."""
    m = Decimal(str(mensual))
    return int(round(12 - Decimal(str(anual)) / m)) if m > 0 else 0


def hora_larga(m: datetime) -> str:
    """'12 de diciembre de 2026 a las 10:30' (hora de Lima)."""
    m = m.astimezone(planes.LIMA)
    return f"{suscripciones.fecha_larga(m.date())} a las {m.strftime('%H:%M')}"


async def propuesta(persona_id, codigo: str, periodo: str) -> tuple[dict | None, dict | None]:
    """(propuesta con 'total' y 'meses', oferta 'completar' o None). El monto lo pone SIEMPRE el servidor.
    - mensual: 1 mes · anual: 12 meses al precio anual · completar: 11 meses por anual - lo ya pagado."""
    if periodo == "completar":
        of = await suscripciones.completar_anual(persona_id)
        if not of or of["plan"] != codigo:
            return None, None
        prop = await suscripciones.proponer(persona_id, codigo, of["meses"])
        return ({**prop, "total": of["monto"]} if prop else None), of
    if periodo not in ("mensual", "anual"):
        return None, None
    prop = await suscripciones.proponer(persona_id, codigo, 12 if periodo == "anual" else 1)
    if not prop or (periodo == "anual" and prop.get("anual") is None):
        return None, None
    return prop, None


async def a_cola(persona_id, plan: str, monto: Decimal, canal: str, pagador: str, pagado_aprox: datetime,
                 meses: int = 1) -> str:
    """Aviso para verificar a mano. -> 'ok' | 'pendiente' (ya tenia uno)."""
    return "ok" if await crear(persona_id, plan, monto, canal, pagador, pagado_aprox, meses) else "pendiente"


async def reservar(persona_id, plan: str, monto: Decimal, canal: str, pagador: str, pagado_aprox: datetime, *,
                   pagook_pago_id: str, pagook_nombre: str | None = None, meses: int = 1) -> str:
    """Crea el aviso 'pendiente'. -> 'ok' | 'pendiente' (la persona ya tiene uno) | 'pago_usado' (ese pago de PagoOK ya
    esta ligado a otro aviso: la unicidad es de la base)."""
    try:
        await db._pool.execute(
            "INSERT INTO club_pago_solicitud (persona_id, plan_codigo, meses, monto, canal, pagador, pagado_aprox, "
            "pagook_pago_id, pagook_nombre, via) VALUES ($1::uuid, $2, $10, $3, $4, $5, $6, $7, $8, $9)",
            str(persona_id), plan, monto, canal, pagador, pagado_aprox, pagook_pago_id, pagook_nombre,
            "pagook", meses)
    except asyncpg.UniqueViolationError as e:
        return "pago_usado" if "pagook" in str(getattr(e, "constraint_name", "") or e) else "pendiente"
    return "ok"


async def soltar_pago(persona_id) -> None:
    """El reclamo en PagoOK no prospero: el aviso sigue 'pendiente' (cola manual) y libera el pago."""
    await db._pool.execute("UPDATE club_pago_solicitud SET pagook_pago_id = NULL, pagook_nombre = NULL, via = 'manual' "
                           "WHERE persona_id = $1::uuid AND estado = 'pendiente'", str(persona_id))


async def cerrar_automatico(persona_id, suscripcion_id: int) -> bool:
    """Aviso 'pendiente' -> 'activado' por el cobro automatico (sin administrador)."""
    r = await db._pool.execute(
        "UPDATE club_pago_solicitud SET estado = 'activado', resuelto_en = now(), resuelto_por = NULL, suscripcion_id = $2 "
        "WHERE persona_id = $1::uuid AND estado = 'pendiente'", str(persona_id), suscripcion_id)
    return r.endswith(" 1")


async def _cobrar_con_pagook(persona_id, plan: str, canal: str, titular: str, prop: dict, datos: dict) -> dict:
    """Intenta el cobro automatico. -> {'activado': bool, ...}. Si no se puede, deja el aviso en la cola manual."""
    ahora = datetime.now(planes.LIMA)
    monto, meses = prop["total"], prop["meses"]
    cola = {"activado": False}
    if not pagook.configurado() or datos["config"].get("_pagook") != "1":
        return {**cola, "estado": await a_cola(persona_id, plan, monto, canal, titular, ahora, meses)}
    veredicto, buenos, motivo = await pagook.buscar(monto, titular)
    if veredicto != "uno":
        planes.log.info("pagos: cobro automatico sin pago unico (%s%s): va a la cola manual",
                        veredicto, f", {motivo}" if motivo else "")
        return {**cola, "estado": await a_cola(persona_id, plan, monto, canal, titular, ahora, meses)}
    pago = buenos[0]
    pid = str(pago["id"])
    momento = pagook.hora_pago(pago) or ahora
    banco = pago.get("banco") if pago.get("banco") in ("yape", "plin") else canal
    # 1) Reservar: el indice unico impide que otro aviso use este mismo pago.
    r = await reservar(persona_id, plan, monto, banco, titular, momento, pagook_pago_id=pid, pagook_nombre=pago.get("nombre"),
                       meses=meses)
    if r == "pendiente":
        return {**cola, "estado": r}
    if r == "pago_usado":                          # ese pago ya activo (o espera) a otra persona
        return {**cola, "estado": await a_cola(persona_id, plan, monto, canal, titular, ahora, meses)}
    # 2) Reclamar en PagoOK (atomico alla).
    rec = await pagook.reclamar(pid)
    if not rec["ok"]:
        await soltar_pago(persona_id)
        return {**cola, "estado": "ok"}
    # 3) Activar el plan y cerrar el aviso. Si algo falla aqui, el pago ya es nuestro: queda 'pendiente' con su id
    #    para que el administrador lo termine desde el panel (no se pierde ni se reclama dos veces).
    try:
        activa = await suscripciones.activar(
            persona_id, plan, meses, precio_cobrado=prop.get("plan_total", monto), canal=banco, pagado_en=momento, pagador=titular,
            nota="Cobro automático con PagoOK", pagook_pago_id=pid, comprobante="", admin_id=None, origen="automatico")
        if not activa:
            raise RuntimeError("proponer devolvio None")
        await cerrar_automatico(persona_id, activa["id"])
    except Exception:
        planes.log.exception("pagos: PagoOK reclamado pero no pude activar el plan (pago %s)", pid)
        return {**cola, "estado": "ok", "reclamado_sin_activar": True}
    # 4) Complementos pagados con el plan (si los hay): las mismas fechas de ese periodo. Si este paso fallara,
    #    el pago y el plan ya están: el panel lo muestra en «Complementos pagados sin activar».
    if prop.get("extras"):
        try:
            from . import complementos
            await complementos.activar(persona_id, prop["extras"], inicio=activa["inicio"], vence=activa["vence"], meses=meses,
                                       origen="con_plan", suscripcion_id=activa["id"], canal=banco, pagado_en=momento,
                                       pagador=titular, nota="Pagado junto con el plan (cobro automático)", pagook_pago_id=pid)
            await suscripciones._avisar_alerta(persona_id, "complemento")
        except Exception:
            planes.log.exception("pagos: plan activado pero no pude registrar sus complementos (pago %s)", pid)
    return {"activado": True, "estado": "ok", "vence": activa["vence"], "plan": plan, "monto": monto, "medio": banco}


@router.post("/api/club/pago")
async def api_ya_pague(payload: dict, request: Request):
    from . import club
    s = await club.socio_actual(request)
    if not s or not s.get("persona_id"):
        return JSONResponse({"ok": False, "error": TX["e_sesion"]}, status_code=401)
    datos = await planes.cargar()
    cfg = datos["config"]
    if not planes.pago_abierto(cfg):
        return JSONResponse({"ok": False, "error": TX["e_cerrado"]}, status_code=409)
    codigo = str(payload.get("plan") or "")
    if not _plan_de_pago(datos, codigo):
        return JSONResponse({"ok": False, "error": TX["e_plan"]}, status_code=422)
    canal = str(payload.get("medio") or "")
    if canal not in {b["canal"] for b in planes.billeteras(cfg)}:
        return JSONResponse({"ok": False, "error": TX["e_medio"]}, status_code=422)
    pagador = nombre_titular(payload.get("titular"))
    if not pagador:
        return JSONResponse({"ok": False, "error": TX["e_titular"]}, status_code=422)
    if await _ya_lo_incluye(s["persona_id"], datos, codigo):
        return JSONResponse({"ok": False, "error": TX["e_plan_mayor"]}, status_code=409)
    if await pendiente_de(s["persona_id"]):
        return JSONResponse({"ok": False, "error": TX["e_pendiente"]}, status_code=409)
    # El monto lo pone el servidor, nunca el navegador: mensual, anual o "completa tu año" (si sigue en plazo).
    prop, _ = await propuesta(s["persona_id"], codigo, str(payload.get("periodo") or "mensual"))
    if not prop:
        return JSONResponse({"ok": False, "error": TX["e_oferta"]}, status_code=409)
    # Complementos pagados junto con el plan: el total (plan + complementos) también lo pone el servidor.
    pedido = {}
    crudo = payload.get("extras") if isinstance(payload.get("extras"), dict) else {}
    if any(str(v if v is not None else "").strip() not in ("", "0") for v in crudo.values()):
        from . import complementos
        periodo = str(payload.get("periodo") or "mensual")
        ofrece = None
        if periodo in ("mensual", "anual") and suscripciones.clientes_buzon(await suscripciones._contexto(), codigo):
            ofrece = await complementos.para_pago(crudo, prop["meses"])
        if not ofrece or ofrece["error"] or not ofrece["detalle"]:
            return JSONResponse({"ok": False, "error": TX["e_extras"]}, status_code=422)
        pedido = ofrece["pedido"]
        prop = {**prop, "plan_total": prop["total"], "total": prop["total"] + ofrece["total"], "extras": ofrece["detalle"]}
    from . import embudo
    await embudo.registrar(request, "ya_pague", codigo, s["persona_id"])
    try:
        res = await _cobrar_con_pagook(s["persona_id"], codigo, canal, pagador, prop, datos)
    except Exception:
        planes.log.exception("pagos: no pude registrar el aviso")
        return JSONResponse({"ok": False, "error": TX["e_falla"]}, status_code=500)
    if res["estado"] == "pendiente":
        return JSONResponse({"ok": False, "error": TX["e_pendiente"]}, status_code=409)
    if pedido:                                   # el aviso recuerda qué complementos se pagaron con el plan
        try:
            await complementos.anotar_en_solicitud(s["persona_id"], pedido)
        except Exception:
            planes.log.exception("pagos: no pude anotar los complementos en el aviso")
    return JSONResponse({"ok": True, "activado": res["activado"]}, headers={"Cache-Control": "no-store"})
