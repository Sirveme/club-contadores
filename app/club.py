"""
Club de Contadores — puerta unica (/club), registro, tablero de herramientas,
Directorio de Contadores (esqueleto) y Calculadora de IGV.

Reglas de la puerta (rol elegido + RUC):
  CONTADOR   en padron                 -> registro, reconocido (verificacion 'padron')
             no en padron, API 6920    -> registro, reconocido ('api')
             no en padron, RUC 20      -> orientar a empresario (puede continuar igual)
             no en padron, natural     -> registro 'por_confirmar' (marca informativa,
                                          revisar=true; NO restringe nada)
  EMPRESARIO en padron / API 6920      -> orientar al Club de Contadores (puede continuar)
             resto                     -> registro empresario ('no_aplica')
  "Escribenos" SOLO si el RUC es invalido o SUNAT dice que no existe. Si la API de
  SUNAT no responde (o no hay token) nunca se bloquea.

Identidad (nombre, distrito) SIEMPRE de fuentes oficiales (padron/API), nunca del
usuario. contadores_padron solo se LEE. El Directorio lista solo club_socios con
opt-in de directorio, nunca el padron.
"""
from __future__ import annotations

import logging
import os
import re
import secrets
from datetime import timedelta
from pathlib import Path

import asyncpg
from fastapi import APIRouter, Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse
from fastapi.templating import Jinja2Templates

from . import db
from . import ruc as ruc_mod
from . import planes as planes_mod
from .club_herramientas import CALCULADORAS_EN_PORTAL, ICONOS

import estadisticas as est  # raiz del proyecto (main.py la agrega a sys.path)

log = logging.getLogger("uvicorn.error")
router = APIRouter()

BASE_DIR = Path(__file__).resolve().parent
SQL_ESQUEMA = BASE_DIR.parent / "sql" / "alter_v10_club.sql"
SQL_IDENTIDAD = BASE_DIR.parent / "sql" / "alter_v11_identidad.sql"
templates = Jinja2Templates(directory=str(BASE_DIR / "templates"))


def identidad_abierta() -> bool:
    """True cuando se entra con DNI + clave (IDENTIDAD_INGRESO_ABIERTO o el registro abierto).
    Solo si se cierra vuelve la puerta vieja RUC + correo (/entrar), como respaldo."""
    from . import identidad
    return identidad.INGRESO_ABIERTO or identidad.REGISTRO_ABIERTO


def como_entrar() -> str:
    """Texto de los botones de entrada, coherente con la forma de entrar vigente."""
    return "Ingresar" if identidad_abierta() else "Entrar con tu RUC"


def url_club(request: Request) -> str:
    """Base de los enlaces al hub desde otra landing: absoluta en contadores. (ahorra el 301);
    relativa en club., Railway y localhost, donde la misma app sirve el ingreso."""
    return f"https://{CLUB_HOST}" if _host(request) == CONTADORES_HOST else ""


def url_portal(request: Request, plan: str = "") -> str:
    """El portal de planes (home del Club), opcionalmente en la pestana de un plan. Absoluta desde
    contadores.perusistemas.pro; relativa en el propio Club."""
    base = url_club(request)
    return (f"{base}/" if base else inicio(request)) + (f"#plan-{plan}" if plan else "")


def url_entrar(sig: str = "", para: str = "") -> str:
    """La puerta vigente: el ingreso con DNI (hub) o, si se cerro, la vieja de RUC + correo."""
    from urllib.parse import urlencode
    sig = _ruta_segura(sig)
    if identidad_abierta():
        q = {k: v for k, v in (("sig", sig), ("para", para if para in ("contador", "empresario") else "")) if v}
        return "/ingresar" + (f"?{urlencode(q, safe='/')}" if q else "")
    q = {k: v for k, v in (("rol", para if para in ("contador", "empresario") else ""), ("sig", sig)) if v}
    return "/entrar" + (f"?{urlencode(q, safe='/')}" if q else "")


templates.env.globals.update(identidad_abierta=identidad_abierta, como_entrar=como_entrar, url_entrar=url_entrar,
                             calculadoras_en_portal=CALCULADORAS_EN_PORTAL)
FOTO_PORTAL = BASE_DIR / "static" / "img" / "duilio.png"   # la sube Duilio; sin ella, espacio reservado


def logo_ccpl() -> str:
    """Ruta publica del logo del Colegio de Contadores Publicos de Loreto (static/img/ccpl-logo.*); '' si no esta."""
    for ext in ("svg", "png", "webp", "jpg"):
        if (BASE_DIR / "static" / "img" / f"ccpl-logo.{ext}").exists():
            return f"/static/img/ccpl-logo.{ext}"
    return ""

def factura_ccpl() -> str:
    """Ejemplo de factura emitida al Colegio (static/img/factura-ccpl-ejemplo.png); '' si no esta: sin boton."""
    return "/static/img/factura-ccpl-ejemplo.png" if (BASE_DIR / "static" / "img" / "factura-ccpl-ejemplo.png").exists() else ""


COOKIE = "club_t"
COOKIE_DIAS = 180
CONSENT_VER = "club-2026-10-07"
DIRECTORIO_VER = "directorio-2026-10-07"
LIMITE_IP_HORA = 5
_CORREO_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
_MINUS = {"DE", "DEL", "LA", "LAS", "LOS", "Y", "EL", "EN"}
MESES_CORTOS = ["", "ene", "feb", "mar", "abr", "may", "jun", "jul", "ago", "set", "oct", "nov", "dic"]
MESES = ["", "enero", "febrero", "marzo", "abril", "mayo", "junio", "julio", "agosto",
         "setiembre", "octubre", "noviembre", "diciembre"]

# Mismas variables (y defaults) que usa la landing de Nuevos Negocios en main.py.
# Verificacion publica de la inscripcion INS-2026-778 en el SIPDP del MINJUS.
ANPD_REGISTRO_URL = os.getenv("ANPD_REGISTRO_URL", "https://sipdp.minjus.gob.pe/sipdp-virtual/public/qr/validate.xhtml"
                              "?key=9D0ZkMDFxSOEFTS1FFjnpg%3D%3D&tk=9FCkCdMbvvxA%2BcDqZ%2FT5mg%3D%3D").strip()
# Foto del garante en /privacidad: basta con dejar el archivo; sin el, un circulo con sus iniciales.
FOTO_GARANTE = "/static/img/duilio-garante.jpg"
PSP_WHATSAPP = "".join(c for c in os.getenv("PSP_WHATSAPP", "967317946") if c.isdigit())
CLUB_HOST = os.getenv("CLUB_HOST", "club.perusistemas.pro").strip().lower()
CONTADORES_HOST = os.getenv("CONTADORES_HOST", "contadores.perusistemas.pro").strip().lower()
DOMINIO_RAIZ = "perusistemas.pro"
MSG_ESCRIBENOS = "No encontramos ese RUC. Revísalo o escríbenos y te ayudamos."


