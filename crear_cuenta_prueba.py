#!/usr/bin/env python3
"""
crear_cuenta_prueba.py — Cuenta de PRUEBA del Club para el ensayo general de cobro.

Crea (idempotente) una persona CONTADOR DE PRUEBA con DNI 99999999, su acceso de contador al plan
Gratis con el distrito Punchana (160108) y su enlace de Nuevos Negocios. NO crea suscripcion ni
ningun plan de pago: quien no tiene suscripcion vigente esta en el plan Gratis.

Marcas para reconocerla, excluirla de metricas y borrarla:
  personas.consentimiento_ver = 'CUENTA_PRUEBA'   (y correo @ejemplo.test)
  accesos.origen              = 'cuenta_prueba'
  suscriptores.origen         = 'cuenta_prueba'

Ingreso: /ingresar con el DNI 99999999 y la clave (Argon2). No hay codigo por WhatsApp/SMS ni enlace.
La clave la escribes TU al aplicar (entrada oculta, con confirmacion, minimo 8 caracteres). No se acepta
por linea de comandos, no se imprime y no se guarda: solo queda su hash.

Uso:
  python crear_cuenta_prueba.py --dry-run                  # solo lectura: dice que haria
  python crear_cuenta_prueba.py --aplicar                  # crea; te pide la clave por teclado
  python crear_cuenta_prueba.py --aplicar --nueva-clave    # cambia la clave de la cuenta ya creada
Deshacer (tambien borra lo que el ensayo cree a su nombre): data-RUCS/deshacer_cuenta_prueba.sql
"""
from __future__ import annotations

import argparse
import asyncio
import getpass
import os
import secrets
import sys
from pathlib import Path

BASE = Path(__file__).resolve().parent
DNI = "99999999"
RUC = "10999999994"                  # 10 + DNI + digito verificador (mod 11): formato valido, sin dueno real
NOMBRE = "CONTADOR DE PRUEBA"
CORREO = "prueba-99999999@ejemplo.test"
WHATSAPP = "967317946"
UBIGEO, DISTRITO = "160108", "PUNCHANA"
MARCA = "CUENTA_PRUEBA"
ORIGEN = "cuenta_prueba"


CLAVE_MIN = 8


def pedir_clave() -> str:
    """Pide la clave con entrada oculta, la confirma y exige el minimo. Hasta 3 intentos."""
    if not sys.stdin.isatty():
        sys.exit("La clave se escribe por teclado: ejecuta el script en una consola, no con la entrada redirigida.")
    for _ in range(3):
        c1 = getpass.getpass(f"Clave para la cuenta de prueba (minimo {CLAVE_MIN} caracteres): ")
        if len(c1) < CLAVE_MIN:
            print(f"  Muy corta: minimo {CLAVE_MIN} caracteres.")
            continue
        if getpass.getpass("Repite la clave: ") != c1:
            print("  No coinciden.")
            continue
        return c1
    sys.exit("Tres intentos sin una clave valida: no se creo nada.")


def dv_ruc(base10: str) -> str:
    pesos = (5, 4, 3, 2, 7, 6, 5, 4, 3, 2)
    r = 11 - sum(int(d) * p for d, p in zip(base10, pesos)) % 11
    return str({10: 0, 11: 1}.get(r, r))


assert RUC == "10" + DNI + dv_ruc("10" + DNI), "el RUC de prueba no cuadra con su digito verificador"


