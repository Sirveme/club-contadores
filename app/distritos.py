"""
Distritos adicionales de Nuevos Negocios (planes de pago).

- El distrito PROPIO del socio sale de su RUC (accesos.ubigeo) y no se elige aqui.
- Los ADICIONALES los elige el socio dentro de su provincia, hasta el limite de su plan:
  club_plan_limite.nn_distritos menos el propio. Se guardan en club_distrito
  (sql/alter_v20_distritos.sql), por persona.
- Agregar un distrito en un cupo libre no tiene restriccion. QUITAR o REEMPLAZAR uno es "el
  cambio": se puede cada `distritos_cambio_dias` dias (club_config; 30 = una vez al mes). La
  fecha del ultimo cambio es el retirado_en mas reciente de sus filas.
- Si el plan baja o vence, las filas no se tocan: valen las mas antiguas que quepan en el plan
  vigente y el resto queda en pausa. Vuelven solas si el socio recupera su plan.
- Cada distrito (el propio y los adicionales) tiene su pagina con la lista y su Excel.

Arriba, logica pura (sin base) para poder probarla; abajo, lectura, escritura y pantallas.
"""
from __future__ import annotations

import asyncio
import io
from datetime import date, datetime, timedelta

from fastapi import APIRouter, Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse, Response

from . import db, planes, suscripciones

import estadisticas as est  # raiz del proyecto (main.py la agrega a sys.path)

router = APIRouter()
HERRAMIENTA = "nn_distritos"
CAMBIO_DIAS = 30                      # respaldo si club_config no trae distritos_cambio_dias
XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"

# Textos fijos de las pantallas (no son precios ni limites: esos salen de la base).
TX = {
    "antetitulo": "Nuevos Negocios",
    "titulo": "Mis distritos",
    "linea_1": "Tu plan {plan} incluye {total} distritos de la provincia de {provincia}: el tuyo y 1 más.",
    "linea_n": "Tu plan {plan} incluye {total} distritos de la provincia de {provincia}: el tuyo y {cupo} más.",
    "tu_distrito": "Tu distrito",
    "adicional": "Adicional",
    "en_pausa": "En pausa",
    "cifra": "{n} negocios nuevos en {mes}",
    "cifra_0": "Sin negocios nuevos en {mes}",
    "ver": "Ver los negocios",
    "excel": "Descargar Excel",
    "libres_1": "Te queda 1 distrito por elegir.",
    "libres_n": "Te quedan {n} distritos por elegir.",
    "elegir": "Elige tus distritos",
    "cambiar": "Cambiar mis distritos",
    "ayuda_1": "Marca 1 distrito. Al lado de cada uno, sus negocios nuevos de {mes}.",
    "ayuda_n": "Marca hasta {cupo}. Al lado de cada uno, sus negocios nuevos de {mes}.",
    "ayuda_sin_mes_1": "Marca 1 distrito de tu provincia.",
    "ayuda_sin_mes_n": "Marca hasta {cupo} distritos de tu provincia.",
    "contador": "{n} de {cupo} elegidos",
    "regla": "Agregar un distrito no gasta tu cambio. Quitar o reemplazar uno sí: puedes hacerlo {cada}.",
    "regla_usada": "Ya usaste tu cambio. Podrás quitar o reemplazar distritos desde el {fecha}.",
    "regla_siguiente": "Si quitas o reemplazas uno hoy, tu siguiente cambio será desde el {fecha}.",
    "cada_mes": "una vez al mes",
    "cada_dias": "una vez cada {dias} días",
    "guardar": "Guardar mis distritos",
    "guardar_cambio": "Guardar y usar mi cambio",
    "guardando": "Guardando…",
    "pausa_1": "Tu plan actual incluye 1 distrito adicional. Estos vuelven cuando subas de plan.",
    "pausa_n": "Tu plan actual incluye {cupo} distritos adicionales. Estos vuelven cuando subas de plan.",
    "sin_distrito": "Tu cuenta todavía no tiene un distrito propio. Escríbenos y lo dejamos listo hoy.",
    "sin_distrito_wa": "Hola, quiero que registren mi distrito en el Club de Contadores.",
    "escribenos": "Escribir por WhatsApp",
    "provincia_sola": "Tu provincia no tiene más distritos para elegir.",
    "volver": "Volver al Club",
    "volver_distritos": "Mis distritos",
    "ver_planes": "Ver los planes",
    # Pagina de un distrito
    "d_titulo": "Nuevos negocios en {distrito}",
    "d_linea_1": "1 empresa nueva en {distrito} desde {desde}.",
    "d_linea_n": "{n} empresas nuevas en {distrito} desde {desde}.",
    "d_vacio": "Todavía no hay empresas nuevas cargadas en {distrito}. Apenas se publiquen, las verás aquí y en tu Excel.",
    "d_mes": "{n} empresas",
    "d_mes_1": "1 empresa",
    "d_per": "{n} personas",
    "d_per_1": "1 persona",
    "d_personas": "Personas con negocio",
    "d_ingresar": "Ingresa para ver las personas con negocio",
    "d_comercial": "Nombre comercial: {nombre}",
    "d_direccion": "Dirección: {direccion}",
    "d_inscrita": "Inscrita el {fecha}",
    "d_nota": "Solo negocios: no cuenta a quien saca RUC sin empresa (independientes).",
    "d_nota_sin_separar": "En los meses marcados no tenemos ese dato para las personas: muestran solo las empresas.",
    "d_cols": ("Mes", "Empresas", "Personas con negocio", "Total negocios"),
    # Errores al guardar
    "e_sesion": "Ingresa al Club para elegir tus distritos.",
    "e_sin_plan": "Tu plan actual no incluye distritos adicionales.",
    "e_sin_distrito": "Tu cuenta todavía no tiene un distrito propio.",
    "e_provincia": "Solo puedes elegir distritos de tu provincia.",
    "e_limite_1": "Tu plan incluye 1 distrito adicional. Desmarca alguno para guardar.",
    "e_limite_n": "Tu plan incluye {cupo} distritos adicionales. Desmarca alguno para guardar.",
    "e_cambio": "Ya usaste tu cambio. Podrás quitar o reemplazar distritos desde el {fecha}.",
    "e_falla": "No pudimos guardar tus distritos. Inténtalo otra vez.",
}


