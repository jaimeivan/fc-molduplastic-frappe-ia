"""Mezcla de medidas y dimensión en una sola pregunta."""

from unittest.mock import patch

import frappe
from frappe.tests.utils import FrappeTestCase

from fc_molduplastic_frappe_ia.molduplastic_ia import api, playbooks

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
PREGUNTA = (
	"muestrame informacion por estado,efectividad,recolectadas,"
	"no recolectadas,siniestros,total"
)
COLS = [
	"estadolocalidad",
	"total",
	"recolectadas",
	"recolectadas_inconsistentes",
	"recolectadas_periodo",
	"no_recolectadas",
	"inconsistentes_no_recolectadas",
	"rezagadas_no_recolectadas",
	"siniestros",
]


class TestMezclaMedidas(FrappeTestCase):
	def test_detecta_la_mezcla_y_el_orden(self):
		self.assertTrue(api._pide_mezcla_medidas(PREGUNTA))
		self.assertEqual(
			api._medidas_mezcla(PREGUNTA),
			["efectividad", "recolectadas", "no_recolectadas", "siniestros", "total"],
		)
		self.assertEqual(
			api._dimension_por_frase(PREGUNTA)
			or api._dimension_de_la_pregunta(PREGUNTA),
			"estadolocalidad",
		)

	def test_no_dispara_con_una_sola_medida_ni_con_un_resumen(self):
		for pregunta in (
			"efectividad por estado",
			"siniestros por estado",
			"piezas por estado",
			"resumen de piezas por estado",
			"recolectadas y no recolectadas",  # sin dimensión
		):
			self.assertFalse(api._pide_mezcla_medidas(pregunta), pregunta)

	def test_si_dispara_con_dos_medidas_y_dimension(self):
		for pregunta in (
			"recolectadas y siniestros por estado",
			"siniestros y total por estado",
			"efectividad y siniestros por región",
		):
			self.assertTrue(api._pide_mezcla_medidas(pregunta), pregunta)

	def test_varias_categorias_no_es_la_mezcla(self):
		# Recolectadas + no recolectadas + pendientes tiene su propia tabla.
		self.assertFalse(
			api._pide_mezcla_medidas("recolectadas y no recolectadas por estado")
		)

	def test_el_spec_arma_las_medidas_y_conserva_el_filtro(self):
		base = {
			"doctype": "Pieza",
			"fields": [],
			"filters": {
				"marca": ["=", "NISSAN"],
				"fecha_hora_carga": [
					"between", "2026-09-01 00:00:00", "2026-09-30 23:59:59",
				],
			},
			"aggregations": [{"func": "count", "field": "*", "alias": "piezas"}],
			"group_by": [],
			"order_by": [],
			"limit": 1,
			"render_chart": None,
			"out_of_scope": False,
		}
		spec = api._preparar_spec(
			base, api._pregunta_det(PREGUNTA), "personalizado", PREGUNTA,
			"2026-09-01", "2026-09-30",
		)
		self.assertEqual(spec["group_by"], ["estadolocalidad"])
		self.assertEqual(spec["filters"].get("marca"), ["=", "NISSAN"])
		alias = [a.get("alias") for a in spec["aggregations"]]
		for esperado in ("total", "recolectadas", "no_recolectadas", "siniestros"):
			self.assertIn(esperado, alias)
		self.assertNotIn("piezas", alias)

	def test_tabla_con_el_orden_pedido_y_los_calculos(self):
		spec = {"group_by": ["estadolocalidad"]}
		resultado = {
			"columnas": COLS,
			"filas": [["Nuevo León", 1830, 641, 0, 0, 155, 0, 0, 593]],
		}
		columnas, filas = api._tabla_mezcla_medidas(
			spec, resultado, api._medidas_mezcla(PREGUNTA)
		)
		self.assertEqual(
			columnas,
			[
				"Estado",
				"Efectividad",
				"Recolectadas",
				"No recolectadas",
				"Siniestros",
				"Total(ingresadas)",
			],
		)
		self.assertEqual(
			filas[0], ["Nuevo León", "35.0%", 641, 155, 593, 1830]
		)

	def test_tabla_sin_dimension_no_se_pinta(self):
		self.assertIsNone(
			api._tabla_mezcla_medidas(
				{"group_by": ["estadolocalidad"]},
				{"columnas": ["total"], "filas": [[1]]},
				["total", "siniestros"],
			)
		)

	def test_la_dimension_nula_se_muestra_legible(self):
		# Regresión: un grupo sin región tronaba con NameError (ETIQUETAS_NULO
		# no vive en api.py) y el chat devolvía HTTP 500.
		resultado = {
			"columnas": COLS,
			"filas": [[None, 51, 1, 0, 0, 0, 0, 15, 15]],
		}
		tabla = api._tabla_mezcla_medidas(
			{"group_by": ["estadolocalidad"]}, resultado, ["efectividad", "total"]
		)
		self.assertIsNotNone(tabla)
		self.assertEqual(tabla[1][0][0], "Sin estado")

	def test_agrega_y_siniestros_son_medidas_no_columnas(self):
		# “por región y agrega el total y siniestros”: “agrega” pide medidas, no
		# columnas. Antes `_completar_columnas` metía `siniestro` al group_by y
		# la tabla salía con una fila por siniestro.
		pregunta = (
			"muestrame la efectividad por region y agrega el total y siniestros"
		)
		self.assertTrue(api._pide_mezcla_medidas(pregunta))
		self.assertIsNone(api._pide_valor_inexistente(pregunta))
		base = {
			"doctype": "Pieza",
			"fields": [],
			"filters": {},
			"aggregations": [{"func": "count", "field": "*", "alias": "piezas"}],
			"group_by": [],
			"order_by": [],
			"limit": 1,
		}
		spec = api._preparar_spec(
			base, api._pregunta_det(pregunta), "personalizado", pregunta,
			"2026-09-01", "2026-09-30",
		)
		self.assertEqual(spec["group_by"], ["region_pais"])
		self.assertEqual(
			[a["alias"] for a in spec["aggregations"]],
			["total", "recolectadas", "recolectadas_inconsistentes",
			 "recolectadas_periodo", "siniestros"],
		)

	def test_pendiente_y_siniestros_no_pisan_la_mezcla(self):
		# Regresión (conversación dvfs61nbjj): la pregunta traía "pendiente" y
		# "siniestros", así que _completar_siniestros_pendientes reemplazaba el
		# spec de la mezcla por un solo `pendientes` y la tabla salía en ceros.
		pregunta = (
			"Muestrame información por estado, efectividad, no entregado, "
			"recolectado, pendiente, total de piezas y siniestros"
		)
		self.assertTrue(api._pide_mezcla_medidas(pregunta))
		self.assertFalse(api._pide_siniestros_pendientes(pregunta))
		base = {
			"doctype": "Pieza",
			"fields": [],
			"filters": {},
			"aggregations": [{"func": "count", "field": "*", "alias": "piezas"}],
			"group_by": [],
			"order_by": [],
			"limit": 1,
		}
		spec = api._preparar_spec(
			base, api._pregunta_det(pregunta), "personalizado", pregunta,
			"2026-11-01", "2026-11-30",
		)
		self.assertEqual(spec["group_by"], ["estadolocalidad"])
		alias = [a.get("alias") for a in spec["aggregations"]]
		for esperado in ("total", "recolectadas", "no_recolectadas", "siniestros"):
			self.assertIn(esperado, alias)
		self.assertNotIn("pendientes", alias)

	def test_detecta_medidas_tras_relleno_y_verbo_de_agregar(self):
		# Regresión (conversación hs68qec1s2): “y agrega el total de piezas y de
		# siniestros” perdía la mezcla porque el “de” rompía la adyacencia y la
		# efectividad quedaba separada de la otra medida por “por región”.
		for pregunta in (
			"Muestrame la efectividad por región y agrega el total de piezas "
			"y de siniestros",
			"efectividad por región y el total de piezas y el de siniestros",
			"efectividad por región y agrega siniestros",
			"efectividad por región y agrega total",
			"efectividad por región y agrega el conteo de siniestros",
		):
			self.assertTrue(api._pide_mezcla_medidas(pregunta), pregunta)

	def test_una_medida_suelta_no_se_convierte_en_mezcla(self):
		for pregunta in (
			"efectividad por taller con al menos 500 piezas",
			"efectividad por taller y al menos 500 piezas",
			"lista las piezas no entregadas del taller CELLINI",
			"piezas del taller CELLINI y de la marca Nissan",
		):
			self.assertFalse(api._pide_mezcla_medidas(pregunta), pregunta)

	def test_las_columnas_mandan_sobre_la_mezcla(self):
		# “agrega la columna de …” pide columnas del resultado, no medidas,
		# aunque venga después de una coma (antes la coma la marcaba mezcla).
		for pregunta in (
			"piezas por taller, agrega la columna de siniestro y marca",
			"efectividad por región y agrega la columna de siniestros",
		):
			self.assertFalse(api._pide_mezcla_medidas(pregunta), pregunta)

	def test_la_pregunta_de_la_conversacion_arma_la_mezcla(self):
		pregunta = (
			"Muestrame la efectividad por región y agrega el total de piezas "
			"y de siniestros"
		)
		self.assertTrue(api._pide_mezcla_medidas(pregunta))
		base = {
			"doctype": "Pieza",
			"fields": [],
			"filters": {
				"fecha_hora_carga": [
					"between", "2026-01-01 00:00:00", "2026-12-07 23:59:59",
				],
			},
			"aggregations": [{"func": "count", "field": "*", "alias": "piezas"}],
			"group_by": [],
			"order_by": [],
			"limit": 1,
		}
		spec = api._preparar_spec(
			base, api._pregunta_det(pregunta), "personalizado", pregunta,
			"2026-01-01", "2026-12-07",
		)
		self.assertEqual(spec["group_by"], ["region_pais"])
		alias = [a.get("alias") for a in spec["aggregations"]]
		for esperado in ("total", "recolectadas", "siniestros"):
			self.assertIn(esperado, alias)
		self.assertNotIn("min_ingresadas", spec)

	def test_dimension_no_pisa_la_mezcla(self):
		pregunta = "información por estado, efectividad y siniestros"
		spec = {"doctype": "Pieza", "group_by": ["region_pais"], "aggregations": []}
		self.assertIs(api._completar_dimension(spec, pregunta), spec)
		self.assertEqual(spec["group_by"], ["region_pais"])

	def test_tabla_sin_las_medidas_no_se_pinta(self):
		# Si el spec ejecutado no trae las medidas, no se pinta una tabla de ceros.
		self.assertIsNone(
			api._tabla_mezcla_medidas(
				{"group_by": ["estadolocalidad"]},
				{
					"columnas": ["estadolocalidad", "pendientes"],
					"filas": [["Nuevo León", 10]],
				},
				["efectividad", "total"],
			)
		)

	def test_ask_pinta_la_tabla_sin_modelo(self):
		frappe.set_user(USUARIO_GNP)
		self.addCleanup(frappe.set_user, "Administrator")
		resultado = {
			"columnas": COLS,
			"filas": [["Nuevo León", 1830, 641, 0, 0, 155, 0, 0, 593]],
			"cobertura": {},
		}
		with patch.object(api, "generate_spec") as generar, \
			patch.object(api, "explain") as explicar, \
			patch.object(api, "ejecutar", return_value=resultado) as ejecutar:
			res = api.ask(
				PREGUNTA,
				periodo="personalizado", desde="2026-09-01", hasta="2026-09-30",
			)
		self.assertTrue(res["ok"], res)
		generar.assert_not_called()
		explicar.assert_not_called()
		ejecutar.assert_called()
		self.assertIn("Información por Estado", res["respuesta"])
		self.assertEqual(res["columnas"][0], "Estado")
		self.assertIn("Efectividad", res["columnas"])
		self.assertIn("Siniestros", res["columnas"])
		self.assertEqual(res["filas"][0][0], "Nuevo León")
		self.assertIn("35.0%", res["filas"][0])

	def test_ejecuta_la_mezcla_contra_la_base(self):
		# Valida el SQL real: count_distinct con filtro y las dos bases.
		base = {
			"doctype": "Pieza",
			"fields": [],
			"filters": {
				"fecha_hora_carga": [
					"between", "2026-09-01 00:00:00", "2026-09-30 23:59:59",
				],
			},
			"aggregations": [{"func": "count", "field": "*", "alias": "piezas"}],
			"group_by": [],
			"order_by": [],
			"limit": 1,
			"render_chart": None,
			"out_of_scope": False,
		}
		spec = api._preparar_spec(
			base, api._pregunta_det(PREGUNTA), "personalizado", PREGUNTA,
			"2026-09-01", "2026-09-30",
		)
		resultado = api.ejecutar(spec, alcance="1")
		self.assertIn("estadolocalidad", resultado["columnas"])
		self.assertIn("total", resultado["columnas"])
		self.assertIn("siniestros", resultado["columnas"])
		self.assertTrue(resultado["filas"])


