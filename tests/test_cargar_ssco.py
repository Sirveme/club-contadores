import unittest
import cargar_ssco as C


def det(**k):
    d = {"razon_social": "ACME SAC", "domicilio": "JR. A NRO. 1 - LIMA", "resolucion": "RI 001/SUNAT",
         "emision": "2026-08-13", "firme": "2026-08-31", "publicacion": "2026-09-30", "representantes": []}
    d.update(k)
    return d


class Normalizar(unittest.TestCase):
    def test_limpiar_solo_espacios(self):
        self.assertEqual(C.limpiar("  JR.  A   NRO. 1 \n- LIMA "), "JR. A NRO. 1 - LIMA")
        self.assertEqual(C.limpiar("M\x92DIEL"), "M\x92DIEL")            # el texto no se altera salvo espacios

    def test_caracter_danado_equivale_al_real(self):
        a, b, c = "NEGOCIOS M_x0092_DIEL E.I.R.L", "NEGOCIOS M\x92DIEL E.I.R.L", "NEGOCIOS M’DIEL E.I.R.L"
        self.assertEqual(C.clave_texto(a), C.clave_texto(b))
        self.assertEqual(C.clave_texto(b), C.clave_texto(c))
        self.assertNotEqual(C.clave_texto(a), C.clave_texto("NEGOCIOS MDIEL E.I.R.L"))

    def test_diferencias(self):
        prev = {"1": det(domicilio="JR. A  NRO. 1 - LIMA"), "2": det(razon_social="M_x0092_X"), "3": det(), "4": det()}
        nue = {"1": det(), "2": det(razon_social="M\x92X"), "3": det(resolucion="RI 002/SUNAT"),
               "5": det(), "": None}
        nue.pop("")
        d = C.diferencias(prev, nue)
        self.assertEqual((d["entra"], d["sale"], d["siguen"]), (["5"], ["4"], ["1", "2", "3"]))
        self.assertEqual(d["cambia"], ["3"])                     # espacios y caracter de Excel no cuentan
        self.assertEqual(d["correcciones"], ["3"])

    def test_cambio_de_fechas_no_es_correccion(self):
        a, b = det(), det(resolucion="RI 002/SUNAT", firme="2026-09-05")
        self.assertFalse(C.es_correccion_resolucion(a, b))
        d = C.diferencias({"1": a}, {"1": b})
        self.assertEqual((d["cambia"], d["correcciones"]), (["1"], []))


if __name__ == "__main__":
    unittest.main()
