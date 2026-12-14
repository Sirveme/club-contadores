"""Pruebas de la espera tras «Ya pagué» (app/pagos.py): la ventana se cuenta desde el primer aviso y con la hora real
del pago, nombres enmascarados por Yape, montos de prueba y «Ya pagué» repetido. Sin base de datos ni red:
    venv\\Scripts\\python.exe -m unittest tests.test_espera -v
"""
import asyncio
import os
import sys
import unittest
from datetime import datetime, timedelta, timezone
from decimal import Decimal

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.pop("DATABASE_URL", None)

from app import pagook, pagos  # noqa: E402

UTC = timezone.utc
AVISO = datetime(2026, 12, 14, 15, 0, 0, tzinfo=UTC)          # el instante del primer «Ya pagué»
S5 = Decimal("5.00")
TITULAR = "Torres Quispe María"


def pago(id_, nombre, seg=-30, monto=5.0, banco="yape"):
    """Un pago como lo entrega PagoOK. `seg`: segundos respecto del aviso (negativo = pagó antes de avisar).
    `hora` es la hora REAL del pago (la del celular), en UTC sin zona."""
    return {"id": str(id_), "nombre": nombre, "monto": monto, "banco": banco,
            "hora": (AVISO + timedelta(seconds=seg)).replace(tzinfo=None).isoformat()}


def elegir(lista, titular=TITULAR, monto=S5):
    v, b = pagos.elegir_pago(lista, monto=monto, titular=titular, aviso=AVISO)
    return v, [x["id"] for x in b]


class Base(unittest.TestCase):
    def setUp(self):
        self._antes = (pagos.CONFIRMA_SEG, pagos.DESFASE_SEG, pagook.VENTANA_SEG)
        pagos.CONFIRMA_SEG, pagos.DESFASE_SEG, pagook.VENTANA_SEG = 180, 60, 120

    def tearDown(self):
        pagos.CONFIRMA_SEG, pagos.DESFASE_SEG, pagook.VENTANA_SEG = self._antes


class Ventana(Base):
    def test_va_de_120_s_antes_del_aviso_al_final_de_la_espera_con_holgura(self):
        desde, hasta = pagos.ventana_pago(AVISO)
        self.assertEqual((AVISO - desde).total_seconds(), 120 + 60)
        self.assertEqual((hasta - AVISO).total_seconds(), 180 + 60)

    def test_pago_tardio_vale_por_su_hora_real_no_por_cuando_llega(self):
        # Pagó 30 s antes de avisar; el celular lo entregó al servidor 2 minutos y medio después.
        tardio = [pago(1, "Maria Torres", seg=-30)]
        self.assertEqual(elegir(tardio), ("uno", ["1"]))
        # Con la regla anterior (120 s hacia atrás desde el momento de CADA búsqueda) ese mismo pago ya no entraba:
        v, _ = pagook.elegir(tardio, monto=S5, titular=TITULAR, ahora=AVISO + timedelta(seconds=150))
        self.assertEqual(v, "ninguno")

    def test_limites_hacia_atras(self):
        self.assertEqual(elegir([pago(1, "Maria Torres", seg=-119)])[0], "uno")       # dentro de los 120 s
        self.assertEqual(elegir([pago(1, "Maria Torres", seg=-170)])[0], "uno")       # reloj del celular 50 s atrasado
        self.assertEqual(elegir([pago(1, "Maria Torres", seg=-181)])[0], "ninguno")
        self.assertEqual(elegir([pago(1, "Maria Torres", seg=-240)])[0], "ninguno")   # pagó 4 minutos antes de avisar

    def test_limites_hacia_adelante(self):
        self.assertEqual(elegir([pago(1, "Maria Torres", seg=100)])[0], "uno")        # avisó y pagó enseguida
        self.assertEqual(elegir([pago(1, "Maria Torres", seg=239)])[0], "uno")
        self.assertEqual(elegir([pago(1, "Maria Torres", seg=241)])[0], "ninguno")    # pasada la espera

    def test_dos_pagos_iguales_no_se_adivinan(self):
        self.assertEqual(elegir([pago(1, "Maria Torres"), pago(2, "María Torres Quispe", banco="plin", seg=40)]), ("varios", ["1", "2"]))

    def test_sin_espera_queda_la_ventana_de_siempre(self):
        pagos.CONFIRMA_SEG = 0
        desde, hasta = pagos.ventana_pago(AVISO)
        self.assertEqual(((AVISO - desde).total_seconds(), (hasta - AVISO).total_seconds()), (180, 60))