# =============================================================================================
# LOGICA PURA
# =============================================================================================
def ubigeo_ok(u) -> str:
    """'150122' si es un distrito del catalogo; '' si no."""
    u = "".join(c for c in str(u or "") if c.isdigit())
    return u if len(u) == 6 and est.nombre_distrito(u) else ""


def provincia_de(ubigeo: str) -> str:
    p = est.geo()["provincias"].get((ubigeo or "")[:4])
    return p["nombre"] if p else ""


def candidatos(principal: str) -> list[dict]:
    """Distritos de la provincia del distrito propio, sin el propio, por orden alfabetico."""
    principal = ubigeo_ok(principal)
    if not principal:
        return []
    pref = principal[:4]
    out = [{"ubigeo": u, "nombre": n} for u, n in est.geo()["distritos"].items()
           if u[:4] == pref and u != principal and len(u) == 6]
    return sorted(out, key=lambda d: est._norm(d["nombre"]))


def separar(filas: list[dict], principal: str | None, cupo: int) -> tuple[list[str], list[str]]:
    """Filas de la persona -> (activos, en_pausa). Activos: los `cupo` mas antiguos sin retirar."""
    vig = [f for f in filas if f["retirado_en"] is None and f["ubigeo"] != principal]
    vig.sort(key=lambda f: (f["elegido_en"], f.get("id") or 0))
    ub = list(dict.fromkeys(f["ubigeo"] for f in vig))
    cupo = max(0, cupo)
    return ub[:cupo], ub[cupo:]


def proximo_cambio(filas: list[dict], dias: int) -> date | None:
    """Desde que dia puede volver a quitar o reemplazar. None = nunca ha cambiado."""
    retiros = [f["retirado_en"] for f in filas if f["retirado_en"] is not None]
    if not retiros:
        return None
    return max(retiros).astimezone(planes.LIMA).date() + timedelta(days=max(0, dias))


def puede_cambiar(filas: list[dict], dias: int, hoy: date) -> bool:
    prox = proximo_cambio(filas, dias)
    return prox is None or hoy >= prox


def resolver(actuales: list[str], pedido: list[str], *, permitidos: set[str], cupo: int, cambio_libre: bool) -> dict:
    """Que hacer para pasar de `actuales` a `pedido`.
    -> {ok, error, agregar, quitar}. error: provincia | limite | cambio."""
    pedido = list(dict.fromkeys(pedido))
    if any(u not in permitidos and u not in actuales for u in pedido):
        return {"ok": False, "error": "provincia", "agregar": [], "quitar": []}
    if len(pedido) > max(0, cupo):
        return {"ok": False, "error": "limite", "agregar": [], "quitar": []}
    quitar = [u for u in actuales if u not in pedido]
    agregar = [u for u in pedido if u not in actuales]
    if quitar and not cambio_libre:
        return {"ok": False, "error": "cambio", "agregar": [], "quitar": []}
    return {"ok": True, "error": None, "agregar": agregar, "quitar": quitar}


