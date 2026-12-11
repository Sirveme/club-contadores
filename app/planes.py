"""
Planes del Club: la escalera gratis -> p5 -> p15 -> p55.

PRECIOS, LIMITES, TEXTOS DE LOS PLANES Y DE LA OFERTA Y NUMEROS DE PAGO viven en la base
(sql/alter_v18_planes.sql: club_plan, club_plan_limite, club_plan_herramienta, club_config).
Aqui NO hay ninguna cifra de negocio.

Lo unico que decide el codigo es si una herramienta esta CONSTRUIDA Y ABIERTA (HERRAMIENTAS):
una fila de club_plan_herramienta cuya herramienta no esta lista no se muestra. El portal
solo ensena lo que funciona; lo no listo no aparece.

Lectura con cache en memoria de 60 s (un cambio en la base se ve en menos de un minuto).
Si las tablas no existen todavia, o no hay base, el portal cae a un RESPALDO minimo: solo
Nuevos Negocios, sin precios ni oferta.
"""
from __future__ import annotations

import logging
import os
import re
import time
from datetime import date, datetime, timedelta, timezone
from urllib.parse import quote

from . import db

log = logging.getLogger("uvicorn.error")
LIMA = timezone(timedelta(hours=-5))   # el Peru no cambia de hora; evita depender de tzdata
CACHE_SEG = 60

# Interruptores para cerrar una herramienta sin tocar la base.
# Distritos adicionales: ademas del interruptor, necesitan su tabla (sql/alter_v20_distritos.sql);
# mientras no exista, la herramienta no aparece. cargar() anota si existe en config["_distritos"].
DISTRITOS_ABIERTO = os.getenv("CLUB_DISTRITOS_ABIERTO", "1").strip() == "1"   # distritos adicionales
BUZON_ABIERTO = os.getenv("CLUB_BUZON_ABIERTO", "1").strip() == "1"           # buzon SUNAT y SUNAFIL
# Pantalla de pago: ademas del interruptor, necesita su tabla (sql/alter_v21_pagos.sql) y un numero
# de Yape o de Plin en club_config. Si falta algo, los botones de los planes siguen yendo a WhatsApp.
PAGO_ABIERTO = os.getenv("CLUB_PAGO_ABIERTO", "1").strip() == "1"
BILLETERAS = (("yape", "Yape"), ("plin", "Plin"))


def _verificador_abierto() -> bool:
    from . import verificador
    return verificador.ABIERTO


def _sire_abierto() -> bool:
    from . import sire
    return sire.ABIERTO


# Lo que el codigo sabe de cada herramienta: su icono, si esta lista y a donde lleva su boton.
#   lista   : funcion (config) -> bool. False = la tarjeta no aparece en ningun plan.
#   url     : destino del boton de la tarjeta ("" = sin boton propio; queda el boton del plan).
#             {nn_url} lo rellena el portal; "config:clave" toma el valor de club_config.
#   cuenta  : True = pide sesion (sin sesion, el mismo boton lleva a entrar).
#   demo    : boton secundario "Ver en accion": abre la herramienta REAL ya consultando RUC_DEMO, sin
#             cuenta (/verificador?ruc= escribe el RUC y consulta solo). Solo si el Verificador esta abierto.
RUC_DEMO = "20615446565"
HERRAMIENTAS = {
    "nn":           {"icono": "chart",  "lista": lambda c: True, "url": "{nn_url}", "cuenta": True},
    "ficha_ruc":    {"icono": "search", "lista": lambda c: enlace_ok(c.get("ficha_ruc_url")), "url": "config:ficha_ruc_url",
                     "demo": f"/verificador?ruc={RUC_DEMO}&ficha=1"},        # la extension no tiene version web: su ficha
    "nn_distritos": {"icono": "pin",    "lista": lambda c: DISTRITOS_ABIERTO and c.get("_distritos") != "0",
                     "url": "/mis-distritos", "cuenta": True},
    "ruc_suelto":   {"icono": "search", "lista": lambda c: _verificador_abierto(), "url": "/verificador",
                     "demo": f"/verificador?ruc={RUC_DEMO}"},
    "verificador":  {"icono": "shield", "lista": lambda c: _verificador_abierto(), "url": "/verificador"},
    "ssco_lote":    {"icono": "layers", "lista": lambda c: _verificador_abierto(), "url": "/verificador"},
    "sire":         {"icono": "grid",   "lista": lambda c: _sire_abierto(), "url": "/sire"},
    "buzon":        {"icono": "inbox",  "lista": lambda c: BUZON_ABIERTO, "url": ""},
}

