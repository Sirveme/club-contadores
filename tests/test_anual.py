"""Plan anual y "Completa tu año" (app/suscripciones.py, app/pagos.py). Logica pura, sin base:
    python -m unittest tests.test_anual -v
"""
import os
import sys
import unittest
from datetime import date, datetime, timedelta
from decimal import Decimal

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.pop("DATABASE_URL", None)

from app import pagos, planes, suscripciones as S  # noqa: E402

ORDEN = {"gratis": 10, "p5": 20, "p15": 30, "p55": 40}
P5 = {"codigo": "p5", "precio_mensual": Decimal(5), "precio_anual": Decimal(50)}
AHORA = datetime(2026, 12, 11, 10, 0, tzinfo=planes.LIMA)
HOY = AHORA.date()


def fila(id_, plan="p5", inicio="2026-12-11", meses=1, cobrado="5", congelado="5", creado=AHORA - timedelta(hours=1)):
    i = date.fromisoformat(inicio)
    return {"id": id_, "plan_codigo": plan, "inicio": i, "vence": S.sumar_meses(i, meses), "meses": meses,
            "precio_cobrado": Decimal(cobrado), "precio_congelado": Decimal(congelado) if congelado else None, "creado_en": creado}


def oferta(filas, plan=P5, horas=24, ahora=AHORA):
    return S.oferta_completar(filas, ORDEN, plan, ahora.date(), ahora, 7, horas)


class TestAnual(unittest.TestCase):
    def test_anual_es_diez_veces_y_respeta_el_congelado(self):
        self.assertEqual(S.anual_total(Decimal(5), Decimal(5), Decimal(50)), Decimal("50.00"))
        self.assertEqual(S.anual_total(Decimal(15), Decimal(15), Decimal(150)), Decimal("150.00"))
        self.assertEqual(S.anual_total(Decimal(5), Decimal(7), Decimal(70)), Decimal("50.00"))   # congelado a 5 con lista 7
        self.assertIsNone(S.anual_total(Decimal(5), Decimal(5), None))                            # sin precio_anual: no hay anual

    def test_total_del_periodo(self):
        self.assertEqual(S.total_periodo(Decimal(5), Decimal(5), Decimal(50), 1), Decimal(5))
        self.assertEqual(S.total_periodo(Decimal(5), Decimal(5), Decimal(50), 12), Decimal("50.00"))
        self.assertEqual(S.total_periodo(Decimal(5), Decimal(5), Decimal(50), 24), Decimal("100.00"))
        self.assertEqual(S.total_periodo(Decimal(5), Decimal(5), None, 12), Decimal(60))        # sin anual: 12 mensuales
        self.assertEqual(pagos.ahorro_meses(5, 50), 2)
        self.assertEqual(pagos.ahorro_meses(55, 550), 2)


class TestCompletar(unittest.TestCase):
    def test_recien_activado_un_mes_paga_anual_menos_lo_pagado(self):
        of = oferta([fila(1)])
        self.assertEqual((of["monto"], of["meses"], of["vence"]), (Decimal("45.00"), 11, date(2027, 12, 11)))
        self.assertEqual(of["hasta"], AHORA + timedelta(hours=23))

    def test_vence_a_las_24_horas_reales(self):
        self.assertIsNone(oferta([fila(1, creado=AHORA - timedelta(hours=24, seconds=1))]))
        self.assertIsNotNone(oferta([fila(1, creado=AHORA - timedelta(hours=23, minutes=59))]))
        self.assertIsNone(oferta([fila(1)], horas=0))                        # 0 = no se ofrece

    def test_no_si_ya_es_anual_o_el_plan_no_tiene_anual(self):
        self.assertIsNone(oferta([fila(1, meses=12, cobrado="50")]))
        self.assertIsNone(oferta([fila(1)], plan={**P5, "precio_anual": None}))

    def test_no_si_la_ultima_activacion_es_otra(self):
        viejo = fila(1, inicio="2026-11-11", creado=AHORA - timedelta(days=30))
        renov = fila(2, inicio="2026-12-11", meses=11, cobrado="45", creado=AHORA - timedelta(minutes=5))   # ya completo
        self.assertIsNone(oferta([viejo, renov]))

    def test_con_congelado_y_lista_mayor(self):
        of = oferta([fila(1, cobrado="5", congelado="5")], plan={**P5, "precio_mensual": Decimal(7), "precio_anual": Decimal(70)})
        self.assertEqual(of["monto"], Decimal("45.00"))                       # 10 x 5 congelado - 5 pagado



class TestTitular(unittest.TestCase):
    BILLS = [{"canal": "yape", "nombre": "Yape", "titular": "Duilio C. Restuccia E."},
             {"canal": "plin", "nombre": "Plin", "titular": "Duilio César Restuccia Eslava"}]

    def test_un_solo_nombre_y_el_abreviado_de_yape(self):
        t = planes.titular_pago({"pago_titular": "Duilio César Restuccia Eslava"}, self.BILLS)
        self.assertEqual(t, {"nombre": "Duilio César Restuccia Eslava", "abreviados": [("Yape", "Duilio C. Restuccia E.")]})

    def test_sin_pago_titular_usa_el_mas_completo(self):
        self.assertEqual(planes.titular_pago({}, self.BILLS)["nombre"], "Duilio César Restuccia Eslava")


if __name__ == "__main__":
    unittest.main()
