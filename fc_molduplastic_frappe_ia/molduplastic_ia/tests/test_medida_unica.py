"""Consultas de una sola medida: ruta determinista, KPI y ambigüedad."""

from unittest.mock import patch

import frappe
from frappe.tests.utils import FrappeTestCase

from fc_molduplastic_frappe_ia.molduplastic_ia import (
	ambiguedad,
	api,
	modelo_semantico,
)

USUARIO_GNP = "pruebas.gnp@molduplastic.test"


class TestMedidaUnicaDeterminista(FrappeTestCase):
	def test_matriz_todas_las_medidas_con_agregacion_canonica(self):
		marco_base = {
			"medida": "",
			"medidas": [],
			"dimensiones": [],
			"filtros": [],
			"proyeccion": [],
			"orden": None,
			"limite": None,
			"min_ingresadas": None,
			"comparacion": None,
			"seguimiento": False,
			"conflictos": [],
		}
		medidas = []
		for clave in modelo_semantico.MEDIDAS:
			if not api._aggs_genericas_de_medida(
				clave, "2026-09-01 00:00:00", "2026-09-30 23:59:59"
			):
				continue
			medidas.append(clave)
			with self.subTest(medida=clave):
				marco = dict(marco_base, medida=clave, medidas=[clave])
				spec = api._spec_canonico_desde_marco(marco, "x")
				self.assertIsNotNone(spec, clave)
				self.assertEqual(spec["group_by"], [], clave)
				self.assertEqual(spec["limit"], 1, clave)
				self.assertEqual(spec["fields"], [], clave)
				self.assertFalse(spec.get("order_by"), clave)
				self.assertTrue(spec.get("aggregations"), clave)
				self.assertEqual(api._clave_medida_unica_spec(spec), clave)
		self.assertGreaterEqual(len(medidas), 18)

	def test_resolucion_canonica_de_paraguas_en_texto_libre(self):
		for pregunta, clave in (
			("cuantas rezagadas hay", "rezagadas"),
			("¿Cuántas rezagadas hay?", "rezagadas"),
			("cuantas inconsistentes hay", "inconsistentes"),
			("cuantas piezas no recolectadas hay", "no_recolectadas"),
			("cuantas piezas hay", "ingresadas"),
		):
			with self.subTest(pregunta=pregunta):
				self.assertEqual(
					api._medidas.resolver_en_texto(pregunta), clave
				)

	def test_paraguas_rezagadas_por_componentes_sin_sumar(self):
		pregunta = "cuantas rezagadas hay"
		det = api._pregunta_det(pregunta)
		marco = api._marco_semantico.construir(det)
		self.assertEqual(marco["medida"], "rezagadas")
		plan = api._planificar_turno(pregunta, det)
		self.assertEqual(plan["accion"], "responder_medida_unica")
		spec = api._spec_canonico_desde_marco(marco, det)
		self.assertIsNotNone(spec)
		self.assertEqual(spec["group_by"], [])
		self.assertEqual(spec["limit"], 1)
		self.assertEqual(
			[a["alias"] for a in spec["aggregations"]],
			["rezagadas_recolectadas", "rezagadas_no_recolectadas"],
		)
		self.assertEqual(api._clave_medida_unica_spec(spec), "rezagadas")

	def test_ask_paraguas_muestra_componentes_sin_total(self):
		frappe.set_user(USUARIO_GNP)
		self.addCleanup(frappe.set_user, "Administrator")
		resultado = {
			"columnas": [
				"rezagadas_recolectadas", "rezagadas_no_recolectadas",
			],
			"filas": [[120, 45]],
			"cobertura": {},
		}
		with patch.object(api, "generate_spec") as generar, \
			patch.object(api, "explain") as explicar, \
			patch.object(api, "ejecutar", return_value=resultado) as ejecutar, \
			patch.object(api, "_analisis_completo", return_value=None), \
			patch.object(
				api,
				"_llamada_normalizacion_lexica",
				side_effect=RuntimeError("sin modelo"),
			):
			res = api.ask("cuantas rezagadas hay")
		self.assertTrue(res.get("ok"), res)
		texto = res["respuesta"]
		self.assertIn("**Rezagadas**", texto)
		self.assertIn("**Rezagadas recolectadas**: 120 piezas", texto)
		self.assertIn("**Rezagadas no recolectadas**: 45 piezas", texto)
		# Los componentes se muestran por separado; no se suma el total.
		self.assertNotIn("165", texto)
		self.assertNotIn("Total", texto)
		self.assertIsNone(res.get("columnas"))
		self.assertIsNone(res.get("filas"))
		generar.assert_not_called()
		explicar.assert_not_called()
		ejecutar.assert_called_once()

	def test_planificador_marca_medida_unica_y_no_cambia_las_agrupadas(self):
		unica = api._planificar_turno(
			"cuantas piezas hay", api._pregunta_det("cuantas piezas hay")
		)
		self.assertEqual(unica["accion"], "responder_medida_unica")
		self.assertEqual(unica["fuente"], "pieza")
		agrupada = api._planificar_turno(
			"efectividad por taller en septiembre",
			api._pregunta_det("efectividad por taller en septiembre"),
		)
		self.assertEqual(agrupada["accion"], "continuar_flujo")
		self.assertEqual(agrupada["fuente"], "pieza")

	def test_ask_medida_unica_arma_kpi_sin_modelo_ni_tabla(self):
		frappe.set_user(USUARIO_GNP)
		self.addCleanup(frappe.set_user, "Administrator")
		resultado = {
			"columnas": ["piezas"],
			"filas": [[1193]],
			"cobertura": {},
			"total_filas": 1,
		}
		with patch.object(api, "generate_spec") as generar, \
			patch.object(api, "explain") as explicar, \
			patch.object(api, "ejecutar", return_value=resultado) as ejecutar, \
			patch.object(api, "_analisis_completo", return_value=None), \
			patch.object(
				api,
				"_llamada_normalizacion_lexica",
				side_effect=RuntimeError("sin modelo"),
			):
			res = api.ask("¿Cuántas piezas hay?")
		self.assertTrue(res.get("ok"), res)
		self.assertIn("**Piezas**", res["respuesta"])
		self.assertIn("**1,193** piezas", res["respuesta"])
		self.assertIsNone(res.get("columnas"))
		self.assertIsNone(res.get("filas"))
		generar.assert_not_called()
		explicar.assert_not_called()
		ejecutar.assert_called_once()

	def test_ask_precio_total_y_efectividad_en_codigo(self):
		frappe.set_user(USUARIO_GNP)
		self.addCleanup(frappe.set_user, "Administrator")
		casos = (
			(
				"precio total",
				{"columnas": ["precios"], "filas": [[12345.67]], "cobertura": {}},
				("**Valor total de las piezas**", "**$12,345.67**"),
			),
			(
				"efectividad",
				{
					"columnas": [
						"total", "recolectadas",
						"recolectadas_inconsistentes", "recolectadas_periodo",
					],
					"filas": [[100, 30, 0, 0]],
					"cobertura": {},
				},
				("**Efectividad de recolección**", "**30.0%**", "Objetivo:"),
			),
		)
		for pregunta, resultado, esperados in casos:
			with self.subTest(pregunta=pregunta):
				with patch.object(api, "generate_spec") as generar, \
					patch.object(api, "explain") as explicar, \
					patch.object(api, "ejecutar", return_value=resultado), \
					patch.object(api, "_analisis_completo", return_value=None), \
					patch.object(
						api,
						"_llamada_normalizacion_lexica",
						side_effect=RuntimeError("sin modelo"),
					):
					res = api.ask(pregunta)
				self.assertTrue(res.get("ok"), res)
				for esperado in esperados:
					self.assertIn(esperado, res["respuesta"])
				generar.assert_not_called()
				explicar.assert_not_called()


