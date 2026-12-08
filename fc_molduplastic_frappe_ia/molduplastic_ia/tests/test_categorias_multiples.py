"""Varias categorías a la vez: "recolectadas, no recolectadas y pendientes"."""

from unittest.mock import patch

import frappe
from frappe.tests.utils import FrappeTestCase

from fc_molduplastic_frappe_ia.molduplastic_ia import api, playbooks

USUARIO_GNP = "pruebas.gnp@molduplastic.test"
COLS_RESUMEN = [
	"total",
	"recolectadas",
	"recolectadas_inconsistentes",
	"recolectadas_periodo",
	"no_recolectadas",
	"pendientes",
	"inconsistentes_recolectadas",
	"inconsistentes_no_recolectadas",
	"rezagadas_recolectadas",
	"rezagadas_no_recolectadas",
]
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


class TestCategoriasMultiples(FrappeTestCase):
	def test_detecta_las_categorias_pedidas(self):
		casos = {
			"piezas recolectadas en septiembre": ["recolectadas"],
			"piezas no recolectadas en septiembre": ["no_recolectadas"],
			"piezas pendientes": ["pendientes"],
			"piezas ingresadas": ["ingresadas"],
			"piezas recolectadas y pendientes": ["recolectadas", "pendientes"],
			"piezas no entregadas y pendientes": ["no_recolectadas", "pendientes"],
			"piezas recolectadas, no recolectadas y pendientes": [
				"recolectadas", "no_recolectadas", "pendientes",
			],
			"piezas ingresadas, recolectadas y no recolectadas": [
				"ingresadas", "recolectadas", "no_recolectadas",
			],
		}
		for pregunta, esperado in casos.items():
			self.assertEqual(api._categorias_pedidas(pregunta), esperado, pregunta)

	def test_no_se_mete_con_las_familias_que_ya_tienen_su_camino(self):
		for pregunta in (
			"resumen de piezas",
			"¿cómo va la recolección?",
			"porcentaje de no entregadas y pendientes",
			"piezas recolectadas contra pendientes",
			"ficha del taller CELLINI",
			"prioridad de piezas pendientes",
			"piezas con estatus Recolectado y pendiente",
			"piezas no recolectadas por taller",
			"recolecciones pendientes",
			"piezas pendientes por recolectar",
		):
			self.assertFalse(api._pide_categorias_multiples(pregunta), pregunta)

	def test_el_spec_conserva_los_filtros_y_arma_las_categorias(self):
		pregunta = "piezas recolectadas, no recolectadas y pendientes en CDMX"
		base = {
			"doctype": "Pieza",
			"fields": [],
			"filters": {"estadolocalidad": ["=", "CDMX"]},
			"aggregations": [
				{
					"func": "count",
					"field": "*",
					"alias": "no_recolectadas",
					"filtros": {
						"fecha_hora_carga": [
							"between", "2026-11-01 00:00:00", "2026-11-30 23:59:59",
						],
					},
				}
			],
			"group_by": [],
			"order_by": [],
			"limit": 1,
		}
		spec = api._preparar_spec(
			base, pregunta, "personalizado", pregunta,
			"2026-11-01", "2026-11-30",
		)
		self.assertIn("estadolocalidad", spec["filters"])
		self.assertNotIn("id_plaza", spec["filters"])
		alias = {a["alias"] for a in spec["aggregations"]}
		for esperado in ("total", "recolectadas", "no_recolectadas", "pendientes"):
			self.assertIn(esperado, alias)
		self.assertEqual(spec["group_by"], [])

	def test_la_tabla_suma_cada_categoria(self):
		resultado = {
			"columnas": COLS_RESUMEN,
			"filas": [[597, 34, 0, 43, 17, 546, 0, 0, 43, 0]],
		}
		columnas, filas = api._tabla_categorias_multiples(
			resultado, ["recolectadas", "no_recolectadas", "pendientes"]
		)
		self.assertEqual(columnas, ["Categoría", "Piezas"])
		self.assertEqual(
			filas,
			[
				["Recolectadas", 34],
				["No recolectadas", 17],
				["Pendientes", 546],
			],
		)

	def test_ask_pinta_las_tres_categorias_sin_llamar_al_modelo(self):
		frappe.set_user(USUARIO_GNP)
		self.addCleanup(frappe.set_user, "Administrator")
		spec = {
			"doctype": "Pieza",
			"fields": [],
			"filters": {"estadolocalidad": ["=", "CDMX"]},
			"aggregations": api._aggs_resumen(
				"2026-11-01 00:00:00", "2026-11-30 23:59:59"
			),
			"group_by": [],
			"order_by": [],
			"limit": 1,
			"render_chart": None,
			"out_of_scope": False,
		}
		with patch.object(api, "generate_spec", return_value=(spec, INFO)) as generar, \
			patch.object(api, "explain") as explicar, \
			patch.object(
				api,
				"ejecutar",
				return_value={
					"columnas": COLS_RESUMEN,
					"filas": [[597, 34, 0, 43, 17, 546, 0, 0, 43, 0]],
					"cobertura": {},
				},
			) as ejecutar:
			res = api.ask(
				"Estado Ciudad de México (CDMX): piezas recolectadas, "
				"no recolectadas y pendientes en CDMX",
				periodo="personalizado", desde="2026-11-01", hasta="2026-11-30",
				sugerencia_modo="Aclaración",
			)
		self.assertTrue(res["ok"], res)
		generar.assert_not_called()
		explicar.assert_not_called()
		ejecutar.assert_called()
		self.assertIn("Piezas recolectadas, no recolectadas y pendientes", res["respuesta"])
		self.assertEqual(res["columnas"], ["Categoría", "Piezas"])
		self.assertEqual(
			res["filas"],
			[
				["Recolectadas", "34"],
				["No recolectadas", "17"],
				["Pendientes", "546"],
			],
		)
		spec_ejecutado = ejecutar.call_args.args[0]
		self.assertEqual(
			spec_ejecutado["filters"]["estadolocalidad"][0], "in"
		)

	def test_la_pregunta_se_arma_en_codigo(self):
		pregunta = "piezas recolectadas,no recolectadas y pendientes en la plaza CDMX"
		self.assertIsNotNone(api._spec_sin_modelo(pregunta))
		self.assertEqual(api.intencion_de_pregunta(pregunta), "categorias_multiples")


