"""Pruebas de los distritos adicionales (app/distritos.py). Sin base de datos:
    venv\\Scripts\\python.exe -m unittest tests.test_distritos -v
"""
import asyncio
import io
import os
import sys
import unittest
from datetime import date, datetime, timedelta

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.pop("DATABASE_URL", None)

from app import distritos, planes  # noqa: E402

MIRAFLORES, BARRANCO, SURCO, SAN_ISIDRO, CALLAO = "150122", "150104", "150140", "150131", "070101"


def fila(ubigeo, elegido, retirado=None, id=0):
    def t(d):
        return datetime(d.year, d.month, d.day, 15, 0, tzinfo=planes.LIMA) if d else None
    return {"id": id, "ubigeo": ubigeo, "elegido_en": t(elegido), "retirado_en": t(retirado)}


class Catalogo(unittest.TestCase):
    def test_candidatos_son_de_la_misma_provincia_y_sin_el_propio(self):
        c = distritos.candidatos(MIRAFLORES)
        ub = {d["ubigeo"] for d in c}
        self.assertEqual({u[:4] for u in ub}, {"1501"})
        self.assertNotIn(MIRAFLORES, ub)
        self.assertIn(BARRANCO, ub)
        self.assertNotIn(CALLAO, ub)                      # el Callao es otra provincia
        en_lima = [u for u in distritos.est.geo()["distritos"] if u[:4] == "1501"]
        self.assertEqual(len(c), len(en_lima) - 1)        # toda la provincia menos el propio
        nombres = [d["nombre"] for d in c]
        self.assertEqual(nombres, sorted(nombres))

    def test_sin_distrito_propio_no_hay_candidatos(self):
        self.assertEqual(distritos.candidatos(""), [])
        self.assertEqual(distritos.candidatos("999999"), [])

    def test_ubigeo_valido(self):
        self.assertEqual(distritos.ubigeo_ok("150122"), "150122")
        self.assertEqual(distritos.ubigeo_ok("15-01-22"), "150122")
        self.assertEqual(distritos.ubigeo_ok("999999"), "")
        self.assertEqual(distritos.ubigeo_ok("1501"), "")
        self.assertEqual(distritos.ubigeo_ok(None), "")


class Elegir(unittest.TestCase):
    PERMITIDOS = {d["ubigeo"] for d in distritos.candidatos(MIRAFLORES)}

    def resolver(self, actuales, pedido, cupo, libre=True):
        return distritos.resolver(actuales, pedido, permitidos=self.PERMITIDOS, cupo=cupo, cambio_libre=libre)

    def test_agregar_en_cupo_libre_no_gasta_el_cambio(self):
        r = self.resolver([BARRANCO], [BARRANCO, SURCO], cupo=2, libre=False)
        self.assertEqual((r["ok"], r["agregar"], r["quitar"]), (True, [SURCO], []))

    def test_no_pasa_del_limite_del_plan(self):
        r = self.resolver([], [BARRANCO, SURCO], cupo=1)
        self.assertEqual((r["ok"], r["error"]), (False, "limite"))
        self.assertEqual(self.resolver([], [BARRANCO], cupo=0)["error"], "limite")

    def test_solo_su_provincia(self):
        self.assertEqual(self.resolver([], [CALLAO], cupo=5)["error"], "provincia")
        self.assertEqual(self.resolver([], [MIRAFLORES], cupo=5)["error"], "provincia")   # el propio no se elige

    def test_reemplazar_es_el_cambio_del_mes(self):
        r = self.resolver([BARRANCO], [SURCO], cupo=1, libre=True)
        self.assertEqual((r["ok"], r["agregar"], r["quitar"]), (True, [SURCO], [BARRANCO]))
        r = self.resolver([BARRANCO], [SURCO], cupo=1, libre=False)
        self.assertEqual((r["ok"], r["error"]), (False, "cambio"))
        self.assertEqual(self.resolver([BARRANCO], [], cupo=1, libre=False)["error"], "cambio")   # quitar tambien

    def test_sin_cambios_no_hace_nada(self):
        r = self.resolver([BARRANCO], [BARRANCO], cupo=1, libre=False)
        self.assertEqual((r["ok"], r["agregar"], r["quitar"]), (True, [], []))

    def test_repetidos_cuentan_una_vez(self):
        r = self.resolver([], [BARRANCO, BARRANCO], cupo=1)
        self.assertEqual((r["ok"], r["agregar"]), (True, [BARRANCO]))

    def test_conserva_uno_de_otra_provincia_que_ya_tenia(self):
        # Su distrito propio cambio de provincia: lo que ya tenia se puede conservar, no sumar mas de alla.
        r = self.resolver([CALLAO], [CALLAO, BARRANCO], cupo=2, libre=False)
        self.assertEqual((r["ok"], r["agregar"]), (True, [BARRANCO]))


