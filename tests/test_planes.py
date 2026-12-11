"""Pruebas del armado del portal por planes (app/planes.py). Sin base de datos:
    venv\\Scripts\\python.exe -m unittest tests.test_planes -v
"""
import os
import sys
import unittest
from datetime import date

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.pop("DATABASE_URL", None)
os.environ["SIRE_ABIERTO"] = "1"
os.environ["VERIFICADOR_ABIERTO"] = "1"

from app import planes  # noqa: E402

ICONOS = {k: f"<{k}/>" for k in ("chart", "search", "pin", "shield", "grid", "inbox", "doc")}


def datos(**cfg):
    def h(plan, clave, orden, titulo, ben="b", nota="", boton="Abrir", imagen="", video=""):
        return {"plan_codigo": plan, "herramienta": clave, "orden": orden, "titulo": titulo, "beneficio": ben,
                "nota": nota, "boton": boton, "imagen": imagen, "video": video}

    def p(codigo, orden, precio, nombre="S/ {precio} al mes"):
        return {"codigo": codigo, "orden": orden, "nombre": nombre, "para_que": "pq", "precio_mensual": precio,
                "precio_anual": None, "titular": "T", "linea": "Buzón de {buzon_clientes}", "boton": "Activar por S/ {precio} al mes"}

    return {
        "planes": [p("gratis", 10, 0, "Gratis"), p("p5", 20, 5), p("p15", 30, 15), p("p55", 40, 55)],
        "limites": {"gratis": {"nn_distritos": 1}, "p5": {"nn_distritos": 2},
                    "p15": {"nn_distritos": 3, "buzon_clientes": 3}, "p55": {"nn_distritos": 6, "buzon_clientes": 15}},
        "herramientas": [
            h("gratis", "nn", 10, "Nuevos Negocios", boton="Ver mi distrito"),
            h("gratis", "ficha_ruc", 20, "Ficha RUC", boton="Instalar"),
            h("p5", "nn_distritos", 15, "NN en {nn_distritos} distritos", ben="Tu distrito y {nn_adicionales} más", boton="Elegir mis distritos"),
            h("p5", "verificador", 30, "Verificador"),
            h("p5", "sire", 40, "Conversor SIRE"),
            h("p15", "buzon", 50, "Buzón", ben="{buzon_clientes} clientes", boton=""),
            h("p55", "buzon", 50, "Buzón", ben="{buzon_clientes} clientes: toda tu cartera", boton=""),
            h("p55", "inventada", 60, "No existe en el código"),
        ],
        "config": {"whatsapp_club": "967317946", "oferta_texto": "Oferta", "oferta_hasta": "2026-12-25",
                   "ficha_ruc_url": "https://ejemplo.pe/ficha", "futuro_titulo": "Sumaremos", "futuro_linea": "L", **cfg},
        "respaldo": False,
    }


def portal(d, con_sesion=False, hoy=date(2026, 12, 8)):
    return planes.armar_portal(d, ICONOS, nn_url="/mi-distrito?t=x", con_sesion=con_sesion, entrar="/ingresar",
                               registro="/nuevos-negocios?ref=club", hoy=hoy)


def claves(plan):
    return [t["herramienta"] for t in plan["tarjetas"]]


