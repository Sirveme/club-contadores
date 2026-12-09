#!/usr/bin/env python3
"""
recuperar_direcciones.py — Completa la direccion y el distrito que faltan en las EMPRESAS (RUC 20)
de Nuevos Negocios, desde el padron reducido de SUNAT.

- Solo empresas de los meses indicados (por defecto julio y agosto 2026).
- Solo RELLENA vacios: no cambia ninguna direccion ni distrito ya guardados.
- Del padron se lee en streaming y solo para esos RUC: ubigeo y partes de la direccion. Nada mas.
- La direccion es la VIGENTE en la fecha del padron, no necesariamente la del dia de inscripcion.
- SUNAT corta el nombre de via: los que llegan al largo maximo se cuentan como truncados.

Uso (primero --dry-run, que no escribe; --aplicar va en UNA transaccion y deja un .sql para deshacer):
  python recuperar_direcciones.py --padron "data-RUCS/padron_reducido_ruc_08-Dic-2026.txt" --dry-run
  (opcional) --sin-truncadas : no guarda las direcciones con el nombre de via cortado
"""
from __future__ import annotations

import argparse
import asyncio
import datetime as dt
import os
import re
import sys
from collections import Counter
from pathlib import Path

BASE = Path(__file__).resolve().parent
MESES = ("2026-07", "2026-08")
LARGO_VIA = 25                  # SUNAT corta NOMBRE DE VIA a este largo
# posicion de cada dato en el padron (su cabecera rotula mal las dos columnas de zona)
COL = {"ubigeo": 4, "tipo_via": 5, "nombre_via": 6, "tipo_zona": 7, "nombre_zona": 8, "numero": 9,
       "interior": 10, "lote": 11, "departamento": 12, "manzana": 13, "kilometro": 14}


def dato(v: str) -> str:
    v = re.sub(r"\s+", " ", v or "").strip()
    return "" if not v.strip("-. ") else v


def componer(p: dict) -> str | None:
    """Partes del padron -> 'av. ejemplo nro. 100 int. 2 urb. demo' (en minusculas, como julio)."""
    via = " ".join(x for x in (p["tipo_via"], p["nombre_via"]) if x) if p["nombre_via"] else ""
    partes = [via]
    for rotulo, k in (("nro.", "numero"), ("int.", "interior"), ("dpto.", "departamento"), ("mz.", "manzana"),
                      ("lt.", "lote"), ("km.", "kilometro")):
        if p[k]:
            partes.append(f"{rotulo} {p[k]}")
    if p["nombre_zona"]:
        partes.append(" ".join(x for x in (p["tipo_zona"], p["nombre_zona"]) if x))
    texto = " ".join(x for x in partes if x).lower()
    return texto or None


def via_truncada(p: dict) -> bool:
    return len(p["nombre_via"]) >= LARGO_VIA


def leer_padron(ruta: Path, rucs: set[str]) -> dict[str, dict]:
    quiero, out = {r.encode() for r in rucs}, {}
    with open(ruta, "rb") as f:
        cab = f.readline().split(b"|")
        if len(cab) < 15 or b"UBIGEO" not in cab[COL["ubigeo"]]:
            sys.exit("El padron cambio de formato: no reconozco sus columnas.")
        for linea in f:
            if linea[:11] in quiero:
                c = linea.decode("latin-1").rstrip("\r\n").split("|")
                if len(c) >= 15:
                    out[c[0]] = {k: dato(c[i]) for k, i in COL.items()}
    return out


VACIA = ("coalesce(direccion_texto,'') = '' AND coalesce(nombre_via,'') IN ('','-') "
         "AND coalesce(nombre_zona,'') IN ('','-')")
# todo lo que NO se va a tocar tiene que quedar igual
HUELLA = ("SELECT md5(string_agg(md5(row(id, ubigeo, distrito, provincia, departamento, direccion_texto, nombre_via, "
          "nombre_zona)::text), '' ORDER BY id)) FROM nuevos_negocios WHERE NOT (id = ANY($1::bigint[]))")
CON_DATO = ("SELECT md5(string_agg(md5(row(id, direccion_texto, nombre_via, nombre_zona)::text), '' ORDER BY id)) "
            f"FROM nuevos_negocios WHERE NOT ({VACIA}) AND NOT (id = ANY($1::bigint[]))")


