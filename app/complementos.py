"""
Complementos del plan: clientes extra y asistentes extra del buzón (alerta.pe).
Tablas: sql/alter_v26_complementos.sql. Los asistentes que INCLUYE cada plan son un límite más
de club_plan_limite ('buzon_asistentes', sql/asistentes_por_plan.sql).

Reglas (decididas por Duilio, 2026-12-11):
- Precio por unidad: mensual, o anual = 10 meses por 12 (lo que diga club_complemento).
- Se compran SOLO junto con el alta o la renovación del plan: un solo pago con el total, y el
  monto lo calcula siempre el servidor. Los sueltos los activa el administrador desde el panel,
  con la fecha de vencimiento que él ponga.
- Cada complemento vence con SU periodo, sin prorrata: comprado con el plan, lleva las mismas
  fechas de ese periodo.
- Valen solo mientras el socio tiene un plan con buzón vigente o en gracia, y tienen los mismos
  días de gracia que el plan.

A alerta.pe viajan en el aviso de siempre (app/alerta.py), cada uno con sus fechas: allá se
aplican solos, día a día, aunque un aviso se pierda.

Sin las tablas (alter_v26 sin correr) todo este módulo responde "no hay": el Club queda como antes.
"""
from __future__ import annotations

import json
import logging
from datetime import date, datetime, timedelta
from decimal import Decimal

from . import db, planes

log = logging.getLogger("club.complementos")

CANTIDAD_MAX = 200                       # por complemento y por compra
# Nombre del campo en la pantalla de pago (/plan/p15?clientes=3&asistentes=1) -> tipo del catálogo.
CAMPOS = {"clientes": "cliente", "asistentes": "asistente"}