# Textos fijos de la pantalla (no son precios, limites ni oferta).
TEXTOS = {
    "al_mes": "al mes",
    "plan": "Plan",
    "hola": "Hola, {nombre}",
    "cifra": "{n} negocios nuevos en {lugar} · {mes}",
    "foto_alt": "Duilio Restuccia, del Club de Contadores",
    "foto_pie": "Duilio Restuccia · Ex SUNAT",
    "quien_soy": "Mira quién soy",
    "quien_titulo": "Duilio Restuccia",
    "quien_items": ["18 años en SUNAT: RUC, Comprobantes, Generación de Deuda, Notificaciones, Sistemas…",
                    "Desarrollador Full Stack"],
    "quien_productos_titulo": "Diseño de productos y negocios:",
    "quien_productos": [("Facturalo.pro", "https://facturalo.pro"), ("QueVendi.pro", "https://quevendi.pro"),
                        ("MeTraes.com", "https://metraes.com"), ("Alerta.pe", "https://alerta.pe"),
                        ("TeAtiendo.pro", "https://teatiendo.pro"), ("PagoOK.pro", "https://pagook.pro"),
                        ("Mita.pe", "https://mita.pe")],
    "quien_linea": "Ing. Economista · 25 años desarrollando sistemas · 5 años en Data Engineering · 2 años con IA",
    "quien_whatsapp": "WhatsApp 967 317 946",
    "cerrar": "Cerrar",
    # Franja de confianza (club_config.mostrar_cliente_ccpl = 1)
    "ccpl_nombre": "Colegio de Contadores Públicos de Loreto",
    "ccpl_linea": "Sus boletas y facturas a colegiados salen por Facturalo.pro.",
    # Encabezado del plan Gratis (el h2 es club_plan.linea)
    "nn_kicker": "Tus próximos clientes",
    # Vista del producto en la portada (tableta y escritorio)
    "vista_titulo": "Nuevos negocios de {distrito}",
    "vista_ejemplo": "Ejemplo",
    "vista_ejemplo_titulo": "Así se ve tu distrito",
    "vista_nota": "Empresas inscritas en {mes}, con su actividad y su fecha de inscripción.",
    "vista_nota_ejemplo": "Empresas ficticias, solo para mostrarte cómo se ve.",
    "incluye": "Incluye todo lo del plan {plan}",
    "ver_video": "Ver video",
    "ver_en_accion": "Ver en acción",
    "mensual": "Mensual",
    "anual": "Anual",
    "ahorras": "ahorras {n} meses",
    "al_anio": "al año",
    "boton_anual": "Activar por S/ {precio} al año",
    "mira_factura": "Mira una factura",
    "factura_titulo": "Factura emitida al Colegio",
    "factura_pie": "Emitida con Facturalo.pro",
    # Bienvenida (pagina de gracias en /mi-plan)
    "bienvenido": "Bienvenido",
    "bienvenido_nombre": "Bienvenido, {nombre}",
    "plan_activo": "Tu plan {plan} está activo hasta el {fecha}.",
    "recordamos": "Te recordamos tu pago {dias} días antes de que venza (el {fecha}), por:",
    "canal_whatsapp": "WhatsApp",
    "canal_email": "Email",
    "guardado": "Guardado",
    "anual_oferta": "Suscríbete 12 meses y ahorras {n} meses.",
    "anual_completa": "Completa tu año por S/ {monto}",
    "anual_si": "Sí quiero",
    "anual_vale": "Vale hasta el {hasta}.",
    "ideas": "Pide una herramienta",
    "ideas_linea": "Las más pedidas las desarrollamos y las recibes sin costo adicional.",
    "ver_distrito": "Ver mi distrito",
    "wa_msg": "Hola, quiero el plan {plan} del Club de Contadores.",
    "wa_renovar": "Hola, quiero renovar mi plan {plan} del Club de Contadores.",
    # Mi plan y avisos de vencimiento
    "mi_plan": "Mi plan",
    "ver_mi_plan": "Ver mi plan",
    "tu_plan": "Este es tu plan",
    "ya_incluido": "Ya lo tienes con tu plan",
    "vence_el": "Vence el {fecha}",
    "aviso_por_vencer": "Tu plan {plan} vence el {fecha}.",
    "aviso_vence_hoy": "Tu plan {plan} vence hoy.",
    "aviso_gracia": "Tu plan {plan} venció el {fecha}. Sigue activo hasta el {gracia}.",
    "renovar": "Renovar por S/ {precio}",
    "congelado": "Precio congelado: renuevas a S/ {precio} al mes mientras mantengas tu suscripción.",
    "sin_plan": "Estás en el plan gratis.",
    "ver_planes": "Ver los planes",
    "subir": "Pasar al plan {plan}",
    "historial": "Tus periodos",
    "buzon_listo": "Tu buzón está activo para {n} clientes.",
    # Buzón con la integración de alerta.pe encendida (app/alerta.py)
    "buzon_incluye": "Tu plan incluye el buzón SUNAT/SUNAFIL de {n} clientes.",
    "buzon_paso": "Se abre en alerta.pe con tu mismo DNI. Ahí cargas a tus clientes con su usuario secundario de SUNAT.",
    "buzon_abrir": "Abrir mi buzón en alerta.pe",
    "buzon_uso": "Tu buzón en alerta.pe: vigilas {n} de {cupo} clientes.",
    "buzon_pausados": "{n} en pausa por el límite de tu plan: sus datos se conservan.",
    "buzon_sin_dato": "Tu buzón en alerta.pe está conectado a tu plan ({cupo} clientes).",
    "buzon_ir": "Ir a mi buzón",
    "buzon_cupo": "Elegir qué clientes vigilar",
    # Asistentes del plan y complementos (app/complementos.py)
    "buzon_asistentes": "Tu plan incluye {n} asistentes para tu buzón.",
    "buzon_asistentes_uso": "Hoy tienes {a} de {l}.",
    "buzon_asistentes_pend": "Hay {p} por aceptar su invitación.",
    "extra_linea": "Además tienes {n} {que} hasta el {fecha}.",
    "extra_agregar": "Sumar clientes o asistentes al renovar",
    "buzon_pendiente": "Tu plan incluye el buzón de {n} clientes. Lo activamos contigo por WhatsApp.",
    "pago_en_revision": "Estamos verificando tu pago del plan {plan}.",
    "pago_ver": "Ver mi aviso",
    "activado": "¡Listo! Tu plan {plan} está activo hasta el {fecha}.",
    "activado_det": "Encontramos tu pago y lo activamos al instante. Gracias por sumarte al Club.",
    "activado_det_manual": "Verificamos tu pago y activamos tu plan. Gracias por sumarte al Club.",
    # Pagina de gracias: solo si entro dentro de la oferta (su periodo guardo precio congelado)
    "congelado_gracias": "Precio congelado mientras mantengas tu suscripción: renuevas a S/ {precio} al mes.",
    # Pagina del plan que hace falta para una herramienta
    "muro_es_del_plan": "es parte del plan {plan}",
    "muro_incluye": "El plan también incluye",
    "muro_ya_tengo": "Ya tengo este plan: ingresar",
    "muro_tu_plan": "Tu plan actual: {plan}.",
    "muro_volver": "Volver al Club",
    # Verificador: un RUC suelto es libre; la lista es del plan
    "lista_del_plan": "Un RUC suelto, sin plan. Listas de hasta {tope} RUC: plan {plan}.",
}