_SIGLAS = {"SAC", "SA", "SAA", "SRL", "EIRL", "SCRL", "SAS"}


def titulo(s: str | None) -> str:
    """Title Case peruano; siglas societarias en mayuscula ('S.A.C.', 'EIRL')."""
    out = []
    for i, w in enumerate((s or "").split()):
        if "." in w.strip(".") or w.upper().replace(".", "") in _SIGLAS:
            out.append(w.upper())
        elif i and w.upper() in _MINUS:
            out.append(w.lower())
        else:
            out.append(w.capitalize())
    return " ".join(out)


templates.env.filters["titulo"] = titulo
templates.env.filters["miles"] = lambda n: f"{int(n):,}" if n is not None else ""


def nombre_saludo(ruc: str, razon: str | None, nombre_comercial: str | None) -> str:
    """Persona natural: SUNAT escribe 'APELLIDO1 APELLIDO2 NOMBRES' -> desde la 3a
    palabra ('Juan Carlos'). Juridica: nombre comercial o razon social."""
    if not ruc.startswith("20"):
        w = (razon or "").split()
        return titulo(" ".join(w[2:] if len(w) > 2 else w)) or "colega"
    return titulo(nombre_comercial or razon) or "colega"


def _pool() -> asyncpg.Pool:
    if db._pool is None:
        raise RuntimeError("El Club necesita base de datos (DATABASE_URL).")
    return db._pool


async def asegurar_esquema() -> None:
    """Esquema del Club (idempotente): socios (alter_v10) e identidad por persona
    (alter_v11: personas, accesos, login_intentos). En produccion ya existen: no-op."""
    if db._pool is not None:
        for sql in (SQL_ESQUEMA, SQL_IDENTIDAD):
            await db._pool.execute(sql.read_text(encoding="utf-8"))


def _client_ip(request: Request) -> str | None:
    """La IP de la persona (app/red.py): X-Real-IP de Railway; nunca X-Forwarded-For, que se puede falsear."""
    from . import red
    return red.ip_cliente(request)


# --- Fuentes oficiales ------------------------------------------------------
async def padron(ruc: str) -> dict | None:
    row = await _pool().fetchrow(
        "SELECT ruc, razon_social, nombre_comercial, tipo, ciiu_tipo, ubigeo, distrito, "
        "provincia, departamento FROM contadores_padron WHERE ruc = $1", ruc)
    return dict(row) if row else None


async def consultar_api(ruc: str) -> dict:
    """SUNAT via apis.net.pe. estado: contador | no_contador | general | no_existe | error.
    'error' (sin token, caida, timeout) nunca bloquea al usuario."""
    if not ruc_mod.APIS_NET_PE_TOKEN:
        return {"estado": "error"}
    try:
        d = await ruc_mod._fetch_ruc_api(ruc)
    except RuntimeError as e:   # _fetch_ruc_api lanza RuntimeError("status N") en no-200
        return {"estado": "no_existe" if str(e) in ("status 404", "status 422") else "error"}
    except Exception as e:
        log.warning("club: RUC %s no verificable via API (%s)", ruc, type(e).__name__)
        return {"estado": "error"}
    razon = (d.get("razonSocial") or d.get("nombre") or "").strip()
    if not razon:
        return {"estado": "no_existe"}
    ciius = ruc_mod._extraer_ciiu(d)
    ubigeo = "".join(c for c in str(d.get("ubigeo") or "") if c.isdigit()) or None
    ubigeo = ubigeo.zfill(6)[-6:] if ubigeo else est.ubigeo_por_nombre(
        d.get("departamento"), d.get("provincia"), d.get("distrito"))
    info = {"razon_social": razon,
            "nombre_comercial": (d.get("nombreComercial") or "").strip() or None,
            "ubigeo": ubigeo, "distrito": est.nombre_distrito(ubigeo) or (d.get("distrito") or None)}
    if any(c.startswith(ruc_mod.CIIU_CONTADOR) for c in ciius):
        return {"estado": "contador", **info}
    return {"estado": "no_contador" if ciius else "general", **info}


async def clasificar(rol: str, ruc: str, continuar: bool = False) -> dict:
    """-> {accion: registro | orientar_empresario | orientar_contador | escribenos,
           verificacion, revisar, razon_social, nombre_comercial, ubigeo, distrito}"""
    if not ruc_mod.ruc_formato_valido(ruc):
        return {"accion": "escribenos", "motivo": "formato",
                "mensaje": "El RUC tiene 11 dígitos y empieza en 10, 15, 17 o 20."}
    p = await padron(ruc)
    if p:
        datos = {"razon_social": p["razon_social"], "nombre_comercial": p["nombre_comercial"],
                 "ubigeo": p["ubigeo"], "distrito": titulo(p["distrito"]) or None}
        if rol == "contador":
            return {"accion": "registro", "verificacion": "padron", "revisar": False, **datos}
        if not continuar:
            return {"accion": "orientar_contador", **datos}
        return {"accion": "registro", "verificacion": "no_aplica", "revisar": False, **datos}

    api = await consultar_api(ruc)
    if api["estado"] == "no_existe":
        return {"accion": "escribenos", "motivo": "no_existe", "mensaje": MSG_ESCRIBENOS}
    datos = {k: api.get(k) for k in ("razon_social", "nombre_comercial", "ubigeo")}
    datos["distrito"] = titulo(api.get("distrito")) or None
    if rol == "contador":
        if api["estado"] == "contador":
            return {"accion": "registro", "verificacion": "api", "revisar": False, **datos}
        if ruc.startswith("20") and not continuar:
            return {"accion": "orientar_empresario", **datos}
        return {"accion": "registro", "verificacion": "por_confirmar", "revisar": True, **datos}
    if api["estado"] == "contador" and not continuar:
        return {"accion": "orientar_contador", **datos}
    return {"accion": "registro", "verificacion": "no_aplica", "revisar": False, **datos}


# --- Socios -----------------------------------------------------------------
async def socio_por_token(token: str | None) -> dict | None:
    if not token or db._pool is None:
        return None
    row = await _pool().fetchrow(
        "SELECT s.*, su.token_baja AS nn_token FROM club_socios s "
        "LEFT JOIN suscriptores su ON su.id = s.suscriptor_id "
        "WHERE s.token = $1 AND s.baja_en IS NULL", token)
    return dict(row) if row else None


