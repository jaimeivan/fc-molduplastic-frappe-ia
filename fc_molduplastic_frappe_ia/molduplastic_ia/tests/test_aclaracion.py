"""Bloque 5: preguntar cuando una mención admite dos lecturas válidas."""

import copy
from unittest.mock import patch

import frappe
from frappe.tests.utils import FrappeTestCase

from fc_molduplastic_frappe_ia.molduplastic_ia import api

USUARIO_GNP = "pruebas.gnp@molduplastic.test"
SPEC_OK = {
	"doctype": "Pieza",
	"fields": [],
	"filters": {},
	"aggregations": [{"func": "count", "field": "*", "alias": "piezas"}],
	"group_by": [],
	"order_by": [],
	"limit": 1,
	"render_chart": None,
	"out_of_scope": False,
}
INFO = {
	"proveedor": "DeepSeek",
	"modelo": "deepseek-chat",
	"prompt": "p",
	"respuesta": "r",
	"tokens_entrada": 10,
	"tokens_salida": 20,
	"latencia_ms": 100,
	"costo_estimado_usd": 0.0,
	"es_fallback": False,
	"motivo_fallback": "",
}


class TestAclaracion(FrappeTestCase):
	def test_leon_admite_submarca_plaza_y_ciudad(self):
		aclaracion = api._aclaracion_necesaria("piezas de León en septiembre")
		self.assertIsNotNone(aclaracion)
		self.assertEqual(aclaracion["mencion"].lower(), "leon")
		self.assertEqual(len(aclaracion["opciones"]), 3)
		texto = " ".join(aclaracion["opciones"]).lower()
		self.assertIn("submarca", texto)
		self.assertIn("plaza", texto)
		self.assertIn("estado guanajuato", texto)
		self.assertTrue(
			all(o.startswith("¿") and o.endswith("?") for o in aclaracion["opciones"])
		)

	def test_la_dimension_explicita_no_pregunta(self):
		for pregunta in (
			"piezas de la submarca León en septiembre",
			"piezas de la ciudad de León en septiembre",
			"piezas de la marca León",
			"piezas del taller León",
			"piezas de la plaza LEON",
		):
			self.assertIsNone(api._aclaracion_necesaria(pregunta), pregunta)

	def test_los_valores_no_ambiguos_no_preguntan(self):
		for pregunta in (
			"piezas de Nissan en septiembre",
			"piezas de Jalisco en septiembre",
			"piezas de Aguascalientes en septiembre",
			"piezas de Nuevo León en septiembre",
			"piezas del taller CELLINI en septiembre",
		):
			self.assertIsNone(api._aclaracion_necesaria(pregunta), pregunta)

	def test_los_codigos_de_plaza_tambien_son_estado(self):
		# El dueño pidió el 2026-12-04 que "resumen de CDMX" pregunte plaza vs
		# estado en vez de responder vacío: CDMX, MTY y GDL son códigos de plaza
		# y también ciudades/estados del habla normal.
		for pregunta, palabras in (
			("resumen de CDMX", ("plaza cdmx", "ciudad de méxico")),
			("piezas de MTY en septiembre", ("plaza mty", "nuevo león")),
			("resumen de GDL", ("plaza gdl", "jalisco")),
		):
			aclaracion = api._aclaracion_necesaria(pregunta)
			self.assertIsNotNone(aclaracion, pregunta)
			texto = " ".join(aclaracion["opciones"]).lower()
			for palabra in palabras:
				self.assertIn(palabra, texto, pregunta)

	def test_los_chips_de_plaza_y_estado_no_preguntan_de_nuevo(self):
		for pregunta in (
			"Plaza CDMX: resumen de CDMX",
			"Estado Ciudad de México (CDMX): resumen de CDMX",
			"Plaza MTY: piezas de MTY en septiembre",
			"Estado Nuevo León (MTY): piezas de MTY en septiembre",
		):
			self.assertIsNone(api._aclaracion_necesaria(pregunta), pregunta)

	def test_el_tipo_suelto_pregunta(self):
		aclaracion = api._aclaracion_necesaria("piezas por tipo en septiembre")
		self.assertIsNotNone(aclaracion)
		self.assertEqual(aclaracion["mencion"], "tipo")
		self.assertEqual(len(aclaracion["opciones"]), 3)
		self.assertTrue(any("tipo de pieza" in o.lower() for o in aclaracion["opciones"]))
		self.assertTrue(any("tipo cdr" in o.lower() for o in aclaracion["opciones"]))
		self.assertTrue(any("submarca" in o.lower() for o in aclaracion["opciones"]))

	def test_el_tipo_explicito_no_pregunta(self):
		for pregunta in (
			"piezas por tipo de pieza en septiembre",
			"piezas por tipo CDR en septiembre",
			"¿qué tipo de pieza se recolecta menos?",
		):
			self.assertIsNone(api._aclaracion_necesaria(pregunta), pregunta)

	def test_una_dimension_de_agrupacion_no_desambigua(self):
		# "por taller" agrupa; no dice que León sea el taller.
		self.assertIsNotNone(api._aclaracion_necesaria("piezas de León por taller"))

	def test_el_chip_de_plaza_y_el_de_estado_filtran_la_dimension_elegida(self):
		def spec(cadena, pregunta):
			base = {
				"doctype": "Pieza",
				"fields": [],
				"filters": {},
				"aggregations": [{"func": "count", "field": "*", "alias": "piezas"}],
				"group_by": [],
				"order_by": [],
				"limit": 1,
			}
			return api._preparar_spec(
				base, cadena, "personalizado", pregunta,
				"2026-09-01", "2026-09-30",
			)

		plaza = spec("plaza cdmx: resumen de cdmx", "Plaza CDMX: resumen de CDMX")
		self.assertEqual(plaza["filters"].get("id_plaza"), ["=", "CDMX"])
		self.assertNotIn("estadolocalidad", plaza["filters"])

		estado = spec(
			"estado ciudad de mexico (cdmx): resumen de cdmx",
			"Estado Ciudad de México (CDMX): resumen de CDMX",
		)
		self.assertNotIn("id_plaza", estado["filters"])
		self.assertIn("estadolocalidad", estado["filters"])

		mty = spec("plaza mty: piezas de mty", "Plaza MTY: piezas de MTY")
		self.assertEqual(mty["filters"].get("id_plaza"), ["=", "MTY"])
		self.assertNotIn("estadolocalidad", mty["filters"])