# Respaldo si no hay base o faltan las tablas: solo lo gratuito, sin precios ni oferta.
RESPALDO = {
    "planes": [{"codigo": "gratis", "orden": 10, "nombre": "Gratis", "para_que": "", "precio_mensual": 0,
                "precio_anual": None, "titular": "NUEVOS NEGOCIOS GRATIS",
                "linea": "Descarga la lista de empresas que recién sacaron su RUC en tu distrito.",
                "boton": "Descargar tus próximos clientes"}],
    "limites": {"gratis": {"nn_distritos": 1}},
    "herramientas": [{"plan_codigo": "gratis", "herramienta": "nn", "orden": 10, "titulo": "Nuevos Negocios",
                      "beneficio": "Quiénes se inscribieron en tu distrito este mes.", "nota": "",
                      "boton": "Ver mi distrito", "imagen": "", "video": ""}],
    "config": {},
    "respaldo": True,
}

_cache: dict = {"t": 0.0, "datos": None}


def enlace_ok(url: str | None) -> bool:
    """Solo rutas propias (/static/..., /ruta) o enlaces https. Nada de javascript: ni data:."""
    u = (url or "").strip()
    return bool(re.match(r"^(/(?!/)|https://)[^\s\"'<>]+$", u))


def invalidar() -> None:
    _cache["t"] = 0.0


