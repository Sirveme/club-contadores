"""
Texto de actividad (CIIU) y razon social de Nuevos Negocios, listo para mostrar.

Los archivos de SUNAT de mayo, junio y agosto 2026 traen la descripcion de la actividad cortada a
40 caracteres, y algunos de mayo y junio con las tildes danadas ("Ã" + otro caracter). Julio la
trae completa, con el mismo codigo CIIU. Aqui se completa AL MOSTRAR (pagina y Excel): la base no
se toca. Logica pura, sin base; el catalogo codigo -> texto completo lo arma db._nn_catalogo_ciiu.
"""
from __future__ import annotations

import re
import unicodedata

# Codigo CIIU -> descripcion completa, tomada de las filas que SI la traen entera.
SQL_CATALOGO = """
    SELECT DISTINCT ON (k) k, d FROM (
      SELECT lpad(ciiu, 4, '0') k, descripcion d, count(*) n FROM nuevos_negocios
      WHERE ciiu ~ '^[0-9]{3,4}$' AND length(descripcion) > 40 AND descripcion !~ '_x00|Ã'
      GROUP BY 1, 2) x
    ORDER BY k, n DESC, length(d) DESC
"""
CORTE = 39          # SUNAT corta a 40 BYTES: desde este peso en UTF-8, la descripcion puede venir cortada
_ESCAPE = re.compile(r"_x00([0-9A-Fa-f]{2})_")      # como escribe Excel un caracter de control


def _byte(c: str) -> int | None:
    for codificacion in ("cp1252", "latin-1"):
        try:
            return c.encode(codificacion)[0]
        except UnicodeEncodeError:
            pass
    return None


def _par(m: re.Match) -> str:
    b = _byte(m.group(1))
    if b is None or not 0x80 <= b <= 0xBF:
        return m.group(0)                   # una "Ã" legitima seguida de otra letra
    return bytes((0xC3, b)).decode("utf-8")


def danado(s: str | None) -> bool:
    return bool(s) and ("Ã" in s or "_x00" in s)


def reparar(s: str | None) -> str | None:
    """Recompone las tildes y la Ñ de un texto UTF-8 leido como si fuera de Windows."""
    if not danado(s):
        return s
    t = _ESCAPE.sub(lambda m: chr(int(m.group(1), 16)), s)
    t = re.sub(r"Ã(.)", _par, t, flags=re.S)
    if len(s) >= 30 and t.endswith("Ã"):           # el corte partio la letra en dos
        t = t[:-1]
    return "".join(c for c in t if unicodedata.category(c) != "Cc").strip()


def codigo(ciiu) -> str:
    """'111' -> '0111' (CIIU Rev.4). '' si no es un codigo."""
    c = str(ciiu or "").strip()
    return c.zfill(4) if c.isdigit() and 3 <= len(c) <= 4 else ""


def _solo_letras(s: str) -> str:
    s = unicodedata.normalize("NFD", s.upper())
    return "".join(c for c in s if c.isalnum() and c.isascii())


def completar(guardada: str | None, completa: str | None) -> str | None:
    """La descripcion a mostrar: la completa del mismo codigo si la guardada vino cortada o danada
    y las dos empiezan igual; si no, la guardada (con las tildes recompuestas)."""
    limpia = reparar(guardada)
    if not guardada or not completa or not (len(guardada.encode("utf-8")) >= CORTE or danado(guardada)):
        return limpia
    inicio = _solo_letras(limpia)[:5]       # SUNAT escribe "VENTAS" en un mes y "VENTA" en otro
    return completa if inicio and _solo_letras(completa).startswith(inicio) else limpia
