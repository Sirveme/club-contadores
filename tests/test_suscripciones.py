"""Pruebas del acceso y del vencimiento (app/suscripciones.py). Logica pura, sin base de datos:
    venv\\Scripts\\python.exe -m unittest tests.test_suscripciones -v
"""
import asyncio
import os
import sys
import unittest
from datetime import date
from decimal import Decimal

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.pop("DATABASE_URL", None)
os.environ["SIRE_ABIERTO"] = "1"
os.environ["VERIFICADOR_ABIERTO"] = "1"

from app import planes, suscripciones as S  # noqa: E402
from tests.test_planes import datos  # noqa: E402

ORDEN = {"gratis": 10, "p5": 20, "p15": 30, "p55": 40}
G = 7                                    # dias de gracia
OFERTA = date(2026, 12, 25)


def f(plan, inicio, vence, congelado=None):
    return {"plan_codigo": plan, "inicio": date.fromisoformat(inicio), "vence": date.fromisoformat(vence),
            "precio_congelado": Decimal(congelado) if congelado is not None else None}


def est(filas, hoy):
    return S.estado(filas, ORDEN, date.fromisoformat(hoy), G)


class Vencimiento(unittest.TestCase):
    def test_sin_filas_es_gratis(self):
        e = est([], "2026-12-08")
        self.assertEqual((e["codigo"], e["estado"], e["vence"]), ("gratis", "sin_plan", None))

    def test_vigente_hasta_el_dia_de_vencimiento_inclusive(self):
        filas = [f("p5", "2026-12-08", "2027-01-08")]
        self.assertEqual(est(filas, "2026-12-08")["estado"], "vigente")
        e = est(filas, "2027-01-08")
        self.assertEqual((e["estado"], e["dias"]), ("vigente", 0))

    def test_gracia_siete_dias_y_luego_sin_plan(self):
        filas = [f("p5", "2026-12-08", "2027-01-08")]
        e = est(filas, "2027-01-09")
        self.assertEqual((e["codigo"], e["estado"], e["dias"]), ("p5", "gracia", -1))
        self.assertEqual(e["gracia_hasta"], date(2027, 1, 15))
        self.assertEqual(est(filas, "2027-01-15")["estado"], "gracia")        # ultimo dia de gracia
        e = est(filas, "2027-01-16")
        self.assertEqual((e["codigo"], e["estado"]), ("gratis", "sin_plan"))

    def test_la_gracia_sale_de_la_configuracion(self):
        filas = [f("p5", "2026-12-08", "2027-01-08")]
        self.assertEqual(S.estado(filas, ORDEN, date(2027, 1, 9), 0)["estado"], "sin_plan")
        self.assertEqual(S.estado(filas, ORDEN, date(2027, 1, 20), 15)["estado"], "gracia")

    def test_renovacion_adelantada_extiende_el_vencimiento(self):
        filas = [f("p5", "2026-12-08", "2027-01-08"), f("p5", "2027-01-08", "2027-02-08")]
        e = est(filas, "2026-12-20")
        self.assertEqual((e["estado"], e["vence"]), ("vigente", date(2027, 2, 8)))

    def test_manda_el_plan_mas_alto_mientras_cubra_el_dia(self):
        filas = [f("p5", "2026-12-01", "2027-12-01"), f("p15", "2026-12-08", "2027-01-08")]
        self.assertEqual(est(filas, "2026-12-20")["codigo"], "p15")
        e = est(filas, "2027-01-20")                                           # p15 vencio; p5 sigue al dia
        self.assertEqual((e["codigo"], e["estado"], e["vence"]), ("p5", "vigente", date(2027, 12, 1)))

    def test_un_periodo_futuro_no_da_acceso_hoy(self):
        self.assertEqual(est([f("p5", "2027-01-01", "2027-02-01")], "2026-12-08")["estado"], "sin_plan")

    def test_plan_que_ya_no_existe_se_ignora(self):
        self.assertEqual(est([f("viejo", "2026-12-01", "2027-12-01")], "2026-12-08")["codigo"], "gratis")

    def test_aviso_cuando_faltan_siete_dias(self):
        filas = [f("p5", "2026-12-08", "2027-01-08")]
        self.assertIsNone(S.aviso(est(filas, "2026-12-31"), 7))                 # faltan 8
        self.assertEqual(S.aviso(est(filas, "2027-01-01"), 7), "por_vencer")   # faltan 7
        self.assertEqual(S.aviso(est(filas, "2027-01-08"), 7), "por_vencer")   # vence hoy
        self.assertEqual(S.aviso(est(filas, "2027-01-10"), 7), "gracia")
        self.assertIsNone(S.aviso(est(filas, "2027-01-20"), 7))                 # ya sin plan
        self.assertIsNone(S.aviso(est([], "2027-01-20"), 7))