class PlanQueBaja(unittest.TestCase):
    HOY = date(2026, 12, 8)

    def test_valen_los_mas_antiguos_que_quepan(self):
        filas = [fila(SURCO, date(2026, 11, 3), id=2), fila(BARRANCO, date(2026, 11, 1), id=1),
                 fila(SAN_ISIDRO, date(2026, 11, 5), id=3)]
        self.assertEqual(distritos.separar(filas, MIRAFLORES, 5), ([BARRANCO, SURCO, SAN_ISIDRO], []))
        self.assertEqual(distritos.separar(filas, MIRAFLORES, 1), ([BARRANCO], [SURCO, SAN_ISIDRO]))
        self.assertEqual(distritos.separar(filas, MIRAFLORES, 0), ([], [BARRANCO, SURCO, SAN_ISIDRO]))

    def test_retirados_y_el_propio_no_cuentan(self):
        filas = [fila(BARRANCO, date(2026, 10, 1), retirado=date(2026, 11, 1)), fila(MIRAFLORES, date(2026, 10, 2)),
                 fila(SURCO, date(2026, 11, 1))]
        self.assertEqual(distritos.separar(filas, MIRAFLORES, 2), ([SURCO], []))

    def test_con_el_plan_recuperado_vuelven_todos(self):
        filas = [fila(BARRANCO, date(2026, 11, 1)), fila(SURCO, date(2026, 11, 3))]
        self.assertEqual(distritos.separar(filas, MIRAFLORES, 1)[1], [SURCO])
        self.assertEqual(distritos.separar(filas, MIRAFLORES, 2), ([BARRANCO, SURCO], []))


class UnCambioAlMes(unittest.TestCase):
    def test_quien_nunca_cambio_puede_cambiar(self):
        filas = [fila(BARRANCO, date(2026, 12, 1))]
        self.assertIsNone(distritos.proximo_cambio(filas, 30))
        self.assertTrue(distritos.puede_cambiar(filas, 30, date(2026, 12, 8)))

    def test_tras_un_cambio_espera_los_dias_de_la_base(self):
        filas = [fila(BARRANCO, date(2026, 11, 1), retirado=date(2026, 12, 8)), fila(SURCO, date(2026, 12, 8))]
        self.assertEqual(distritos.proximo_cambio(filas, 30), date(2027, 1, 7))
        self.assertFalse(distritos.puede_cambiar(filas, 30, date(2026, 12, 9)))
        self.assertFalse(distritos.puede_cambiar(filas, 30, date(2027, 1, 6)))
        self.assertTrue(distritos.puede_cambiar(filas, 30, date(2027, 1, 7)))
        self.assertTrue(distritos.puede_cambiar(filas, 7, date(2026, 12, 15)))        # el plazo es de la base

    def test_cuenta_el_cambio_mas_reciente(self):
        filas = [fila(BARRANCO, date(2026, 9, 1), retirado=date(2026, 10, 1)),
                 fila(SURCO, date(2026, 10, 1), retirado=date(2026, 12, 1))]
        self.assertEqual(distritos.proximo_cambio(filas, 30), date(2026, 12, 31))

    def test_la_fecha_es_la_de_lima(self):
        # 03:00 UTC del 9 de diciembre todavia es 8 de diciembre en Lima.
        from datetime import timezone
        f = {"id": 1, "ubigeo": BARRANCO, "elegido_en": datetime(2026, 11, 1, tzinfo=timezone.utc),
             "retirado_en": datetime(2026, 12, 9, 3, 0, tzinfo=timezone.utc)}
        self.assertEqual(distritos.proximo_cambio([f], 30), date(2026, 12, 8) + timedelta(days=30))