async def socio_actual(request: Request, perfil: str | None = None) -> dict | None:
    """Quien esta dentro. MANDA LA PERSONA (DNI, club_id); la sesion vieja (RUC + correo,
    club_t) solo se lee si no hay persona, mientras dura la transicion (se retira en la 1e).
    `perfil`: con los dos perfiles, el acceso de ese lado (lo pide cada pagina)."""
    from . import identidad              # import tardio: identidad importa club
    p = await identidad.socio_desde_persona(request, perfil)
    if p:
        return p
    s = await socio_por_token(request.cookies.get(COOKIE))
    if s:
        s["fuente"] = "socio"
        return s
    return None


async def _slug_libre(base: str, ruc: str) -> str:
    s = est.slug(base)[:60].strip("-") or ruc
    if await _pool().fetchval("SELECT 1 FROM club_socios WHERE slug = $1", s):
        s = f"{s}-{ruc[-4:]}"
    return s


async def _enlazar_suscriptor(ruc: str, info: dict, correo: str, whatsapp: str | None,
                              ip: str | None, ua: str) -> int | None:
    """Reusa Nuevos Negocios: busca (o crea) la fila de suscriptores del RUC para que
    la tarjeta abra su /mi-distrito actual. Si no se puede (correo usado por otro
    RUC, limite por IP) el socio queda sin enlace; no bloquea el registro."""
    sid = await _pool().fetchval("SELECT id FROM suscriptores WHERE ruc = $1", ruc)
    if sid or not info.get("ubigeo"):
        return sid
    res = await db.nn_crear_suscriptor({
        "ruc": ruc, "razon_social": info.get("razon_social"),
        "nombre_comercial": info.get("nombre_comercial"), "es_contador": True,
        "distrito": info.get("distrito"), "ubigeo": info.get("ubigeo"),
        "correo": correo, "whatsapp": whatsapp, "origen": "club",
        "consentimiento": True, "ip": ip or "", "user_agent": ua})
    if not res.get("ok"):
        log.info("club: RUC %s sin enlace a suscriptores (%s)", ruc, res.get("motivo"))
        return None
    return await _pool().fetchval("SELECT id FROM suscriptores WHERE ruc = $1", ruc)


def _host(request: Request) -> str:
    return (request.headers.get("host") or "").split(":")[0].lower()


def inicio(request: Request) -> str:
    """Home del Club: '/' en club.perusistemas.pro; '/club' en cualquier otro host
    (contadores., Railway, localhost), donde '/' es la landing de Nuevos Negocios."""
    return "/" if _host(request) == CLUB_HOST else "/club"


def _ruta_segura(sig: str) -> str:
    """Solo rutas internas: "/algo". Fuera "//otro.sitio", "/\\otro.sitio" (los navegadores
    tratan la barra invertida como "/") y caracteres de control."""
    if not sig.startswith("/") or sig.startswith("//") or "\\" in sig or any(ord(c) < 32 for c in sig):
        return ""
    return sig


def _destino(request: Request, rol: str, siguiente: str = "") -> str:
    """A donde va el socio al entrar: la pagina que pidio (ruta interna segura) o su inicio."""
    return _ruta_segura(siguiente) or (inicio(request) if rol == "contador" else "/empresario")


def _dominio_cookie(request: Request) -> str | None:
    """En *.perusistemas.pro la sesion vale para todos los subdominios (club. y
    contadores.): quien entra por uno sigue dentro en el otro."""
    return f".{DOMINIO_RAIZ}" if _host(request).endswith(f".{DOMINIO_RAIZ}") else None


def _con_cookie(resp, request: Request, token: str):
    https = request.url.scheme == "https" or request.headers.get("x-forwarded-proto") == "https"
    resp.set_cookie(COOKIE, token, max_age=COOKIE_DIAS * 86400, httponly=True,
                    samesite="lax", secure=https, domain=_dominio_cookie(request))
    return resp


# --- De donde vino quien se registra (?ref=) -----------------------------------
# Los enlaces de afuera (p. ej. la web del Colegio: ?ref=ccpl) pueden caer en cualquier pagina y la
# persona registrarse mas tarde, desde otra. El primer ?ref= de afuera queda en una cookie y el
# registro lo guarda como origen. Los ref que pone el propio sitio ("club", ...) no cuentan.
COOKIE_REF = "club_ref"
REF_DIAS = 60
_REF_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{1,39}$")
REF_PROPIOS = {"club", "nuevos-negocios", "identidad"}


def ref_valido(v: str | None) -> str:
    """El ref limpio (minusculas) si es de campana externa; '' si no sirve o es del propio sitio."""
    v = (v or "").strip().lower()
    return v if _REF_RE.match(v) and v not in REF_PROPIOS else ""


def ref_de(request: Request, propuesto: str | None = "") -> str | None:
    """El origen a guardar: el ref de campana que trae el formulario; si no trae uno, el de la cookie."""
    return ref_valido(propuesto) or ref_valido(request.cookies.get(COOKIE_REF)) or None


async def capturar_ref(request: Request, call_next):
    """GET con ?ref= de afuera y sin cookie previa: guarda el ref (gana el primero)."""
    resp = await call_next(request)
    if request.method == "GET" and not request.cookies.get(COOKIE_REF):
        ref = ref_valido(request.query_params.get("ref"))
        if ref:
            https = request.url.scheme == "https" or request.headers.get("x-forwarded-proto") == "https"
            resp.set_cookie(COOKIE_REF, ref, max_age=REF_DIAS * 86400, httponly=True,
                            samesite="lax", secure=https, domain=_dominio_cookie(request))
    return resp


# --- Rutas y dominios ---------------------------------------------------------
# Rutas del Club SIN repetir "club": / (tablero) · /entrar · /igv · /directorio[/ubigeo]
#   · /c/{slug} · /perfil · /empresario · /salir.  Internamente el tablero vive en
#   /club; en club.perusistemas.pro se sirve en "/".
# URLs viejas (/club/tablero, /club/igv, /club/directorio, ...) -> 301 a las nuevas.
RUTAS_CLUB = ("/entrar", "/igv", "/directorio", "/c", "/perfil", "/empresario", "/salir",
              "/registro", "/ingresar", "/cambiar-clave", "/activar", "/privacidad", "/verificador",
              "/a-donde", "/lado", "/extension", "/mi-plan", "/ideas")


def ruta_nueva(path: str, home: str) -> str | None:
    """URL vieja del Club -> nueva (None si no es una URL vieja)."""
    if path in ("/club/", "/club/tablero"):
        return home
    if path.startswith("/club/"):
        return path[len("/club"):]               # /club/igv -> /igv
    return None


