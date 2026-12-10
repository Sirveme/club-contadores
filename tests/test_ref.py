import unittest
from types import SimpleNamespace

from app import club


def req(cookie=None):
    return SimpleNamespace(cookies={club.COOKIE_REF: cookie} if cookie else {})


class Ref(unittest.TestCase):
    def test_ref_de_campana(self):
        self.assertEqual(club.ref_valido("ccpl"), "ccpl")
        self.assertEqual(club.ref_valido(" CCPL "), "ccpl")
        self.assertEqual(club.ref_valido("ficha-ruc"), "ficha-ruc")

    def test_ref_propio_o_raro_no_cuenta(self):
        for v in ("club", "nuevos-negocios", "", None, "x", "<script>", "a" * 41, "ccpl;drop"):
            self.assertEqual(club.ref_valido(v), "", v)

    def test_origen_del_registro(self):
        self.assertEqual(club.ref_de(req("ccpl"), "club"), "ccpl")          # el formulario trae el ref propio: vale la cookie
        self.assertEqual(club.ref_de(req("ccpl"), "asamblea"), "asamblea")  # el formulario trae una campana: vale esa
        self.assertEqual(club.ref_de(req(), ""), None)
        self.assertEqual(club.ref_de(req("<x>"), None), None)


if __name__ == "__main__":
    unittest.main()
