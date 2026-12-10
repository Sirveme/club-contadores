import asyncio
import unittest
from datetime import datetime, timedelta, timezone
from decimal import Decimal

from app import pagook as K

UTC = timezone.utc
AHORA = datetime(2026, 12, 10, 15, 0, 0, tzinfo=UTC)


def pago(id_, nombre, monto=5.0, seg_atras=30, banco="yape"):
    return {"id": str(id_), "nombre": nombre, "monto": monto, "banco": banco,
            "hora": (AHORA - timedelta(seconds=seg_atras)).replace(tzinfo=None).isoformat()}   # PagoOK: UTC sin zona


class Nombres(unittest.TestCase):
    def test_yape_y_plin_del_mismo_titular(self):
        d = "Restuccia Eslava Duilio César"                      # lo que escribe el socio: Apellidos y Nombres
        self.assertTrue(K.nombres_coinciden(d, "Duilio Restuccia"))                       # Yape
        self.assertTrue(K.nombres_coinciden(d, "Duilio César Restuccia Eslava"))          # Plin
        self.assertTrue(K.nombres_coinciden(d, "DUILIO CESAR RESTUCCIA ESLAVA"))

    def test_sin_tildes_ni_mayusculas_y_orden_indistinto(self):
        self.assertTrue(K.nombres_coinciden("PÉREZ GARCÍA JUAN", "juan perez garcia"))
        self.assertTrue(K.nombres_coinciden("Juan Pérez García", "Pérez García, Juan"))
        self.assertTrue(K.nombres_coinciden("Torres Quispe María", "María Torres"))

    def test_iniciales_y_truncados(self):
        self.assertTrue(K.nombres_coinciden("Pérez García Juan Carlos", "Juan P."))
        self.assertTrue(K.nombres_coinciden("Pérez García Juan Carlos", "Juan Pere*"))

    def test_no_es_la_misma_persona(self):
        self.assertFalse(K.nombres_coinciden("Pérez García Juan", "Juan Torres"))
        self.assertFalse(K.nombres_coinciden("Pérez García Juan", "Luis Pérez"))
        self.assertFalse(K.nombres_coinciden("Pérez García Juan", "Juan"))              # un solo nombre no identifica
        self.assertFalse(K.nombres_coinciden("Juan", "Juan Pérez"))
        self.assertFalse(K.nombres_coinciden("", "Juan Pérez"))
        self.assertFalse(K.nombres_coinciden("Pérez García Juan", None))

    def test_cada_palabra_se_usa_una_vez(self):
        self.assertFalse(K.nombres_coinciden("Pérez Juan", "Juan Juan"))

    def test_particulas_no_cuentan(self):
        self.assertTrue(K.nombres_coinciden("De la Cruz Soto Ana", "Ana Cruz"))


class Eleccion(unittest.TestCase):
    M = Decimal("5.00")

    def test_un_pago_exacto_a_su_nombre(self):
        v, b = K.elegir([pago(1, "Duilio Restuccia")], monto=self.M, titular="Restuccia Eslava Duilio César", ahora=AHORA)
        self.assertEqual((v, [x["id"] for x in b]), ("uno", ["1"]))

    def test_monto_distinto_no_sirve(self):
        v, _ = K.elegir([pago(1, "Duilio Restuccia", monto=4.0), pago(2, "Duilio Restuccia", monto=5.5)],
                        monto=self.M, titular="Restuccia Eslava Duilio", ahora=AHORA)
        self.assertEqual(v, "ninguno")

    def test_fuera_de_la_ventana_no_sirve(self):
        v, _ = K.elegir([pago(1, "Duilio Restuccia", seg_atras=300)], monto=self.M, titular="Restuccia Duilio", ahora=AHORA)
        self.assertEqual(v, "ninguno")
        v, _ = K.elegir([pago(1, "Duilio Restuccia", seg_atras=100)], monto=self.M, titular="Restuccia Duilio", ahora=AHORA)
        self.assertEqual(v, "uno")                                       # 100 s: dentro de 120

    def test_otro_nombre_no_sirve(self):
        v, _ = K.elegir([pago(1, "Luis Torres")], monto=self.M, titular="Restuccia Duilio", ahora=AHORA)
        self.assertEqual(v, "ninguno")

    def test_dos_coincidencias_no_se_adivinan(self):
        v, b = K.elegir([pago(1, "Duilio Restuccia"), pago(2, "Duilio César Restuccia Eslava", banco="plin")],
                        monto=self.M, titular="Restuccia Eslava Duilio César", ahora=AHORA)
        self.assertEqual((v, len(b)), ("varios", 2))

    def test_una_transferencia_no_se_reclama_sola(self):
        v, _ = K.elegir([pago(1, "Duilio Restuccia", banco="BCP")], monto=self.M, titular="Restuccia Duilio", ahora=AHORA)
        self.assertEqual(v, "ninguno")

    def test_hora_futura_lejana_no_sirve(self):
        p = pago(1, "Duilio Restuccia", seg_atras=-600)
        v, _ = K.elegir([p], monto=self.M, titular="Restuccia Duilio", ahora=AHORA)
        self.assertEqual(v, "ninguno")


class Busqueda(unittest.TestCase):
    def correr(self, respuestas, **kw):
        llamadas = []

        async def listar_fn(monto, desde, hasta):
            llamadas.append((monto, desde, hasta))
            return respuestas.pop(0)

        async def dormir(_):
            pass
        r = asyncio.run(K.buscar(Decimal("5.00"), "Restuccia Duilio", ahora_fn=lambda: AHORA, dormir=dormir, listar_fn=listar_fn))
        return r, llamadas

    def test_reintenta_hasta_que_llega_el_aviso(self):
        r, llamadas = self.correr([{"ok": True, "pagos": []}, {"ok": True, "pagos": [pago(7, "Duilio Restuccia")]}])
        self.assertEqual((r[0], r[2], len(llamadas)), ("uno", "", 2))

    def test_sin_pago_tras_los_reintentos(self):
        r, llamadas = self.correr([{"ok": True, "pagos": []}] * K.REINTENTOS)
        self.assertEqual((r[0], len(llamadas)), ("ninguno", K.REINTENTOS))

    def test_sin_llave_no_reintenta(self):
        r, llamadas = self.correr([{"ok": False, "error": "sin_llave"}])
        self.assertEqual((r[0], r[2], len(llamadas)), ("ninguno", "sin_llave", 1))

    def test_pagook_caido_va_a_la_cola(self):
        r, _ = self.correr([{"ok": False, "error": "timeout"}] * K.REINTENTOS)
        self.assertEqual((r[0], r[2]), ("ninguno", "timeout"))

    def test_la_ventana_pedida_cubre_los_120_segundos(self):
        _, llamadas = self.correr([{"ok": True, "pagos": [pago(1, "Duilio Restuccia")]}])
        _, desde, hasta = llamadas[0]
        self.assertGreaterEqual((AHORA - desde).total_seconds(), K.VENTANA_SEG)


if __name__ == "__main__":
    unittest.main()
