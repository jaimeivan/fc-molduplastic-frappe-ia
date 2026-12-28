"""Períodos compuestos entre dos meses ("entre septiembre y octubre").

Regresión del seguimiento real: «y entre septiembre y octubre» reutilizaba la
consulta anterior pero dejaba solo septiembre porque el parser de período
tomaba el primer mes mencionado.
"""

from datetime import date

from frappe.tests.utils import FrappeTestCase

from fc_molduplastic_frappe_ia.molduplastic_ia import api, descomposicion, reglas


class TestRangoEntreMeses(FrappeTestCase):
	def setUp(self):
		self.anio = date.today().year

	def test_rango_entre_meses_y_variantes(self):
		esperado = (
			f"{self.anio}-09-01 00:00:00",
			f"{self.anio}-10-31 23:59:59",
		)
		for pregunta in (
			"y entre septiembre y octubre",
			"entre septiembre y octubre",
			"de septiembre a octubre",
			"desde septiembre hasta octubre",
			f"entre septiembre y octubre de {self.anio}",
		):
			self.assertEqual(reglas.rango_entre_meses(pregunta), esperado, pregunta)
		self.assertEqual(
			reglas.texto_rango_entre_meses("y entre septiembre y octubre"),
			"entre septiembre y octubre",
		)
		self.assertIsNone(reglas.rango_entre_meses("septiembre"))

	def test_rango_cruza_anio_si_el_fin_es_anterior(self):
		rango = reglas.rango_entre_meses("desde noviembre hasta febrero", 2026)
		self.assertEqual(
			rango, ("2026-11-01 00:00:00", "2027-02-28 23:59:59")
		)
		self.assertEqual(
			reglas.rango_entre_meses("entre diciembre y enero de 2027", 2026),
			("2026-12-01 00:00:00", "2027-01-31 23:59:59"),
		)

	def test_api_y_descomposicion_interpretan_el_rango(self):
		pregunta = "y entre septiembre y octubre"
		self.assertEqual(
			api._rango_de_comparacion(api._pregunta_det(pregunta)),
			(
				f"{self.anio}-09-01 00:00:00",
				f"{self.anio}-10-31 23:59:59",
			),
		)
		periodo = descomposicion.descomponer(pregunta)["periodo"]
		self.assertEqual(periodo["tipo"], "rango")
		self.assertEqual(periodo["texto"], "entre septiembre y octubre")

	def test_seguimiento_reancla_filtros_globales_y_de_agregaciones(self):
		contexto = {
			"pregunta": "Cuantos faros no han sido recolectados en el estado de yucatan",
			"periodo": {
				"desde": "2026-11-01 00:00:00",
				"hasta": "2026-11-30 23:59:59",
			},
			"spec": {
				"doctype": "Pieza",
				"fields": [],
				"filters": {
					"parte_pieza": ["=", "FARO"],
					"estadolocalidad": ["=", "Yucatán"],
					"fecha_hora_carga": [
						"between", "2026-11-01 00:00:00", "2026-11-30 23:59:59",
					],
				},
				"aggregations": [
					{
						"func": "count",
						"field": "*",
						"alias": "no_recolectadas",
						"filtros": {
							"fecha_hora_carga": [
								"between", "2026-11-01 00:00:00",
								"2026-11-30 23:59:59",
							],
							"recolectable": ["=", 1],
						},
					}
				],
				"group_by": [],
				"order_by": [],
				"limit": 1,
			},
		}
		spec = api._spec_seguimiento_datos(contexto, "y entre septiembre y octubre")
		rango = [f"{self.anio}-09-01 00:00:00", f"{self.anio}-10-31 23:59:59"]
		self.assertEqual(spec["filters"]["fecha_hora_carga"], ["between", *rango])
		self.assertEqual(
			spec["aggregations"][0]["filtros"]["fecha_hora_carga"],
			["between", *rango],
		)
		self.assertEqual(spec["filters"]["parte_pieza"], ["=", "FARO"])
		self.assertEqual(spec["filters"]["estadolocalidad"], ["=", "Yucatán"])

	def test_el_servidor_corrige_el_periodo_del_modelo_si_tomo_solo_un_mes(self):
		spec = {
			"doctype": "Pieza",
			"fields": [],
			"filters": {
				"fecha_hora_carga": [
					"between", f"{self.anio}-09-01 00:00:00",
					f"{self.anio}-09-30 23:59:59",
				],
			},
			"aggregations": [
				{
					"func": "count",
					"field": "*",
					"alias": "piezas",
					"filtros": {
						"fecha_hora_carga": [
							"between", f"{self.anio}-09-01 00:00:00",
							f"{self.anio}-09-30 23:59:59",
						],
					},
				}
			],
			"group_by": [],
			"order_by": [],
			"limit": 1,
		}
		out = api._aplicar_periodo(
			spec, "personalizado", "y entre septiembre y octubre", None, None
		)
		rango = [f"{self.anio}-09-01 00:00:00", f"{self.anio}-10-31 23:59:59"]
		self.assertEqual(out["filters"]["fecha_hora_carga"], ["between", *rango])
		self.assertEqual(
			out["aggregations"][0]["filtros"]["fecha_hora_carga"],
			["between", *rango],
		)