def mes_largo(mes: str | None, con_anio: bool = False) -> str:
    """'2026-11' -> 'noviembre' (o 'noviembre 2026')."""
    try:
        y, m = (mes or "").split("-")
        return f"{suscripciones.MESES_ES[int(m)]} {y}" if con_anio else suscripciones.MESES_ES[int(m)]
    except (ValueError, IndexError):
        return ""


def por_mes(negocios: list[dict], personas: list[dict] = ()) -> list[dict]:
    """Listados planos -> grupos por mes, el mas reciente primero."""
    grupos: dict[str, tuple[list, list]] = {}
    for i, filas in enumerate((negocios, personas)):
        for n in filas:
            grupos.setdefault(n["mes"], ([], []))[i].append(n)
    return [{"mes": m, "mes_label": mes_largo(m, True), "total": len(grupos[m][0]), "negocios": grupos[m][0],
             "total_personas": len(grupos[m][1]), "personas": grupos[m][1]}
            for m in sorted(grupos, reverse=True)]


def titular(n: int, distrito: str, mes: str | None) -> str:
    """'12 empresas nuevas en Miraflores en agosto de 2026', con su singular."""
    nombre = mes_largo(mes)
    if not nombre:
        return f"Nuevos negocios en {distrito}"
    cuando = f"en {nombre} de {mes[:4]}"
    if n == 0:
        return f"Ninguna empresa nueva en {distrito} {cuando}"
    cuantas = "1 empresa nueva" if n == 1 else f"{n:,}".replace(",", " ") + " empresas nuevas"
    return f"{cuantas} en {distrito} {cuando}"


def saludo(nombre: str | None) -> str:
    """'Hola, ACME S.A.C.' sin doble punto cuando la razon social ya termina en punto."""
    nombre = (nombre or "").strip()
    if not nombre:
        return ""
    return f"Hola, {nombre}" + ("" if nombre.endswith(".") else ".")


def nombre_archivo(ubigeo: str) -> str:
    return f"nuevos-negocios-{est.slug(est.nombre_distrito(ubigeo) or 'distrito')}.xlsx"


def excel_distrito(distrito: str, negocios: list[dict], desglose: list[dict], personas: list[dict] | None = None,
                   con_direccion: bool = False) -> bytes:
    """El Excel de un distrito: empresas nuevas (una fila por empresa, con filtro), personas con
    negocio (solo para el dueno del distrito: `personas`) y el resumen por mes. Claro, para imprimir."""
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Font, PatternFill

    negrita, cab = Font(bold=True), PatternFill("solid", fgColor="D9EAD3")
    wb = Workbook()
    wb.remove(wb.active)

    def hoja(titulo, filas, nombre_col, direccion):
        ws = wb.create_sheet(titulo)
        columnas = ["Mes", "Fecha de inscripción", "RUC", nombre_col, "Nombre comercial", "CIIU", "Actividad"]
        anchos = [10, 20, 14, 52, 32, 8, 60]
        if direccion:
            columnas, anchos = columnas + ["Dirección"], anchos + [60]
        ws.append(columnas)
        for n in filas:
            fecha = None
            try:
                fecha = datetime.strptime(n.get("fecha") or "", "%d/%m/%Y").date()
            except ValueError:
                pass
            ws.append([n.get("mes") or "", fecha, str(n.get("ruc") or ""), n.get("razon_social") or "",
                       n.get("nombre_comercial") or "", str(n.get("ciiu") or ""), n.get("descripcion") or ""]
                      + ([n.get("direccion") or ""] if direccion else []))
            fila = ws[ws.max_row]
            fila[1].number_format = "DD/MM/YYYY"
            for c in fila:                      # un texto que empieza con "=" es texto, no una formula
                if isinstance(c.value, str) and c.value.startswith("="):
                    c.data_type = "s"
        ultima = "ABCDEFGH"[len(columnas) - 1]
        for col, ancho in zip("ABCDEFGH", anchos):
            ws.column_dimensions[col].width = ancho
        ws.freeze_panes = "A2"
        ws.auto_filter.ref = f"A1:{ultima}{max(1, ws.max_row)}"

    hoja("Empresas nuevas", negocios, "Razón social", con_direccion)
    if personas is not None:
        hoja("Personas con negocio", personas, "Nombre", False)

    rs = wb.create_sheet("Resumen por mes")
    rs.append(["Mes", "Empresas", "Personas con negocio", "Total de negocios"])
    for d in desglose:
        comp = d.get("comparable", True)
        rs.append([mes_largo(d["mes"], True), d["juridicas"], d["naturales_con_negocio"] if comp else "sin separar",
                   d["negocios"] if comp else None])
    rs.append([])
    for nota in (f"Distrito: {distrito}", TX["d_nota"]):
        rs.append([nota])
    for col, ancho in zip("ABCD", (18, 12, 22, 18)):
        rs.column_dimensions[col].width = ancho
    for hoja in wb.worksheets:
        for c in hoja[1]:
            c.font, c.fill, c.alignment = negrita, cab, Alignment(vertical="center")
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