class TestMezclaFilaTotal(FrappeTestCase):
	"""Fila de Total de la mezcla de medidas (dueño, 2026-12-07)."""

	def test_la_tabla_lleva_fila_de_total(self):
		# “Muestrame la efectividad por región y agrega el total de piezas y de
		# siniestros” (conversación sgi2covldj): los siniestros son únicos y se
		# consultan; no se suman las celdas.
		spec = {
			"group_by": ["estadolocalidad"],
			"aggregations": [
				{"func": "count", "field": "*", "alias": "total"},
				{"func": "count", "field": "*", "alias": "recolectadas"},
				{"func": "count_distinct", "field": "siniestro", "alias": "siniestros"},
			],
			"limit": 50,
		}
		resultado = {
			"columnas": COLS,
			"filas": [
				["Nuevo León", 10000, 1000, 0, 0, 500, 0, 0, 2000],
				["Chihuahua", 5032, 800, 0, 0, 300, 0, 0, 1914],
			],
		}
		columnas, filas = api._tabla_mezcla_medidas(
			spec,
			resultado,
			["efectividad", "recolectadas", "no_recolectadas", "siniestros", "total"],
		)
		tabla = {"columnas": columnas, "filas": filas}
		with patch.object(
			api, "ejecutar", return_value={"columnas": ["siniestros"], "filas": [[3914]]}
		):
			total = api._fila_total(spec, tabla, None, PREGUNTA, None, None, resultado)
		self.assertEqual(total, ["Total", "12.0%", 1800, 800, 3914, 15032])


