"""Mezcla de medidas y dimensión en una sola pregunta."""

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