class TestCategoriasSugerencias(FrappeTestCase):
	"""Chips de varias categorías: paquete real sobre ingresadas (2026-12-08)."""

	def test_ask_usa_la_medida_principal_y_ofrece_chips(self):
		frappe.set_user(USUARIO_GNP)
		self.addCleanup(frappe.set_user, "Administrator")
		resultado = {
			"columnas": COLS_RESUMEN,
			"filas": [[597, 34, 0, 43, 17, 546, 0, 0, 43, 0]],
			"cobertura": {},
		}
		pack = {
			"analisis": {"tipo": "conteo", "periodo": {}},
			"hallazgos": [],
			"sugerencias": [],
			"consultas": 2,
			"latencia_ms": 5,
		}
		pregunta = "piezas recolectadas,no recolectadas y pendientes en la plaza CDMX"
		with patch.object(api, "_modo_sugerencias", return_value="Modelo libre"), \
			patch.object(api, "_sugerencias_habilitadas", return_value=True), \
			patch.object(api, "generate_spec") as generar, \
			patch.object(api, "explain") as explicar, \
			patch.object(api, "ejecutar", return_value=resultado), \
			patch.object(api, "_analisis_completo", return_value=pack) as analizar:
			res = api.ask(
				pregunta,
				periodo="personalizado", desde="2026-11-01", hasta="2026-11-30",
			)
		self.assertTrue(res["ok"], res)
		generar.assert_not_called()
		explicar.assert_not_called()
		analizar.assert_called()
		spec_analizado = analizar.call_args.args[0]
		self.assertEqual(
			[a["alias"] for a in spec_analizado["aggregations"]], ["total"]
		)
		self.assertEqual(spec_analizado["filters"]["id_plaza"], ["=", "CDMX"])
		self.assertEqual(res["preguntas_sugeridas"], playbooks.preguntas_para("conteo"))
		self.assertEqual(res["sugerencias_modo"], "Playbook")
		self.assertNotIn("**Lo que veo**", res["respuesta"])