def billeteras(cfg: dict) -> list[dict]:
    """Las billeteras con numero cargado en club_config (9 digitos que empiezan en 9), con su titular."""
    out = []
    for canal, nombre in BILLETERAS:
        n = "".join(c for c in (cfg.get(f"{canal}_numero") or "") if c.isdigit())
        if len(n) == 9 and n.startswith("9"):
            out.append({"canal": canal, "nombre": nombre, "numero": n, "numero_txt": f"{n[:3]} {n[3:6]} {n[6:]}",
                        "titular": (cfg.get(f"{canal}_titular") or cfg.get("pago_titular") or "").strip()})
    return out


def titular_pago(cfg: dict, bills: list[dict]) -> dict:
    """Un solo nombre para todas las billeteras: el completo (pago_titular; si falta, el mas largo de ellas).
    -> {nombre, abreviados: [(billetera, como la muestra)]} para las que lo abrevian (Yape: 'Duilio C. Restuccia E.')."""
    completo = (cfg.get("pago_titular") or "").strip() or max((b["titular"] for b in bills), key=len, default="")
    abreviados = [(b["nombre"], b["titular"]) for b in bills if b["titular"] and b["titular"] != completo]
    return {"nombre": completo, "abreviados": abreviados}


def pago_abierto(cfg: dict) -> bool:
    """True si la pantalla de pago puede atender: interruptor, tabla y al menos una billetera."""
    return PAGO_ABIERTO and cfg.get("_pagos") != "0" and bool(billeteras(cfg))


async def cargar() -> dict:
    """Planes activos, limites, herramientas por plan y parametros. Cache de 60 s."""
    ahora = time.monotonic()
    if _cache["datos"] is not None and ahora - _cache["t"] < CACHE_SEG:
        return _cache["datos"]
    datos = RESPALDO
    if not db.demo_mode() and db._pool is not None:
        try:
            async with db._pool.acquire() as con:
                planes = [dict(r) for r in await con.fetch(
                    "SELECT codigo, orden, nombre, para_que, precio_mensual, precio_anual, titular, linea, boton "
                    "FROM club_plan WHERE activo ORDER BY orden")]
                limites: dict[str, dict] = {}
                for r in await con.fetch("SELECT plan_codigo, clave, valor FROM club_plan_limite"):
                    limites.setdefault(r["plan_codigo"], {})[r["clave"]] = r["valor"]
                herr = [dict(r) for r in await con.fetch(
                    "SELECT plan_codigo, herramienta, orden, titulo, beneficio, nota, boton, imagen, video "
                    "FROM club_plan_herramienta WHERE activo ORDER BY orden, id")]
                config = {r["clave"]: r["valor"] for r in await con.fetch("SELECT clave, valor FROM club_config")}
                config["_distritos"] = "1" if await con.fetchval("SELECT to_regclass('club_distrito') IS NOT NULL") else "0"
                config["_pagos"] = "1" if await con.fetchval("SELECT to_regclass('club_pago_solicitud') IS NOT NULL") else "0"
                config["_pagook"] = "1" if await con.fetchval(
                    "SELECT EXISTS (SELECT 1 FROM information_schema.columns WHERE table_name = 'club_pago_solicitud' "
                    "AND column_name = 'pagook_pago_id')") else "0"          # alter_v22 corrido: el cobro automatico puede reservar
            if planes:
                datos = {"planes": planes, "limites": limites, "herramientas": herr, "config": config, "respaldo": False}
            else:
                log.error("planes: club_plan no tiene planes activos; el portal usa el respaldo")
        except Exception as e:   # tablas sin crear (falta correr alter_v18) o base caida
            log.error("planes: no pude leer las tablas de planes (%s); el portal usa el respaldo", e)
    _cache.update(t=ahora, datos=datos)
    return datos