class TestMezclaSugerencias(FrappeTestCase):
	"""Chips de la mezcla: paquete real sobre la medida principal (2026-12-08)."""

	def test_la_medida_principal_conserva_filtros_y_periodo(self):
		base = {
			"doctype": "Pieza",
			"fields": [],
			"filters": {"estadolocalidad": ["=", "Nuevo León"]},
			"aggregations": [{"func": "count", "field": "*", "alias": "piezas"}],
			"group_by": [],
			"order_by": [],
			"limit": 1,
			"render_chart": None,
			"out_of_scope": False,
		}
		spec = api._preparar_spec(
			base, api._pregunta_det(PREGUNTA), "personalizado", PREGUNTA,
			"2026-09-01", "2026-09-30",
		)
		reducido = api._spec_de_medida_principal(spec)
		self.assertEqual(
			[a["alias"] for a in reducido["aggregations"]], ["total"]
		)
		self.assertEqual(reducido["group_by"], spec["group_by"])
		self.assertEqual(reducido["filters"]["estadolocalidad"], ["=", "Nuevo León"])
		self.assertEqual(reducido["filters"]["fecha_hora_carga"][0], "between")
		self.assertEqual(reducido["filters"]["recolectable"], ["=", 1])
		self.assertNotIn("fecha_hora_recoleccion", reducido["filters"])
		self.assertNotIn("id_estatus", reducido["filters"])

	def test_ask_usa_la_medida_principal_y_ofrece_chips(self):
		frappe.set_user(USUARIO_GNP)
		self.addCleanup(frappe.set_user, "Administrator")
		resultado = {
			"columnas": COLS,
			"filas": [["Nuevo León", 1830, 641, 0, 0, 155, 0, 0, 593]],
			"cobertura": {},
		}
		pack = {
			"analisis": {"tipo": "conteo", "periodo": {}},
			"hallazgos": [],
			"sugerencias": [],
			"consultas": 2,
			"latencia_ms": 5,
		}
		with patch.object(api, "_modo_sugerencias", return_value="Modelo libre"), \
			patch.object(api, "_sugerencias_habilitadas", return_value=True), \
			patch.object(api, "generate_spec") as generar, \
			patch.object(api, "explain") as explicar, \
			patch.object(api, "ejecutar", return_value=resultado), \
			patch.object(api, "_analisis_completo", return_value=pack) as analizar:
			res = api.ask(
				PREGUNTA,
				periodo="personalizado", desde="2026-09-01", hasta="2026-09-30",
			)
		self.assertTrue(res["ok"], res)
		generar.assert_not_called()
		explicar.assert_not_called()
		analizar.assert_called()
		spec_analizado = analizar.call_args.args[0]
		self.assertEqual(
			[a["alias"] for a in spec_analizado["aggregations"]], ["total"]
		)
		self.assertEqual(res["preguntas_sugeridas"], playbooks.preguntas_para("conteo"))
		self.assertEqual(res["sugerencias_modo"], "Playbook")
		self.assertNotIn("**Lo que veo**", res["respuesta"])

	def test_si_el_analisis_no_cabe_no_avisa_y_deja_los_chips(self):
		frappe.set_user(USUARIO_GNP)
		self.addCleanup(frappe.set_user, "Administrator")
		resultado = {
			"columnas": COLS,
			"filas": [["Nuevo León", 1830, 641, 0, 0, 155, 0, 0, 593]],
			"cobertura": {},
		}
		with patch.object(api, "_modo_sugerencias", return_value="Modelo libre"), \
			patch.object(api, "_sugerencias_habilitadas", return_value=True), \
			patch.object(api, "ejecutar", return_value=resultado), \
			patch.object(api, "_analisis_completo", side_effect=api.TiempoPrevisto(90)):
			res = api.ask(
				PREGUNTA,
				periodo="personalizado", desde="2026-09-01", hasta="2026-09-30",
			)
		self.assertTrue(res["ok"], res)
		self.assertNotIn("Reduce el período", res["respuesta"])
		self.assertEqual(res["preguntas_sugeridas"], playbooks.preguntas_para("conteo"))
		self.assertEqual(res["sugerencias_modo"], "Playbook")
