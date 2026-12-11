"""Complementos del plan (app/complementos.py): precios, pedido, vigencia y lo que viaja a alerta.pe. Lógica pura:
    python -m unittest tests.test_complementos -v
"""
import os
import sys
import unittest
from datetime import date
from decimal import Decimal

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.pop("DATABASE_URL", None)

from app import complementos as C  # noqa: E402

CAT = [{"codigo": "cliente_extra", "tipo": "cliente", "nombre": "cliente extra", "nombre_plural": "clientes extra",
        "precio_mensual": Decimal("1"), "precio_anual": Decimal("10")},
       {"codigo": "asistente_extra", "tipo": "asistente", "nombre": "asistente extra", "nombre_plural": "asistentes extra",
        "precio_mensual": Decimal("5"), "precio_anual": Decimal("50")}]

# El MISMO caso está en C:\\alertape-repo\\test_cupos.py (EXTRAS_DEL_CLUB): lo que el Club manda con 7 días de
# gracia para estas dos filas es exactamente la lista que alerta.pe suma día a día.
FILAS = [
    {"id": 1, "tipo": "cliente", "cantidad": 3, "inicio": date(2026, 12, 10), "vence": date(2027, 1, 10), "anulado_en": None},
    {"id": 2, "tipo": "asistente", "cantidad": 1, "inicio": date(2026, 12, 20), "vence": date(2026, 12, 31), "anulado_en": None},
]
EXTRAS_PARA_ALERTA = [
    {"tipo": "cliente", "cantidad": 3, "desde": "2026-12-10", "hasta": "2027-01-17"},
    {"tipo": "asistente", "cantidad": 1, "desde": "2026-12-20", "hasta": "2027-01-07"},
]


class TestPrecios(unittest.TestCase):
    def test_mensual_y_anual_10_por_12(self):
        cli, asi = CAT
        self.assertEqual(C.precio(cli, 1, 1), Decimal("1.00"))
        self.assertEqual(C.precio(cli, 3, 1), Decimal("3.00"))
        self.assertEqual(C.precio(cli, 3, 12), Decimal("30.00"))          # 10 meses por 12
        self.assertEqual(C.precio(asi, 1, 1), Decimal("5.00"))
        self.assertEqual(C.precio(asi, 2, 12), Decimal("100.00"))
        self.assertEqual(C.precio(asi, 1, 11), Decimal("55.00"))          # 11 meses: sin descuento anual
        self.assertEqual(C.precio(asi, 1, 24), Decimal("100.00"))

    def test_sin_precio_anual_cobra_los_12_meses(self):
        self.assertEqual(C.precio({"precio_mensual": Decimal("5"), "precio_anual": None}, 1, 12), Decimal("60.00"))

    def test_pedido_desde_la_pantalla_y_desde_el_aviso(self):
        self.assertEqual(C.leer_pedido({"clientes": "3", "asistentes": "1", "periodo": "anual"}, CAT),
                         {"cliente_extra": 3, "asistente_extra": 1})
        self.assertEqual(C.leer_pedido({"cliente_extra": 2}, CAT), {"cliente_extra": 2})
        self.assertEqual(C.leer_pedido({"clientes": "0", "asistentes": ""}, CAT), {})
        self.assertEqual(C.leer_pedido({}, CAT), {})

    def test_cantidades_malas_se_rechazan(self):
        for malo in ("-1", "abc", "1.5", str(C.CANTIDAD_MAX + 1)):
            self.assertIsNone(C.leer_pedido({"clientes": malo}, CAT), malo)

    def test_detalle_total_y_resumen(self):
        det = C.detalle(CAT, {"asistente_extra": 1, "cliente_extra": 3}, 1)
        self.assertEqual([(d["codigo"], d["cantidad"], d["monto"]) for d in det],
                         [("cliente_extra", 3, Decimal("3.00")), ("asistente_extra", 1, Decimal("5.00"))])
        self.assertEqual(C.total(det), Decimal("8.00"))
        self.assertEqual(C.resumen(det), "3 clientes extra y 1 asistente extra")
        self.assertEqual(C.total(C.detalle(CAT, {"cliente_extra": 3, "asistente_extra": 1}, 12)), Decimal("80.00"))
        self.assertEqual(C.total([]), 0)


class TestVigencia(unittest.TestCase):
    def test_cada_complemento_vale_su_periodo_mas_la_gracia(self):
        v = lambda d: C.vigentes_de(FILAS, d, 7)                                    # noqa: E731
        self.assertEqual(v(date(2026, 12, 9)), {"cliente": 0, "asistente": 0})      # aún no empieza
        self.assertEqual(v(date(2026, 12, 19)), {"cliente": 3, "asistente": 0})
        self.assertEqual(v(date(2026, 12, 20)), {"cliente": 3, "asistente": 1})
        self.assertEqual(v(date(2027, 1, 7)), {"cliente": 3, "asistente": 1})       # último día de gracia del asistente
        self.assertEqual(v(date(2027, 1, 8)), {"cliente": 3, "asistente": 0})
        self.assertEqual(v(date(2027, 1, 17)), {"cliente": 3, "asistente": 0})
        self.assertEqual(v(date(2027, 1, 18)), {"cliente": 0, "asistente": 0})

    def test_anulado_no_cuenta(self):
        filas = [{**FILAS[0], "anulado_en": "x"}, FILAS[1]]
        self.assertEqual(C.vigentes_de(filas, date(2026, 12, 25), 7), {"cliente": 0, "asistente": 1})
        self.assertEqual(C.para_alerta_de(filas, date(2026, 12, 25), 7), [EXTRAS_PARA_ALERTA[1]])

    def test_lo_que_viaja_a_alerta_pe(self):
        self.assertEqual(C.para_alerta_de(FILAS, date(2026, 12, 11), 7), EXTRAS_PARA_ALERTA)   # el futuro también va
        self.assertEqual(C.para_alerta_de(FILAS, date(2027, 1, 8), 7), [EXTRAS_PARA_ALERTA[0]])
        self.assertEqual(C.para_alerta_de(FILAS, date(2027, 1, 18), 7), [])


if __name__ == "__main__":
    unittest.main()