class Periodos(unittest.TestCase):
    def per(self, filas, plan, meses, hoy):
        return S.nuevo_periodo(filas, ORDEN, plan, meses, date.fromisoformat(hoy), G)

    def test_alta_empieza_hoy(self):
        p = self.per([], "p5", 1, "2026-12-08")
        self.assertEqual((p["tipo"], p["inicio"], p["vence"]), ("alta", date(2026, 12, 8), date(2027, 1, 8)))

    def test_renovar_antes_no_pierde_dias(self):
        p = self.per([f("p5", "2026-12-08", "2027-01-08")], "p5", 3, "2026-12-30")
        self.assertEqual((p["tipo"], p["inicio"], p["vence"]), ("renovacion", date(2027, 1, 8), date(2027, 4, 8)))

    def test_renovar_en_gracia_continua_desde_el_vencimiento(self):
        p = self.per([f("p5", "2026-12-08", "2027-01-08")], "p5", 1, "2027-01-12")
        self.assertEqual((p["tipo"], p["inicio"], p["vence"]), ("renovacion", date(2027, 1, 8), date(2027, 2, 8)))

    def test_volver_despues_de_la_gracia_es_alta_nueva(self):
        p = self.per([f("p5", "2026-12-08", "2027-01-08")], "p5", 1, "2027-03-01")
        self.assertEqual((p["tipo"], p["inicio"]), ("alta", date(2027, 3, 1)))

    def test_cambio_de_plan_empieza_hoy(self):
        p = self.per([f("p5", "2026-12-08", "2027-01-08")], "p15", 1, "2026-12-20")
        self.assertEqual((p["tipo"], p["inicio"], p["vence"]), ("cambio", date(2026, 12, 20), date(2027, 1, 20)))

    def test_fin_de_mes(self):
        self.assertEqual(S.sumar_meses(date(2027, 1, 31), 1), date(2027, 2, 28))
        self.assertEqual(S.sumar_meses(date(2026, 12, 31), 2), date(2027, 2, 28))
        self.assertEqual(S.sumar_meses(date(2026, 11, 30), 12), date(2027, 11, 30))
        self.assertEqual(S.sumar_meses(date(2028, 1, 31), 1), date(2028, 2, 29))   # bisiesto


class PrecioCongelado(unittest.TestCase):
    def cong(self, filas, plan, lista, dia, oferta=OFERTA):
        return S.precio_congelado(filas, ORDEN, plan, Decimal(lista), date.fromisoformat(dia), oferta, G)

    def test_entra_hasta_el_ultimo_dia_de_la_oferta(self):
        self.assertEqual(self.cong([], "p5", "5", "2026-12-08"), Decimal("5"))
        self.assertEqual(self.cong([], "p5", "5", "2026-12-25"), Decimal("5"))
        self.assertIsNone(self.cong([], "p5", "5", "2026-12-26"))

    def test_sin_fecha_de_oferta_no_se_congela(self):
        self.assertIsNone(self.cong([], "p5", "5", "2026-12-08", oferta=None))

    def test_al_renovar_conserva_su_precio_aunque_suba_la_lista(self):
        filas = [f("p5", "2026-12-08", "2027-01-08", "5")]
        self.assertEqual(self.cong(filas, "p5", "9", "2027-01-05"), Decimal("5"))     # al dia
        self.assertEqual(self.cong(filas, "p5", "9", "2027-01-14"), Decimal("5"))     # en gracia

    def test_pasada_la_gracia_pierde_el_precio(self):
        filas = [f("p5", "2026-12-08", "2027-01-08", "5")]
        self.assertIsNone(self.cong(filas, "p5", "9", "2027-01-16"))

    def test_cambio_de_plan_despues_de_la_oferta_no_congela(self):
        filas = [f("p5", "2026-12-08", "2027-06-08", "5")]
        self.assertIsNone(self.cong(filas, "p15", "15", "2027-02-01"))
        self.assertEqual(self.cong(filas, "p15", "15", "2026-12-20"), Decimal("15"))  # dentro de la oferta