class Escalera(unittest.TestCase):
    def setUp(self):
        planes.DISTRITOS_ABIERTO = False
        planes.BUZON_ABIERTO = True

    def test_cada_plan_incluye_lo_del_anterior(self):
        g, p5, p15, p55 = portal(datos())["planes"]
        self.assertEqual(claves(g), ["nn", "ficha_ruc"])
        self.assertEqual(claves(p5), ["nn", "ficha_ruc", "verificador", "sire"])
        self.assertEqual(claves(p15), ["nn", "ficha_ruc", "verificador", "sire", "buzon"])
        self.assertEqual(claves(p55), ["nn", "ficha_ruc", "verificador", "sire", "buzon"])

    def test_propias_y_heredadas(self):
        _, p5, p15, p55 = portal(datos())["planes"]
        self.assertEqual([t["herramienta"] for t in p5["tarjetas"] if t["propia"]], ["verificador", "sire"])
        self.assertEqual([t["herramienta"] for t in p15["tarjetas"] if t["propia"]], ["buzon"])
        self.assertEqual([t["herramienta"] for t in p55["tarjetas"] if t["propia"]], ["buzon"])   # reemplaza al de p15

    def test_los_textos_toman_las_cifras_de_los_limites(self):
        _, p5, p15, p55 = portal(datos())["planes"]
        self.assertEqual(p5["nombre"], "S/ 5 al mes")
        self.assertEqual(p15["boton"], "Activar por S/ 15 al mes")
        self.assertEqual(p15["linea"], "Buzón de 3")
        self.assertEqual(p55["linea"], "Buzón de 15")
        self.assertEqual(next(t for t in p15["tarjetas"] if t["herramienta"] == "buzon")["beneficio"], "3 clientes")
        self.assertEqual(next(t for t in p55["tarjetas"] if t["herramienta"] == "buzon")["beneficio"], "15 clientes: toda tu cartera")

    def test_cambiar_el_precio_en_la_base_cambia_el_portal(self):
        d = datos()
        d["planes"][1]["precio_mensual"] = 7.5
        p5 = portal(d)["planes"][1]
        self.assertEqual((p5["precio"], p5["boton"]), ("7.50", "Activar por S/ 7.50 al mes"))

    def test_limite_heredado(self):
        d = datos()
        self.assertEqual(planes.limites_de(d, "p5"), {"nn_distritos": 2})          # p5 no tiene buzon
        self.assertEqual(planes.limites_de(d, "p55")["buzon_clientes"], 15)
        del d["limites"]["p55"]["buzon_clientes"]
        self.assertEqual(planes.limites_de(d, "p55")["buzon_clientes"], 3)           # hereda el de p15


class SoloLoQueFunciona(unittest.TestCase):
    def setUp(self):
        planes.DISTRITOS_ABIERTO = False
        planes.BUZON_ABIERTO = True

    def test_lo_no_listo_no_aparece(self):
        todas = [c for pl in portal(datos())["planes"] for c in claves(pl)]
        self.assertNotIn("nn_distritos", todas)      # distritos adicionales: interruptor cerrado
        self.assertNotIn("inventada", todas)         # fila de la base que el codigo no conoce

    def test_distritos_aparecen_al_abrirse(self):
        planes.DISTRITOS_ABIERTO = True
        _, p5, _, p55 = portal(datos())["planes"]
        t = next(t for t in p5["tarjetas"] if t["herramienta"] == "nn_distritos")
        self.assertEqual((t["titulo"], t["beneficio"]), ("NN en 2 distritos", "Tu distrito y 1 más"))
        t = next(t for t in p55["tarjetas"] if t["herramienta"] == "nn_distritos")
        self.assertEqual((t["titulo"], t["beneficio"]), ("NN en 6 distritos", "Tu distrito y 5 más"))
        self.assertEqual((t["boton"], t["url"]), ("Elegir mis distritos", "/ingresar"))    # sin sesion pasa por el ingreso
        t = next(t for t in portal(datos(), con_sesion=True)["planes"][1]["tarjetas"] if t["herramienta"] == "nn_distritos")
        self.assertEqual(t["url"], "/mis-distritos")

    def test_distritos_no_aparecen_sin_su_tabla(self):
        planes.DISTRITOS_ABIERTO = True
        todas = [c for pl in portal(datos(_distritos="0"))["planes"] for c in claves(pl)]
        self.assertNotIn("nn_distritos", todas)      # falta ejecutar alter_v20: la herramienta no se ofrece

    def test_ficha_ruc_solo_con_enlace_de_instalacion(self):
        self.assertNotIn("ficha_ruc", claves(portal(datos(ficha_ruc_url=""))["planes"][0]))
        self.assertNotIn("ficha_ruc", claves(portal(datos(ficha_ruc_url="javascript:alert(1)"))["planes"][0]))
        t = portal(datos())["planes"][0]["tarjetas"][1]
        self.assertEqual((t["boton"], t["url"], t["externa"]), ("Instalar", "https://ejemplo.pe/ficha", True))

    def test_buzon_cerrado_no_aparece(self):
        planes.BUZON_ABIERTO = False
        self.assertNotIn("buzon", claves(portal(datos())["planes"][2]))