# =============================================================================================
# LECTURA Y ESCRITURA
# =============================================================================================
async def filas_de(persona_id) -> list[dict]:
    """Todas las filas de la persona (vigentes y retiradas), la mas antigua primero."""
    if db.demo_mode() or db._pool is None or not persona_id:
        return []
    try:
        rows = await db._pool.fetch(
            "SELECT id, ubigeo, elegido_en, retirado_en FROM club_distrito WHERE persona_id = $1::uuid "
            "ORDER BY elegido_en, id", str(persona_id))
    except Exception as e:                      # tabla sin crear: nadie tiene distritos adicionales
        planes.log.error("distritos: no pude leer club_distrito (%s)", e)
        return []
    return [dict(r) for r in rows]


async def acceso(s: dict | None) -> dict:
    """Lo que el plan del socio le da: {abierto, cupo, dias, plan}. cupo = distritos adicionales."""
    datos = await planes.cargar()
    cfg = datos["config"]
    out = {"abierto": bool(planes.HERRAMIENTAS[HERRAMIENTA]["lista"](cfg)), "cupo": 0,
           "dias": suscripciones.entero(cfg.get("distritos_cambio_dias"), CAMBIO_DIAS), "plan": None}
    if not out["abierto"] or not s or not s.get("persona_id"):
        return out
    out["plan"] = plan = await suscripciones.plan_de(s["persona_id"])
    if s.get("admin"):                          # quien administra prueba con el limite mas alto, sin plan
        limite = max((int(v["nn_distritos"]) for v in datos["limites"].values() if "nn_distritos" in v), default=1)
    elif any(h["herramienta"] == HERRAMIENTA for h in planes.herramientas_de(datos, plan["codigo"])):
        limite = int(planes.limites_de(datos, plan["codigo"]).get("nn_distritos") or 1)
    else:
        limite = 1
    out["cupo"] = max(0, limite - 1)
    return out


async def aplicar(persona_id, pedido: list[str], *, principal: str, cupo: int, dias: int) -> dict:
    """Deja los distritos adicionales de la persona como `pedido`, si las reglas lo permiten.
    Todo dentro de una transaccion con candado por persona: dos envios a la vez no pasan el limite."""
    permitidos = {c["ubigeo"] for c in candidatos(principal)}
    async with db._pool.acquire() as con:
        async with con.transaction():
            await con.execute("SELECT pg_advisory_xact_lock(hashtext($1))", f"club_distrito:{persona_id}")
            filas = [dict(r) for r in await con.fetch(
                "SELECT id, ubigeo, elegido_en, retirado_en FROM club_distrito WHERE persona_id = $1::uuid "
                "ORDER BY elegido_en, id", str(persona_id))]
            activos, pausados = separar(filas, principal, cupo)
            r = resolver(activos + pausados, pedido, permitidos=permitidos, cupo=cupo,
                         cambio_libre=puede_cambiar(filas, dias, suscripciones.hoy_lima()))
            r["proximo"] = proximo_cambio(filas, dias)
            if not r["ok"]:
                return r
            if r["quitar"]:
                await con.execute(
                    "UPDATE club_distrito SET retirado_en = now() WHERE persona_id = $1::uuid AND retirado_en IS NULL "
                    "AND ubigeo = ANY($2::text[])", str(persona_id), r["quitar"])
            for u in r["agregar"]:
                await con.execute("INSERT INTO club_distrito (persona_id, ubigeo) VALUES ($1::uuid, $2)", str(persona_id), u)
    return r


