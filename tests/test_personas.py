"""Personas con negocio: lista, Excel, meses sin dato y acceso sin sesion."""
import io
import unittest
from unittest import mock

from openpyxl import load_workbook

from app import db, distritos

EMPRESA = {"mes": "2026-10", "fecha": "05/10/2026", "ruc": "20600000011", "razon_social": "EMPRESA DEMO S.A.C.",
           "nombre_comercial": None, "ciiu": "4773", "descripcion": "VENTA", "direccion": "Av. Demo 123"}
PERSONA = {"mes": "2026-10", "fecha": "06/10/2026", "ruc": "10000000017", "razon_social": "PEREZ GARCIA JUAN",
           "nombre_comercial": None, "ciiu": "5610", "descripcion": "RESTAURANTES"}
DESGLOSE = [{"mes": "2026-10", "juridicas": 1, "naturales_con_negocio": 1, "negocios": 2, "comparable": True},
            {"mes": "2026-05", "juridicas": 3, "naturales_con_negocio": 0, "negocios": 3, "comparable": False}]


def libro(**kw):
    return load_workbook(io.BytesIO(distritos.excel_distrito("Miraflores", [EMPRESA], DESGLOSE, **kw)))


class Meses(unittest.TestCase):
    def test_personas_debajo_de_las_empresas_del_mismo_mes(self):
        m = distritos.por_mes([EMPRESA], [PERSONA])
        self.assertEqual((m[0]["total"], m[0]["total_personas"]), (1, 1))

    def test_distrito_sin_personas(self):
        m = distritos.por_mes([EMPRESA], [])
        self.assertEqual((m[0]["total_personas"], m[0]["personas"]), (0, []))

    def test_mes_solo_con_personas(self):
        m = distritos.por_mes([], [PERSONA])
        self.assertEqual((m[0]["total"], m[0]["total_personas"]), (0, 1))


class Excel(unittest.TestCase):
    def test_dueno_con_personas_y_direccion(self):
        wb = libro(personas=[PERSONA], con_direccion=True)
        emp = list(wb["Empresas nuevas"].iter_rows(values_only=True))
        per = list(wb["Personas con negocio"].iter_rows(values_only=True))
        self.assertEqual(emp[0][-1], "Dirección")
        self.assertEqual(per[0], ("Mes", "Fecha de inscripción", "RUC", "Nombre", "Nombre comercial", "CIIU", "Actividad"))
        self.assertEqual(per[1][2:5], ("10000000017", "PEREZ GARCIA JUAN", None))      # sin nombre comercial

    def test_sin_dueno_ni_personas_ni_direccion(self):
        wb = libro()
        self.assertEqual(wb.sheetnames, ["Empresas nuevas", "Resumen por mes"])
        todo = " ".join(str(v) for h in wb for fila in h.iter_rows(values_only=True) for v in fila)
        self.assertNotIn("Av. Demo", todo)
        self.assertNotIn("10000000017", todo)

    def test_mes_sin_dato_queda_marcado(self):
        filas = list(libro()["Resumen por mes"].iter_rows(values_only=True))
        self.assertIn(("Mayo 2026".lower(), 3, "sin separar", None),
                      [(str(f[0]).lower(),) + f[1:4] for f in filas if f[0]])


class Consultas(unittest.TestCase):
    """Lo que se sirve sin sesion pide solo empresas; las personas son RUC 10 con negocio."""

    def test_definicion_de_persona_con_negocio(self):
        self.assertIn("^(10|15|17)", db.PERSONA)
        self.assertIn("ruc LIKE '10%'", db.PERSONA_DNI)
        self.assertIn("CO[NM]", db.CON_NEGOCIO)
        self.assertIn(db.PERSONA, db.NEGOCIO_REAL_DESGLOSE)


class AccesoSinSesion(unittest.IsolatedAsyncioTestCase):
    async def test_sin_sesion_no_es_dueno(self):
        with mock.patch.object(distritos, "_socio", mock.AsyncMock(return_value=None)):
            self.assertFalse(await distritos.es_dueno(None, "150122"))

    async def test_admin_lo_ve_en_cualquier_distrito(self):
        socio = {"rol": "contador", "ubigeo": None, "persona_id": None, "admin": True}
        with mock.patch.object(distritos, "_socio", mock.AsyncMock(return_value=socio)):
            self.assertTrue(await distritos.es_dueno(None, "160108"))
            self.assertFalse(await distritos.es_dueno(None, "999999"))         # ni inventado

    async def test_sesion_sin_distrito_no_es_dueno(self):
        socio = {"rol": "contador", "ubigeo": None, "persona_id": None, "admin": False}
        with mock.patch.object(distritos, "_socio", mock.AsyncMock(return_value=socio)),              mock.patch.object(distritos, "acceso", mock.AsyncMock(return_value={"cupo": 0})):
            self.assertFalse(await distritos.es_dueno(None, "160108"))

    async def test_otro_distrito_no_es_dueno(self):
        socio = {"rol": "contador", "ubigeo": "150131", "persona_id": None}
        with mock.patch.object(distritos, "_socio", mock.AsyncMock(return_value=socio)), \
             mock.patch.object(distritos, "acceso", mock.AsyncMock(return_value={"cupo": 0})):
            self.assertFalse(await distritos.es_dueno(None, "150122"))
            self.assertTrue(await distritos.es_dueno(None, "150131"))


if __name__ == "__main__":
    unittest.main()