class BotonesYOferta(unittest.TestCase):
    def setUp(self):
        planes.DISTRITOS_ABIERTO = False
        planes.BUZON_ABIERTO = True

    def test_boton_gratis_registro_o_mi_distrito(self):
        self.assertEqual(portal(datos())["planes"][0]["destino"], "/nuevos-negocios?ref=club")
        self.assertEqual(portal(datos(), con_sesion=True)["planes"][0]["destino"], "/mi-distrito?t=x")

    def test_boton_de_pago_va_al_whatsapp_de_la_base(self):
        p5 = portal(datos())["planes"][1]
        self.assertTrue(p5["destino"].startswith("https://wa.me/51967317946?text="))
        self.assertIn("S/%205%20al%20mes", p5["destino"])
        self.assertEqual(portal(datos(whatsapp_club=""))["planes"][1]["destino"], "")     # sin numero: sin boton

    def test_nuevos_negocios_pide_cuenta(self):
        t = portal(datos())["planes"][0]["tarjetas"][0]
        self.assertEqual((t["url"], t["boton"]), ("/ingresar", "Ver mi distrito"))   # mismo texto; pasa por el ingreso
        t = portal(datos(), con_sesion=True)["planes"][0]["tarjetas"][0]
        self.assertEqual((t["url"], t["boton"]), ("/mi-distrito?t=x", "Ver mi distrito"))

    def test_oferta_se_oculta_pasada_su_fecha(self):
        self.assertEqual(portal(datos(), hoy=date(2026, 12, 25))["oferta"], "Oferta")     # el ultimo dia aun se ve
        self.assertEqual(portal(datos(), hoy=date(2026, 12, 26))["oferta"], "")
        self.assertEqual(portal(datos(oferta_texto=""))["oferta"], "")

    def test_oferta_por_plan_con_su_precio_y_nunca_en_gratis(self):
        po = portal(datos(oferta_texto="A solo S/ {precio} si entras hasta el 31 de diciembre"))
        por_plan = {p["codigo"]: p["oferta"] for p in po["planes"]}
        self.assertEqual(por_plan["gratis"], "")
        for p in po["planes"]:
            if p["de_pago"]:
                self.assertEqual(p["oferta"], f"A solo S/ {p['precio']} si entras hasta el 31 de diciembre")
        po = portal(datos(oferta_texto="A solo S/ {precio}"), hoy=date(2026, 12, 26))
        self.assertTrue(all(p["oferta"] == "" for p in po["planes"]))                    # pasada la fecha, en ninguno

    def test_seccion_de_lo_que_viene(self):
        self.assertEqual(portal(datos())["futuro"], {"titulo": "Sumaremos", "linea": "L"})
        self.assertIsNone(portal(datos(futuro_titulo=""))["futuro"])


class ImagenYVideo(unittest.TestCase):
    def setUp(self):
        planes.DISTRITOS_ABIERTO = False

    def _verificador(self, imagen="", video=""):
        d = datos()
        fila = next(h for h in d["herramientas"] if h["herramienta"] == "verificador")
        fila.update(imagen=imagen, video=video)
        return next(t for t in portal(d)["planes"][1]["tarjetas"] if t["herramienta"] == "verificador")

    def test_vacios_no_dejan_espacio(self):
        t = self._verificador()
        self.assertEqual((t["imagen"], t["video"], t["video_enlace"]), ("", "", ""))

    def test_imagen_y_video_propios(self):
        t = self._verificador("/static/img/verificador.png", "/static/video/verificador.mp4")
        self.assertEqual((t["imagen"], t["video"], t["video_enlace"]),
                         ("/static/img/verificador.png", "/static/video/verificador.mp4", ""))

    def test_video_externo_va_como_enlace(self):
        t = self._verificador(video="https://www.youtube.com/watch?v=abc")
        self.assertEqual((t["video"], t["video_enlace"]), ("", "https://www.youtube.com/watch?v=abc"))

    def test_rutas_peligrosas_se_descartan(self):
        for malo in ("javascript:alert(1)", "data:text/html,x", "//otro.sitio/x.png", "http://sin-https.pe/x.png", 'x" onerror="y'):
            t = self._verificador(imagen=malo, video=malo)
            self.assertEqual((t["imagen"], t["video"], t["video_enlace"]), ("", "", ""), malo)


class Respaldo(unittest.TestCase):
    def test_sin_base_solo_lo_gratuito_y_sin_precios(self):
        po = portal(planes.RESPALDO)
        self.assertEqual([p["codigo"] for p in po["planes"]], ["gratis"])
        self.assertEqual(claves(po["planes"][0]), ["nn"])
        self.assertEqual((po["oferta"], po["futuro"], po["respaldo"]), ("", None, True))


if __name__ == "__main__":
    unittest.main()
