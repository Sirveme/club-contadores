"""Texto de Nuevos Negocios: actividades cortadas, tildes danadas, titular y saludo."""
import unittest

from app import actividades as a
from app import distritos as d

LARGA = "VENTA DE PARTES PIEZAS Y ACCESORIOS PARA VEHÍCULOS AUTOMOTORES"


class Completar(unittest.TestCase):
    def test_cortada_se_completa(self):
        self.assertEqual(a.completar("VENTAS DE PARTES, PIEZAS Y ACCESORIOS PA", LARGA), LARGA)

    def test_cortada_con_tildes_pesa_40_bytes(self):
        corta = "MANTENIMIENTO Y REPARACIÓN DE VEHÍCULO"          # 38 letras, 40 bytes
        larga = "MANTENIMIENTO Y REPARACIÓN DE VEHÍCULOS AUTOMOTORES"
        self.assertEqual(a.completar(corta, larga), larga)

    def test_corta_y_sana_no_se_toca(self):
        self.assertEqual(a.completar("CULTIVO DE ARROZ", LARGA), "CULTIVO DE ARROZ")

    def test_otra_actividad_no_se_reemplaza(self):
        otra = "TRANSPORTE DE CARGA POR CARRETERA Y MAS "
        self.assertEqual(a.completar(otra, LARGA), otra)

    def test_sin_catalogo_o_vacia(self):
        self.assertEqual(a.completar("ACTIVIDADES DE OTRAS ASOCIACIONES N.C.P.", None),
                         "ACTIVIDADES DE OTRAS ASOCIACIONES N.C.P.")
        self.assertIsNone(a.completar(None, LARGA))

    def test_codigo(self):
        self.assertEqual(a.codigo("111"), "0111")
        self.assertEqual(a.codigo("4530"), "4530")
        self.assertEqual(a.codigo("70109"), "")
        self.assertEqual(a.codigo(None), "")


class Reparar(unittest.TestCase):
    def test_tildes_y_enie(self):
        self.assertEqual(a.reparar("PRODUCTOS LÃ_x0081_CTEOS"), "PRODUCTOS LÁCTEOS")
        self.assertEqual(a.reparar("TEÃ‘IDO"), "TEÑIDO")
        self.assertEqual(a.reparar("ACTIVIDADES DE MÃ‰DICOS"), "ACTIVIDADES DE MÉDICOS")

    def test_letra_partida_por_el_corte(self):
        self.assertEqual(a.reparar("FABRICACIÓN DE ARTÍCULOS DE CUCHILLERÃ"), "FABRICACIÓN DE ARTÍCULOS DE CUCHILLER")

    def test_texto_sano_igual(self):
        for s in ("INVERSIONES EJEMPLO S.A.C.", "SÃO PAULO", None, ""):
            self.assertEqual(a.reparar(s), s)


class Titular(unittest.TestCase):
    def test_singular_plural_y_cero(self):
        self.assertEqual(d.titular(1, "Miraflores", "2026-08"), "1 empresa nueva en Miraflores en agosto de 2026")
        self.assertEqual(d.titular(12, "Miraflores", "2026-08"), "12 empresas nuevas en Miraflores en agosto de 2026")
        self.assertEqual(d.titular(0, "Miraflores", "2026-08"), "Ninguna empresa nueva en Miraflores en agosto de 2026")
        self.assertEqual(d.titular(0, "Miraflores", None), "Nuevos negocios en Miraflores")

    def test_saludo_sin_doble_punto(self):
        self.assertEqual(d.saludo("ESTUDIO EJEMPLO S.A.C."), "Hola, ESTUDIO EJEMPLO S.A.C.")
        self.assertEqual(d.saludo("PÉREZ GARCÍA JUAN"), "Hola, PÉREZ GARCÍA JUAN.")
        self.assertEqual(d.saludo(None), "")


if __name__ == "__main__":
    unittest.main()