def es_ruta_club(path: str) -> bool:
    return path == "/club" or path.startswith("/club/") or any(path == r or path.startswith(r + "/") for r in RUTAS_CLUB)


async def enrutar_por_dominio(request: Request, call_next):
    """club.perusistemas.pro/ -> tablero en la misma URL; URLs viejas -> 301 a las nuevas;
    contadores.perusistemas.pro/club* y rutas del Club -> 301 a club.perusistemas.pro.
    contadores.perusistemas.pro/ (Nuevos Negocios), /club-legacy, /reportes y APIs: sin cambios."""
    host, path = _host(request), request.url.path
    query = f"?{request.url.query}" if request.url.query else ""
    lectura = request.method in ("GET", "HEAD")
    if host == CLUB_HOST:
        if lectura:
            nueva = "/" if path == "/club" else ruta_nueva(path, "/")
            if nueva is not None:
                return RedirectResponse(nueva + query, status_code=301)
        if path == "/":
            request.scope["path"] = "/club"
    elif host == CONTADORES_HOST:
        if lectura and es_ruta_club(path):
            nueva = "/" if path == "/club" else (ruta_nueva(path, "/") or path)
            return RedirectResponse(f"https://{CLUB_HOST}{nueva}{query}", status_code=301)
    elif lectura:                                  # localhost / Railway
        nueva = ruta_nueva(path, "/club")
        if nueva is not None:
            return RedirectResponse(nueva + query, status_code=301)
    return await call_next(request)


# --- API: puerta y registro ---------------------------------------------------
def _publico(r: dict, rol: str, ruc: str) -> dict:
    out = {"ok": True, "accion": r["accion"], "rol": rol, "ruc": ruc}
    if r["accion"] == "escribenos":
        out["mensaje"] = r["mensaje"]
        return out
    out.update({"verificacion": r.get("verificacion"), "distrito": r.get("distrito"),
                "razon_social": titulo(r.get("razon_social")) or None,
                "nombre": nombre_saludo(ruc, r.get("razon_social"), r.get("nombre_comercial"))
                if r.get("razon_social") else None})
    return out


@router.post("/api/club/ruc")
async def api_club_ruc(payload: dict):
    rol = payload.get("rol")
    ruc = "".join(c for c in str(payload.get("ruc") or "") if c.isdigit())
    if rol not in ("contador", "empresario"):
        return JSONResponse({"ok": False, "error": "Elige si eres contador o empresario."}, status_code=422)
    if ruc_mod.ruc_formato_valido(ruc) and await _pool().fetchval(
            "SELECT 1 FROM club_socios WHERE ruc = $1 AND baja_en IS NULL", ruc):
        return JSONResponse({"ok": True, "accion": "ya_registrado", "ruc": ruc, "rol": rol})
    r = await clasificar(rol, ruc, bool(payload.get("continuar")))
    return JSONResponse(_publico(r, rol, ruc))


@router.post("/api/club/registro")
async def api_club_registro(payload: dict, request: Request):
    if (payload.get("empresa_web") or "").strip():          # honeypot
        return JSONResponse({"ok": True})
    rol = payload.get("rol")
    ruc = "".join(c for c in str(payload.get("ruc") or "") if c.isdigit())
    correo = (payload.get("correo") or "").strip().lower()
    wa_raw = (payload.get("whatsapp") or "").strip()
    whatsapp = db.norm_whatsapp(wa_raw)
    if rol not in ("contador", "empresario"):
        return JSONResponse({"ok": False, "error": "Elige si eres contador o empresario."}, status_code=422)
    if not _CORREO_RE.match(correo):
        return JSONResponse({"ok": False, "error": "Indica un correo válido."}, status_code=422)
    if wa_raw and not whatsapp:
        return JSONResponse({"ok": False, "error": "El WhatsApp tiene 9 dígitos y empieza en 9."}, status_code=422)
    if not payload.get("consentimiento"):
        return JSONResponse({"ok": False, "error": "Para entrar al Club necesitamos tu autorización."},
                            status_code=422)
    r = await clasificar(rol, ruc, bool(payload.get("continuar")))
    if r["accion"] != "registro":
        return JSONResponse({"ok": False, **_publico(r, rol, ruc)}, status_code=409)

    ip, ua = _client_ip(request), (request.headers.get("user-agent") or "")[:400]
    if ip and await _pool().fetchval(
            "SELECT count(*) FROM club_socios WHERE ip = $1::inet AND created_at > now() - interval '1 hour'",
            ip) >= LIMITE_IP_HORA:
        return JSONResponse({"ok": False, "error": "Recibimos varios registros desde tu red. Intenta más tarde."},
                            status_code=429)
    optin = rol == "contador" and bool(payload.get("directorio_optin"))
    token = secrets.token_urlsafe(32)
    slug = await _slug_libre(r.get("nombre_comercial") or r.get("razon_social") or ruc, ruc)
    sid = await _enlazar_suscriptor(ruc, r, correo, whatsapp, ip, ua) if rol == "contador" else None
    try:
        await _pool().execute(
            """
            INSERT INTO club_socios
              (ruc, rol, verificacion, revisar, razon_social, nombre_comercial, ubigeo, distrito,
               correo, whatsapp, consentimiento, consentimiento_en, consentimiento_ver, token,
               suscriptor_id, directorio_optin, directorio_optin_en, directorio_optin_ver, slug,
               origen, ip, user_agent)
            VALUES ($1,$2,$3,$4,$5,$6,$7,$8,$9,$10, true, now(), $11, $12, $13,
                    $14, CASE WHEN $14 THEN now() END, CASE WHEN $14 THEN $15 END, $16,
                    $17, $18::inet, $19)
            """,
            ruc, rol, r["verificacion"], r["revisar"], r.get("razon_social"), r.get("nombre_comercial"),
            r.get("ubigeo"), r.get("distrito"), correo, whatsapp, CONSENT_VER, token, sid,
            optin, DIRECTORIO_VER, slug, ref_de(request, payload.get("origen")) or (payload.get("origen") or "club")[:60],
            ip, ua or None)
    except asyncpg.UniqueViolationError:
        return JSONResponse({"ok": False, "accion": "ya_registrado",
                             "error": "Este RUC ya está en el Club."}, status_code=409)
    resp = JSONResponse({"ok": True, "link": _destino(request, rol, str(payload.get("siguiente") or ""))})
    return _con_cookie(resp, request, token)