class CupoDelPlan(unittest.TestCase):
    """acceso(): el cupo sale del limite nn_distritos del plan, y solo si el plan trae la herramienta."""

    def setUp(self):
        from tests.test_planes import datos
        self.datos = datos()
        planes.DISTRITOS_ABIERTO = True
        self._cargar, self._plan_de = planes.cargar, distritos.suscripciones.plan_de

        async def cargar():
            return self.datos
        planes.cargar = cargar

    def tearDown(self):
        planes.cargar, distritos.suscripciones.plan_de = self._cargar, self._plan_de

    def cupo(self, codigo, **socio):
        async def plan_de(_):
            return {"codigo": codigo, "nombre": codigo, "estado": "vigente"}
        distritos.suscripciones.plan_de = plan_de
        return asyncio.run(distritos.acceso({"persona_id": "x", **socio}))["cupo"]

    def test_cupo_por_plan(self):
        self.assertEqual([self.cupo(c) for c in ("gratis", "p5", "p15", "p55")], [0, 1, 2, 5])

    def test_cambiar_el_limite_en_la_base_cambia_el_cupo(self):
        self.datos["limites"]["p5"]["nn_distritos"] = 4
        self.assertEqual(self.cupo("p5"), 3)

    def test_sin_sesion_o_cerrado_no_hay_cupo(self):
        self.assertEqual(asyncio.run(distritos.acceso(None))["cupo"], 0)
        planes.DISTRITOS_ABIERTO = False
        self.assertEqual(self.cupo("p55"), 0)
        planes.DISTRITOS_ABIERTO = True
        self.datos["config"]["_distritos"] = "0"            # falta la tabla (alter_v20 sin ejecutar)
        self.assertEqual(self.cupo("p55"), 0)

    def test_plan_sin_la_herramienta_no_da_cupo(self):
        self.datos["herramientas"] = [h for h in self.datos["herramientas"] if h["herramienta"] != "nn_distritos"]
        self.assertEqual(self.cupo("p55"), 0)

    def test_quien_administra_prueba_con_el_limite_mas_alto(self):
        self.assertEqual(self.cupo("gratis", admin=True), 5)

    def test_dias_entre_cambios_salen_de_la_base(self):
        self.assertEqual(asyncio.run(distritos.acceso(None))["dias"], 30)
        self.datos["config"]["distritos_cambio_dias"] = "15"
        self.assertEqual(asyncio.run(distritos.acceso(None))["dias"], 15)


class Excel(unittest.TestCase):
    NEGOCIOS = [
        {"mes": "2026-11", "fecha": "14/11/2026", "ruc": "20601234501", "razon_social": "INVERSIONES AURORA SAC",
         "ciiu": "4711", "descripcion": "Venta al por menor"},
        {"mes": "2026-10", "fecha": None, "ruc": "20601234502", "razon_social": "=CMD() SAC", "ciiu": None, "descripcion": None},
    ]
    DESGLOSE = [
        {"mes": "2026-11", "juridicas": 1, "naturales_con_negocio": 4, "negocios": 5, "comparable": True},
        {"mes": "2026-06", "juridicas": 3, "naturales_con_negocio": 0, "negocios": 3, "comparable": False},
    ]

    def libro(self):
        from openpyxl import load_workbook
        return load_workbook(io.BytesIO(distritos.excel_distrito("Miraflores", self.NEGOCIOS, self.DESGLOSE)))

    def test_una_fila_por_empresa(self):
        ws = self.libro()["Empresas nuevas"]
        filas = list(ws.iter_rows(values_only=True))
        self.assertEqual(filas[0], ("Mes", "Fecha de inscripción", "RUC", "Razón social", "Nombre comercial", "CIIU", "Actividad"))
        self.assertEqual(len(filas), 3)
        self.assertEqual(filas[1][2], "20601234501")                       # el RUC va como texto: no pierde digitos
        self.assertEqual(filas[1][1].date(), date(2026, 11, 14))           # fecha de verdad, para ordenar y filtrar
        self.assertEqual(ws.freeze_panes, "A2")
        self.assertEqual(ws.auto_filter.ref, "A1:G3")

    def test_un_texto_con_igual_no_se_vuelve_formula(self):
        c = self.libro()["Empresas nuevas"]["D3"]
        self.assertEqual((c.value, c.data_type), ("=CMD() SAC", "s"))

    def test_resumen_por_mes(self):
        filas = list(self.libro()["Resumen por mes"].iter_rows(values_only=True))
        self.assertEqual(filas[1], ("noviembre 2026", 1, 4, 5))
        self.assertEqual(filas[2], ("junio 2026", 3, "sin separar", None))  # mes sin el dato de las personas
        self.assertIn(("Distrito: Miraflores", None, None, None), filas)

    def test_nombre_del_archivo(self):
        self.assertEqual(distritos.nombre_archivo(MIRAFLORES), "nuevos-negocios-miraflores.xlsx")
        self.assertEqual(distritos.nombre_archivo(SURCO), "nuevos-negocios-santiago-de-surco.xlsx")


if __name__ == "__main__":
    unittest.main()
