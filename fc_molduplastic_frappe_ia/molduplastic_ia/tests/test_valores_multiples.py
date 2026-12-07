"""Filtros por varios valores de una misma dimensión."""

from unittest.mock import patch

import frappe
from frappe.tests.utils import FrappeTestCase

from fc_molduplastic_frappe_ia.molduplastic_ia import api

USUARIO_GNP = "pruebas.gnp@molduplastic.test"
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


def _spec():
	return {
		"doctype": "Pieza",
		"fields": [],
		"filters": {},
		"aggregations": [],
		"group_by": [],
		"order_by": [],
		"limit": 50,
		"render_chart": None,
		"out_of_scope": False,
	}


def _preparar(pregunta):
	spec = api._completar_valor_especifico(_spec(), pregunta)
	spec = api._completar_region(spec, pregunta)
	return api._completar_valores_multiples(spec, pregunta)


class TestValoresMultiples(FrappeTestCase):
	def test_varias_marcas(self):
		spec = _preparar("piezas de las marcas Nissan y Toyota en septiembre")
		self.assertEqual(spec["filters"]["marca"], ["in", ["NISSAN", "TOYOTA"]])

	def test_varios_talleres(self):
		spec = _preparar(
			"piezas de los talleres CELLINI y CRASH AUTOMOTRIZ en septiembre"
		)
		self.assertEqual(
			spec["filters"]["taller_asignado"],
			["in", ["CELLINI", "CRASH AUTOMOTRIZ"]],
		)

	def test_varias_plazas(self):
		spec = _preparar("piezas de las plazas MTY y GDL en septiembre")
		self.assertEqual(spec["filters"]["id_plaza"], ["in", ["MTY", "GDL"]])

	def test_varios_estados_sin_confundir_leon_con_la_plaza(self):
		spec = _preparar("piezas de los estados Jalisco y Nuevo León en septiembre")
		self.assertEqual(
			spec["filters"]["estadolocalidad"],
			["in", ["Jalisco", "Nuevo León"]],
		)
		self.assertNotIn("id_plaza", spec["filters"])
		self.assertNotIn("tipo", spec["filters"])

	def test_una_sola_entidad_no_se_convierte_en_lista(self):
		spec = _preparar("piezas de Nuevo León en septiembre")
		self.assertEqual(spec["filters"]["estadolocalidad"], ["=", "Nuevo León"])
		self.assertNotIn("id_plaza", spec["filters"])
		self.assertNotIn("tipo", spec["filters"])

	def test_cdmx_no_es_estado_y_plaza_a_la_vez(self):
		spec = api._completar_valor_especifico(_spec(), "piezas de CDMX en septiembre")
		self.assertIn("estadolocalidad", spec["filters"])
		self.assertNotIn("id_plaza", spec["filters"])

	def test_varias_regiones(self):
		spec = _preparar("piezas de las regiones Norte y Bajío en septiembre")
		self.assertEqual(spec["filters"]["region_pais"], ["in", ["Norte", "Bajío"]])

	def test_varias_partes(self):
		spec = _preparar("piezas de las partes FACIA y FARO en septiembre")
		self.assertEqual(spec["filters"]["parte_pieza"], ["in", ["FACIA", "FARO"]])
		self.assertNotIn("piezades", spec["filters"])

	def test_varias_submarcas(self):
		spec = _preparar("piezas de las submarcas Versa y Sentra en septiembre")
		condicion = spec["filters"]["tipo"]
		self.assertEqual(condicion[0], "in_like")
		self.assertEqual(set(condicion[1]), {"VERSA%", "SENTRA%"})

	def test_una_sola_submarca_conserva_el_like(self):
		spec = _preparar("piezas de la submarca Versa en septiembre")
		self.assertEqual(spec["filters"]["tipo"], ["like", "VERSA%"])

	def test_varios_tipos_carga(self):
		spec = _preparar("piezas de los tipos CDR Taller y Agencia en septiembre")
		self.assertEqual(spec["filters"]["tipo_carga"], ["in", ["10", "11"]])

	def test_varios_modelos(self):
		spec = _preparar("piezas modelos 2023 y 2024 en septiembre")
		self.assertEqual(spec["filters"]["modelo"], ["in", [2023, 2024]])

	def test_varios_paises(self):
		spec = _preparar("piezas de los países Japón y Alemania en septiembre")
		self.assertEqual(
			spec["filters"]["pais_origen"], ["in", ["JAPON", "ALEMANIA"]]
		)

	def test_las_columnas_no_son_valores(self):
		spec = _preparar("piezas con marca, modelo y año en septiembre")
		self.assertNotIn("marca", spec["filters"])
		self.assertNotIn("modelo", spec["filters"])

	def test_la_comparacion_conserva_su_camino(self):
		# "Nissan contra Toyota" lo resuelve `_completar_comparacion`; aquí no
		# se toca el filtro simple.
		spec = _preparar("piezas de Nissan contra Toyota en septiembre")
		self.assertNotEqual(spec["filters"].get("marca"), ["in", ["NISSAN", "TOYOTA"]])

	def test_el_resumen_no_se_toca(self):
		spec = _spec()
		out = api._completar_valores_multiples(
			spec, "resumen de piezas de las marcas Nissan y Toyota"
		)
		self.assertEqual(out["filters"], {})

	def test_ask_ejecuta_el_in_de_marcas(self):
		frappe.set_user(USUARIO_GNP)
		self.addCleanup(frappe.set_user, "Administrator")
		base = {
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
		with patch.object(api, "generate_spec", return_value=(base, INFO)), \
			patch.object(
				api,
				"ejecutar",
				return_value={"columnas": ["piezas"], "filas": [[2]], "cobertura": {}},
			) as ejecutar, \
			patch.object(api, "explain", return_value=("2 piezas.", INFO)), \
			patch.object(api, "_analisis_completo", return_value=None):
			res = api.ask(
				"piezas de las marcas Nissan y Toyota en septiembre",
				periodo="este_mes",
			)
		self.assertTrue(res["ok"], res)
		spec = ejecutar.call_args.args[0]
		self.assertEqual(spec["filters"]["marca"], ["in", ["NISSAN", "TOYOTA"]])

	def test_in_like_valida_y_suma_igual_que_los_likes_sueltos(self):
		from fc_molduplastic_frappe_ia.molduplastic_ia.validate_spec import validar_spec

		def spec_tipo(condicion):
			return {
				"doctype": "Pieza",
				"fields": [],
				"filters": {
					"fecha_hora_carga": [
						"between", "2026-09-01 00:00:00", "2026-09-30 23:59:59",
					],
					"tipo": condicion,
				},
				"aggregations": [{"func": "count", "field": "*", "alias": "piezas"}],
				"group_by": [],
				"order_by": [],
				"limit": 1,
			}

		multi = validar_spec(spec_tipo(["in_like", ["VERSA%", "SENTRA%"]]))
		self.assertEqual(multi["filters"]["tipo"][0], "in_like")
		total_multi = api.ejecutar(multi, alcance="1")["filas"][0][0]
		total = 0
		for prefijo in ("VERSA%", "SENTRA%"):
			resultado = api.ejecutar(
				validar_spec(spec_tipo(["like", prefijo])), alcance="1"
			)
			total += resultado["filas"][0][0]
		self.assertEqual(total_multi, total)