# =============================================================================================
# PANTALLAS
# =============================================================================================
async def _socio(request: Request) -> dict | None:
    """El socio con sesion, por su lado contador (Nuevos Negocios es del contador)."""
    from . import club
    s = await club.socio_actual(request)
    if s and s["rol"] != "contador" and "contador" in s.get("perfiles", ()):
        s = await club.socio_actual(request, "contador")
    return s


def _fecha(d: date | None) -> str:
    return suscripciones.fecha_larga(d) if d else ""


def _cada(dias: int) -> str:
    return TX["cada_mes"] if dias == 30 else TX["cada_dias"].format(dias=dias)


@router.get("/mis-distritos", response_class=HTMLResponse)
async def pagina(request: Request):
    from . import club
    from .club_herramientas import ICONOS
    s = await _socio(request)
    if not s:
        return RedirectResponse(club.url_entrar("/mis-distritos"), status_code=303)
    if s["rol"] != "contador":
        return RedirectResponse("/empresario", status_code=303)
    acc = await acceso(s)
    if not acc["cupo"]:
        if not acc["abierto"] or not await suscripciones.plan_minimo(HERRAMIENTA):
            return RedirectResponse(club.inicio(request), status_code=303)
        return await club.muro_de_plan(request, HERRAMIENTA, s)

    principal = ubigeo_ok(s.get("ubigeo"))
    filas = await filas_de(s["persona_id"])
    activos, pausados = separar(filas, principal, acc["cupo"])
    cand = candidatos(principal)
    conteo = await db.nn_conteo_distritos(([principal] if principal else []) + [c["ubigeo"] for c in cand] + activos + pausados)
    mes = mes_largo(conteo["mes"])

    def ficha(u: str) -> dict:
        return {"ubigeo": u, "nombre": club.titulo(est.nombre_distrito(u) or u), "n": conteo["n"].get(u, 0)}

    hoy = suscripciones.hoy_lima()
    elegidos = set(activos + pausados)
    libre = puede_cambiar(filas, acc["dias"], hoy)
    cfg = (await planes.cargar())["config"]
    return club.templates.TemplateResponse(request, "club/distritos.html", {
        "s": s, "inicio": club.inicio(request), "tx": TX, "mi_plan": acc["plan"], "mes": mes,
        "ico": ICONOS["pin"], "tx_plan": planes.TEXTOS["ver_mi_plan"],
        "provincia": club.titulo(provincia_de(principal)), "principal": ficha(principal) if principal else None,
        "activos": [ficha(u) for u in activos], "pausados": [ficha(u) for u in pausados],
        "cupo": acc["cupo"], "total": acc["cupo"] + 1, "libres": max(0, acc["cupo"] - len(elegidos)),
        "candidatos": [{**ficha(c["ubigeo"]), "elegido": c["ubigeo"] in elegidos} for c in cand],
        "cambio_libre": libre, "cada": _cada(acc["dias"]),
        "proximo_txt": _fecha(proximo_cambio(filas, acc["dias"])),
        "siguiente_txt": _fecha(hoy + timedelta(days=acc["dias"])),
        "wa_distrito": suscripciones.enlace_whatsapp(cfg.get("whatsapp_club"), TX["sin_distrito_wa"]),
    }, headers={"Cache-Control": "no-store"})


@router.post("/api/club/distritos")
async def api_guardar(payload: dict, request: Request):
    s = await _socio(request)
    if not s or s["rol"] != "contador" or not s.get("persona_id"):
        return JSONResponse({"ok": False, "error": TX["e_sesion"]}, status_code=401)
    acc = await acceso(s)
    if not acc["cupo"]:
        return JSONResponse({"ok": False, "error": TX["e_sin_plan"]}, status_code=403)
    principal = ubigeo_ok(s.get("ubigeo"))
    if not principal:
        return JSONResponse({"ok": False, "error": TX["e_sin_distrito"]}, status_code=409)
    crudo = payload.get("distritos")
    if not isinstance(crudo, list) or len(crudo) > 60:
        return JSONResponse({"ok": False, "error": TX["e_provincia"]}, status_code=422)
    pedido = [ubigeo_ok(u) for u in crudo]
    if not all(pedido):
        return JSONResponse({"ok": False, "error": TX["e_provincia"]}, status_code=422)
    try:
        r = await aplicar(s["persona_id"], pedido, principal=principal, cupo=acc["cupo"], dias=acc["dias"])
    except Exception:
        planes.log.exception("distritos: no pude guardar")
        return JSONResponse({"ok": False, "error": TX["e_falla"]}, status_code=500)
    if not r["ok"]:
        error = {"provincia": TX["e_provincia"],
                 "limite": TX["e_limite_1"] if acc["cupo"] == 1 else TX["e_limite_n"].format(cupo=acc["cupo"]),
                 "cambio": TX["e_cambio"].format(fecha=_fecha(r["proximo"]))}[r["error"]]
        return JSONResponse({"ok": False, "error": error}, status_code=409 if r["error"] == "cambio" else 422)
    return JSONResponse({"ok": True, "agregados": len(r["agregar"]), "quitados": len(r["quitar"])})


