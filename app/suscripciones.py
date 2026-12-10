"""
Suscripciones del Club: que plan tiene una persona, hasta cuando, y que puede usar.

- Una fila de club_suscripcion = un periodo pagado. NADA marca vencidos: el estado se calcula
  al leer, con la fecha de hoy (hora de Lima).
      vigente   inicio <= hoy <= vence
      gracia    vencio hace `gracia_dias` o menos (club_config): conserva acceso y precio congelado
      sin_plan  lo demas -> plan gratis
- Renovar el mismo plan = otra fila cuyo inicio es el vence de la anterior (pagar antes no hace
  perder dias). Cambiar de plan = fila nueva desde hoy; mientras dos filas cubren el dia, manda
  el plan mas alto de la escalera.
- Precio congelado: quien entra hasta `oferta_hasta` guarda el precio mensual de ese dia en su
  fila; al renovar el MISMO plan sin salirse de la gracia, lo conserva.
- puede(persona, herramienta): la unica puerta. Con club_config.acceso_por_plan = 0 no exige
  plan (todo sigue como antes); con 1, la herramienta tiene que estar en el plan de la persona.

La parte de arriba es logica pura (sin base), para poder probarla; la de abajo lee y escribe.
"""
from __future__ import annotations

import calendar
from datetime import date, datetime, timedelta
from decimal import Decimal
from urllib.parse import quote

from . import db, planes

ESTADOS = ("vigente", "gracia", "sin_plan")
MESES_MAX = 36
CANALES = ("yape", "plin", "transferencia", "efectivo", "cortesia")
MESES_ES = ["", "enero", "febrero", "marzo", "abril", "mayo", "junio", "julio", "agosto",
            "setiembre", "octubre", "noviembre", "diciembre"]


def hoy_lima() -> date:
    return datetime.now(planes.LIMA).date()


def fecha_larga(d: date) -> str:
    return f"{d.day} de {MESES_ES[d.month]} de {d.year}"


def sumar_meses(d: date, n: int) -> date:
    """Mismo dia, n meses despues; si el mes no tiene ese dia, su ultimo dia (31 ene + 1 -> 28 feb)."""
    m = d.month - 1 + n
    anio, mes = d.year + m // 12, m % 12 + 1
    return date(anio, mes, min(d.day, calendar.monthrange(anio, mes)[1]))


def fecha_o_none(v: str | None) -> date | None:
    try:
        return date.fromisoformat((v or "").strip())
    except ValueError:
        return None


def entero(v, por_defecto: int) -> int:
    try:
        return max(0, int(str(v).strip()))
    except (TypeError, ValueError):
        return por_defecto


# =============================================================================================
# LOGICA PURA
# =============================================================================================
def estado(filas: list[dict], orden: dict[str, int], hoy: date, gracia_dias: int) -> dict:
    """Plan y estado de una persona a partir de sus periodos NO anulados.
    -> {codigo, estado, vence, gracia_hasta, dias, precio_congelado}. Sin plan: codigo 'gratis'."""
    filas = [f for f in filas if f["plan_codigo"] in orden]
    al_dia = [f for f in filas if f["inicio"] <= hoy <= f["vence"]]
    en_gracia = [f for f in filas if f["vence"] < hoy <= f["vence"] + timedelta(days=gracia_dias)]
    grupo, est = (al_dia, "vigente") if al_dia else (en_gracia, "gracia")
    if not grupo:
        return {"codigo": "gratis", "estado": "sin_plan", "vence": None, "gracia_hasta": None, "dias": None,
                "precio_congelado": None}
    codigo = max(grupo, key=lambda f: (orden[f["plan_codigo"]], f["vence"]))["plan_codigo"]
    del_plan = sorted((f for f in filas if f["plan_codigo"] == codigo), key=lambda f: f["vence"])
    ultima = max((f for f in grupo if f["plan_codigo"] == codigo), key=lambda f: f["vence"])
    # Renovaciones pagadas por adelantado: el vencimiento real es el final de la cadena.
    for f in del_plan:
        if f["inicio"] <= ultima["vence"] < f["vence"]:
            ultima = f
    vence = ultima["vence"]
    return {"codigo": codigo, "estado": est, "vence": vence, "gracia_hasta": vence + timedelta(days=gracia_dias),
            "dias": (vence - hoy).days, "precio_congelado": ultima.get("precio_congelado")}


def nuevo_periodo(filas: list[dict], orden: dict[str, int], plan: str, meses: int, hoy: date,
                  gracia_dias: int) -> dict:
    """Fechas del periodo que se va a activar. Mismo plan vigente o en gracia -> renovacion (empieza
    donde termino el anterior). Si no, alta o cambio de plan (empieza hoy)."""
    e = estado(filas, orden, hoy, gracia_dias)
    if e["codigo"] == plan and e["estado"] in ("vigente", "gracia"):
        inicio, tipo = e["vence"], "renovacion"
    else:
        inicio, tipo = hoy, ("cambio" if e["estado"] != "sin_plan" else "alta")
    return {"inicio": inicio, "vence": sumar_meses(inicio, meses), "tipo": tipo, "anterior": e}