class NombresEnmascarados(Base):
    def test_yape_enmascara_el_apellido(self):
        self.assertEqual(elegir([pago(1, "Maria Tor*")])[0], "uno")
        self.assertEqual(elegir([pago(1, "MARIA TOR*")])[0], "uno")
        self.assertEqual(elegir([pago(1, "Juan Per*")], titular="Pérez García Juan")[0], "uno")
        self.assertEqual(elegir([pago(1, "Juan Per*")], titular="juan perez")[0], "uno")
        self.assertEqual(elegir([pago(1, "Maria Tor*")], titular="Maria Tor*")[0], "uno")        # lo copió tal cual lo ve

    def test_plin_trae_el_nombre_completo(self):
        self.assertEqual(elegir([pago(1, "MARÍA TORRES QUISPE", banco="plin")])[0], "uno")
        self.assertEqual(elegir([pago(1, "maria torres quispe", banco="plin")], titular="TORRES QUISPE MARIA")[0], "uno")

    def test_el_prefijo_tiene_que_ser_de_esa_persona(self):
        self.assertEqual(elegir([pago(1, "Maria Tor*")], titular="Tello Quispe María")[0], "ninguno")
        self.assertEqual(elegir([pago(1, "Mario Tor*")])[0], "ninguno")                           # otro nombre de pila
        self.assertEqual(elegir([pago(1, "Juan Per*")])[0], "ninguno")
        self.assertEqual(elegir([pago(1, "Maria*")])[0], "ninguno")                               # una sola palabra no identifica


class MontosDePrueba(Base):
    def test_de_1_06_a_1_20_no_coinciden_con_ningun_plan(self):
        raros = [pago(100 + c, "Maria Torres", monto=c / 100) for c in range(106, 121)]
        for plan in ("5.00", "15.00", "55.00", "50.00", "150.00", "550.00", "45.00", "13.00"):
            self.assertEqual(elegir(raros, monto=Decimal(plan)), ("ninguno", []), plan)

    def test_el_monto_tiene_que_ser_exacto(self):
        self.assertEqual(elegir([pago(1, "Maria Torres", monto=4.99), pago(2, "Maria Torres", monto=5.01)])[0], "ninguno")
        self.assertEqual(elegir([pago(1, "Maria Torres", monto=5.0)], monto=Decimal("13.00"))[0], "ninguno")   # plan con extras

    def test_a_pagook_solo_se_le_pide_el_monto_del_aviso(self):
        pedidos = []

        async def listar(monto, desde, hasta, cliente=None):
            pedidos.append((monto, desde, hasta))
            return {"ok": True, "pagos": [pago(1, "Maria Torres", monto=1.1), pago(2, "Maria Tor*", seg=-20)]}

        async def sin_usar(lista):
            return lista

        orig = (pagook.listar, pagos._sin_usar)
        pagook.listar, pagos._sin_usar = listar, sin_usar
        try:
            sol = {"id": 1, "monto": S5, "pagador": TITULAR, "creado_en": AVISO}
            v, b, motivo = asyncio.run(pagos.buscar_pago(sol))
        finally:
            pagook.listar, pagos._sin_usar = orig
        self.assertEqual((v, [x["id"] for x in b], motivo), ("uno", ["2"], ""))
        self.assertEqual(pedidos, [(S5, AVISO - timedelta(seconds=180), AVISO + timedelta(seconds=240))])

    def test_pagook_caido_se_sigue_esperando(self):
        async def listar(monto, desde, hasta, cliente=None):
            return {"ok": False, "error": "timeout"}

        orig = pagook.listar
        pagook.listar = listar
        try:
            r = asyncio.run(pagos.buscar_pago({"id": 1, "monto": S5, "pagador": TITULAR, "creado_en": AVISO}))
        finally:
            pagook.listar = orig
        self.assertEqual(r, ("ninguno", [], "timeout"))