@router.post("/api/club/reingresar")
async def api_club_reingresar(payload: dict, request: Request):
    """Ya registrado: vuelve a entrar con el correo con que se registro."""
    ruc = "".join(c for c in str(payload.get("ruc") or "") if c.isdigit())
    correo = (payload.get("correo") or "").strip().lower()
    # Tope de intentos fallidos por IP y por RUC (app/intentos.py): sin él se adivina el correo de un RUC.
    from . import intentos
    ip, doc = _client_ip(request), (ruc[:11] or None)
    if intentos.REINGRESO.llena(ip, doc):
        return JSONResponse({"ok": False, "error": intentos.mensaje(PSP_WHATSAPP)}, status_code=429,
                            headers={"Retry-After": str(intentos.VENTANA_MIN * 60)})
    row = await _pool().fetchrow(
        "SELECT token, rol, persona_id FROM club_socios WHERE ruc = $1 AND lower(correo) = $2 AND baja_en IS NULL",
        ruc, correo)
    if not row:
        intentos.REINGRESO.anotar(ip, doc)
        return JSONResponse({"ok": False, "error": "Ese correo no coincide con el registrado para este RUC."},
                            status_code=403)
    # RUC + correo ya NO es una puerta para quien tiene cuenta por DNI: lo lleva a su ingreso
    # (o a crear su clave). Nunca da sesion de persona: es una prueba mas debil que una clave.
    from . import identidad
    sig = _ruta_segura(str(payload.get("siguiente") or ""))
    estado = await _pool().fetchval("SELECT estado FROM personas WHERE id = $1", row["persona_id"]) if row["persona_id"] else None
    if estado == "activa" and identidad.ingreso_para(request):     # ingreso cerrado: respaldo, entra como antes
        return JSONResponse({"ok": False, "accion": "ingresar", "link": "/ingresar" + (f"?sig={sig}" if sig else ""),
                             "error": "Tu cuenta ya usa DNI y clave: ingresa con tu DNI."}, status_code=409)
    if estado == "por_activar" and identidad.ingreso_para(request):
        return JSONResponse({"ok": False, "accion": "activar", "link": "/activar" + (f"?sig={sig}" if sig else ""),
                             "error": "Ahora entras con tu DNI: crea tu clave una sola vez y listo."}, status_code=409)
    return _con_cookie(JSONResponse({"ok": True, "link": _destino(request, row["rol"], str(payload.get("siguiente") or ""))}),
                       request, row["token"])


@router.post("/api/club/perfil/directorio")
async def api_club_directorio_optin(payload: dict, request: Request):
    s = await socio_actual(request)
    if not s or s["rol"] != "contador":
        return JSONResponse({"ok": False, "error": "Entra al Club para cambiar esto."}, status_code=401)
    optin = bool(payload.get("optin"))
    sets = ("SET directorio_optin = $2, directorio_optin_en = CASE WHEN $2 THEN now() END, "
            "directorio_optin_ver = CASE WHEN $2 THEN $3 END")
    if s.get("fuente") == "persona":
        if not s.get("acceso_id"):
            return JSONResponse({"ok": False, "error": "Vincula tu RUC para aparecer en el Directorio."}, status_code=409)
        await _pool().execute(f"UPDATE accesos {sets}, updated_at = now() WHERE id = $1::uuid", s["acceso_id"], optin, DIRECTORIO_VER)
    else:
        await _pool().execute(f"UPDATE club_socios {sets} WHERE id = $1", s["id"], optin, DIRECTORIO_VER)
        # Si el socio ya migro a persona, su acceso es la fuente del Directorio: se mantiene igual.
        await _pool().execute(f"UPDATE accesos {sets}, updated_at = now() WHERE club_socio_id = $1", s["id"], optin, DIRECTORIO_VER)
    return JSONResponse({"ok": True, "optin": optin})


# --- Paginas ------------------------------------------------------------------
@router.get("/entrar", response_class=HTMLResponse)
async def club_entrar(request: Request, rol: str = "", ref: str = "", sig: str = ""):
    """Registro / ingreso con RUC. NO es la puerta del Club: lo pide cada herramienta
    'con tu cuenta'. `sig` = a donde volver despues de entrar."""
    s = await socio_actual(request)
    if s:
        return RedirectResponse(_destino(request, s["rol"], sig), status_code=303)
    if identidad_abierta():
        # Con la identidad abierta se entra con DNI: /entrar (RUC + correo) ya no se ofrece.
        return RedirectResponse(url_entrar(sig, rol), status_code=303)
    return templates.TemplateResponse(request, "club/puerta.html", {
        "s": None, "inicio": inicio(request), "rol": rol if rol in ("contador", "empresario") else "",
        "origen": (ref or "club")[:60], "sig": _ruta_segura(sig),
        "anpd_url": ANPD_REGISTRO_URL, "psp_whatsapp": PSP_WHATSAPP})


def _sire_tarjeta() -> dict | None:
    from . import sire
    return sire.tarjeta_tablero()


def _verificador_tarjeta() -> dict | None:
    from . import verificador
    return verificador.tarjeta_tablero()


async def _por_activar(s: dict | None, request: Request) -> bool:
    """Socio viejo (cookie RUC + correo) cuya persona aun no crea su clave: el tablero
    le muestra el aviso de activacion (solo con la identidad abierta)."""
    from . import identidad
    if not (s and s.get("fuente") == "socio" and s.get("persona_id") and identidad.ingreso_para(request)):
        return False
    return bool(await _pool().fetchval("SELECT estado = 'por_activar' FROM personas WHERE id = $1", s["persona_id"]))


async def _nn_resumen(ubigeo: str | None) -> dict | None:
    """Portada de la vitrina: NEGOCIOS REALES (juridicas + personas con negocio; sin
    independientes sin empresa) del distrito, o de todo el Peru si ubigeo es None.
    Solo meses comparables (desde julio 2026: mayo/junio no traen el tipo de
    contribuyente). Cifra grande = mes mas reciente."""
    filas = [d for d in await db.nn_desglose(ubigeo) if d["comparable"]][:3]
    if not filas:
        return None
    meses = [{"mes": MESES_CORTOS[int(f["mes"][5:7])], "n": f["negocios"]} for f in reversed(filas)]
    tope = max(m["n"] for m in meses) or 1
    for m in meses:
        m["pct"] = max(4, round(100 * m["n"] / tope))
    u = filas[0]
    return {"meses": meses, "total": u["negocios"], "juridicas": u["juridicas"],
            "naturales": u["naturales_con_negocio"], "mes_largo": MESES[int(u["mes"][5:7])],
            "mes_dato": f"{MESES[int(u['mes'][5:7])]} {u['mes'][:4]}"}