def precio_congelado(filas: list[dict], orden: dict[str, int], plan: str, precio_lista: Decimal, dia_pago: date,
                     oferta_hasta: date | None, gracia_dias: int) -> Decimal | None:
    """Precio mensual que queda congelado para el periodo nuevo (None = sin congelar).
    - Renueva el mismo plan sin salirse de la gracia y ya tenia precio congelado -> lo conserva.
    - Entra (alta, cambio de plan o regreso tras la gracia) hasta el ultimo dia de la oferta -> se
      congela el precio de lista de ese dia.
    - Entra despues de la oferta -> sin congelar."""
    e = estado(filas, orden, dia_pago, gracia_dias)
    if e["codigo"] == plan and e["estado"] in ("vigente", "gracia") and e["precio_congelado"] is not None:
        return Decimal(e["precio_congelado"])
    if oferta_hasta and dia_pago <= oferta_hasta:
        return Decimal(precio_lista)
    return None


def aviso(e: dict, aviso_dias: int) -> str | None:
    """Que aviso le toca al socio al entrar: 'por_vencer' (faltan aviso_dias o menos), 'gracia' o None."""
    if e["estado"] == "gracia":
        return "gracia"
    if e["estado"] == "vigente" and e["dias"] is not None and e["dias"] <= aviso_dias:
        return "por_vencer"
    return None


# =============================================================================================
# LECTURA
# =============================================================================================
_COLS = ("id, persona_id, plan_codigo, inicio, vence, meses, precio_cobrado, precio_congelado, origen, canal, "
         "pagado_en, pagador, nota, pagook_pago_id, comprobante, activado_por, creado_en, anulado_en, anulado_motivo")


async def hay_tablas() -> bool:
    if db.demo_mode() or db._pool is None:
        return False
    return bool(await db._pool.fetchval(
        "SELECT to_regclass('club_suscripcion') IS NOT NULL AND to_regclass('club_buzon') IS NOT NULL"))


async def _contexto() -> dict:
    """Lo que hace falta de los planes para calcular: orden de la escalera y parametros."""
    datos = await planes.cargar()
    cfg = datos["config"]
    return {"datos": datos, "cfg": cfg, "orden": {p["codigo"]: p["orden"] for p in datos["planes"]},
            "gracia": entero(cfg.get("gracia_dias"), 7), "aviso": entero(cfg.get("aviso_dias"), 7),
            "oferta_hasta": fecha_o_none(cfg.get("oferta_hasta")),
            "control": (cfg.get("acceso_por_plan") or "0").strip() == "1"}


async def control_activo() -> bool:
    return (await _contexto())["control"]


async def filas_de(persona_id, todas: bool = False) -> list[dict]:
    if db.demo_mode() or db._pool is None or not persona_id:
        return []
    try:
        rows = await db._pool.fetch(
            f"SELECT {_COLS} FROM club_suscripcion WHERE persona_id = $1::uuid"
            + ("" if todas else " AND anulado_en IS NULL") + " ORDER BY inicio DESC, id DESC", str(persona_id))
    except Exception as e:                      # tablas sin crear: nadie tiene plan
        planes.log.error("suscripciones: no pude leer club_suscripcion (%s)", e)
        return []
    return [dict(r) for r in rows]


def _con_plan(e: dict, ctx: dict) -> dict:
    """Agrega al estado los datos del plan (nombre, precio) y el aviso que corresponde."""
    p = next((x for x in ctx["datos"]["planes"] if x["codigo"] == e["codigo"]), None)
    precio = Decimal(p["precio_mensual"]) if p else Decimal(0)
    nombre = p["nombre"].replace("{precio}", planes._num(precio)) if p else "Gratis"
    paga = Decimal(e["precio_congelado"]) if e["precio_congelado"] is not None else precio
    return {**e, "nombre": nombre, "precio_lista": precio, "precio_renovar": paga, "precio_renovar_txt": planes._num(paga),
            "congelado": e["precio_congelado"] is not None, "aviso": aviso(e, ctx["aviso"]),
            "vence_txt": fecha_larga(e["vence"]) if e["vence"] else "",
            "gracia_txt": fecha_larga(e["gracia_hasta"]) if e["gracia_hasta"] else ""}


async def plan_de(persona_id) -> dict:
    """Plan actual de la persona (o el gratis), con nombre, vencimiento, precio de renovacion y aviso."""
    ctx = await _contexto()
    e = estado(await filas_de(persona_id), ctx["orden"], hoy_lima(), ctx["gracia"])
    return _con_plan(e, ctx)