# =============================================================================================
# LOGICA PURA
# =============================================================================================
def precio(c: dict, cantidad: int, meses: int) -> Decimal:
    """Lo que cuestan `cantidad` unidades por `meses`. Cada bloque de 12 meses va al precio anual
    (si el complemento lo tiene); el resto, al mensual. Igual que suscripciones.total_periodo."""
    mensual, anual = Decimal(c["precio_mensual"]), c.get("precio_anual")
    if anual is not None and Decimal(anual) > 0 and meses % 12 == 0:
        return (Decimal(anual) * (meses // 12) * cantidad).quantize(Decimal("0.01"))
    return (mensual * meses * cantidad).quantize(Decimal("0.01"))


def leer_pedido(origen, cat: list[dict]) -> dict[str, int] | None:
    """Cantidades pedidas -> {'cliente_extra': 3}. `origen` es un dict con 'clientes'/'asistentes'
    (pantalla de pago) o con los códigos del catálogo (aviso guardado). Ceros fuera.
    None = algo no es un número válido (negativo, texto, más de CANTIDAD_MAX)."""
    out: dict[str, int] = {}
    por_tipo = {c["tipo"]: c["codigo"] for c in cat}
    for clave, v in (origen or {}).items():
        codigo = clave if any(c["codigo"] == clave for c in cat) else por_tipo.get(CAMPOS.get(clave, ""))
        if codigo is None or v in (None, ""):
            continue
        try:
            n = int(str(v).strip())
        except ValueError:
            return None
        if not 0 <= n <= CANTIDAD_MAX:
            return None
        if n:
            out[codigo] = out.get(codigo, 0) + n
    return out


def detalle(cat: list[dict], pedido: dict[str, int], meses: int) -> list[dict]:
    """El pedido con nombres y montos, en el orden del catálogo."""
    out = []
    for c in cat:
        n = pedido.get(c["codigo"], 0)
        if n:
            out.append({"codigo": c["codigo"], "tipo": c["tipo"], "cantidad": n,
                        "nombre": c["nombre"] if n == 1 else c["nombre_plural"], "monto": precio(c, n, meses)})
    return out


def total(det: list[dict]) -> Decimal:
    return sum((d["monto"] for d in det), Decimal(0))


def resumen(det: list[dict]) -> str:
    """'3 clientes extra y 1 asistente extra' (para el panel y los mensajes)."""
    partes = [f"{d['cantidad']} {d['nombre']}" for d in det]
    return " y ".join(partes) if len(partes) <= 2 else ", ".join(partes[:-1]) + " y " + partes[-1]


def vigentes_de(filas: list[dict], hoy: date, gracia_dias: int) -> dict[str, int]:
    """Cuánto suman HOY los complementos: {'cliente': n, 'asistente': m}. Cada fila vale de su
    `inicio` a su `vence` más la gracia (días completos de Lima)."""
    tot = {"cliente": 0, "asistente": 0}
    for f in filas:
        if not f.get("anulado_en") and f["inicio"] <= hoy <= f["vence"] + timedelta(days=gracia_dias):
            tot[f["tipo"]] += int(f["cantidad"])
    return tot


def para_alerta_de(filas: list[dict], hoy: date, gracia_dias: int) -> list[dict]:
    """Lo que viaja a alerta.pe: cada complemento que aún no terminó, con sus fechas. `hasta` ya
    incluye la gracia. Los que empiezan después (pagados con una renovación adelantada) también
    van: allá cuentan recién desde su `desde`."""
    out = []
    for f in sorted(filas, key=lambda f: (f["inicio"], f["id"])):
        hasta = f["vence"] + timedelta(days=gracia_dias)
        if not f.get("anulado_en") and hasta >= hoy:
            out.append({"tipo": f["tipo"], "cantidad": int(f["cantidad"]),
                        "desde": f["inicio"].isoformat(), "hasta": hasta.isoformat()})
    return out


# =============================================================================================
# BASE
# =============================================================================================
async def disponible() -> bool:
    """Tablas creadas (alter_v26). Si no, no hay complementos y nada cambia."""
    if db.demo_mode() or db._pool is None:
        return False
    try:
        return bool(await db._pool.fetchval(
            "SELECT to_regclass('club_complemento') IS NOT NULL AND to_regclass('club_suscripcion_complemento') IS NOT NULL"))
    except Exception:
        return False


async def catalogo(solo_activos: bool = True) -> list[dict]:
    if not await disponible():
        return []
    return [dict(r) for r in await db._pool.fetch(
        "SELECT codigo, tipo, nombre, nombre_plural, precio_mensual, precio_anual, activo FROM club_complemento "
        + ("WHERE activo " if solo_activos else "") + "ORDER BY orden, codigo")]


async def filas_de(persona_id, todas: bool = False) -> list[dict]:
    """Complementos de la persona, con el tipo del catálogo. Sin tablas: []."""
    if not persona_id or not await disponible():
        return []
    return [dict(r) for r in await db._pool.fetch(
        "SELECT s.id, s.complemento, c.tipo, c.nombre, c.nombre_plural, s.cantidad, s.inicio, s.vence, s.meses, "
        "s.precio_cobrado, s.origen, s.suscripcion_id, s.canal, s.pagado_en, s.nota, s.creado_en, s.anulado_en, s.anulado_motivo "
        "FROM club_suscripcion_complemento s JOIN club_complemento c ON c.codigo = s.complemento "
        "WHERE s.persona_id = $1::uuid" + ("" if todas else " AND s.anulado_en IS NULL")
        + " ORDER BY s.inicio DESC, s.id DESC", str(persona_id))]


async def activar(persona_id, det: list[dict], *, inicio: date, vence: date, meses: int | None, origen: str,
                  suscripcion_id: int | None = None, canal: str = "", pagado_en: datetime | None = None,
                  pagador: str = "", nota: str = "", pagook_pago_id: str = "", admin_id=None) -> int:
    """Registra los complementos de `det` (de detalle()) para ese periodo. -> cuántas filas."""
    async with db._pool.acquire() as con, con.transaction():
        for d in det:
            await con.execute(
                """INSERT INTO club_suscripcion_complemento (persona_id, complemento, cantidad, inicio, vence, meses,
                       precio_cobrado, origen, suscripcion_id, canal, pagado_en, pagador, nota, pagook_pago_id, activado_por)
                   VALUES ($1::uuid, $2, $3, $4, $5, $6, $7, $8, $9, $10, $11, $12, $13, $14, $15::uuid)""",
                str(persona_id), d["codigo"], d["cantidad"], inicio, vence, meses, d["monto"],
                origen if origen in ("manual", "con_plan") else "manual", suscripcion_id, canal or None, pagado_en,
                pagador or None, nota or None, pagook_pago_id or None, str(admin_id) if admin_id else None)
    return len(det)


async def anular(fila_id: int, admin_id, motivo: str):
    """Anula un complemento (no se borra). -> persona_id, o None si no existía o ya estaba anulado."""
    return await db._pool.fetchval(
        "UPDATE club_suscripcion_complemento SET anulado_en = now(), anulado_por = $2::uuid, anulado_motivo = $3 "
        "WHERE id = $1 AND anulado_en IS NULL RETURNING persona_id",
        fila_id, str(admin_id) if admin_id else None, motivo or None)


# --- El aviso "Ya pagué" recuerda los complementos pagados con el plan -----------------------
async def anotar_en_solicitud(persona_id, pedido: dict[str, int]) -> None:
    """Guarda el pedido en el aviso más reciente de la persona (el que acaba de crear el cobro)."""
    if not pedido:
        return
    await db._pool.execute(
        "UPDATE club_pago_solicitud SET complementos = $2::jsonb WHERE id = (SELECT id FROM club_pago_solicitud "
        "WHERE persona_id = $1::uuid AND creado_en > now() - interval '10 minutes' ORDER BY id DESC LIMIT 1)",
        str(persona_id), json.dumps(pedido))


async def de_solicitud(solicitud_id: int) -> dict[str, int]:
    """El pedido guardado en un aviso ({} si no trae o si no hay tablas)."""
    if not solicitud_id or not await disponible():
        return {}
    v = await db._pool.fetchval("SELECT complementos FROM club_pago_solicitud WHERE id = $1", int(solicitud_id))
    try:
        d = json.loads(v) if isinstance(v, str) else (v or {})
        return {str(k): int(n) for k, n in d.items() if int(n) > 0}
    except (TypeError, ValueError, AttributeError):
        return {}


async def pagados_sin_activar() -> list[dict]:
    """Avisos ya ACTIVADOS que traían complementos y cuyo periodo no tiene ninguno registrado: el
    pago entró, el plan se activó y los complementos no (falló ese paso). Para el panel."""
    if not await disponible():
        return []
    return [dict(r) for r in await db._pool.fetch(
        "SELECT q.id, p.dni, COALESCE(p.nombre_completo, p.nombres, '') AS nombre, q.complementos, q.monto, q.resuelto_en "
        "FROM club_pago_solicitud q JOIN personas p ON p.id = q.persona_id "
        "WHERE q.estado = 'activado' AND q.complementos IS NOT NULL AND q.suscripcion_id IS NOT NULL "
        "AND NOT EXISTS (SELECT 1 FROM club_suscripcion_complemento s WHERE s.suscripcion_id = q.suscripcion_id) "
        "ORDER BY q.resuelto_en DESC LIMIT 50")]


# =============================================================================================
# LO QUE USAN LAS PANTALLAS
# =============================================================================================
async def vigentes(persona_id, hoy: date, gracia_dias: int) -> dict[str, int]:
    return vigentes_de(await filas_de(persona_id), hoy, gracia_dias)


def renovables_de(filas: list[dict], hoy: date, gracia_dias: int, fin_periodo: date) -> dict[str, int]:
    """Lo que la renovación precarga: los vigentes HOY que terminan dentro del periodo pagado del plan
    (`vence` igual o anterior a `fin_periodo`). Un suelto que lo supera sigue corriendo en el periodo
    nuevo: precargarlo sería cobrarlo dos veces."""
    return vigentes_de([f for f in filas if f["vence"] <= fin_periodo], hoy, gracia_dias)


async def renovables(persona_id, hoy: date, gracia_dias: int, fin_periodo: date) -> dict[str, int]:
    return renovables_de(await filas_de(persona_id), hoy, gracia_dias, fin_periodo)


async def para_alerta(persona_id, hoy: date, gracia_dias: int) -> list[dict]:
    return para_alerta_de(await filas_de(persona_id), hoy, gracia_dias)


async def para_pago(pedido_crudo: dict, meses: int) -> dict | None:
    """Lo que la pantalla de pago ofrece y lo pedido. None = no hay complementos que ofrecer.
    -> {'opciones': [...], 'detalle': [...], 'total': Decimal, 'pedido': {...}, 'error': bool}"""
    cat = await catalogo()
    if not cat:
        return None
    pedido = leer_pedido(pedido_crudo, cat)
    error = pedido is None
    pedido = pedido or {}
    det = detalle(cat, pedido, meses)
    anual = meses % 12 == 0
    campo = {v: k for k, v in CAMPOS.items()}
    return {"opciones": [{"codigo": c["codigo"], "campo": campo[c["tipo"]], "nombre": c["nombre"], "nombre_plural": c["nombre_plural"],
                          "cantidad": pedido.get(c["codigo"], 0), "precio": planes._num(precio(c, 1, meses)),
                          "anual": anual and c.get("precio_anual") is not None} for c in cat],
            "detalle": det, "total": total(det), "pedido": pedido, "error": error, "max": CANTIDAD_MAX}