EJEMPLO_VISTA = [   # empresas y direcciones FICTICIAS: nunca se muestran negocios reales a quien no entro a su distrito
    {"razon_social": "Comercial Andina del Sur S.A.C.", "fecha": "04/11/2026", "descripcion": "Venta al por menor de abarrotes",
     "direccion": "Av. Principal 123"},
    {"razon_social": "Inversiones Río Claro E.I.R.L.", "fecha": "06/11/2026", "descripcion": "Servicios de construcción",
     "direccion": "Jr. Las Flores 456"},
    {"razon_social": "Servicios Generales Alba S.A.C.", "fecha": "09/11/2026", "descripcion": "Actividades de limpieza",
     "direccion": "Calle Los Pinos 789"},
]


async def _vista_hero(request: Request, s: dict | None, tx: dict) -> dict:
    """La vista del producto de la portada: las 3 empresas nuevas mas recientes del distrito (sin boton: el
    boton principal del hero ya lleva al Excel). Con sesion y distrito, empresas JURIDICAS reales de ese
    distrito; sin ellas, un ejemplo con empresas ficticias marcado "Ejemplo"."""
    if s and s.get("ubigeo"):
        # La direccion de empresas reales: solo para el dueno de ese distrito o quien administra.
        from . import distritos
        con_dir = await distritos.es_dueno(request, s["ubigeo"])
        filas = (await db.nn_negocios_distrito(s["ubigeo"], con_direccion=con_dir))[:3]
        if filas:
            distrito = titulo(s.get("distrito") or "tu distrito")
            mes = MESES[int(filas[0]["mes"][5:7])]
            return {"real": True, "titulo": tx["vista_titulo"].format(distrito=distrito),
                    "nota": tx["vista_nota"].format(mes=mes),
                    "filas": [{"razon_social": titulo(f["razon_social"]), "fecha": f["fecha"],
                               "descripcion": (f["descripcion"] or "").capitalize(),
                               "direccion": (f.get("direccion") or "") if con_dir else ""} for f in filas]}
    return {"real": False, "titulo": tx["vista_ejemplo_titulo"], "nota": tx["vista_nota_ejemplo"], "filas": EJEMPLO_VISTA}


def _url_registro(sig: str) -> str:
    """A donde va quien aun no tiene cuenta: al registro con DNI si ya esta abierto para todos;
    si no, al registro de Nuevos Negocios (WhatsApp, correo y un distrito), que es el que funciona."""
    from urllib.parse import quote
    from . import identidad
    return f"/registro?sig={quote(_ruta_segura(sig), safe='/')}" if identidad.REGISTRO_ABIERTO else "/nuevos-negocios?ref=club"


@router.get("/club", response_class=HTMLResponse)
async def club_tablero(request: Request, t: str = ""):
    """TABLERO PUBLICO = home del Club. Sin sesion se ve todo y las gratis se usan;
    las 'con tu cuenta' llevan a /entrar. Con sesion: datos de su distrito."""
    home = inicio(request)
    if t:   # enlace antiguo con token -> cookie y URL limpia
        return _con_cookie(RedirectResponse(home, status_code=303), request, t)
    s = await socio_actual(request)
    if s and s["rol"] != "contador":
        if "contador" not in s.get("perfiles", ()):
            return RedirectResponse("/empresario", status_code=303)
        s = await socio_actual(request, "contador")      # tiene los dos: esta pagina es del lado contador
    p = contadores_distrito = None
    entrar = url_entrar(home)
    if s:
        if s.get("fuente") == "socio":
            await _pool().execute("UPDATE club_socios SET ultimo_acceso_en = now() WHERE id = $1", s["id"])
        p = await padron(s["ruc"])
        if s["ubigeo"]:
            contadores_distrito = await _pool().fetchval(
                "SELECT count(*) FROM contadores_padron WHERE ubigeo = $1 AND activo_corte_2026_09", s["ubigeo"])
        nn_url = f"/mi-distrito?t={s['nn_token']}" if s.get("nn_token") else "/nuevos-negocios?ref=club"
        nn = await _nn_resumen(s["ubigeo"]) if s["ubigeo"] else None
    else:
        nn_url = entrar
        nn = await _nn_resumen(None)            # todo el Peru
    from . import suscripciones
    mi_plan = await suscripciones.plan_de(s["persona_id"]) if s and s.get("persona_id") else None
    portal = planes_mod.armar_portal(await planes_mod.cargar(), ICONOS, nn_url=nn_url, con_sesion=bool(s),
                                     entrar=entrar, registro=_url_registro(home),
                                     mi_plan=mi_plan)
    vista = await _vista_hero(request, s, portal["textos"])
    cifra = portal["textos"]["cifra"].format(
        n=f"{nn['total']:,}", lugar=s["distrito"] if s and s.get("distrito") else "el Perú", mes=nn["mes_dato"]) if nn else ""
    ubic = ""
    if s:
        ubic = " · ".join(titulo(x) for x in ((p or {}).get("distrito") or s["distrito"],
                                              (p or {}).get("provincia"), (p or {}).get("departamento")) if x)
    return templates.TemplateResponse(request, "club/tablero.html", {
        "s": s, "p": p, "inicio": home, "entrar": entrar,
        "nombre": (s.get("nombre_saludo") or nombre_saludo(s["ruc"] or "", s["razon_social"], s["nombre_comercial"])) if s else None,
        "ubic": ubic, "portal": portal, "cifra": cifra, "nn_url": nn_url, "mi_plan": mi_plan, "vista": vista,
        "pago": await _pago_en_revision(s, portal),
        "foto": FOTO_PORTAL.exists(), "logo_ccpl": logo_ccpl(), "factura_ccpl": factura_ccpl(), "contadores_distrito": contadores_distrito,
        "por_activar": await _por_activar(s, request)})


async def _pago_en_revision(s: dict | None, portal: dict) -> dict | None:
    """El aviso "Ya pagué" que el socio tiene en verificacion: {plan, codigo}. None si no hay."""
    from . import pagos
    sol = await pagos.pendiente_de(s["persona_id"]) if s and s.get("persona_id") else None
    if not sol:
        return None
    plan = next((p["nombre"] for p in portal["planes"] if p["codigo"] == sol["plan_codigo"]), sol["plan_codigo"])
    return {"codigo": sol["plan_codigo"], "plan": plan}