def _num(v) -> str:
    """5 -> '5'; 5.50 -> '5.50'. Sin decimales cuando el valor es entero."""
    f = float(v or 0)
    return str(int(f)) if f == int(f) else f"{f:.2f}"


def limites_de(datos: dict, codigo: str) -> dict:
    """Limites efectivos de un plan: los propios y, lo que no tenga, heredado de los planes anteriores."""
    out: dict = {}
    for p in datos["planes"]:
        out.update(datos["limites"].get(p["codigo"], {}))
        if p["codigo"] == codigo:
            break
    return out


def herramientas_de(datos: dict, codigo: str) -> list[dict]:
    """Herramientas que tiene un plan: las suyas y las heredadas. Si un plan superior trae su
    propia fila de una herramienta, reemplaza a la heredada. Solo las que estan LISTAS."""
    cfg = datos["config"]
    por_clave: dict[str, dict] = {}
    for p in datos["planes"]:
        for h in datos["herramientas"]:
            if h["plan_codigo"] != p["codigo"]:
                continue
            reg = HERRAMIENTAS.get(h["herramienta"])
            if reg and reg["lista"](cfg):
                por_clave[h["herramienta"]] = {**h, "propia": p["codigo"] == codigo}
        if p["codigo"] == codigo:
            break
    return sorted(por_clave.values(), key=lambda h: h["orden"])


async def limite(codigo: str, clave: str, por_defecto: int = 0) -> int:
    """Un limite de un plan (heredado si no lo tiene). Para las reglas de acceso."""
    datos = await cargar()
    v = limites_de(datos, codigo).get(clave)
    return int(v) if v is not None else por_defecto


async def puede_ver(codigo: str, herramienta: str) -> bool:
    """True si el plan incluye la herramienta (propia o heredada) y esta lista."""
    datos = await cargar()
    return any(h["herramienta"] == herramienta for h in herramientas_de(datos, codigo))


def _oferta(cfg: dict, hoy: date) -> str:
    """Texto de la franja de oferta, o '' si no hay o ya paso su fecha."""
    texto = (cfg.get("oferta_texto") or "").strip()
    hasta = (cfg.get("oferta_hasta") or "").strip()
    if not texto:
        return ""
    if hasta:
        try:
            if hoy > date.fromisoformat(hasta):
                return ""
        except ValueError:
            log.error("planes: club_config.oferta_hasta no es una fecha AAAA-MM-DD: %r", hasta)
    return texto


def _medio(url: str, extensiones: tuple[str, ...]) -> bool:
    return enlace_ok(url) and url.lower().split("?")[0].endswith(extensiones)


