"""Mezcla de medidas y dimensión en una sola pregunta."""

from unittest.mock import patch

import frappe
from frappe.tests.utils import FrappeTestCase

from fc_molduplastic_frappe_ia.molduplastic_ia import api, contrato, playbooks, query_executor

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
COLS_REGION = ["region_pais"] + COLS[1:]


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
		for esperado in ("total", "recolectadas", "no_recolectadas", "pendientes", "siniestros"):
			self.assertIn(esperado, alias)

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

	def test_la_medida_pedida_gana_en_el_orden_implicito(self):
		spec = {
			"aggregations": [
				{"alias": "total"},
				{"alias": "recolectadas"},
				{"alias": "recolectadas_inconsistentes"},
				{"alias": "siniestros"},
			]
		}
		pregunta = (
			"Muestrame la efectividad por región y agrega el total de piezas "
			"y de siniestros"
		)
		self.assertEqual(
			api._alias_de_medida_por_orden(spec, pregunta), "total"
		)
		self.assertEqual(
			api._alias_de_medida_por_orden(spec, "efectividad por región"),
			"total",
		)
		self.assertEqual(
			api._alias_de_medida_por_orden(
				spec, "efectividad por región y siniestros, ordena por siniestros"
			),
			"siniestros",
		)
		solo_efec = {"aggregations": [{"alias": "total"}, {"alias": "recolectadas"}]}
		self.assertEqual(
			api._alias_de_medida_por_orden(solo_efec, "efectividad por taller"), "total"
		)

	def test_matriz_de_medidas_y_orden_de_la_mezcla(self):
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
		}
		casos = (
			(
				"Muestrame la efectividad por región y agrega el total de "
				"piezas y de siniestros",
				"total", "desc", "total",
				{"total", "recolectadas", "siniestros"},
			),
			(
				"efectividad por región, siniestros",
				"siniestros", "desc", "siniestros",
				{"total", "recolectadas", "siniestros"},
			),
			(
				"efectividad por región y siniestros, ordena por siniestros "
				"de menor a mayor",
				"siniestros", "asc", "siniestros",
				{"total", "recolectadas", "siniestros"},
			),
			(
				"efectividad por región y siniestros, ordena por total de menor a mayor",
				"total", "asc", "total",
				{"total", "recolectadas", "siniestros"},
			),
			(
				"efectividad por región y siniestros, ordena por efectividad "
				"de menor a mayor",
				"efectividad", "asc", "efectividad",
				{"total", "recolectadas", "siniestros"},
			),
		)
		for pregunta, campo, direccion, alias_sql, esperados in casos:
			self.assertTrue(api._pide_mezcla_medidas(pregunta), pregunta)
			cfg = api._orden_mezcla(pregunta)
			self.assertEqual(cfg["campo"], campo, pregunta)
			self.assertEqual(cfg["dir"], direccion, pregunta)
			spec = api._completar_mezcla_medidas(
				{**base, "aggregations": [dict(a) for a in base["aggregations"]]},
				pregunta,
			)
			self.assertEqual(spec["group_by"], ["region_pais"], pregunta)
			self.assertEqual(
				spec["order_by"], [{"field": alias_sql, "dir": direccion}], pregunta
			)
			agns = {str(a.get("alias") or "").lower() for a in spec["aggregations"]}
			self.assertTrue(esperados <= agns, (pregunta, agns))
			spec_validado = api.validar_spec(spec)
			self.assertEqual(
				spec_validado["order_by"], [{"field": alias_sql, "dir": direccion}], pregunta
			)

	def test_el_orden_por_efectividad_se_calcula_en_el_sql(self):
		spec = {
			"doctype": "Pieza",
			"fields": [],
			"filters": {},
			"aggregations": [
				{"func": "count", "field": "*", "alias": "total"},
				{"func": "count", "field": "*", "alias": "recolectadas"},
				{"func": "count", "field": "*", "alias": "recolectadas_inconsistentes"},
			],
			"group_by": ["region_pais"],
			"order_by": [{"field": "efectividad", "dir": "asc"}],
			"limit": 50,
		}
		sql, _ = query_executor._sql_de_consulta("tabPieza", spec, "1=1", [])
		self.assertIn("ORDER BY (CASE WHEN", sql)
		self.assertIn("ASC LIMIT %s", sql)

	def test_el_contrato_no_repite_los_grupos_con_columnas_de_medida(self):
		# Regresión: “y agrega el total de piezas y de siniestros” hacía que el
		# contrato pidiera las columnas piezades y siniestro; la reparación las
		# metía al group_by y la tabla salía con una fila por región × pieza ×
		# siniestro (región repetida). El spec de la mezcla ya trae las medidas.
		pregunta = (
			"Muestrame la efectividad por región y agrega el total de piezas "
			"y de siniestros"
		)
		self.assertEqual(api._columnas_para_contrato(pregunta), [])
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
		des = api._descomposicion_semantica(api._pregunta_det(pregunta))
		spec, marco, resultado, reparado = api._verificar_contrato_spec(
			spec, pregunta, descomposicion=des,
			pregunta_det=api._pregunta_det(pregunta),
		)
		self.assertTrue(resultado["cumple"], resultado)
		self.assertFalse(reparado)
		self.assertEqual(spec["group_by"], ["region_pais"])
		self.assertNotIn("piezades", spec["group_by"])
		self.assertNotIn("siniestro", spec["group_by"])
		self.assertFalse(
			any(o.get("tipo") == "columna" for o in contrato.obligaciones(marco))
		)

	def test_el_contrato_excluye_columnas_en_otras_familias_con_formato(self):
		for pregunta in (
			"efectividad por región y agrega siniestros",
			"efectividad por región y agrega el total de piezas",
			"recolectadas y no recolectadas por estado y agrega siniestros",
			"resumen de piezas por región y agrega la columna de siniestro y marca",
			"efectividad por taller con al menos 500 piezas",
		):
			self.assertEqual(
				api._columnas_para_contrato(pregunta), [], pregunta
			)

	def test_reparacion_no_agrupa_por_el_campo_de_un_count_distinct(self):
		spec = {
			"doctype": "Pieza",
			"fields": [],
			"filters": {},
			"aggregations": [
				{"func": "count", "field": "*", "alias": "total"},
				{"func": "count_distinct", "field": "siniestro", "alias": "siniestros"},
			],
			"group_by": ["region_pais"],
			"order_by": [],
			"limit": 50,
		}
		reparado = api._reparar_spec_para_contrato(
			spec,
			{},
			{"faltantes": [{"tipo": "columna", "valor": "siniestro"}]},
		)
		self.assertEqual(reparado["group_by"], ["region_pais"])

	def test_orden_por_medida_pedida_no_por_recolectadas(self):
		# La efectividad usa `recolectadas` por dentro, pero si no se pidió no
		# puede ser el criterio de orden: manda una medida pedida (`total` aquí).
		pregunta = (
			"Muestrame la efectividad por región y agrega el total de piezas "
			"y de siniestros"
		)
		cfg = api._orden_mezcla(pregunta, api._medidas_mezcla_para_mostrar(pregunta))
		self.assertEqual(cfg["campo"], "total")
		self.assertEqual(cfg["dir"], "desc")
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
		self.assertEqual(spec["order_by"], [{"field": "total", "dir": "desc"}])
		resultado = {
			"columnas": COLS_REGION,
			"filas": [
				["Norte", 100, 10, 0, 0, 0, 0, 0, 50],
				["Sur", 300, 10, 0, 0, 0, 0, 0, 10],
			],
		}
		_, filas = api._tabla_mezcla_medidas(
			spec, resultado, api._medidas_mezcla_para_mostrar(pregunta),
			pregunta=pregunta,
		)
		self.assertEqual([f[0] for f in filas], ["Sur", "Norte"])

	def test_orden_explicito_manda_sobre_el_implicito(self):
		pregunta = (
			"Muestrame la efectividad por región y agrega el total de piezas "
			"y de siniestros, ordenado por siniestros de menor a mayor"
		)
		self.assertEqual(api._orden_explicito_mezcla(pregunta), "siniestros")
		cfg = api._orden_mezcla(pregunta, api._medidas_mezcla_para_mostrar(pregunta))
		self.assertEqual(cfg["campo"], "siniestros")
		self.assertEqual(cfg["dir"], "asc")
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
		self.assertEqual(spec["order_by"], [{"field": "siniestros", "dir": "asc"}])
		des = api._descomposicion_semantica(api._pregunta_det(pregunta))
		self.assertEqual(des["orden"], "asc")
		spec_final, _marco, resultado_contrato, _reparado = (
			api._verificar_contrato_spec(
				spec, pregunta, descomposicion=des,
				pregunta_det=api._pregunta_det(pregunta),
			)
		)
		self.assertTrue(resultado_contrato["cumple"], resultado_contrato)
		self.assertEqual(spec_final["order_by"], [{"field": "siniestros", "dir": "asc"}])
		resultado = {
			"columnas": COLS_REGION,
			"filas": [
				["Norte", 500, 10, 0, 0, 0, 0, 0, 50],
				["Sur", 100, 10, 0, 0, 0, 0, 0, 5],
			],
		}
		_, filas = api._tabla_mezcla_medidas(
			spec, resultado, api._medidas_mezcla_para_mostrar(pregunta),
			pregunta=pregunta,
		)
		self.assertEqual([f[0] for f in filas], ["Sur", "Norte"])

	def test_orden_explicito_reconoce_direccion_y_no_confunde_dimension(self):
		for pregunta, esperado in (
			("efectividad por región y siniestros de mayor a menor por siniestros", "siniestros"),
			("efectividad por región y siniestros, de menor a mayor por el total", "total"),
			("efectividad por región ordena por la efectividad ascendente", "efectividad"),
			("efectividad por región y siniestros", None),
			("efectividad por región y agrega el total de piezas y de siniestros", None),
		):
			self.assertEqual(
				api._orden_explicito_mezcla(pregunta), esperado, pregunta
			)
		cfg = api._orden_mezcla(
			"efectividad por región y siniestros de mayor a menor por siniestros"
		)
		self.assertEqual(cfg, {"campo": "siniestros", "dir": "desc", "explicito": True})
		cfg_ef = api._orden_mezcla(
			"efectividad por región y agrega total y siniestros, "
			"ordena por efectividad de menor a mayor"
		)
		self.assertEqual(
			cfg_ef, {"campo": "efectividad", "dir": "asc", "explicito": True}
		)

	def test_orden_explicito_por_total_agrega_la_medida_si_faltaba(self):
		pregunta = (
			"efectividad por región y siniestros, ordena por total de menor a mayor"
		)
		self.assertIn("total", api._medidas_mezcla_para_mostrar(pregunta))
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
		self.assertEqual(spec["order_by"], [{"field": "total", "dir": "asc"}])
		self.assertTrue(
			any(a.get("alias") == "total" for a in spec["aggregations"])
		)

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
		self.assertIn("Total(ingresadas) de mayor a menor", res["respuesta"])
		self.assertNotIn("Recolectadas de mayor a menor", res["respuesta"])

	def test_pregunta_del_dueno_no_agrupa_por_siniestro(self):
		# Regresión (2026-12-18): la descomposición metía “siniestro” como
		# segunda dimensión y el contrato la reparaba en el group_by, así que la
		# tabla salía con una fila por siniestro y repetía el estado (534 filas).
		pregunta = (
			"Muestrame información por estado, efectividad, no entregado, "
			"recolectado, pendiente, total de piezas y siniestros"
		)
		self.assertEqual(
			api._medidas_mezcla(pregunta),
			[
				"efectividad", "no_recolectadas", "recolectadas",
				"pendientes", "total", "siniestros",
			],
		)
		des = api._descomposicion_semantica(api._pregunta_det(pregunta))
		self.assertEqual(des["agrupacion"], ["estado"])
		self.assertEqual(des["dimensiones"], ["estado"])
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
			"2026-12-01", "2026-12-18",
		)
		self.assertEqual(spec["group_by"], ["estadolocalidad"])
		spec, _marco, resultado, reparado = api._verificar_contrato_spec(
			spec, pregunta,
			descomposicion=des,
			pregunta_det=api._pregunta_det(pregunta),
		)
		self.assertTrue(resultado["cumple"], resultado)
		self.assertFalse(reparado)
		self.assertEqual(spec["group_by"], ["estadolocalidad"])
		alias = [a.get("alias") for a in spec["aggregations"]]
		self.assertIn("pendientes", alias)
		self.assertIn("siniestros", alias)

	def test_tabla_de_la_pregunta_del_dueno_incluye_pendientes_y_respeta_limit(self):
		spec = {
			"group_by": ["estadolocalidad"],
			"limit": 2,
		}
		columnas_resultado = COLS + ["pendientes"]
		filas = [
			["Nuevo León", 46, 0, 0, 0, 0, 0, 0, 1, 12],
			["Jalisco", 13, 0, 0, 0, 0, 0, 0, 1, 5],
			["Chihuahua", 9, 0, 0, 0, 0, 0, 0, 1, 4],
		]
		columnas, filas_tabla = api._tabla_mezcla_medidas(
			spec,
			{"columnas": columnas_resultado, "filas": filas},
			api._medidas_mezcla(
				"Muestrame información por estado, efectividad, no entregado, "
				"recolectado, pendiente, total de piezas y siniestros"
			),
		)
		self.assertIn("Pendientes", columnas)
		self.assertEqual(len(filas_tabla), 2)
		self.assertEqual(filas_tabla[0][0], "Nuevo León")
		self.assertEqual(filas_tabla[0][columnas.index("Pendientes")], 12)
		self.assertEqual(filas_tabla[0][columnas.index("Siniestros")], 1)

	def test_limite_sql_de_la_mezcla_no_se_amplia(self):
		from fc_molduplastic_frappe_ia.molduplastic_ia import query_executor

		spec = {
			"doctype": "Pieza",
			"fields": [],
			"filters": {},
			"aggregations": [
				{"func": "count", "field": "*", "alias": "total"},
				{"func": "count", "field": "*", "alias": "recolectadas"},
				{"func": "count", "field": "*", "alias": "no_recolectadas"},
				{"func": "count", "field": "*", "alias": "inconsistentes_no_recolectadas"},
				{"func": "count", "field": "*", "alias": "rezagadas_no_recolectadas"},
				{"func": "count", "field": "*", "alias": "pendientes"},
				{"func": "count_distinct", "field": "siniestro", "alias": "siniestros"},
			],
			"group_by": ["estadolocalidad"],
			"limit": 50,
		}
		self.assertEqual(query_executor._limite_sql(spec), 50)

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