async def muro_de_plan(request: Request, herramienta: str, s: dict | None, status_code: int = 200):
    """La pagina que ve quien abre una herramienta que su plan no incluye: que es, en que plan
    viene y el boton para activarlo. Todo sale de la base (planes y precios)."""
    from . import suscripciones
    datos = await planes_mod.cargar()
    minimo = await suscripciones.plan_minimo(herramienta)
    portal = planes_mod.armar_portal(datos, ICONOS, nn_url="", con_sesion=bool(s), entrar="", registro="")
    plan = next((p for p in portal["planes"] if minimo and p["codigo"] == minimo["codigo"]), None)
    tarjeta = next((t for t in (plan or {}).get("tarjetas", []) if t["herramienta"] == herramienta), None)
    mi_plan = await suscripciones.plan_de(s["persona_id"]) if s and s.get("persona_id") else None
    sig = request.url.path
    return templates.TemplateResponse(request, "club/plan_requerido.html", {
        "s": s, "inicio": inicio(request), "plan": plan, "tarjeta": tarjeta, "mi_plan": mi_plan, "tx": portal["textos"],
        "url_plan": url_portal(request, plan["codigo"]) if plan else url_portal(request),
        "url_ingresar": f"{url_club(request)}{url_entrar(sig)}", "entrar_sig": sig},
        status_code=status_code, headers={"Cache-Control": "no-store"})


@router.get("/mi-plan", response_class=HTMLResponse)
async def club_mi_plan(request: Request, activado: str = ""):
    """Mi plan: cual tengo, hasta cuando, a que precio renuevo y que incluye."""
    from . import suscripciones
    s = await socio_actual(request)
    if not s:
        return RedirectResponse(url_entrar("/mi-plan"), status_code=303)
    datos = await planes_mod.cargar()
    mi_plan = await suscripciones.plan_de(s.get("persona_id"))
    portal = planes_mod.armar_portal(datos, ICONOS, nn_url="", con_sesion=True, entrar="", registro="",
                                     mi_plan=mi_plan)
    plan = next((p for p in portal["planes"] if p["codigo"] == mi_plan["codigo"]), None)
    siguiente = next((p for p in portal["planes"] if p["de_pago"] and plan and p["orden"] > plan["orden"]), None)
    historial, buzon = [], None
    if s.get("persona_id") and await suscripciones.hay_tablas():
        nombres = {p["codigo"]: p["nombre"] for p in portal["planes"]}
        for f in await suscripciones.filas_de(s["persona_id"]):
            historial.append({"plan": nombres.get(f["plan_codigo"], f["plan_codigo"]),
                              "inicio": suscripciones.fecha_larga(f["inicio"]), "vence": suscripciones.fecha_larga(f["vence"])})
        ctx = await suscripciones._contexto()
        del_plan = suscripciones.clientes_buzon(ctx, mi_plan["codigo"]) if mi_plan["estado"] != "sin_plan" else 0
        if del_plan:
            activos = await _pool().fetchval("SELECT clientes FROM club_buzon WHERE persona_id = $1::uuid", s["persona_id"]) or 0
            # Integración con alerta.pe (app/alerta.py): botón para vincular y uso REAL. None = apagada.
            from . import alerta
            buzon = {"plan": del_plan, "activos": activos, "alerta": await alerta.para_mi_plan(s["persona_id"], del_plan)}
            # Asistentes que incluye el plan (None = aún sin ese límite) y complementos que valen hoy.
            from . import complementos
            hoy_x = suscripciones.hoy_lima()
            buzon["asistentes"] = suscripciones.asistentes_buzon(ctx, mi_plan["codigo"])
            buzon["extras"] = [{"cantidad": f["cantidad"], "nombre": f["nombre"] if f["cantidad"] == 1 else f["nombre_plural"],
                                "vence": suscripciones.fecha_larga(f["vence"])}
                               for f in await complementos.filas_de(s["persona_id"])
                               if f["inicio"] <= hoy_x <= f["vence"] + timedelta(days=ctx["gracia"])]
            buzon["hay_complementos"] = bool(await complementos.catalogo())
    tx = portal["textos"]
    # Renovar: por la pantalla de pago; si aun no puede atender, por el WhatsApp del Club.
    renovar_url = f"/plan/{mi_plan['codigo']}" if planes_mod.pago_abierto(datos["config"]) else suscripciones.enlace_whatsapp(
        datos["config"].get("whatsapp_club"), tx["wa_renovar"].format(plan=mi_plan["nombre"]))
    # Pagina de gracias: al volver del cobro automatico (?activado=1) o, una sola vez, tras activarlo la cola manual.
    from . import pagos
    sol = await pagos.por_celebrar(s.get("persona_id"), request.cookies.get(pagos.COOKIE_CELEBRADO)) if s.get("persona_id") else None
    celebra = mi_plan["estado"] == "vigente" and (activado == "1" or sol is not None)
    manual = sol is not None and sol.get("resuelto_por") is not None and activado != "1"
    # Bienvenida: recordatorio de pago (solo canales que funcionan) y "Completa tu año" (plazo real, de club_config).
    recordatorio = None
    if celebra and s.get("persona_id"):
        ctx = await suscripciones._contexto()
        pref = await suscripciones.recordatorio_de(s["persona_id"])
        wa = "".join(c for c in (s.get("whatsapp") or "") if c.isdigit())[-9:]
        recordatorio = {"dias": ctx["aviso"], "fecha": suscripciones.fecha_larga(mi_plan["vence"] - timedelta(days=ctx["aviso"])),
                        "canales": suscripciones.CANALES_RECORDATORIO, "pref": pref,
                        "whatsapp": f"{wa[:3]} {wa[3:6]} {wa[6:]}" if len(wa) == 9 else ""}
    completar = await suscripciones.completar_anual(s.get("persona_id")) if mi_plan["estado"] == "vigente" else None
    if completar:
        completar = {**completar, "monto_txt": planes_mod._num(completar["monto"]), "hasta_txt": pagos.hora_larga(completar["hasta"]),
                     "ahorras": pagos.ahorro_meses(mi_plan["precio_renovar"], completar["anual"]),
                     "url": f"/plan/{completar['plan']}?periodo=completar"}
    resp = templates.TemplateResponse(request, "club/mi_plan.html", {
        "s": s, "inicio": inicio(request), "mi_plan": mi_plan, "plan": plan, "siguiente": siguiente,
        "renovar_url": renovar_url, "pago": await _pago_en_revision(s, portal),
        "celebra": celebra, "celebra_det": tx["activado_det_manual" if manual else "activado_det"],
        "recordatorio": recordatorio, "completar": completar, "foto": FOTO_PORTAL.exists(),
        "historial": historial, "buzon": buzon, "tx": portal["textos"]}, headers={"Cache-Control": "no-store"})
    if sol is not None:                         # visto (celebrado o no): /plan/... ya no vuelve a mandar aqui
        resp.set_cookie(pagos.COOKIE_CELEBRADO, str(sol["id"]), max_age=60 * 86400, httponly=True, samesite="lax",
                        secure=request.url.scheme == "https", path="/")
    return resp


