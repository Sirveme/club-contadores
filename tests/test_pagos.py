"""Pruebas de la pantalla de pago (app/pagos.py y lo que planes.py decide sobre ella). Sin base de datos:
    venv\\Scripts\\python.exe -m unittest tests.test_pagos -v
"""
import os
import sys
import unittest
from datetime import date, datetime, timedelta, timezone

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.pop("DATABASE_URL", None)

from app import pagos, planes  # noqa: E402
from tests.test_planes import datos, portal  # noqa: E402

LIMA = planes.LIMA
AHORA = datetime(2026, 12, 8, 10, 30, tzinfo=LIMA)
CFG = {"yape_numero": "967317946", "plin_numero": "967 317 946", "yape_titular": "Titular en Yape",
       "plin_titular": "Titular en Plin"}


class Billeteras(unittest.TestCase):
    def setUp(self):
        planes.PAGO_ABIERTO = True

    def test_numeros_y_titulares_salen_de_la_base(self):
        y, p = planes.billeteras(CFG)
        self.assertEqual((y["canal"], y["nombre"], y["numero"], y["numero_txt"], y["titular"]),
                         ("yape", "Yape", "967317946", "967 317 946", "Titular en Yape"))
        self.assertEqual((p["canal"], p["numero"], p["titular"]), ("plin", "967317946", "Titular en Plin"))

    def test_sin_numero_valido_la_billetera_no_aparece(self):
        self.assertEqual([b["canal"] for b in planes.billeteras({**CFG, "plin_numero": ""})], ["yape"])
        self.assertEqual(planes.billeteras({"yape_numero": "12345", "plin_numero": "867317946"}), [])

    def test_titular_unico_de_respaldo(self):
        b = planes.billeteras({"yape_numero": "967317946", "pago_titular": "Un solo titular"})
        self.assertEqual(b[0]["titular"], "Un solo titular")

    def test_cuando_esta_abierta(self):
        self.assertTrue(planes.pago_abierto(CFG))
        self.assertFalse(planes.pago_abierto({**CFG, "_pagos": "0"}))           # falta la tabla (alter_v21 sin ejecutar)
        self.assertFalse(planes.pago_abierto({"yape_numero": "", "plin_numero": ""}))   # sin numeros de pago
        planes.PAGO_ABIERTO = False
        self.assertFalse(planes.pago_abierto(CFG))                              # interruptor cerrado


class BotonDelPlan(unittest.TestCase):
    def setUp(self):
        planes.PAGO_ABIERTO = True

    def test_con_pantalla_de_pago_el_boton_va_a_ella(self):
        _, p5, p15, p55 = portal(datos(**CFG))["planes"]
        self.assertEqual([(p["destino"], p["externo"]) for p in (p5, p15, p55)],
                         [("/plan/p5", False), ("/plan/p15", False), ("/plan/p55", False)])

    def test_sin_pantalla_de_pago_sigue_el_whatsapp(self):
        for cfg in ({}, {**CFG, "_pagos": "0"}):
            p5 = portal(datos(**cfg))["planes"][1]
            self.assertTrue(p5["destino"].startswith("https://wa.me/51967317946?text="), p5["destino"])
            self.assertTrue(p5["externo"])

    def test_el_gratis_no_cambia(self):
        self.assertEqual(portal(datos(**CFG))["planes"][0]["destino"], "/nuevos-negocios?ref=club")


class TitularDeLaBilletera(unittest.TestCase):
    def test_se_guarda_como_lo_escribio_sin_espacios_de_mas(self):
        self.assertEqual(pagos.nombre_titular("  Juan   Perez  G. "), "Juan Perez G.")
        self.assertEqual(pagos.nombre_titular("MARÍA TORRES QUISPE"), "MARÍA TORRES QUISPE")

    def test_lo_que_no_es_un_nombre(self):
        for malo in ("", "  ", "ab", "12345678", "x" * 81, "Juan\nPerez", None):
            self.assertEqual(pagos.nombre_titular(malo), "", repr(malo))