class Espera(Base):
    def sol(self, **k):
        return {"estado": "pendiente", "creado_en": AVISO, "resuelto_en": None, "resuelto_por": None,
                "plan_codigo": "p5", "meses": 1, "monto": S5, **k}

    def test_dura_tres_minutos_desde_el_primer_aviso(self):
        self.assertTrue(pagos.en_espera(self.sol(), AVISO + timedelta(seconds=1), True))
        self.assertTrue(pagos.en_espera(self.sol(), AVISO + timedelta(seconds=179), True))
        self.assertFalse(pagos.en_espera(self.sol(), AVISO + timedelta(seconds=180), True))     # pasa a la cola manual

    def test_sin_cobro_automatico_no_hay_espera(self):
        self.assertFalse(pagos.en_espera(self.sol(), AVISO + timedelta(seconds=1), False))
        pagos.CONFIRMA_SEG = 0
        self.assertFalse(pagos.en_espera(self.sol(), AVISO + timedelta(seconds=1), True))

    def test_solo_un_aviso_pendiente_espera(self):
        self.assertFalse(pagos.en_espera(self.sol(estado="activado"), AVISO + timedelta(seconds=1), True))
        self.assertFalse(pagos.en_espera(None, AVISO, True))

    def test_cuanto_falta_y_como_se_dice(self):
        self.assertEqual(pagos.falta_seg(self.sol(), AVISO + timedelta(seconds=10)), 170)
        self.assertEqual(pagos.falta_seg(self.sol(), AVISO + timedelta(seconds=500)), 0)
        self.assertEqual(pagos.plazo_txt(), "3 minutos")
        pagos.CONFIRMA_SEG = 60
        self.assertEqual(pagos.plazo_txt(), "1 minuto")

    def test_textos_de_la_espera(self):
        t = pagos.TX
        self.assertEqual(t["espera_titulo"], "Estamos confirmando tu pago…")
        self.assertEqual(t["espera_linea"].format(plazo=pagos.plazo_txt(), plan="Club S/ 5"),
                         "Puede tardar hasta 3 minutos. Deja esta página abierta: apenas lo ubiquemos, tu plan Club S/ 5 queda activo.")
        self.assertEqual(t["espera_nota"], "Si pasa ese tiempo y no lo ubicamos, lo verificamos nosotros. No pagues otra vez.")
        self.assertEqual(t["despues_espera"].format(plazo=pagos.plazo_txt()),
                         "Tu plan se activa apenas confirmemos tu pago; puede tardar hasta 3 minutos. Si no lo ubicamos, lo verificamos nosotros.")


class Repetido(Base):
    def activado(self, **k):
        return {"estado": "activado", "resuelto_en": AVISO, "resuelto_por": None, "plan_codigo": "p5", "meses": 1,
                "monto": S5, **k}

    def test_el_mismo_ya_pague_justo_despues_de_activarse(self):
        self.assertTrue(pagos.repetido(self.activado(), "p5", 1, Decimal("5"), AVISO + timedelta(seconds=20)))

    def test_otro_plan_otros_meses_u_otro_monto_es_un_pago_nuevo(self):
        ahora = AVISO + timedelta(seconds=20)
        self.assertFalse(pagos.repetido(self.activado(), "p15", 1, Decimal("15"), ahora))
        self.assertFalse(pagos.repetido(self.activado(), "p5", 11, Decimal("45"), ahora))        # «Completa tu año»
        self.assertFalse(pagos.repetido(self.activado(), "p5", 1, Decimal("13"), ahora))         # ahora con extras

    def test_pasados_los_tres_minutos_ya_es_otro_aviso(self):
        self.assertFalse(pagos.repetido(self.activado(), "p5", 1, S5, AVISO + timedelta(seconds=181)))

    def test_lo_que_activo_el_administrador_no_cuenta(self):
        self.assertFalse(pagos.repetido(self.activado(resuelto_por="x"), "p5", 1, S5, AVISO + timedelta(seconds=20)))
        self.assertFalse(pagos.repetido(None, "p5", 1, S5, AVISO))
        self.assertFalse(pagos.repetido({**self.activado(), "estado": "pendiente"}, "p5", 1, S5, AVISO))


if __name__ == "__main__":
    unittest.main()
