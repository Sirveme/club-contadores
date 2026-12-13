"""
La IP real de quien hace el pedido. De ella dependen los topes de intentos: si se pudiera
falsear, no servirian de nada.

Railway (docs: Public Networking > Specs & Limits > Request Headers) entrega en `X-Real-IP` la IP
de quien se conecto a su borde. `X-Forwarded-For` NO esta documentado y el cliente puede mandarlo
con lo que quiera: aqui no se lee nunca.

El Club ademas pasa por Cloudflare. En ese caso quien se conecta a Railway es Cloudflare y la IP
de la persona viene en `CF-Connecting-IP`. Esa cabecera solo se cree cuando el pedido de verdad
llego desde Cloudflare (X-Real-IP dentro de sus rangos publicados): asi, quien entre directo al
dominio de Railway no puede inventarla.

Sin X-Real-IP (pruebas en esta PC) vale la IP de la conexion. Si esa conexion es de una red
interna (un proxy que no dijo de quien era el pedido) no hay IP confiable: se devuelve None y los
topes por IP no se aplican, para no bloquear a todos juntos; los topes por DNI o RUC siguen.
"""
from __future__ import annotations

import ipaddress
import logging

log = logging.getLogger("club.red")

# https://www.cloudflare.com/ips-v4 y /ips-v6 (leidos el 2026-12-13). Cambian muy rara vez; si
# Cloudflare agrega un rango y falta aqui, a esos pedidos se les cuenta la IP de Cloudflare.
CLOUDFLARE = tuple(ipaddress.ip_network(r) for r in (
    "173.245.48.0/20", "103.21.244.0/22", "103.22.200.0/22", "103.31.4.0/22", "141.101.64.0/18",
    "108.162.192.0/18", "190.93.240.0/20", "188.114.96.0/20", "197.234.240.0/22", "198.41.128.0/17",
    "162.158.0.0/15", "104.16.0.0/13", "104.24.0.0/14", "172.64.0.0/13", "131.0.72.0/22",
    "2400:cb00::/32", "2606:4700::/32", "2803:f800::/32", "2405:b500::/32", "2405:8100::/32",
    "2a06:98c0::/29", "2c0f:f248::/32"))

_avisado = False


def _ip(v):
    try:
        return ipaddress.ip_address(str(v or "").strip())
    except ValueError:
        return None


def es_cloudflare(ip) -> bool:
    return any(ip.version == r.version and ip in r for r in CLOUDFLARE)


def ip_de(real_ip, cf_ip, conexion) -> str | None:
    """(X-Real-IP, CF-Connecting-IP, IP de la conexion) -> la IP de la persona, o None si no hay
    una confiable. Logica pura: se prueba sola (tests/test_red.py)."""
    borde = _ip(real_ip)
    if borde is None:                              # sin el borde de Railway delante: pruebas locales
        borde = _ip(conexion)
        if borde is None or not (borde.is_loopback or borde.is_global):
            return None
    if es_cloudflare(borde):
        persona = _ip(cf_ip)
        if persona is not None:
            return str(persona)
    return str(borde)


def ip_cliente(request) -> str | None:
    global _avisado
    h = request.headers
    ip = ip_de(h.get("x-real-ip"), h.get("cf-connecting-ip"), request.client.host if request.client else None)
    if ip is None and not _avisado:
        _avisado = True
        log.warning("red: el pedido llego sin X-Real-IP y desde una red interna; los topes por IP no se aplican")
    return ip
