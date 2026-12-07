"""Preguntas de catálogo: ¿existe la plaza Monterrey?"""

from unittest.mock import patch

import frappe
from frappe.tests.utils import FrappeTestCase

from fc_molduplastic_frappe_ia.molduplastic_ia import api
from fc_molduplastic_frappe_ia.molduplastic_ia.regiones import region_de
from fc_molduplastic_frappe_ia.molduplastic_ia.validate_spec import (
	SpecInvalida,
	validar_spec,
)

USUARIO_GNP = "pruebas.gnp@molduplastic.test"


class TestCatalogo(FrappeTestCase):
	def test_existe_la_plaza_de_una_ciudad(self):
		self.assertEqual(
			api._pide_catalogo("existe la plaza monterrey?"),
			("existe", "plaza", "monterrey"),
		)
		self.assertEqual(
			api._texto_catalogo("EXISTE_CATALOGO: plaza|monterrey"),
			"No hay una plaza llamada Monterrey; la plaza que corresponde a "
			"Monterrey es MTY (región Norte).",
		)

	def test_existe_la_plaza_por_codigo(self):
		self.assertEqual(
			api._texto_catalogo("EXISTE_CATALOGO: plaza|MTY"),
			"Sí, la plaza MTY existe (región Norte).",
		)

	def test_cual_es_la_plaza_de_una_ciudad(self):
		self.assertEqual(
			api._pide_catalogo("¿cuál es la plaza de Monterrey?"),
			("plaza_de", None, "monterrey"),
		)
		self.assertEqual(
			api._texto_catalogo("CATALOGO_PLAZA_DE: monterrey"),
			"La plaza de Monterrey es MTY (región Norte).",
		)

	def test_plazas_de_un_estado(self):
		self.assertEqual(
			api._texto_catalogo("CATALOGO_PLAZAS_DE: nuevo leon"),
			"En Nuevo León la plaza es MTY.",
		)

	def test_existe_taller_marca_submarca_estado_region(self):
		self.assertIn(
			"Sí, el taller CELLINI existe",
			api._texto_catalogo("EXISTE_CATALOGO: taller|CELLINI"),
		)
		self.assertIn(
			"Sí, la marca TESLA existe",
			api._texto_catalogo("EXISTE_CATALOGO: marca|Tesla"),
		)
		self.assertIn(
			"Sí, hay", api._texto_catalogo("EXISTE_CATALOGO: submarca|Versa")
		)
		self.assertIn(
			"(región Occidente)",
			api._texto_catalogo("EXISTE_CATALOGO: estado|Jalisco"),
		)
		self.assertIn(
			"Sí, la región Norte existe",
			api._texto_catalogo("EXISTE_CATALOGO: region|Norte"),
		)

	def test_una_marca_inexistente_lo_dice(self):
		texto = api._texto_catalogo("EXISTE_CATALOGO: marca|NOEXISTE")
		self.assertTrue(texto.startswith("No encontré esa marca"), texto)

	def test_lista_de_plazas(self):
		texto = api._texto_catalogo("CATALOGO_LISTA: plazas")
		self.assertIn("Hay 38 plazas", texto)
		self.assertIn("Norte: MTY", texto)

	def test_region_de_una_plaza(self):
		self.assertEqual(region_de("MTY"), "Norte")
		self.assertEqual(region_de("GDL"), "Occidente")
		self.assertEqual(
			api._texto_catalogo("REGION_DE: MTY"),
			"MTY está en la región Norte.",
		)

	def test_las_preguntas_de_datos_no_entran_al_catalogo(self):
		for pregunta in (
			"¿cuántas piezas hay en la plaza MTY?",
			"recolecciones por plaza en noviembre",
			"efectividad por plaza en septiembre",
			"piezas de la marca Nissan",
		):
			self.assertIsNone(api._pide_catalogo(pregunta), pregunta)

	def test_el_spec_es_respuesta_directa_y_valida(self):
		spec = api._spec_sin_modelo("existe la plaza monterrey?")
		self.assertEqual(
			spec, {"respuesta_directa": "EXISTE_CATALOGO: plaza|monterrey"}
		)
		self.assertEqual(
			validar_spec(spec),
			{"respuesta_directa": "EXISTE_CATALOGO: plaza|monterrey"},
		)

	def test_tokens_invalidos_se_rechazan(self):
		for token in (
			"EXISTE_CATALOGO: intruso|Monterrey",
			"EXISTE_CATALOGO: plaza|",
			"CATALOGO_PLAZA_DE: ",
			"CATALOGO_LISTA: talleres",
		):
			with self.assertRaises(SpecInvalida):
				validar_spec({"respuesta_directa": token})

	def test_ask_contesta_sin_tabla_ni_modelo(self):
		frappe.set_user(USUARIO_GNP)
		self.addCleanup(frappe.set_user, "Administrator")
		with patch.object(api, "generate_spec") as generar, \
			patch.object(api, "ejecutar") as ejecutar, \
			patch.object(api, "explain") as explicar:
			res = api.ask("existe la plaza monterrey?", universo="TODAS")
		self.assertTrue(res["ok"], res)
		self.assertTrue(res.get("sin_consulta"))
		self.assertIn("MTY", res["respuesta"])
		self.assertIn("Monterrey", res["respuesta"])
		self.assertIsNone(res.get("columnas"))
		generar.assert_not_called()
		ejecutar.assert_not_called()
		explicar.assert_not_called()

	def test_la_intencion_es_catalogo(self):
		self.assertEqual(
			api.intencion_de_pregunta("existe la plaza monterrey?"), "catalogo"
		)

	def test_un_valor_inexistente_en_una_dimension_se_indica(self):
		self.assertEqual(
			api._pide_valor_inexistente("piezas de la marca XYZ en septiembre"),
			("marca", "XYZ"),
		)
		self.assertEqual(
			api._pide_valor_inexistente("piezas del taller NOEXISTE en septiembre"),
			("taller", "NOEXISTE"),
		)
		self.assertEqual(
			api._pide_valor_inexistente("piezas de la plaza Monterrey en septiembre"),
			("plaza", "Monterrey"),
		)
		self.assertIn(
			"no encontré la marca",
			api._texto_valor_inexistente("marca", "XYZ").lower(),
		)
		self.assertIn(
			"MTY", api._texto_valor_inexistente("plaza", "Monterrey")
		)

	def test_los_valores_existentes_no_se_marcan(self):
		for pregunta in (
			"piezas de la marca Nissan en septiembre",
			"piezas del taller CELLINI en septiembre",
			"piezas de la plaza MTY en septiembre",
			"piezas de la submarca Versa en septiembre",
			"piezas de la parte FACIA en septiembre",
			"piezas del estado Jalisco en septiembre",
		):
			self.assertIsNone(api._pide_valor_inexistente(pregunta), pregunta)

	def test_las_frases_genericas_no_se_marcan(self):
		for pregunta in (
			"piezas por taller",
			"piezas del taller asignado",
			"talleres con más piezas",
			"estado de la recolección",
			"piezas con las columnas marca y modelo",
			"piezas modelo 2024",
		):
			self.assertIsNone(api._pide_valor_inexistente(pregunta), pregunta)

	def test_las_frases_de_ranking_no_se_confunden_con_valores(self):
		for pregunta in (
			"¿qué marcas tienen más siniestros en septiembre?",
			"partes más dañadas en septiembre",
			"¿qué tipo de pieza se recolecta menos?",
			"marcas de autos con más siniestros en septiembre",
			"¿qué talleres tienen más piezas?",
			"¿cuáles son las submarcas con más piezas?",
		):
			self.assertIsNone(api._pide_valor_inexistente(pregunta), pregunta)

	def test_el_spec_del_valor_inexistente_es_respuesta_directa(self):
		spec = api._spec_sin_modelo("piezas de la marca XYZ en septiembre")
		self.assertEqual(
			spec, {"respuesta_directa": "VALOR_INEXISTENTE: marca|XYZ"}
		)
		self.assertEqual(
			validar_spec(spec),
			{"respuesta_directa": "VALOR_INEXISTENTE: marca|XYZ"},
		)

	def test_ask_avisa_del_valor_inexistente_sin_tabla_ni_modelo(self):
		frappe.set_user(USUARIO_GNP)
		self.addCleanup(frappe.set_user, "Administrator")
		with patch.object(api, "generate_spec") as generar, \
			patch.object(api, "ejecutar") as ejecutar, \
			patch.object(api, "explain") as explicar:
			res = api.ask(
				"piezas de la marca XYZ en septiembre",
				periodo="personalizado", desde="2026-09-01", hasta="2026-09-30",
				universo="TODAS",
			)
		self.assertTrue(res["ok"], res)
		self.assertTrue(res.get("sin_consulta"))
		self.assertIn("No encontré la marca", res["respuesta"])
		self.assertIn("xyz", res["respuesta"].lower())
		self.assertIsNone(res.get("columnas"))
		generar.assert_not_called()
		ejecutar.assert_not_called()
		explicar.assert_not_called()
