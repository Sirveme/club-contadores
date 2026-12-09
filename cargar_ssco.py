"""Carga del padron SSCO (Sujetos Sin Capacidad Operativa) como marca 'ssco'.

Uso (cada mes, con el Excel nuevo de SUNAT y su fecha "informacion actualizada al"):
  python cargar_ssco.py RUTA.xlsx --corte 2026-11-30 --dry-run   # compara con lo cargado; no escribe
  python cargar_ssco.py RUTA.xlsx --corte 2026-11-30 --aplicar   # exige ese dry-run (misma huella del archivo)
Cada carga REEMPLAZA las marcas vigentes y AGREGA al historial (ruc_marcas_hist) quien entra, sale o
cambia: lo anterior nunca se borra. El dry-run deja data-RUCS/deshacer_ssco_<corte>.sql, que repone el
estado previo desde ese historial.

Formato real (corte 30-09-2026, 766 filas):
- El RUC viene como NUMERO decimal de Excel (10002179496.0): se pasa a texto de 11 digitos.
- Documento del representante: numero de 11 digitos (RUC), o texto con prefijo en varias
  grafias ("DNI: 8d", "DNI:8d", "DNI N.º 8d", "CE: 9d", "CE N.º 9d", "CE N° 9d"; tambien
  PAS / CED). Un DNI puede venir sin su cero inicial (1538115 -> 01538115).
- Varios representantes: documentos y nombres separados por comas, emparejados por posicion.
- El documento se guarda y se muestra TAL CUAL lo publica SUNAT (decision de Duilio).

--dry-run no escribe nada: reporta y guarda cargas-padron/dryrun_ssco_<corte>.json.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import sys
import time
from collections import Counter
from datetime import date, datetime

from app import padron as P

sys.stdout.reconfigure(encoding="utf-8")
CARPETA = os.path.join(os.path.dirname(os.path.abspath(__file__)), "cargas-padron")
_PREFIJO = re.compile(r"^(DNI|CE|PAS|CED|RUC)\s*(?:N\s*[.°º]*\s*[°º]?\.?)?\s*:?\s*([A-Z0-9-]+)$", re.I)


def texto_numero(v) -> str:
    if isinstance(v, float) and v.is_integer():
        return str(int(v))
    if isinstance(v, int):
        return str(v)
    return str(v or "").strip()


def parsear_documento(parte: str) -> dict:
    """'DNI N.º 76969380' -> {tipo:'DNI', doc:'76969380', publicado:'DNI N.º 76969380'}."""
    publicado = parte.strip()
    m = _PREFIJO.match(publicado)
    if m:
        tipo, doc = m.group(1).upper(), m.group(2)
    elif publicado.isdigit():
        tipo, doc = ("RUC", publicado) if len(publicado) == 11 else ("DNI", publicado) if len(publicado) <= 8 else ("?", publicado)
    else:
        tipo, doc = "?", publicado
    if tipo == "DNI" and doc.isdigit() and len(doc) < 8:
        doc = doc.zfill(8)                     # Excel le comio el cero inicial
    return {"tipo": tipo, "doc": doc, "publicado": publicado}


def representantes(doc_celda, nombres_celda) -> tuple[list[dict], bool]:
    """Empareja documentos y nombres por posicion. -> (lista, cuadra)"""
    docs = [x for x in (texto_numero(doc_celda) if not isinstance(doc_celda, str) else doc_celda).split(",") if x.strip()]
    noms = [x.strip() for x in str(nombres_celda or "").split(",") if x.strip()]
    cuadra = len(docs) == len(noms)
    out = []
    for i, d in enumerate(docs):
        r = parsear_documento(d)
        r["nombre"] = noms[i] if cuadra else (str(nombres_celda or "").strip() if i == 0 else "")
        out.append(r)
    return out, cuadra


def limpiar(t) -> str:
    """Texto como se muestra: solo colapsa espacios multiples y recorta bordes (nada mas)."""
    return re.sub(r"\s+", " ", str(t or "")).strip()


_XHEX = re.compile(r"_x([0-9A-Fa-f]{4})_")
_APOS = {chr(0x92): chr(0x2019), chr(0x2019): chr(0x2019)}   #  (Windows-1252 mal leido) y la comilla ’ son la misma


def clave_texto(t) -> str:
    """SOLO para comparar: el caracter que Excel dano ('_x0092_') equivale al real ('' o la comilla ’)."""
    t = _XHEX.sub(lambda m: chr(int(m.group(1), 16)), limpiar(t))
    return "".join(_APOS.get(c, c) for c in t)


def canonico(d: dict) -> dict:
    """Detalle comparable: domicilio y razon social por su clave; lo demas tal cual."""
    return {**{k: v for k, v in d.items() if not k.startswith("_")},
            "razon_social": clave_texto(d.get("razon_social")), "domicilio": clave_texto(d.get("domicilio"))}


def es_correccion_resolucion(antes: dict, ahora: dict) -> bool:
    """Cambia SOLO el numero de resolucion y las fechas (emision, firmeza, publicacion) son las mismas."""
    return (antes.get("resolucion") != ahora.get("resolucion")
            and all(antes.get(k) == ahora.get(k) for k in ("emision", "firme", "publicacion")))


def diferencias(previas: dict, nuevas_detalle: dict) -> dict:
    """Entran / salen / siguen / cambian (cambio REAL, ignorando espacios y el caracter dañado de Excel)
    y, dentro de los que cambian, las correcciones de resolucion."""
    entra = sorted(r for r in nuevas_detalle if r not in previas)
    sale = sorted(r for r in previas if r not in nuevas_detalle)
    siguen = sorted(r for r in nuevas_detalle if r in previas)
    cambia = [r for r in siguen if canonico(previas[r]) != canonico(nuevas_detalle[r])]
    correcciones = [r for r in cambia if es_correccion_resolucion(previas[r], nuevas_detalle[r])]
    return {"entra": entra, "sale": sale, "siguen": siguen, "cambia": cambia, "correcciones": correcciones}


def fecha(v):
    return v.date().isoformat() if isinstance(v, datetime) else (v.isoformat() if isinstance(v, date) else None)


def leer(ruta):
    from openpyxl import load_workbook
    ws = load_workbook(ruta, read_only=True, data_only=True).worksheets[0]
    filas = [f for f in ws.iter_rows(values_only=True) if any(v is not None for v in f)]
    cab = [str(v or "").strip() for v in filas[0]]
    if not cab[0].upper().startswith("RUC") or len(cab) < 9:
        raise SystemExit(f"Cabecera inesperada: {cab}")
    return cab, filas[1:]


def huella(ruta: str) -> str:
    h = hashlib.sha256()
    with open(ruta, "rb") as f:
        for bloque in iter(lambda: f.read(1 << 20), b""):
            h.update(bloque)
    return h.hexdigest()


async def comparar(marcas: list[dict]) -> dict | None:
    """Compara el archivo con lo vigente en la base (SOLO LECTURA). None si no hay base."""
    import asyncpg
    try:
        conn = await asyncpg.connect(url_bd(), server_settings={"default_transaction_read_only": "on"})
    except Exception as e:                                    # sin base: el dry-run sigue siendo valido
        print(f"  (sin comparar: no pude leer la base: {type(e).__name__})")
        return None
    try:
        try:
            previas = {r["ruc"]: json.loads(r["detalle"]) for r in
                       await conn.fetch("SELECT ruc, detalle FROM ruc_marcas WHERE padron = 'ssco'")}
            corte_prev = await conn.fetchval("SELECT corte FROM padrones WHERE codigo = 'ssco'")
        except asyncpg.UndefinedTableError:                # primera carga: aun no existen las tablas
            previas, corte_prev = {}, None
    finally:
        await conn.close()
    nuevas = {m["ruc"]: m for m in marcas}
    dif = diferencias(previas, {r: m["detalle"] for r, m in nuevas.items()})
    entra, sale, siguen, cambia = dif["entra"], dif["sale"], dif["siguen"], dif["cambia"]
    return {"corte_previo": corte_prev.isoformat() if corte_prev else None, "vigentes_antes": len(previas),
            "entran": entra, "salen": sale, "siguen": siguen, "cambian": cambia,
            "correcciones_resolucion": dif["correcciones"],
            "solo_formato": [r for r in siguen if r not in set(cambia) and previas[r] != nuevas[r]["detalle"]],
            "razon": {**{r: nuevas[r]["detalle"]["razon_social"] for r in entra},
                      **{r: previas[r].get("razon_social", "") for r in sale},
                      **{r: nuevas[r]["detalle"]["razon_social"] for r in siguen}},
            "motivo_cambio": {r: sorted(k for k in nuevas[r]["detalle"] if canonico(nuevas[r]["detalle"])[k] != canonico(previas[r]).get(k))
                              for r in cambia},
            "detalle_correcciones": {r: {"antes": previas[r].get("resolucion"), "ahora": nuevas[r]["detalle"]["resolucion"]}
                                     for r in dif["correcciones"]}}


def sql_deshacer(corte: str, previo: str | None) -> str:
    """Repone las marcas vigentes al estado ANTERIOR a este corte a partir del historial (que se conserva
    hasta aqui) y quita del historial lo que esta carga agrego. Exacto mientras no haya cargas posteriores."""
    return f"""-- Deshace la carga SSCO del corte {corte} (cargar_ssco.py). Ejecutar en PGAdmin. Solo vale si es la ULTIMA carga.
