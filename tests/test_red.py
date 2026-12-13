"""La IP de la persona (app/red.py): X-Real-IP de Railway, CF-Connecting-IP solo si el pedido vino de Cloudflare,
y nunca X-Forwarded-For."""
import unittest
from types import SimpleNamespace

from app import red


def pedido(cabeceras: dict, conexion: str | None = "127.0.0.1"):
    return SimpleNamespace(headers={k.lower(): v for k, v in cabeceras.items()},
                           client=SimpleNamespace(host=conexion) if conexion else None)


class IpDe(unittest.TestCase):
    def test_x_real_ip_es_la_que_vale(self):
        self.assertEqual(red.ip_de("200.48.1.9", None, "10.0.0.5"), "200.48.1.9")

    def test_sin_x_real_ip_vale_la_conexion_local_o_publica(self):
        self.assertEqual(red.ip_de(None, None, "127.0.0.1"), "127.0.0.1")
        self.assertEqual(red.ip_de("", None, "200.48.1.9"), "200.48.1.9")

    def test_sin_x_real_ip_y_conexion_de_red_interna_no_hay_ip(self):
        for interna in ("10.0.0.5", "100.64.0.3", "192.168.1.1", "fd12::1"):
            self.assertIsNone(red.ip_de(None, None, interna), interna)

    def test_basura_no_es_una_ip(self):
        self.assertIsNone(red.ip_de("no-soy-ip", None, "testclient"))
        self.assertEqual(red.ip_de("1.2.3.4, 5.6.7.8", None, "127.0.0.1"), "127.0.0.1")   # una lista no es una IP

    def test_cf_connecting_ip_solo_si_el_pedido_vino_de_cloudflare(self):
        self.assertEqual(red.ip_de("172.64.0.10", "190.40.1.1", "10.0.0.5"), "190.40.1.1")
        self.assertEqual(red.ip_de("2606:4700::1", "2800:200::7", "10.0.0.5"), "2800:200::7")
        self.assertEqual(red.ip_de("200.48.1.9", "190.40.1.1", "10.0.0.5"), "200.48.1.9")    # directo a Railway: inventada
        self.assertEqual(red.ip_de(None, "190.40.1.1", "127.0.0.1"), "127.0.0.1")

    def test_cloudflare_sin_cabecera_o_con_basura_cuenta_la_de_cloudflare(self):
        self.assertEqual(red.ip_de("172.64.0.10", None, "10.0.0.5"), "172.64.0.10")
        self.assertEqual(red.ip_de("172.64.0.10", "x", "10.0.0.5"), "172.64.0.10")

    def test_rangos_de_cloudflare(self):
        import ipaddress
        self.assertTrue(red.es_cloudflare(ipaddress.ip_address("104.16.0.1")))
        self.assertTrue(red.es_cloudflare(ipaddress.ip_address("2a06:98c0::1")))
        self.assertFalse(red.es_cloudflare(ipaddress.ip_address("8.8.8.8")))
        self.assertEqual(len(red.CLOUDFLARE), 22)


class IpCliente(unittest.TestCase):
    def test_x_forwarded_for_no_se_lee_nunca(self):
        self.assertEqual(red.ip_cliente(pedido({"X-Forwarded-For": "9.9.9.9"})), "127.0.0.1")
        self.assertEqual(red.ip_cliente(pedido({"X-Forwarded-For": "9.9.9.9", "X-Real-IP": "200.48.1.9"})), "200.48.1.9")

    def test_sin_conexion_ni_cabeceras(self):
        self.assertIsNone(red.ip_cliente(pedido({}, conexion=None)))

    def test_club_y_main_usan_la_misma(self):
        from app import club
        import app.main as m
        p = pedido({"X-Forwarded-For": "9.9.9.9", "X-Real-IP": "200.48.1.9"})
        self.assertEqual((club._client_ip(p), m._client_ip(p)), ("200.48.1.9", "200.48.1.9"))
        self.assertEqual((club._client_ip(pedido({}, "10.0.0.5")), m._client_ip(pedido({}, "10.0.0.5"))), (None, ""))


if __name__ == "__main__":
    unittest.main()