async def puede(persona: dict | None, herramienta: str) -> bool:
    """LA puerta de cada herramienta. `persona` = fila de personas con sesion valida (o None)."""
    ctx = await _contexto()
    if not ctx["control"]:
        return True                              # sin control por plan: manda el interruptor de la herramienta
    from . import identidad
    if persona and persona.get("dni") in identidad.ADMIN_DNI:
        return True
    codigo = estado(await filas_de(persona["id"]), ctx["orden"], hoy_lima(), ctx["gracia"])["codigo"] if persona else "gratis"
    return any(h["herramienta"] == herramienta for h in planes.herramientas_de(ctx["datos"], codigo))


async def limite_de(persona: dict | None, clave: str, por_defecto: int = 0) -> int:
    """Un limite del plan de la persona (p. ej. nn_distritos). Sin plan: el del gratis."""
    ctx = await _contexto()
    codigo = estado(await filas_de(persona["id"]), ctx["orden"], hoy_lima(), ctx["gracia"])["codigo"] if persona else "gratis"
    v = planes.limites_de(ctx["datos"], codigo).get(clave)
    return int(v) if v is not None else por_defecto


async def plan_minimo(herramienta: str) -> dict | None:
    """El primer plan de la escalera que trae la herramienta (para decir cual hace falta)."""
    ctx = await _contexto()
    for p in ctx["datos"]["planes"]:
        if any(h["herramienta"] == herramienta for h in planes.herramientas_de(ctx["datos"], p["codigo"])):
            precio = planes._num(p["precio_mensual"])
            return {"codigo": p["codigo"], "nombre": p["nombre"].replace("{precio}", precio), "precio": precio,
                    "boton": p["boton"].replace("{precio}", precio), "para_que": p["para_que"]}
    return None


# =============================================================================================
# ESCRITURA (solo desde /panel/suscripciones)
# =============================================================================================
async def proponer(persona_id, plan: str, meses: int, dia_pago: date | None = None) -> dict | None:
    """Fechas y precios del periodo que se activaria: lo que el panel muestra antes de confirmar."""
    ctx = await _contexto()
    p = next((x for x in ctx["datos"]["planes"] if x["codigo"] == plan and Decimal(x["precio_mensual"]) > 0), None)
    if not p or not 1 <= meses <= MESES_MAX:
        return None
    filas, hoy = await filas_de(persona_id), hoy_lima()
    per = nuevo_periodo(filas, ctx["orden"], plan, meses, hoy, ctx["gracia"])
    lista = Decimal(p["precio_mensual"])
    cong = precio_congelado(filas, ctx["orden"], plan, lista, dia_pago or hoy, ctx["oferta_hasta"], ctx["gracia"])
    mensual = cong if cong is not None else lista
    return {**per, "plan": plan, "meses": meses, "precio_lista": lista, "precio_congelado": cong,
            "precio_mensual": mensual, "total": mensual * meses}


async def activar(persona_id, plan: str, meses: int, *, precio_cobrado: Decimal, canal: str, pagado_en: datetime | None,
                  pagador: str, nota: str, pagook_pago_id: str, comprobante: str, admin_id,
                  origen: str = "manual") -> dict | None:
    """Registra un periodo pagado (alta, renovacion o cambio de plan). -> la propuesta aplicada, o None."""
    dia_pago = pagado_en.astimezone(planes.LIMA).date() if pagado_en else None
    prop = await proponer(persona_id, plan, meses, dia_pago)
    if not prop:
        return None
    prop["id"] = await db._pool.fetchval(
        """INSERT INTO club_suscripcion (persona_id, plan_codigo, inicio, vence, meses, precio_cobrado, precio_congelado,
               origen, canal, pagado_en, pagador, nota, pagook_pago_id, comprobante, activado_por)
           VALUES ($1::uuid, $2, $3, $4, $5, $6, $7, $15, $8, $9, $10, $11, $12, $13, $14::uuid) RETURNING id""",
        str(persona_id), plan, prop["inicio"], prop["vence"], meses, precio_cobrado, prop["precio_congelado"],
        canal or None, pagado_en, pagador or None, nota or None, pagook_pago_id or None, comprobante or None,
        str(admin_id) if admin_id else None, origen if origen in ("manual", "automatico") else "manual")
    return prop


async def anular(suscripcion_id: int, admin_id, motivo: str) -> bool:
    """Anula un periodo (no se borra: queda en el historial). El acceso se recalcula solo."""
    r = await db._pool.execute(
        "UPDATE club_suscripcion SET anulado_en = now(), anulado_por = $2::uuid, anulado_motivo = $3 "
        "WHERE id = $1 AND anulado_en IS NULL", suscripcion_id, str(admin_id) if admin_id else None, motivo or None)
    return r.endswith(" 1")


