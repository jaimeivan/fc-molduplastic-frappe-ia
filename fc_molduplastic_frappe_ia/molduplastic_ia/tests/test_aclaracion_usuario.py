"""Aclaraciones en lenguaje natural ligadas a la interpretación reconocida."""

from unittest.mock import patch

import frappe
from frappe.tests.utils import FrappeTestCase

from fc_molduplastic_frappe_ia.molduplastic_ia import (
	aclaracion_usuario,
	api,
)

JERGA = (
	"medida",
	"dimensión",
	"filtro",
	"catálogo",
	"métrica",
	"estructura",
	"grano",
	"semántic",
)


class TestAclaracionUsuario(FrappeTestCase):
	def setUp(self):
		frappe.set_user("Administrator")
		self.addCleanup(frappe.set_user, "Administrator")

	def test_mensaje_usa_lo_entendido_y_los_terminos_no_ubicados(self):
		q = "cuales es la cantidad de piezas autorizadas a cambio por origen"
		with patch.object(api, "generate_spec") as generar, \
			patch.object(api, "ejecutar") as ejecutar, \
			patch.object(
				api,
				"_llamada_normalizacion_lexica",
				side_effect=RuntimeError("sin modelo"),
			):
			res = api.ask(q, universo="TODAS")
		self.assertTrue(res.get("ok"), res)
		self.assertEqual(res.get("sugerencias_modo"), "Aclaración")
		texto = res["respuesta"]
		self.assertIn("Entendí que quieres contar piezas.", texto)
		self.assertIn("No sé cómo aplicar «autorizadas» y «cambio» a esa consulta.", texto)
		for termino in JERGA:
			self.assertNotIn(termino, texto.lower(), termino)
		chips = res.get("preguntas_sugeridas") or []
		self.assertIn("¿Cuántas piezas hay?", chips)
		self.assertIn("¿Cuántas piezas recolectadas hay?", chips)
		self.assertIsNone(res.get("columnas"))
		self.assertIsNone(res.get("filas"))
		generar.assert_not_called()
		ejecutar.assert_not_called()

	def test_resumen_incluye_detalle_y_fechas_reconocidos(self):
		des = {
			"medida": "ingresadas",
			"agrupacion": ["pais"],
			"periodo": {"tipo": "mes", "texto": "septiembre"},
		}
		texto = aclaracion_usuario.mensaje_consulta_sin_sentido(
			["autorizadas"], des,
		)
		self.assertTrue(
			texto.startswith(
				"Entendí que quieres contar piezas con detalle por país de origen en septiembre."
			),
			texto,
		)
		self.assertIn("No sé cómo aplicar «autorizadas» a esa consulta.", texto)
		for termino in JERGA:
			self.assertNotIn(termino, texto.lower(), termino)

	def test_guia_compartida_sin_jerga(self):
		guia = aclaracion_usuario.GUIA_ACLARACION
		self.assertEqual(api.GUIA_ACLARACION, guia)
		self.assertIn("qué quieres saber", guia)
		self.assertIn("cómo quieres agruparlo", guia)
		self.assertIn("fechas", guia)
		for termino in JERGA:
			self.assertNotIn(termino, guia.lower(), termino)

	def test_opciones_no_ofrecen_un_tema_ajeno(self):
		des = {"medida": "piezas"}
		sugerencia = aclaracion_usuario.sugerencia_desde_descomposicion(des)
		alternativa = aclaracion_usuario.alternativa_para_interpretacion(
			des, sugerencia,
		)
		self.assertEqual(sugerencia, "¿Cuántas piezas hay?")
		self.assertNotIn("efectividad", alternativa.lower())
