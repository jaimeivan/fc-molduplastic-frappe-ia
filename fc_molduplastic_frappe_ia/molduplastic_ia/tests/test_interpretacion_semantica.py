"""Esqueleto semántico determinista, bloqueo de medida y catálogo canónico."""

from frappe.tests.utils import FrappeTestCase

from fc_molduplastic_frappe_ia.molduplastic_ia import (
	api,
	descomposicion,
	interpretacion_semantica,
)


class TestEsqueletoSemantico(FrappeTestCase):
	def test_negacion_con_auxiliares_queda_como_no_recolectadas(self):
		pregunta = "Cuantos faros no han sido recolectados en el estado de yucatan"
		esqueleto = interpretacion_semantica.crear_esqueleto(
			descomposicion.descomponer(pregunta)
		)
		self.assertEqual(esqueleto["medida"], "no_recolectadas")
		self.assertTrue(esqueleto["bloqueada"])

	def test_proyeccion_o_ambiguedad_no_bloquean_la_medida(self):
		con_ambiguedad = interpretacion_semantica.crear_esqueleto(
			{
				"medida": "no_recolectadas",
				"ambiguedades": [{"tipo": "medida", "mencion": "no"}],
			}
		)
		self.assertFalse(con_ambiguedad["bloqueada"])
		self.assertIsNone(con_ambiguedad["medida"])
		con_proyeccion = interpretacion_semantica.crear_esqueleto(
			{"medida": "recolectadas", "proyeccion": [{"expresion": "recolectadas"}]}
		)
		self.assertFalse(con_proyeccion["bloqueada"])
		self.assertIsNone(con_proyeccion["medida"])

	def test_comparar_detecta_spec_con_otra_medida(self):
		pregunta = "Cuantos faros no han sido recolectados en el estado de yucatan"
		esqueleto = interpretacion_semantica.crear_esqueleto(
			descomposicion.descomponer(pregunta)
		)
		incorrecto = {"aggregations": [{"alias": "piezas"}]}
		comparacion = interpretacion_semantica.comparar(incorrecto, esqueleto)
		self.assertFalse(comparacion["cumple"])
		self.assertIn("no_recolectadas", comparacion["diferencia"])
		correcto = {
			"aggregations": [
				{"alias": "no_recolectadas"},
				{"alias": "inconsistentes_no_recolectadas"},
				{"alias": "rezagadas_no_recolectadas"},
			]
		}
		self.assertTrue(
			interpretacion_semantica.comparar(correcto, esqueleto)["cumple"]
		)

	def test_preparar_spec_repara_faros_no_recolectados_y_conserva_filtros(self):
		pregunta = "Cuantos faros no han sido recolectados en el estado de yucatan"
		spec = {
			"doctype": "Pieza",
			"fields": [],
			"filters": {
				"parte_pieza": ["=", "faros"],
				"estadolocalidad": ["=", "yucatan"],
			},
			"aggregations": [
				{"func": "count", "field": "*", "alias": "piezas",
				 "filtros": {"recolectable": ["=", 1]}}
			],
			"group_by": [],
			"order_by": [],
			"limit": 1,
		}
		out = api._preparar_spec(
			spec, api._pregunta_det(pregunta), "personalizado", pregunta,
			"2026-12-01 00:00:00", "2026-12-23 23:59:59",
		)
		self.assertEqual(
			[a["alias"] for a in out["aggregations"]],
			[
				"no_recolectadas",
				"inconsistentes_no_recolectadas",
				"rezagadas_no_recolectadas",
			],
		)
		self.assertEqual(out["filters"]["parte_pieza"], ["=", "FARO"])
		self.assertEqual(out["filters"]["estadolocalidad"], ["=", "Yucatán"])

	def test_preparar_spec_repara_recolectadas_y_conserva_agrupacion(self):
		pregunta = "cuantos motores se recolectaron por marca de vehiculo en noviembre"
		spec = {
			"doctype": "Pieza",
			"fields": [],
			"filters": {"parte_pieza": ["=", "motores"]},
			"aggregations": [
				{"func": "count", "field": "*", "alias": "piezas",
				 "filtros": {"recolectable": ["=", 1]}}
			],
			"group_by": ["marca"],
			"order_by": [],
			"limit": 50,
		}
		out = api._preparar_spec(
			spec, api._pregunta_det(pregunta), "personalizado", pregunta,
			"2026-11-01 00:00:00", "2026-11-30 23:59:59",
		)
		self.assertEqual(
			[a["alias"] for a in out["aggregations"]],
			["recolectadas", "recolectadas_inconsistentes", "recolectadas_periodo"],
		)
		self.assertEqual(out["group_by"], ["marca"])
		self.assertEqual(out["filters"]["parte_pieza"], ["=", "MOTOR"])

	def test_la_supervision_no_pisa_la_medida_determinista(self):
		pregunta = "Cuantos faros no han sido recolectados en el estado de yucatan"
		spec = {
			"doctype": "Pieza",
			"fields": [],
			"filters": {},
			"aggregations": [],
			"group_by": [],
			"order_by": [],
			"limit": 1,
		}
		supervision = {
			"pregunta_interpretada": "¿Cuántas piezas se recolectaron en Yucatán?",
			"intencion": "conteo",
			"medida": "recolectadas",
			"filtros": [
				{"concepto": "parte", "valor": "FAROS", "operador": "incluir"},
				{"concepto": "estado", "valor": "Yucatán", "operador": "incluir"},
			],
			"agrupacion": [],
		}
		out = api._preparar_spec(
			spec, api._pregunta_det(pregunta), "personalizado", pregunta,
			"2026-12-01 00:00:00", "2026-12-23 23:59:59",
			supervision=supervision,
		)
		self.assertEqual(
			[a["alias"] for a in out["aggregations"]],
			[
				"no_recolectadas",
				"inconsistentes_no_recolectadas",
				"rezagadas_no_recolectadas",
			],
		)
		self.assertEqual(out["filters"]["parte_pieza"], ["=", "FARO"])
		self.assertEqual(out["filters"]["estadolocalidad"], ["=", "Yucatán"])

	def test_canoniza_filtros_de_catalogo_en_global_y_agregaciones(self):
		spec = {
			"doctype": "Pieza",
			"fields": [],
			"filters": {
				"parte_pieza": ["=", "faros"],
				"estadolocalidad": ["=", "yucatan"],
			},
			"aggregations": [
				{
					"func": "count",
					"field": "*",
					"alias": "x",
					"filtros": {"parte_pieza": ["in", ["motores", "faros"]]},
				}
			],
		}
		out = api._canonizar_filtros_catalogo(spec)
		self.assertEqual(out["filters"]["parte_pieza"], ["=", "FARO"])
		self.assertEqual(out["filters"]["estadolocalidad"], ["=", "Yucatán"])
		self.assertEqual(
			out["aggregations"][0]["filtros"]["parte_pieza"],
			["in", ["MOTOR", "FARO"]],
		)