class CuandoPago(unittest.TestCase):
    def test_hoy_y_ayer_en_hora_de_lima(self):
        m, err = pagos.momento_pago("hoy", "09:15", AHORA)
        self.assertEqual((m, err), (datetime(2026, 12, 8, 9, 15, tzinfo=LIMA), None))
        m, err = pagos.momento_pago("ayer", "22:40", AHORA)
        self.assertEqual((m, err), (datetime(2026, 12, 7, 22, 40, tzinfo=LIMA), None))

    def test_la_fecha_es_la_de_lima_aunque_el_servidor_este_en_utc(self):
        ahora_utc = datetime(2026, 12, 9, 3, 0, tzinfo=timezone.utc)            # 22:00 del 8 en Lima
        m, _ = pagos.momento_pago("hoy", "21:30", ahora_utc)
        self.assertEqual(m, datetime(2026, 12, 8, 21, 30, tzinfo=LIMA))

    def test_una_hora_que_no_llega_se_rechaza(self):
        self.assertEqual(pagos.momento_pago("hoy", "18:00", AHORA), (None, "futuro"))
        self.assertIsNone(pagos.momento_pago("hoy", "10:40", AHORA)[1])         # unos minutos de tolerancia
        self.assertIsNone(pagos.momento_pago("ayer", "18:00", AHORA)[1])

    def test_datos_mal_formados(self):
        self.assertEqual(pagos.momento_pago("mañana", "10:00", AHORA), (None, "dia"))
        self.assertEqual(pagos.momento_pago("hoy", "", AHORA), (None, "hora"))
        self.assertEqual(pagos.momento_pago("hoy", "25:99", AHORA), (None, "hora"))

    def test_como_se_lee(self):
        hoy = date(2026, 12, 8)
        self.assertEqual(pagos.cuando_txt(datetime(2026, 12, 8, 10, 30, tzinfo=LIMA), hoy), "hoy a las 10:30 a. m.")
        self.assertEqual(pagos.cuando_txt(datetime(2026, 12, 7, 21, 5, tzinfo=LIMA), hoy), "ayer a las 9:05 p. m.")
        self.assertEqual(pagos.cuando_txt(datetime(2026, 12, 5, 0, 10, tzinfo=LIMA), hoy), "el 5 de diciembre a las 12:10 a. m.")
        self.assertEqual(pagos.cuando_txt(datetime(2026, 12, 8, 17, 0, tzinfo=timezone.utc), hoy), "hoy a las 12:00 p. m.")


class TextosYAvisos(unittest.TestCase):
    def test_medios(self):
        dos = planes.billeteras(CFG)
        self.assertEqual(pagos.medios_txt(dos), "Yape o Plin")
        self.assertEqual(pagos.medios_txt(dos, "tu"), "tu Yape o tu Plin")
        self.assertEqual(pagos.medios_txt(dos[:1]), "Yape")

    def test_el_rechazo_se_muestra_unos_dias(self):
        sol = {"estado": "rechazado", "resuelto_en": AHORA - timedelta(days=3)}
        self.assertTrue(pagos.rechazo_visible(sol, AHORA))
        self.assertFalse(pagos.rechazo_visible({**sol, "resuelto_en": AHORA - timedelta(days=15)}, AHORA))
        self.assertFalse(pagos.rechazo_visible({**sol, "estado": "activado"}, AHORA))
        self.assertFalse(pagos.rechazo_visible(None, AHORA))

    def test_mensaje_de_whatsapp(self):
        self.assertEqual(pagos.mensaje("Hola {nombre}: S/ {monto} por {medio}", nombre="Juan", monto="5", medio="Yape"),
                         "Hola Juan: S/ 5 por Yape")
        self.assertEqual(pagos.mensaje(None, nombre="Juan"), "")


if __name__ == "__main__":
    unittest.main()