async def es_dueno(request: Request, ubigeo: str) -> bool:
    """Hay sesion y ese distrito es suyo (el propio o un adicional activo). Quien administra el Club
    (ADMIN_DNI) lo ve en cualquier distrito: revisa lo que ven los socios. El enlace ?t= NO cuenta:
    solo dice QUE distrito se muestra, no QUIEN lo mira."""
    s = await _socio(request)
    if s and s.get("admin") and ubigeo_ok(ubigeo):
        return True
    return bool((await _distrito_permitido(request, ubigeo))[1])


async def _distrito_permitido(request: Request, ubigeo: str) -> tuple[dict | None, str, dict]:
    """(socio, ubigeo, acceso) si ese distrito es suyo: el propio o un adicional activo. ubigeo '' = no."""
    s = await _socio(request)
    if not s or s["rol"] != "contador":
        return s, "", {}
    acc = await acceso(s)
    u, principal = ubigeo_ok(ubigeo), ubigeo_ok(s.get("ubigeo"))
    if not u:
        return s, "", acc
    if u == principal:
        return s, u, acc
    activos, _ = separar(await filas_de(s.get("persona_id")), principal, acc["cupo"]) if acc["cupo"] else ([], [])
    return s, (u if u in activos else ""), acc


@router.get("/mis-distritos/{ubigeo}", response_class=HTMLResponse)
async def pagina_distrito(request: Request, ubigeo: str):
    from . import club
    s, u, acc = await _distrito_permitido(request, ubigeo)
    if not s:
        return RedirectResponse(club.url_entrar(f"/mis-distritos/{ubigeo_ok(ubigeo)}" if ubigeo_ok(ubigeo) else "/mis-distritos"),
                                status_code=303)
    if not u:
        return RedirectResponse("/mis-distritos", status_code=303)
    negocios = await db.nn_negocios_distrito(u, con_direccion=True)
    desglose = await db.nn_desglose(u)
    for d in desglose:
        d["mes_label"] = mes_largo(d["mes"], True)
    meses = por_mes(negocios, await db.nn_personas_distrito(u))
    return club.templates.TemplateResponse(request, "club/distrito.html", {
        "s": s, "inicio": club.inicio(request), "tx": TX, "mi_plan": acc.get("plan"), "ubigeo": u,
        "distrito": club.titulo(est.nombre_distrito(u)), "propio": u == ubigeo_ok(s.get("ubigeo")),
        "con_lista": bool(acc.get("cupo")), "meses": meses, "total": len(negocios), "desglose": desglose,
        "desde": next((m["mes_label"] for m in reversed(meses) if m["total"]), ""),
    }, headers={"Cache-Control": "no-store"})


@router.get("/mis-distritos/{ubigeo}/excel")
async def descargar_excel(request: Request, ubigeo: str):
    from . import club
    s, u, _ = await _distrito_permitido(request, ubigeo)
    if not s:
        return RedirectResponse(club.url_entrar("/mis-distritos"), status_code=303)
    if not u:
        return JSONResponse({"error": "no encontrado"}, status_code=404)
    return await respuesta_excel(u, dueno=True)


async def respuesta_excel(ubigeo: str, dueno: bool = False) -> Response:
    """El Excel del distrito, listo para descargar. Lo usa tambien /mi-distrito/descargar.
    `dueno`: sesion con ese distrito asignado -> incluye personas y direcciones."""
    negocios = await db.nn_negocios_distrito(ubigeo, con_direccion=dueno)
    desglose = await db.nn_desglose(ubigeo)
    personas = await db.nn_personas_distrito(ubigeo) if dueno else None
    from . import club
    contenido = await asyncio.to_thread(excel_distrito, club.titulo(est.nombre_distrito(ubigeo) or ""), negocios,
                                        desglose, personas, dueno)
    return Response(contenido, media_type=XLSX, headers={
        "Content-Disposition": f'attachment; filename="{nombre_archivo(ubigeo)}"', "Cache-Control": "no-store"})
