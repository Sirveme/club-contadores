"""Tope de intentos por IP y por documento (app/intentos.py) y la regla de los DNI reservados."""
import unittest
from unittest import mock

from app import identidad, intentos


class Reloj:
    def __init__(self):
        self.t = 1000.0

    def __call__(self):
        return self.t


class TopeDeIntentos(unittest.TestCase):
    def setUp(self):
        self.r = Reloj()

    def test_se_llena_al_llegar_al_maximo_y_no_antes(self):
        t = intentos.Tope(3, reloj=self.r)
        for _ in range(2):
            t.anotar("a")
        self.assertFalse(t.lleno("a"))
        t.anotar("a")
        self.assertTrue(t.lleno("a"))
        self.assertFalse(t.lleno("b"))

    def test_la_ventana_se_mueve(self):
        t = intentos.Tope(2, ventana_s=900, reloj=self.r)
        t.anotar("a"); self.r.t += 600; t.anotar("a")
        self.assertTrue(t.lleno("a"))
        self.r.t += 299
        self.assertTrue(t.lleno("a"))
        self.r.t += 1                                     # el primero cumplio 15 minutos
        self.assertFalse(t.lleno("a"))
        self.r.t += 600
        self.assertFalse(t.lleno("a"))
        self.assertEqual(t._t, {})                        # sin intentos vivos no queda nada guardado

    def test_sin_clave_no_cuenta(self):
        t = intentos.Tope(1, reloj=self.r)
        t.anotar(None); t.anotar("")
        self.assertFalse(t.lleno(None))
        self.assertEqual(t._t, {})

    def test_memoria_acotada(self):
        t = intentos.Tope(5, reloj=self.r)
        with mock.patch.object(intentos, "MAX_CLAVES", 100):
            for i in range(100):
                t.anotar(f"vieja{i}")
            self.r.t += 901
            t.anotar("nueva")                             # las 100 ya vencieron: se sueltan
            self.assertEqual(list(t._t), ["nueva"])
            for i in range(300):
                self.r.t += 1
                t.anotar(f"k{i}")
            self.assertLessEqual(len(t._t), 100)
            self.assertIn("k299", t._t)                   # las recientes se conservan

    def test_puerta_por_ip_o_por_documento(self):
        p = intentos.Puerta(por_ip=3, por_doc=2, reloj=self.r)
        p.anotar("1.1.1.1", "11111111"); p.anotar("2.2.2.2", "11111111")
        self.assertTrue(p.llena("3.3.3.3", "11111111"))           # otra IP no salva al documento
        self.assertFalse(p.llena("1.1.1.1", "22222222"))
        p.anotar("1.1.1.1", "22222222"); p.anotar("1.1.1.1", "33333333")
        self.assertTrue(p.llena("1.1.1.1", "44444444"))           # otro documento no salva a la IP
        self.assertFalse(p.llena(None, "44444444"))               # sin IP confiable solo manda el documento
        p.vaciar()
        self.assertFalse(p.llena("1.1.1.1", "11111111"))

    def test_topes_configurados(self):
        self.assertEqual((intentos.REGISTRO.ip.maximo, intentos.REGISTRO.doc.maximo), (30, 5))
        self.assertEqual((intentos.REINGRESO.ip.maximo, intentos.REINGRESO.doc.maximo), (10, 5))
        self.assertEqual(intentos.REGISTRO.doc.ventana_s, 900)

    def test_mensaje_claro(self):
        m = intentos.mensaje("967317946")
        self.assertEqual(m, "Hiciste varios intentos seguidos. Espera 15 minutos y vuelve a intentarlo, o escríbenos al 967 317 946.")
        self.assertEqual(intentos.mensaje(""), "Hiciste varios intentos seguidos. Espera 15 minutos y vuelve a intentarlo.")


class DniReservado(unittest.TestCase):
    def test_solo_los_de_admin_dni(self):
        with mock.patch.object(identidad, "ADMIN_DNI", {"12345678"}):
            self.assertTrue(identidad._dni_reservado("12345678"))
            self.assertFalse(identidad._dni_reservado("87654321"))
        with mock.patch.object(identidad, "ADMIN_DNI", set()):
            self.assertFalse(identidad._dni_reservado("12345678"))

    def test_respuesta_neutra(self):
        import json
        r = identidad._sin_registro("la prueba")
        cuerpo = json.loads(r.body)
        self.assertEqual(r.status_code, 403)
        self.assertEqual(cuerpo, {"ok": False, "error": "No pudimos completar tu registro. Escríbenos al 967 317 946."})


if __name__ == "__main__":
    unittest.main()