class TestMedidaAisladaAmbigua(FrappeTestCase):
	def setUp(self):
		frappe.set_user("Administrator")
		self.addCleanup(frappe.set_user, "Administrator")

	def test_precio_suelto_pregunta_total_o_promedio(self):
		amb = ambiguedad.detectar("precio", solo_materiales=True)
		self.assertTrue(
			any(a.get("tipo") == "medida_aislada_ambigua" for a in amb)
		)
		acl = api._aclaracion_medida_aislada("precio")
		self.assertIsNotNone(acl)
		self.assertIn("Precio total", acl["pregunta"])
		self.assertIn("Precio promedio", acl["pregunta"])
		self.assertIn("¿Cuál es el precio total?", acl["opciones"])
		self.assertIn("¿Cuál es el precio promedio?", acl["opciones"])

	def test_medida_completa_no_es_ambigua(self):
		for pregunta in (
			"precio promedio",
			"precio total",
			"cuantas piezas hay",
			"efectividad",
		):
			self.assertIsNone(api._aclaracion_medida_aislada(pregunta), pregunta)

	def test_ask_precio_suelto_pide_aclaracion_sin_consultar(self):
		with patch.object(api, "generate_spec") as generar, \
			patch.object(api, "ejecutar") as ejecutar, \
			patch.object(
				api,
				"_llamada_normalizacion_lexica",
				side_effect=RuntimeError("sin modelo"),
			):
			res = api.ask("precio", universo="TODAS")
		self.assertTrue(res.get("ok"), res)
		self.assertEqual(res.get("sugerencias_modo"), "Aclaración")
		self.assertIn("Precio total", res["respuesta"])
		self.assertIn("Precio promedio", res["respuesta"])
		self.assertIsNone(res.get("columnas"))
		generar.assert_not_called()
		ejecutar.assert_not_called()
