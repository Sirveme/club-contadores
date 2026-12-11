"""Integración con alerta.pe (app/alerta.py): firma, rotación de llave y esperas. Lógica pura:
    python -m unittest tests.test_alerta -v
"""
import os
import sys
import unittest
from datetime import date, datetime

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.pop("DATABASE_URL", None)

from app import alerta, suscripciones  # noqa: E402

LLAVE = "k" * 40
# El MISMO vector está en C:\\alertape-repo\\test_cupos.py: si uno de los dos lados cambia la firma, falla.
VECTOR = "c835bd520de87925a4f3414ab617d0d616bf82195137161b726031f74a1fa778"


class TestFirma(unittest.TestCase):
    VARS = ("CLUB_ALERTA_KEY", "CLUB_ALERTA_KEY_ANTERIOR")

    def setUp(self):
        self._previo = {k: os.environ.get(k) for k in self.VARS}
        for k in self.VARS:
            os.environ.pop(k, None)

    def tearDown(self):
        for k, v in self._previo.items():
            os.environ.pop(k, None) if v is None else os.environ.__setitem__(k, v)

    def test_vector_compartido_con_alerta_pe(self):
        self.assertEqual(alerta.firmar(LLAVE.encode(), "1000", "POST", "/api/club/cupo", b'{"a":1}'), VECTOR)

    def test_sin_llave_o_llave_corta_esta_apagada(self):
        self.assertFalse(alerta.activa())
        os.environ["CLUB_ALERTA_KEY"] = "corta"
        self.assertFalse(alerta.activa())
        self.assertFalse(alerta.firma_valida("1", "x", "POST", "/r", b"", ahora=1))

    def test_valida_y_alteraciones(self):
        os.environ["CLUB_ALERTA_KEY"] = LLAVE
        c = alerta.cabeceras_firma("POST", "/api/alerta/canjear", b"{}", ahora=500)
        f, s = c[alerta.CABECERA_FECHA], c[alerta.CABECERA_FIRMA]
        self.assertTrue(alerta.firma_valida(f, s, "POST", "/api/alerta/canjear", b"{}", ahora=500))
        self.assertTrue(alerta.firma_valida(f, s.upper(), "POST", "/api/alerta/canjear", b"{}", ahora=500))
        self.assertFalse(alerta.firma_valida(f, s, "POST", "/api/alerta/canjear", b"{ }", ahora=500))
        self.assertFalse(alerta.firma_valida(f, s, "POST", "/api/alerta/otra", b"{}", ahora=500))
        self.assertFalse(alerta.firma_valida(f, s, "POST", "/api/alerta/canjear", b"{}", ahora=500 + 301))
        self.assertFalse(alerta.firma_valida(None, s, "POST", "/api/alerta/canjear", b"{}", ahora=500))

    def test_rotacion(self):
        vieja, nueva = "v" * 40, "n" * 40
        os.environ["CLUB_ALERTA_KEY"] = vieja
        c = alerta.cabeceras_firma("GET", "/r?x=1", b"", ahora=9)
        os.environ["CLUB_ALERTA_KEY"], os.environ["CLUB_ALERTA_KEY_ANTERIOR"] = nueva, vieja
        self.assertTrue(alerta.firma_valida(c[alerta.CABECERA_FECHA], c[alerta.CABECERA_FIRMA], "GET", "/r?x=1", b"", ahora=9))
        self.assertEqual(alerta.llaves()[0], nueva.encode())            # se firma con la nueva
        del os.environ["CLUB_ALERTA_KEY_ANTERIOR"]
        self.assertFalse(alerta.firma_valida(c[alerta.CABECERA_FECHA], c[alerta.CABECERA_FIRMA], "GET", "/r?x=1", b"", ahora=9))


# El MISMO borde está en C:\\alertape-repo\\test_cupos.py (BORDE): un plan que «vence el 10 de enero de
# 2027» con 7 días de gracia. Los instantes van en UTC, como los da el servidor.
# (instante, estado que dice el Club, RUC que deja vigilar alerta.pe con un plan de 10)
BORDE = [
    ("2027-01-11T04:59:00+00:00", "vigente", 10),    # 10/01 23:59 de Lima: último minuto del plan
    ("2027-01-11T05:00:00+00:00", "gracia", 10),     # 11/01 00:00 de Lima: empieza la gracia
    ("2027-01-18T04:59:00+00:00", "gracia", 10),     # 17/01 23:59 de Lima: último minuto de la gracia
    ("2027-01-18T05:00:00+00:00", "sin_plan", 0),    # 18/01 00:00 de Lima: se acabó
]


class TestBordeDeDia(unittest.TestCase):
    """23:59 y 00:00 de Lima: el Club y alerta.pe cambian de estado en el mismo minuto."""
    FILAS = [{"plan_codigo": "p5", "inicio": date(2026, 12, 10), "vence": date(2027, 1, 10), "precio_congelado": None}]
    ORDEN = {"gratis": 0, "p5": 1}

    def test_hoy_es_el_dia_de_lima(self):
        self.assertEqual(suscripciones.hoy_lima(datetime.fromisoformat("2027-01-11T04:59:00+00:00")), date(2027, 1, 10))
        self.assertEqual(suscripciones.hoy_lima(datetime.fromisoformat("2027-01-11T05:00:00+00:00")), date(2027, 1, 11))

    def test_estado_del_plan_en_el_borde(self):
        for instante, estado, rucs in BORDE:
            e = suscripciones.estado(self.FILAS, self.ORDEN, suscripciones.hoy_lima(datetime.fromisoformat(instante)), 7)
            self.assertEqual(e["estado"], estado, instante)
            # Lo que se le manda a alerta.pe: las mismas dos fechas mientras hay plan; después, nada (0 RUC).
            self.assertEqual((e["vence"], e["gracia_hasta"]),
                             (date(2027, 1, 10), date(2027, 1, 17)) if rucs else (None, None), instante)

    def test_la_fecha_se_escribe_igual_que_en_alerta_pe(self):
        self.assertEqual(suscripciones.fecha_larga(date(2027, 1, 10)), "10 de enero de 2027")
        self.assertEqual(suscripciones.fecha_larga(date(2026, 9, 1)), "1 de setiembre de 2026")


class TestCola(unittest.TestCase):
    def test_espera_creciente_con_tope(self):
        self.assertEqual([alerta.espera_minutos(n) for n in (1, 2, 3, 4, 5)], [1, 2, 4, 8, 16])
        self.assertEqual(alerta.espera_minutos(30), alerta.ESPERA_MAX_MIN)
        self.assertEqual(alerta.espera_minutos(0), 1)

    def test_el_codigo_se_guarda_como_hash(self):
        h = alerta.hash_codigo("abc")
        self.assertEqual(len(h), 64)
        self.assertNotIn("abc", h)


if __name__ == "__main__":
    unittest.main()