@router.post("/api/club/recordatorio")
async def api_recordatorio(payload: dict, request: Request):
    """Preferencia del recordatorio de pago (pagina de bienvenida)."""
    from . import suscripciones
    s = await socio_actual(request)
    if not s or not s.get("persona_id"):
        return JSONResponse({"ok": False, "error": "Entra a tu cuenta para guardar esto."}, status_code=401)
    ok = await suscripciones.guardar_recordatorio(s["persona_id"], bool(payload.get("whatsapp")), bool(payload.get("email")))
    return JSONResponse({"ok": ok, **({} if ok else {"error": "No pudimos guardar tu preferencia."})},
                        status_code=200 if ok else 503)


@router.get("/perfil")
async def club_perfil(request: Request):
    s = await socio_actual(request)
    if not s:
        return RedirectResponse(url_entrar("/perfil"), status_code=303)
    base = inicio(request) if s["rol"] == "contador" else "/empresario"
    return RedirectResponse(base + "#perfil", status_code=303)


@router.get("/empresario", response_class=HTMLResponse)
async def club_empresario(request: Request):
    s = await socio_actual(request)
    if not s:
        return RedirectResponse(url_entrar("/empresario", "empresario"), status_code=303)
    if s["rol"] != "empresario" and "empresario" in s.get("perfiles", ()):
        s = await socio_actual(request, "empresario")    # tiene los dos: esta pagina es del lado empresario
    return templates.TemplateResponse(request, "club/empresario.html", {
        "s": s, "inicio": inicio(request),
        "nombre": s.get("nombre_saludo") or nombre_saludo(s["ruc"] or "", s["razon_social"], s["nombre_comercial"])})


@router.get("/igv", response_class=HTMLResponse)
async def club_igv(request: Request):
    """Gratis y SIN cuenta: no pide sesion."""
    s = await socio_actual(request)
    return templates.TemplateResponse(request, "club/igv.html", {"s": s, "inicio": inicio(request)})


@router.get("/directorio", response_class=HTMLResponse)
async def club_directorio_inicio(request: Request, ubigeo: str = ""):
    s = await socio_actual(request)
    destino = "".join(c for c in ubigeo if c.isdigit()) or (s or {}).get("ubigeo")
    if destino and est.nombre_distrito(destino):
        return RedirectResponse(f"/directorio/{destino}", status_code=303)
    return templates.TemplateResponse(request, "club/directorio.html", {
        "s": s, "inicio": inicio(request), "ubigeo": None, "filas": [], "distrito": None})


@router.get("/directorio/{ubigeo}", response_class=HTMLResponse)
async def club_directorio(request: Request, ubigeo: str):
    distrito = est.nombre_distrito(ubigeo)
    if not distrito:
        return RedirectResponse("/directorio", status_code=303)
    s = await socio_actual(request)
    filas = [dict(r) for r in await _pool().fetch(
        """
        SELECT * FROM (
          SELECT id::text AS id, ruc, razon_social, nombre_comercial, especialidad1, especialidad2, distrito, slug, created_at
          FROM club_socios WHERE ubigeo = $1 AND rol = 'contador' AND directorio_optin AND baja_en IS NULL
                AND persona_id IS NULL
          UNION ALL
          SELECT a.id::text, a.ruc, a.razon_social, a.nombre_comercial, a.especialidad1, a.especialidad2, a.distrito,
                 a.slug, a.created_at
          FROM accesos a JOIN personas p ON p.id = a.persona_id
          WHERE a.ubigeo = $1 AND a.perfil = 'contador' AND a.directorio_optin AND a.revocado_en IS NULL
                AND p.estado <> 'baja'
        ) d ORDER BY created_at""", ubigeo)]
    yo = {str(s.get("id")), str(s.get("acceso_id"))} if s else set()
    for f in filas:
        f["nombre"] = titulo(f["nombre_comercial"] or f["razon_social"])
        f["yo"] = f["id"] in yo or bool(s and s.get("ruc") and s["ruc"] == f["ruc"])
    padron_n = await _pool().fetchval(
        "SELECT count(*) FROM contadores_padron WHERE ubigeo = $1 AND activo_corte_2026_09", ubigeo)
    return templates.TemplateResponse(request, "club/directorio.html", {
        "s": s, "inicio": inicio(request), "ubigeo": ubigeo, "distrito": titulo(distrito), "filas": filas,
        "padron_n": padron_n, "vacias": max(0, 8 - len(filas))})


@router.get("/c/{slug}", response_class=HTMLResponse)
async def club_mini_pagina(request: Request, slug: str):
    """Mini-pagina individual: ESQUELETO (se completa despues). Solo si dio opt-in."""
    row = await _pool().fetchrow(
        "SELECT a.razon_social, a.nombre_comercial, a.distrito, a.ubigeo, a.especialidad1, a.especialidad2 "
        "FROM accesos a JOIN personas p ON p.id = a.persona_id WHERE a.slug = $1 AND a.directorio_optin "
        "AND a.revocado_en IS NULL AND p.estado <> 'baja'", slug) or await _pool().fetchrow(
        "SELECT razon_social, nombre_comercial, distrito, ubigeo, especialidad1, especialidad2 "
        "FROM club_socios WHERE slug = $1 AND directorio_optin AND baja_en IS NULL AND persona_id IS NULL", slug)
    if not row:
        return HTMLResponse("No encontramos esta página.", status_code=404)
    s = await socio_actual(request)
    return templates.TemplateResponse(request, "club/mini.html", {
        "s": s, "inicio": inicio(request), "c": dict(row),
        "nombre": titulo(row["nombre_comercial"] or row["razon_social"])})


@router.get("/privacidad", response_class=HTMLResponse)
async def club_privacidad(request: Request):
    """Politica de Privacidad del Club. Publica (no depende del interruptor de la
    identidad): debe estar publicada y revisada ANTES de abrir el registro."""
    foto = FOTO_GARANTE if os.path.exists(os.path.join(BASE_DIR, FOTO_GARANTE.lstrip("/"))) else None
    return templates.TemplateResponse(request, "club/privacidad.html", {
        "s": await socio_actual(request), "inicio": inicio(request), "anpd_url": ANPD_REGISTRO_URL,
        "foto_garante": foto})


@router.get("/salir")
async def club_salir(request: Request):
    from . import identidad
    await identidad.cerrar_sesion_persona(request)
    resp = RedirectResponse(inicio(request), status_code=303)
    identidad._sin_sesion(resp, request)
    resp.delete_cookie(COOKIE)                       # cookie antigua (solo este host)
    if _dominio_cookie(request):
        resp.delete_cookie(COOKIE, domain=_dominio_cookie(request))
    return resp