async def ejecutar(padron_ruta: Path, meses: list[str], aplicar: bool, sin_truncadas: bool):
    import asyncpg
    for linea in (BASE / ".env").read_text(encoding="utf-8").splitlines():
        if linea.startswith("DATABASE_URL="):
            os.environ.setdefault("DATABASE_URL", linea.split("=", 1)[1].strip().strip('"'))
    conn = await asyncpg.connect(os.environ["DATABASE_URL"])
    try:
        cat = {r["ubigeo"]: r for r in await conn.fetch("SELECT * FROM cat_ubigeo")}
        filas = await conn.fetch(
            f"SELECT id, ruc, mes_inscripcion mes, distrito, coalesce(ubigeo,'') = '' sin_ubigeo, ({VACIA}) sin_dir "
            f"FROM nuevos_negocios WHERE mes_inscripcion = ANY($1::text[]) AND tipo = 'juridica' AND ruc LIKE '20%' "
            f"AND (coalesce(ubigeo,'') = '' OR ({VACIA})) ORDER BY id", meses)
        print(f"Empresas de {', '.join(meses)} a las que les falta direccion o distrito: {len(filas):,}")
        print("Leyendo el padron reducido...", flush=True)
        padron = leer_padron(padron_ruta, {r["ruc"] for r in filas})

        dirs, ubis, n = [], [], {m: Counter() for m in meses}
        ejemplos = {"completa": [], "truncada": []}
        for r in filas:
            p, c = padron.get(r["ruc"]), n[r["mes"]]
            if r["sin_dir"]:
                c["falta direccion"] += 1
                texto = componer(p) if p else None
                if not texto:
                    c["dir: sin dato (no esta en el padron)" if not p else "dir: sin dato (campos vacios)"] += 1
                else:
                    clase = "truncada" if via_truncada(p) else "completa"
                    c[f"dir: {clase}"] += 1
                    if len(ejemplos[clase]) < 3:
                        ejemplos[clase].append((r["ruc"], texto))
                    if not (sin_truncadas and clase == "truncada"):
                        dirs.append((r["id"], texto))
            if r["sin_ubigeo"]:
                c["falta distrito"] += 1
                u = cat.get(p["ubigeo"]) if p else None
                if not u:
                    c["dist: sin dato"] += 1
                else:
                    c["dist: recuperado"] += 1
                    ubis.append((r["id"], u["ubigeo"], u["distrito"], u["provincia"], u["departamento"]))

        for m in meses:
            c = n[m]
            print(f"\n== {m} ==")
            print(f"  sin direccion: {c['falta direccion']:,}  ->  completas {c['dir: completa']:,} | "
                  f"truncadas {c['dir: truncada']:,} | sin dato {c['dir: sin dato (no esta en el padron)'] + c['dir: sin dato (campos vacios)']:,} "
                  f"(no estan en el padron {c['dir: sin dato (no esta en el padron)']:,}, campos vacios {c['dir: sin dato (campos vacios)']:,})")
            print(f"  sin distrito:  {c['falta distrito']:,}  ->  recuperados {c['dist: recuperado']:,} | sin dato {c['dist: sin dato']:,}")
        largos = Counter(len(p["nombre_via"]) for p in padron.values() if p["nombre_via"])
        print(f"\nLargo maximo de NOMBRE DE VIA en estos RUC: {max(largos, default=0)} (se marca truncado desde {LARGO_VIA})")
        for clase, lst in ejemplos.items():
            for ruc, texto in lst:
                print(f"  ejemplo {clase}: {ruc} | {texto}")
        print(f"\nSe escribiria: {len(dirs):,} direcciones y {len(ubis):,} distritos"
              + (" (sin las truncadas)" if sin_truncadas else " (incluidas las truncadas)"))
        if not aplicar:
            print("DRY-RUN: no se escribio nada.")
            return

        tocadas = sorted({i for i, _ in dirs} | {u[0] for u in ubis})
        previos = await conn.fetch("SELECT id, distrito, provincia, departamento FROM nuevos_negocios WHERE id = ANY($1::bigint[])",
                                   [u[0] for u in ubis])
        async with conn.transaction():
            antes = (await conn.fetchval(HUELLA, tocadas), await conn.fetchval(CON_DATO, [i for i, _ in dirs]))
            await conn.executemany(f"UPDATE nuevos_negocios SET direccion_texto = $2 WHERE id = $1 AND {VACIA}", dirs)
            await conn.executemany(
                "UPDATE nuevos_negocios SET ubigeo = $2, distrito = coalesce(nullif(distrito,''), $3), "
                "provincia = coalesce(nullif(provincia,''), $4), departamento = coalesce(nullif(departamento,''), $5) "
                "WHERE id = $1 AND coalesce(ubigeo,'') = ''", ubis)
            despues = (await conn.fetchval(HUELLA, tocadas), await conn.fetchval(CON_DATO, [i for i, _ in dirs]))
            if antes != despues:
                raise SystemExit("Verificacion fallida (cambio algo que no debia): ROLLBACK")
            deshacer = BASE / "data-RUCS" / f"deshacer_recuperacion_{dt.datetime.now():%Y%m%d_%H%M}.sql"
            sql = []
            if dirs:
                sql.append(f"UPDATE nuevos_negocios SET direccion_texto = NULL WHERE id IN ({','.join(str(i) for i, _ in dirs)});")
            lit = lambda v: "NULL" if v is None else "'" + v.replace("'", "''") + "'"
            sql += [f"UPDATE nuevos_negocios SET ubigeo = NULL, distrito = {lit(r['distrito'])}, provincia = {lit(r['provincia'])}, "
                    f"departamento = {lit(r['departamento'])} WHERE id = {r['id']};" for r in previos]
            deshacer.write_text("\n".join(sql) + "\n", encoding="utf-8")
        print(f"Escrito (COMMIT). Para deshacer: {deshacer}")
    finally:
        await conn.close()


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser()
    ap.add_argument("--padron", required=True, type=Path)
    ap.add_argument("--meses", default=",".join(MESES), help="AAAA-MM separados por coma")
    ap.add_argument("--sin-truncadas", action="store_true")
    g = ap.add_mutually_exclusive_group(required=True)
    g.add_argument("--dry-run", action="store_true")
    g.add_argument("--aplicar", action="store_true")
    a = ap.parse_args()
    meses = [m.strip() for m in a.meses.split(",") if m.strip()]
    if not meses or not all(re.fullmatch(r"20\d\d-(0[1-9]|1[0-2])", m) for m in meses):
        sys.exit("--meses debe ser AAAA-MM separados por coma.")
    if not a.padron.exists():
        sys.exit(f"No existe el archivo: {a.padron}")
    asyncio.run(ejecutar(a.padron, meses, a.aplicar, a.sin_truncadas))


if __name__ == "__main__":
    main()