class Acceso(unittest.TestCase):
    """puede(): con los planes de prueba y las filas de cada persona, sin base de datos."""

    def setUp(self):
        planes.DISTRITOS_ABIERTO = False
        planes.BUZON_ABIERTO = True
        self.filas = {}
        self.control = "1"

        async def cargar():
            return datos(acceso_por_plan=self.control, gracia_dias="7", aviso_dias="7")

        async def filas_de(persona_id, todas=False):
            return self.filas.get(persona_id, [])

        self._orig = (planes.cargar, S.filas_de, S.hoy_lima)
        planes.cargar, S.filas_de, S.hoy_lima = cargar, filas_de, lambda: date(2026, 12, 20)

    def tearDown(self):
        planes.cargar, S.filas_de, S.hoy_lima = self._orig

    def puede(self, persona, herramienta):
        return asyncio.run(S.puede(persona, herramienta))

    def test_sin_sesion_solo_lo_gratuito(self):
        self.assertTrue(self.puede(None, "nn"))
        self.assertFalse(self.puede(None, "verificador"))
        self.assertFalse(self.puede(None, "sire"))

    def test_plan_vigente_abre_sus_herramientas_y_las_heredadas(self):
        self.filas["a"] = [f("p5", "2026-12-08", "2027-01-08")]
        ana = {"id": "a", "dni": "00000001"}
        self.assertTrue(self.puede(ana, "verificador"))
        self.assertTrue(self.puede(ana, "sire"))
        self.assertTrue(self.puede(ana, "nn"))
        self.assertFalse(self.puede(ana, "buzon"))                                 # es de p15

    def test_en_gracia_conserva_el_acceso_y_luego_lo_pierde(self):
        ana = {"id": "a", "dni": "00000001"}
        self.filas["a"] = [f("p5", "2026-11-15", "2026-12-15")]                     # vencio hace 5 dias
        self.assertTrue(self.puede(ana, "sire"))
        self.filas["a"] = [f("p5", "2026-11-08", "2026-12-08")]                     # vencio hace 12 dias
        self.assertFalse(self.puede(ana, "sire"))

    def test_anulado_no_cuenta(self):
        self.filas["a"] = []                                                       # filas_de ya excluye los anulados
        self.assertFalse(self.puede({"id": "a", "dni": "00000001"}, "verificador"))

    def test_con_el_control_apagado_todo_sigue_abierto(self):
        self.control = "0"
        self.assertTrue(self.puede(None, "verificador"))
        self.assertTrue(self.puede(None, "sire"))

    def test_herramienta_cerrada_no_la_abre_ningun_plan(self):
        planes.BUZON_ABIERTO = False
        self.filas["a"] = [f("p55", "2026-12-08", "2027-01-08")]
        self.assertFalse(self.puede({"id": "a", "dni": "00000001"}, "buzon"))

    def test_limite_de_distritos_segun_el_plan(self):
        self.filas["a"] = [f("p15", "2026-12-08", "2027-01-08")]
        self.assertEqual(asyncio.run(S.limite_de({"id": "a"}, "nn_distritos", 1)), 3)
        self.assertEqual(asyncio.run(S.limite_de({"id": "b"}, "nn_distritos", 1)), 1)   # sin plan
        self.assertEqual(asyncio.run(S.limite_de(None, "nn_distritos", 1)), 1)

    def test_plan_minimo_de_cada_herramienta(self):
        self.assertEqual(asyncio.run(S.plan_minimo("sire"))["codigo"], "p5")
        self.assertEqual(asyncio.run(S.plan_minimo("buzon"))["codigo"], "p15")
        self.assertEqual(asyncio.run(S.plan_minimo("nn"))["codigo"], "gratis")
        self.assertIsNone(asyncio.run(S.plan_minimo("nn_distritos")))               # aun cerrado

    def test_clientes_de_buzon_por_plan(self):
        ctx = asyncio.run(S._contexto())
        self.assertEqual([S.clientes_buzon(ctx, c) for c in ("gratis", "p5", "p15", "p55")], [0, 0, 3, 15])


if __name__ == "__main__":
    unittest.main()