BEGIN;
DELETE FROM ruc_marcas WHERE padron = 'ssco';
INSERT INTO ruc_marcas (ruc, padron, desde, corte, detalle)
SELECT ruc, 'ssco', NULLIF(detalle->>'firme', '')::date, DATE '{previo}', detalle - '_motivo' - '_resolucion_anterior'
FROM (SELECT DISTINCT ON (ruc) ruc, evento, detalle FROM ruc_marcas_hist
      WHERE padron = 'ssco' AND corte < DATE '{corte}' ORDER BY ruc, corte DESC, id DESC) h
WHERE evento <> 'sale';
DELETE FROM ruc_marcas_hist WHERE padron = 'ssco' AND corte = DATE '{corte}';
UPDATE padrones SET corte = DATE '{previo}' WHERE codigo = 'ssco';
-- Debe coincidir con las marcas vigentes de antes de la carga:
SELECT count(*) AS vigentes, max(corte) AS corte FROM ruc_marcas WHERE padron = 'ssco';
COMMIT;
""" if previo else "-- No habia una carga anterior: no hay estado al que volver.\n"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("xlsx"); ap.add_argument("--corte", required=True, type=date.fromisoformat)
    g = ap.add_mutually_exclusive_group(required=True)
    g.add_argument("--dry-run", action="store_true"); g.add_argument("--prueba", action="store_true")
    g.add_argument("--aplicar", action="store_true")
    a = ap.parse_args()
    cab, filas = leer(a.xlsx)
    marcas, problemas, tipos, n_multi = [], [], Counter(), 0
    vistos = set()
    for i, f in enumerate(filas, 2):
        ruc = texto_numero(f[0])
        if not P.RUC_RE.match(ruc):
            problemas.append({"fila": i, "problema": "ruc_invalido", "valor": ruc}); continue
        if ruc in vistos:
            problemas.append({"fila": i, "problema": "duplicado", "valor": ruc}); continue
        vistos.add(ruc)
        reps, cuadra = representantes(f[6], f[7])
        if not cuadra:
            problemas.append({"fila": i, "problema": "docs_y_nombres_no_cuadran", "valor": f"{f[6]} / {f[7]}"})
        if len(reps) > 1:
            n_multi += 1
        for r in reps:
            tipos[r["tipo"]] += 1
            if r["tipo"] == "?":
                problemas.append({"fila": i, "problema": "documento_sin_tipo", "valor": r["publicado"]})
        if not P.ruc_dv_ok(ruc):
            problemas.append({"fila": i, "problema": "dv_no_cuadra(se_carga)", "valor": ruc})
        marcas.append({"ruc": ruc, "padron": "ssco", "desde": fecha(f[5]), "corte": a.corte.isoformat(),
                       "detalle": {"razon_social": limpiar(f[1]), "domicilio": limpiar(f[2]),
                                   "resolucion": str(f[3] or "").strip(), "emision": fecha(f[4]), "firme": fecha(f[5]),
                                   "publicacion": fecha(f[8]), "representantes": reps}})
    rep = {"modo": "dry-run", "archivo": a.xlsx, "corte": a.corte.isoformat(), "generado": time.strftime("%Y-%m-%d %H:%M:%S"),
           "cabecera": cab, "filas": len(filas), "marcas": len(marcas), "con_varios_representantes": n_multi,
           "tipos_de_documento": dict(tipos.most_common()), "problemas": problemas,
           "publicacion_por_mes": dict(sorted(Counter((m["detalle"]["publicacion"] or "")[:7] for m in marcas).items())),
           "ejemplos": [m for m in marcas if len(m["detalle"]["representantes"]) > 1][:2] + marcas[:2]
                       + [m for m in marcas if any(r["publicado"] != r["doc"] for r in m["detalle"]["representantes"])][:4]}
    rep["huella"] = huella(a.xlsx)
    salida = os.path.join(CARPETA, f"dryrun_ssco_{a.corte.isoformat()}.json")
    if a.aplicar:                                   # solo con el dry-run de ESTE archivo y ESTE corte
        try:
            previo = json.load(open(salida, encoding="utf-8"))
        except OSError:
            raise SystemExit(f"Falta el dry-run de este corte. Corre primero: --corte {a.corte} --dry-run")
        if previo.get("huella") != rep["huella"] or previo.get("marcas") != len(marcas):
            raise SystemExit("El archivo cambio desde el dry-run (otra huella). Repite el --dry-run.")
    if a.prueba or a.aplicar:
        import asyncio
        asyncio.run(aplicar("prueba_padron" if a.prueba else "public", marcas, a.corte))
        return
    import asyncio
    print(f"{len(filas)} filas → {len(marcas)} marcas SSCO ({len(set(m['ruc'][:2] for m in marcas))} prefijos: "
          f"{dict(sorted(Counter(m['ruc'][:2] for m in marcas).items()))}); {n_multi} con varios representantes; "
          f"documentos {dict(tipos.most_common())}; {len(problemas)} observaciones.")
    cmp_ = asyncio.run(comparar(marcas))
    if cmp_:
        rep["comparacion"] = {k: (len(v) if isinstance(v, list) else v) for k, v in cmp_.items() if k not in ("razon", "motivo_cambio", "detalle_correcciones")}
        rep["comparacion"]["detalle_correcciones"] = cmp_["detalle_correcciones"]
        print(f"\nContra lo cargado (corte {cmp_['corte_previo']}, {cmp_['vigentes_antes']:,} vigentes):")
        print(f"  ENTRAN  {len(cmp_['entran']):,}   SALEN  {len(cmp_['salen']):,}   SIGUEN  {len(cmp_['siguen']):,} "
              f"(de ellos con cambio real: {len(cmp_['cambian']):,}; solo espacios/caracter de Excel: {len(cmp_['solo_formato']):,})")
        for r, v in cmp_["detalle_correcciones"].items():
            print(f"  CORRECCION DE RESOLUCION {r}: {v['antes']}  ->  {v['ahora']}")
        for t, grupo in (("entran", cmp_["entran"]), ("salen", cmp_["salen"]), ("siguen", cmp_["siguen"])):
            pref = Counter(r[:2] for r in grupo)
            print(f"  {t}: por prefijo {dict(sorted(pref.items()))}")
        for t, grupo in (("ENTRAN", cmp_["entran"]), ("SALEN", cmp_["salen"]), ("SIGUEN", cmp_["siguen"])):
            for r in [x for x in grupo if x.startswith("20")][:3]:
                print(f"    {t}: {r} | {cmp_['razon'].get(r, '')}")
        if cmp_["cambian"]:
            print(f"  campos que cambian en los que siguen: {dict(Counter(c for v in cmp_['motivo_cambio'].values() for c in v).most_common())}")
        undo = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data-RUCS", f"deshacer_ssco_{a.corte.isoformat()}.sql")
        open(undo, "w", encoding="utf-8").write(sql_deshacer(a.corte.isoformat(), cmp_["corte_previo"]))
        print(f"  deshacer: {undo}")
    os.makedirs(CARPETA, exist_ok=True)
    json.dump(rep, open(salida, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    print(f"\nReporte: {salida}\nDRY-RUN: no se escribio nada.")


def url_bd() -> str:
    if os.environ.get("DATABASE_URL"):                  # como los demas cargadores: la variable manda sobre .env
        return os.environ["DATABASE_URL"]
    for l in open(os.path.join(os.path.dirname(os.path.abspath(__file__)), ".env"), encoding="utf-8"):
        m = re.match(r"^DATABASE_URL=(.+)", l.strip())
        if m:
            return m[1].strip().strip('"')
    raise SystemExit("Falta DATABASE_URL en .env")


async def aplicar(esquema: str, marcas: list[dict], corte: date):
    """Reemplaza las marcas 'ssco' por las del corte y deja en el historial quien entra,
    sale o cambia. Todo en una transaccion."""
    import asyncpg
    sql = open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "sql", "alter_v12_verificador.sql"),
               encoding="utf-8").read()
    conn = await asyncpg.connect(url_bd())
    try:
        if esquema != "public":
            await conn.execute(f"CREATE SCHEMA IF NOT EXISTS {esquema}")
        await conn.execute(f"SET search_path TO {esquema}, public")
        await conn.execute(sql)
        previas = {r["ruc"]: json.loads(r["detalle"]) for r in
                   await conn.fetch("SELECT ruc, detalle FROM ruc_marcas WHERE padron = 'ssco'")}
        corte_actual = await conn.fetchval("SELECT corte FROM padrones WHERE codigo = 'ssco'")
        if esquema == "public" and corte_actual and corte < corte_actual:
            raise SystemExit(f"El corte {corte} es anterior al ya cargado ({corte_actual}): no se aplica.")
        nuevas = {m["ruc"]: m for m in marcas}
        dif = diferencias(previas, {r: m["detalle"] for r, m in nuevas.items()})
        entra, sale, cambia, correcciones = dif["entra"], dif["sale"], dif["cambia"], set(dif["correcciones"])
        async with conn.transaction():
            hist = ([(r, "entra", nuevas[r]["detalle"]) for r in entra] + [(r, "sale", previas[r]) for r in sale]
                    + [(r, "cambia", {**nuevas[r]["detalle"], "_motivo": "correccion_de_resolucion",
                                      "_resolucion_anterior": previas[r].get("resolucion")}
                        if r in correcciones else nuevas[r]["detalle"]) for r in cambia])
            await conn.executemany(
                "INSERT INTO ruc_marcas_hist (ruc, padron, evento, corte, detalle) VALUES ($1, 'ssco', $2, $3, $4::jsonb)",
                [(r, ev, corte, json.dumps(d, ensure_ascii=False)) for r, ev, d in hist])
            await conn.execute("DELETE FROM ruc_marcas WHERE padron = 'ssco'")
            await conn.executemany(
                "INSERT INTO ruc_marcas (ruc, padron, desde, corte, detalle) VALUES ($1, 'ssco', $2, $3, $4::jsonb)",
                [(m["ruc"], date.fromisoformat(m["desde"]) if m["desde"] else None, corte,
                  json.dumps(m["detalle"], ensure_ascii=False)) for m in marcas])
            await conn.execute("UPDATE padrones SET corte = $1 WHERE codigo = 'ssco'", corte)
        vigentes = await conn.fetchval("SELECT count(*) FROM ruc_marcas WHERE padron = 'ssco'")
        en_hist = await conn.fetchval("SELECT count(*) FROM ruc_marcas_hist WHERE padron = 'ssco' AND corte = $1", corte)
        print(f"[{esquema}] SSCO al {corte}: {len(marcas)} marcas vigentes ({vigentes} en la base) · historial: "
              f"{len(entra)} entran, {len(sale)} salen, {len(cambia)} cambian (de ellos {len(correcciones)} correccion de resolucion) ({en_hist} filas guardadas; lo anterior se conserva).")
    finally:
        await conn.close()


if __name__ == "__main__":
    main()