def armar_portal(datos: dict, iconos: dict, *, nn_url: str, con_sesion: bool, entrar: str,
                 registro: str, mi_plan: dict | None = None, hoy: date | None = None) -> dict:
    """Lo que pinta club/tablero.html: planes con sus tarjetas, oferta y seccion de lo que viene."""
    cfg = datos["config"]
    hoy = hoy or datetime.now(LIMA).date()
    wa_num = "".join(c for c in (cfg.get("whatsapp_club") or "") if c.isdigit())
    orden_mio = next((p["orden"] for p in datos["planes"] if mi_plan and mi_plan.get("estado") != "sin_plan"
                      and p["codigo"] == mi_plan["codigo"]), None)
    planes, previo = [], None
    oferta = _oferta(cfg, hoy)
    for p in datos["planes"]:
        lim = limites_de(datos, p["codigo"])
        valores = {"precio": _num(p["precio_mensual"]), **{k: _num(v) for k, v in lim.items()}}
        if "nn_distritos" in lim:
            valores["nn_adicionales"] = _num(max(0, int(lim["nn_distritos"]) - 1))

        def fmt(s: str, v=valores) -> str:
            for k, x in v.items():
                s = s.replace("{" + k + "}", x)
            return s

        de_pago = float(p["precio_mensual"]) > 0
        nombre = fmt(p["nombre"])
        tarjetas = []
        for h in herramientas_de(datos, p["codigo"]):
            reg = HERRAMIENTAS[h["herramienta"]]
            url = reg["url"]
            if url.startswith("config:"):
                url = (cfg.get(url[7:]) or "").strip()
            url = url.replace("{nn_url}", nn_url)
            boton = fmt(h["boton"]) if url else ""
            if url and reg.get("cuenta") and not con_sesion:
                url = entrar                     # el boton dice lo mismo; sin sesion pasa primero por el ingreso
            demo = reg.get("demo", "") if _verificador_abierto() else ""
            nueva = bool(url) and url != entrar                     # herramienta: pestaña nueva; el ingreso, no
            video = h["video"].strip()
            tarjetas.append({
                "herramienta": h["herramienta"], "propia": h["propia"], "titulo": fmt(h["titulo"]),
                "beneficio": fmt(h["beneficio"]), "nota": fmt(h["nota"]),
                "url": url if boton else "", "boton": boton, "externa": url.startswith("http"), "demo": demo, "nueva": nueva,
                "imagen": h["imagen"].strip() if _medio(h["imagen"].strip(), (".png", ".jpg", ".jpeg", ".webp", ".svg", ".gif")) else "",
                "video": video if _medio(video, (".mp4", ".webm")) else "",          # se reproduce en la tarjeta
                "video_enlace": video if enlace_ok(video) and not _medio(video, (".mp4", ".webm")) else "",
                "svg": iconos.get(reg["icono"], iconos["doc"]),
            })
        # Boton principal del plan. Gratis: a su distrito (con sesion) o a registrarse. De pago: a la
        # pantalla de pago; si aun no puede atender, al WhatsApp del Club.
        if de_pago and pago_abierto(cfg):
            destino = f"/plan/{p['codigo']}"
        elif de_pago:
            destino = (f"https://wa.me/51{wa_num}?text=" + quote(TEXTOS["wa_msg"].format(plan=nombre))) if len(wa_num) == 9 else ""
        else:
            destino = nn_url if con_sesion else registro
        boton, mio = fmt(p["boton"]), False
        if not de_pago and con_sesion:           # quien ya entro: el boton lleva a su distrito
            boton = TEXTOS["ver_distrito"]
        # Quien ya tiene plan: en el suyo (y en los que ya incluye) el boton lleva a "Mi plan".
        if de_pago and orden_mio is not None and p["orden"] <= orden_mio:
            mio = p["orden"] == orden_mio
            boton, destino = TEXTOS["tu_plan" if mio else "ya_incluido"], "/mi-plan"
        # Anual (12 meses = precio_anual): solo donde el boton lleva a la pantalla de pago.
        anual = None
        if de_pago and destino.startswith("/plan/") and p.get("precio_anual") and float(p["precio_anual"]) > 0:
            pa = _num(p["precio_anual"])
            anual = {"precio": pa, "destino": f"{destino}?periodo=anual", "boton": TEXTOS["boton_anual"].format(precio=pa),
                     "ahorras": TEXTOS["ahorras"].format(n=int(round(12 - float(p["precio_anual"]) / float(p["precio_mensual"]))))}
        planes.append({
            "codigo": p["codigo"], "orden": p["orden"], "anual": anual, "nombre": nombre, "para_que": p["para_que"], "de_pago": de_pago,
            "precio": valores["precio"], "titular": fmt(p["titular"]), "linea": fmt(p["linea"]), "mio": mio,
            "boton": boton, "destino": destino, "externo": destino.startswith("http"),
            "tarjetas": tarjetas,
            "oferta": fmt(oferta) if de_pago else "",          # "A solo S/ {precio} ...": cada plan con su precio
            "incluye": TEXTOS["incluye"].format(plan=previo["nombre"]) if previo else "",
            "incluye_codigo": previo["codigo"] if previo else "",
        })
        previo = planes[-1]
    futuro = None
    if (cfg.get("futuro_titulo") or "").strip():
        futuro = {"titulo": cfg["futuro_titulo"].strip(), "linea": (cfg.get("futuro_linea") or "").strip()}
    return {"planes": planes, "oferta": oferta, "futuro": futuro, "textos": TEXTOS,
            "cliente_ccpl": (cfg.get("mostrar_cliente_ccpl") or "").strip() == "1",
            "respaldo": datos.get("respaldo", False)}