async def ejecutar(aplicar: bool, nueva_clave: bool):
    import asyncpg
    from argon2 import PasswordHasher
    for linea in (BASE / ".env").read_text(encoding="utf-8").splitlines():
        if linea.startswith("DATABASE_URL="):
            os.environ.setdefault("DATABASE_URL", linea.split("=", 1)[1].strip().strip('"').strip("'"))
    conn = await asyncpg.connect(os.environ["DATABASE_URL"])
    try:
        p = await conn.fetchrow("SELECT id, consentimiento_ver, estado FROM personas WHERE dni = $1", DNI)
        if p and p["consentimiento_ver"] != MARCA:
            sys.exit(f"El DNI {DNI} ya existe y NO es una cuenta de prueba: no toco nada.")
        a = await conn.fetchval("SELECT id FROM accesos WHERE ruc = $1 AND perfil = 'contador'", RUC)
        s = await conn.fetchrow("SELECT id, ubigeo FROM suscriptores WHERE ruc = $1", RUC)
        correo_ajeno = await conn.fetchval(
            "SELECT 1 FROM suscriptores WHERE lower(correo) = $1 AND ruc <> $2", CORREO, RUC)
        suscr = await conn.fetchval("SELECT count(*) FROM club_suscripcion WHERE persona_id = $1", p["id"]) if p else 0
        print("Cuenta de prueba del Club")
        print(f"  persona  DNI {DNI} «{NOMBRE}»: {'YA EXISTE' if p else 'se creara'} (activa, correo ficticio, celular {WHATSAPP})")
        print(f"  acceso   contador · RUC {RUC} · {DISTRITO} ({UBIGEO}) · titular · sin directorio: {'YA EXISTE' if a else 'se creara'}")
        print(f"  enlace   Nuevos Negocios de {DISTRITO}: {'YA EXISTE' if s else 'se creara'}")
        print(f"  plan     Gratis (suscripciones vigentes o historicas: {suscr}); no se crea ninguna")
        if correo_ajeno:
            sys.exit("El correo ficticio ya lo usa otro suscriptor: no se puede crear.")
        if not aplicar:
            print("\nDRY-RUN: no se escribio nada.")
            return
        hash_ = None
        if not p or nueva_clave:                       # se pide ANTES de escribir; en memoria solo el hash
            hash_ = PasswordHasher().hash(pedir_clave())
        async with conn.transaction():
            if not p:
                pid = await conn.fetchval(
                    """INSERT INTO personas (dni, nombre_completo, nombres, apellido_paterno, apellido_materno, nombre_verificado,
                           correo, whatsapp, clave_hash, debe_cambiar_clave, estado, consentimiento_en, consentimiento_ver, activada_en)
                       VALUES ($1, $2, 'Contador de', 'Prueba', '', false, $3, $4, $5, false, 'activa', now(), $6, now())
                       RETURNING id""", DNI, NOMBRE, CORREO, WHATSAPP, hash_, MARCA)
            else:
                pid = p["id"]
                if nueva_clave:
                    await conn.execute("UPDATE personas SET clave_hash = $2, sesion_version = sesion_version + 1, updated_at = now() "
                                       "WHERE id = $1", pid, hash_)
            if not s:
                sid = await conn.fetchval(
                    """INSERT INTO suscriptores (ruc, razon_social, es_contador, distrito, ubigeo, correo, whatsapp, origen,
                           consentimiento, consentimiento_en, token_baja)
                       VALUES ($1, $2, true, $3, $4, $5, $6, $7, true, now(), $8) RETURNING id""",
                    RUC, NOMBRE, DISTRITO, UBIGEO, CORREO, WHATSAPP, ORIGEN, secrets.token_urlsafe(24))
            else:
                sid = s["id"]
            if not a:
                await conn.execute(
                    """INSERT INTO accesos (persona_id, ruc, perfil, relacion, verificacion, actividad, revisar, es_principal,
                           razon_social, ubigeo, distrito, directorio_optin, suscriptor_id, origen)
                       VALUES ($1, $2, 'contador', 'titular', 'dni_en_ruc', 'padron', false, true, $3, $4, $5, false, $6, $7)""",
                    pid, RUC, NOMBRE, UBIGEO, DISTRITO, sid, ORIGEN)
        print("\nHecho (COMMIT).")
        if hash_:
            print(f"  Ingreso: /ingresar con el DNI {DNI} y la clave que acabas de escribir.")
        else:
            print("  La cuenta ya existia: su clave no cambia (usa --nueva-clave para cambiarla).")
    finally:
        await conn.close()


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser()
    g = ap.add_mutually_exclusive_group(required=True)
    g.add_argument("--dry-run", action="store_true")
    g.add_argument("--aplicar", action="store_true")
    ap.add_argument("--nueva-clave", action="store_true")
    a = ap.parse_args()
    asyncio.run(ejecutar(a.aplicar, a.nueva_clave))


if __name__ == "__main__":
    main()