async def marcar_buzon(persona_id, clientes: int, admin_id, nota: str = "") -> None:
    """Anota cuantos clientes del buzon quedaron activados a mano en alerta.pe para este socio."""
    await db._pool.execute(
        """INSERT INTO club_buzon (persona_id, clientes, actualizado_por, nota) VALUES ($1::uuid, $2, $3::uuid, $4)
           ON CONFLICT (persona_id) DO UPDATE SET clientes = EXCLUDED.clientes, actualizado_en = now(),
               actualizado_por = EXCLUDED.actualizado_por, nota = EXCLUDED.nota""",
        str(persona_id), clientes, str(admin_id) if admin_id else None, nota or None)


# =============================================================================================
# TABLERO DEL PANEL
# =============================================================================================
def enlace_whatsapp(numero: str | None, mensaje: str) -> str:
    n = "".join(c for c in (numero or "") if c.isdigit())
    return f"https://wa.me/51{n}?text={quote(mensaje)}" if len(n) == 9 else ""


def clientes_buzon(ctx: dict, codigo: str) -> int:
    """Clientes de buzon que da un plan (0 si el plan no trae el buzon o esta cerrado)."""
    if not any(h["herramienta"] == "buzon" for h in planes.herramientas_de(ctx["datos"], codigo)):
        return 0
    return int(planes.limites_de(ctx["datos"], codigo).get("buzon_clientes") or 0)


async def tablero() -> dict:
    """Para el panel: socios con plan (vigente o en gracia), los que vencen pronto con su mensaje de
    WhatsApp ya redactado, y el buzon por activar o por retirar."""
    ctx = await _contexto()
    hoy = hoy_lima()
    rows = await db._pool.fetch(
        """SELECT s.plan_codigo, s.inicio, s.vence, s.precio_congelado, s.persona_id,
                   p.dni, p.nombres, p.nombre_completo, p.whatsapp, coalesce(b.clientes, 0) AS buzon_activado
            FROM personas p
            LEFT JOIN club_suscripcion s ON s.persona_id = p.id AND s.anulado_en IS NULL
                 AND s.vence >= $1::date - $2::int
            LEFT JOIN club_buzon b ON b.persona_id = p.id
            WHERE s.id IS NOT NULL OR coalesce(b.clientes, 0) > 0""", hoy, ctx["gracia"])
    por_persona: dict = {}
    for r in rows:
        d = por_persona.setdefault(r["persona_id"], {"persona_id": str(r["persona_id"]), "dni": r["dni"],
                                                     "nombre": r["nombres"] or r["nombre_completo"] or "",
                                                     "nombre_completo": r["nombre_completo"] or "", "whatsapp": r["whatsapp"],
                                                     "buzon_activado": r["buzon_activado"], "filas": []})
        if r["plan_codigo"]:
            d["filas"].append({"plan_codigo": r["plan_codigo"], "inicio": r["inicio"], "vence": r["vence"],
                               "precio_congelado": r["precio_congelado"]})
    socios, por_vencer, buzon_activar, buzon_retirar = [], [], [], []
    for d in por_persona.values():
        e = _con_plan(estado(d.pop("filas"), ctx["orden"], hoy, ctx["gracia"]), ctx)
        # "nombre" es el de la persona; el del plan va en "nombre_plan".
        d.update({**e, "nombre": d["nombre"], "nombre_plan": e["nombre"]},
                 buzon_plan=clientes_buzon(ctx, e["codigo"]) if e["estado"] != "sin_plan" else 0)
        if e["estado"] != "sin_plan":
            socios.append(d)
            if e["aviso"]:
                msg = (ctx["cfg"].get("aviso_gracia_msg" if e["aviso"] == "gracia" else "aviso_vence_msg") or "")
                for k, v in (("nombre", (d["nombre"] or "").strip().split(" ")[0].title()), ("plan", e["nombre"]),
                             ("fecha", e["vence_txt"]), ("precio", e["precio_renovar_txt"])):
                    msg = msg.replace("{" + k + "}", v)
                d["wa"] = enlace_whatsapp(d["whatsapp"], msg) if msg else ""
                por_vencer.append(d)
        if d["buzon_plan"] > d["buzon_activado"]:
            buzon_activar.append(d)
        elif d["buzon_plan"] < d["buzon_activado"]:
            buzon_retirar.append(d)
    socios.sort(key=lambda d: d["vence"])
    por_vencer.sort(key=lambda d: d["vence"])
    return {"socios": socios, "por_vencer": por_vencer, "buzon_activar": buzon_activar, "buzon_retirar": buzon_retirar,
            "aviso_dias": ctx["aviso"], "gracia_dias": ctx["gracia"], "control": ctx["control"],
            "oferta_hasta": ctx["oferta_hasta"]}