class TestAclaracionEnAsk(FrappeTestCase):
	def setUp(self):
		frappe.set_user(USUARIO_GNP)
		self.addCleanup(frappe.set_user, "Administrator")

	def test_pregunta_sin_sentido_o_mezcla_incoherente_pide_aclaracion(self):
		for pregunta, texto in (
			("dame la pizza de las piezas por taller", "No sé cómo aplicar «pizza»"),
			(
				"efectividad y precio promedio por taller",
				"no se pueden combinar",
			),
		):
			with patch.object(api, "generate_spec") as generar, \
				patch.object(api, "ejecutar") as ejecutar, \
				patch.object(
					api,
					"_llamada_normalizacion_lexica",
					side_effect=RuntimeError("sin modelo"),
				):
				res = api.ask(pregunta)
			self.assertTrue(res["ok"], (pregunta, res))
			self.assertIn(texto, res["respuesta"], pregunta)
			self.assertEqual(res["sugerencias_modo"], "Aclaración", pregunta)
			self.assertGreaterEqual(len(res["preguntas_sugeridas"]), 2, pregunta)
			generar.assert_not_called()
			ejecutar.assert_not_called()

	def test_la_pregunta_ambigua_no_consulta_y_ofrece_opciones(self):
		with patch.object(api, "ejecutar") as ejecutar:
			res = api.ask("piezas de León en septiembre")
		self.assertTrue(res["ok"])
		self.assertIn("¿A qué te refieres con", res["respuesta"])
		self.assertIn("qué quieres saber", res["respuesta"])
		self.assertIn("cómo quieres agruparlo", res["respuesta"])
		self.assertEqual(res["sugerencias_modo"], "Aclaración")
		self.assertGreaterEqual(len(res["preguntas_sugeridas"]), 2)
		self.assertIsNone(res["columnas"])
		ejecutar.assert_not_called()

	def test_pregunta_que_mezcla_medidas_sin_dimension_pide_aclaracion(self):
		pregunta = "siniestralidad y con menor efectividad de entrega"
		with patch.object(api, "generate_spec") as generar, \
			patch.object(api, "ejecutar") as ejecutar:
			res = api.ask(
				pregunta,
				periodo="personalizado", desde="2026-11-01", hasta="2026-11-30",
			)
		self.assertTrue(res["ok"], res)
		self.assertIn("No estoy seguro de qué quieres consultar", res["respuesta"])
		self.assertIn("dime qué quieres contar", res["respuesta"])
		self.assertIn("cómo quieres agruparlo", res["respuesta"])
		self.assertIn("en qué fechas", res["respuesta"])
		self.assertNotIn("medida, la dimensión y el período", res["respuesta"])
		self.assertEqual(res["sugerencias_modo"], "Aclaración")
		chips = res["preguntas_sugeridas"]
		self.assertGreaterEqual(len(chips), 2)
		texto_chips = " | ".join(chips)
		self.assertIn("Siniestros", texto_chips)
		self.assertIn("efectividad", texto_chips)
		generar.assert_not_called()
		ejecutar.assert_not_called()
		# El chip conjunto conserva las dos medidas al ejecutarse.
		base = {
			"doctype": "Pieza", "fields": [], "filters": {},
			"aggregations": [], "group_by": [], "order_by": [], "limit": 1,
		}
		spec = api._preparar_spec(
			base, chips[0], "personalizado", chips[0],
			"2026-11-01", "2026-11-30",
		)
		alias = {a.get("alias") for a in spec.get("aggregations") or []}
		self.assertIn("total", alias)
		self.assertIn("siniestros", alias)
		self.assertTrue(spec.get("group_by"))

	def test_la_opcion_elegida_ya_no_vuelve_a_preguntar(self):
		with patch.object(
			api, "generate_spec", return_value=(copy.deepcopy(SPEC_OK), INFO)
		) as generar, patch.object(
			api,
			"ejecutar",
			return_value={"columnas": ["piezas"], "filas": [[1]], "cobertura": {}},
		) as ejecutar, patch.object(api, "explain", return_value=("Listo.", INFO)), patch.object(
			api, "_analisis_completo", return_value=None
		):
			res = api.ask(
				"Submarca LEON: piezas de León en septiembre",
				sugerencia_modo="Aclaración",
			)
		self.assertTrue(res["ok"], res)
		self.assertTrue(ejecutar.called or generar.called)
		self.assertNotIn("¿A qué te refieres", res["respuesta"])

	def test_una_pregunta_explicita_no_pide_aclaracion(self):
		with patch.object(
			api, "generate_spec", return_value=(copy.deepcopy(SPEC_OK), INFO)
		) as generar, patch.object(
			api,
			"ejecutar",
			return_value={"columnas": ["piezas"], "filas": [[1]], "cobertura": {}},
		) as ejecutar, patch.object(api, "explain", return_value=("Listo.", INFO)), patch.object(
			api, "_analisis_completo", return_value=None
		):
			res = api.ask("piezas de la submarca León en septiembre")
		self.assertTrue(res["ok"], res)
		self.assertTrue(ejecutar.called or generar.called)
		self.assertNotIn("¿A qué te refieres", res["respuesta"])
