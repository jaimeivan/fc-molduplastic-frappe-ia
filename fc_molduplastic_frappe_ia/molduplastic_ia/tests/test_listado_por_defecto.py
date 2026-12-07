"""Sin “cuántas/cuántos”, una pregunta por piezas se contesta con un listado."""

import copy
from unittest.mock import patch

import frappe
from frappe.tests.utils import FrappeTestCase

from fc_molduplastic_frappe_ia.molduplastic_ia import api, llm_factory as F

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
SPEC_CONTEO = {
	"doctype": "Pieza",
	"fields": [],
	"filters": {
		"fecha_hora_carga": ["between", "2026-09-01 00:00:00", "2026-09-30 23:59:59"],
		"marca": ["=", "Nissan"],
	},
	"aggregations": [{"func": "count", "field": "*", "alias": "piezas"}],
	"group_by": [],
	"order_by": [],
	"limit": 1,
	"render_chart": None,
	"out_of_scope": False,
}


class TestDeteccion(FrappeTestCase):
	def test_conteo_explicito(self):
		for pregunta in (
			"¿cuántas piezas hay?",
			"cuantos talleres",
			"cuánto valen las piezas",
			"número de siniestros",
			"total de piezas",
			"conteo por marca",
			"cuenta de talleres",
			"cantidad de piezas",
		):
			self.assertTrue(api._pide_conteo_explicito(pregunta), pregunta)

	def test_listado_por_defecto(self):
		for pregunta in (
			"dame las piezas de la marca Nissan en septiembre",
			"piezas de la marca Nissan",
			"muéstrame las piezas del taller CELLINI",
		):
			self.assertTrue(api._pide_listado_por_defecto(pregunta), pregunta)

	def test_no_aplica_a_conteos_medidas_ni_rankings(self):
		for pregunta in (
			"¿cuántas piezas de la marca Nissan?",
			"piezas ingresadas de la marca Nissan",
			"piezas recolectadas de la marca Nissan",
			"piezas pendientes de la marca Nissan",
			"piezas no entregadas de la marca Nissan",
			"top 10 piezas de la marca Nissan",
			"piezas por marca",
			"precio promedio de las piezas",
			"efectividad de las piezas",
		):
			if pregunta == "piezas por marca":
				self.assertTrue(api._pide_listado_por_defecto(pregunta), pregunta)
			else:
				self.assertFalse(api._pide_listado_por_defecto(pregunta), pregunta)


class TestConversion(FrappeTestCase):
	def test_convierte_un_total_en_listado(self):
		spec = copy.deepcopy(SPEC_CONTEO)
		out = api._completar_listado_por_defecto(
			spec, "dame las piezas de la marca Nissan en septiembre"
		)
		self.assertEqual(out["fields"], api.COLUMNAS_PRIORIDAD)
		self.assertEqual(out["aggregations"], [])
		self.assertEqual(out["group_by"], [])
		self.assertEqual(out["order_by"], [{"field": "preciovale", "dir": "desc"}])
		self.assertEqual(out["filters"]["marca"], ["=", "Nissan"])
		self.assertEqual(out["filters"]["recolectable"], ["=", 1])

	def test_con_agrupacion_no_se_toca(self):
		spec = copy.deepcopy(SPEC_CONTEO)
		spec["group_by"] = ["marca"]
		out = api._completar_listado_por_defecto(spec, "piezas por marca")
		self.assertEqual(out["group_by"], ["marca"])
		self.assertEqual(out["aggregations"][0]["func"], "count")

	def test_con_cuantas_no_se_toca(self):
		spec = copy.deepcopy(SPEC_CONTEO)
		out = api._completar_listado_por_defecto(
			spec, "¿cuántas piezas de la marca Nissan en septiembre?"
		)
		self.assertEqual(out["aggregations"][0]["func"], "count")
		self.assertEqual(out["fields"], [])

	def test_una_medida_no_se_toca(self):
		spec = copy.deepcopy(SPEC_CONTEO)
		spec["aggregations"] = [{"func": "sum", "field": "preciovale", "alias": "precios"}]
		out = api._completar_listado_por_defecto(
			spec, "dame las piezas con su precio de la marca Nissan"
		)
		self.assertEqual(out["aggregations"][0]["func"], "sum")


class TestEnAsk(FrappeTestCase):
	def setUp(self):
		frappe.set_user(USUARIO_GNP)
		self.addCleanup(frappe.set_user, "Administrator")

	def test_sin_cuantas_consulta_un_listado(self):
		with patch.object(
			api, "generate_spec", return_value=(copy.deepcopy(SPEC_CONTEO), INFO)
		), patch.object(api, "ejecutar") as ejecutar, patch.object(
			api, "explain", return_value=("Listo.", INFO)
		), patch.object(api, "_analisis_completo", return_value=None):
			ejecutar.return_value = {
				"columnas": [
					"siniestro",
					"marca",
					"modelo",
					"tipo",
					"piezades",
					"preciovale",
					"id_estatus",
				],
				"filas": [["S1", "Nissan", 2024, "Versa", "FACIA", 100.0, 100]],
				"cobertura": {},
			}
			res = api.ask("dame las piezas de la marca Nissan en septiembre")
		self.assertTrue(res["ok"], res)
		spec_ejecutado = ejecutar.call_args.args[0]
		self.assertEqual(spec_ejecutado["fields"], api.COLUMNAS_PRIORIDAD)
		self.assertEqual(spec_ejecutado["aggregations"], [])

	def test_con_cuantas_sigue_siendo_conteo(self):
		with patch.object(
			api, "generate_spec", return_value=(copy.deepcopy(SPEC_CONTEO), INFO)
		), patch.object(api, "ejecutar") as ejecutar, patch.object(
			api, "explain", return_value=("Listo.", INFO)
		), patch.object(api, "_analisis_completo", return_value=None):
			ejecutar.return_value = {
				"columnas": ["piezas"],
				"filas": [[1128]],
				"cobertura": {},
			}
			res = api.ask("¿cuántas piezas de la marca Nissan en septiembre?")
		self.assertTrue(res["ok"], res)
		spec_ejecutado = ejecutar.call_args.args[0]
		self.assertEqual(spec_ejecutado["fields"], [])
		self.assertEqual(spec_ejecutado["aggregations"][0]["func"], "count")

	def test_el_prompt_lo_indica(self):
		self.assertIn("Conteo o listado", F.SYSTEM_SPEC)
