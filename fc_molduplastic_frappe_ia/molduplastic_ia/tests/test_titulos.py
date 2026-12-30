"""Títulos universales: metadata, compositor, filtros, período y Top."""

from unittest.mock import patch

import frappe
from frappe.tests.utils import FrappeTestCase

from fc_molduplastic_frappe_ia.molduplastic_ia import (
	api,
	filtros_semanticos,
	modelo_semantico,
	titulos,
)

USUARIO_GNP = "pruebas.gnp@molduplastic.test"


class TestTitulosEstructurales(FrappeTestCase):
	def test_todas_las_medidas_tienen_titulo_usuario(self):
		for clave, datos in modelo_semantico.MEDIDAS.items():
			with self.subTest(medida=clave):
				titulo = datos.get("titulo_usuario")
				self.assertTrue(titulo, clave)
				self.assertEqual(titulo, titulos.titulo_medida(clave))

	def test_pregunta_motores_2026_compone_titulo_completo(self):
		spec = {
			"doctype": "Pieza",
			"fields": [],
			"filters": {
				"parte_pieza": ["=", "MOTOR"],
			},
			"aggregations": [
				{"func": "count", "field": "*", "alias": "recolectadas"},
				{"func": "count", "field": "*", "alias": "recolectadas_inconsistentes"},
				{"func": "count", "field": "*", "alias": "recolectadas_periodo"},
			],
			"group_by": [],
			"limit": 1,
		}
		self.assertEqual(
			api._titulo_respuesta(
				spec, "cuantos motores se recolectaron en el 2026"
			),
			"Piezas recolectadas de tipo Motor en 2026",
		)
		self.assertEqual(
			filtros_semanticos.sufijo_titulo(spec), " de tipo Motor"
		)

	def test_ask_motores_2026_muestra_titulo_compuesto(self):
		frappe.set_user(USUARIO_GNP)
		self.addCleanup(frappe.set_user, "Administrator")
		resultado = {
			"columnas": [
				"recolectadas",
				"recolectadas_inconsistentes",
				"recolectadas_periodo",
			],
			"filas": [[10, 0, 0]],
			"cobertura": {},
		}
		with patch.object(api, "generate_spec") as generar, \
			patch.object(api, "explain") as explicar, \
			patch.object(api, "ejecutar", return_value=resultado), \
			patch.object(api, "_analisis_completo", return_value=None), \
			patch.object(
				api,
				"_llamada_normalizacion_lexica",
				side_effect=RuntimeError("sin modelo"),
			):
			res = api.ask("cuantos motores se recolectaron en el 2026")
		self.assertTrue(res.get("ok"), res)
		self.assertIn(
			"**Piezas recolectadas de tipo Motor en 2026**",
			res["respuesta"],
		)
		generar.assert_not_called()
		explicar.assert_not_called()

	def test_medida_con_dimension_y_periodo(self):
		spec = {
			"aggregations": [
				{"func": "count", "field": "*", "alias": "ingresadas"}
			],
			"group_by": ["taller_asignado"],
			"filters": {},
		}
		self.assertEqual(
			api._titulo_respuesta(spec, "piezas ingresadas por taller en septiembre"),
			"Piezas ingresadas por Taller en septiembre",
		)
		self.assertEqual(
			api._titulo_respuesta(
				spec, "piezas ingresadas por taller en septiembre de 2026"
			),
			"Piezas ingresadas por Taller en septiembre de 2026",
		)

	def test_efectividad_con_recoleccion_y_region(self):
		spec = {
			"aggregations": [
				{"func": "count", "field": "*", "alias": "total"},
				{"func": "count", "field": "*", "alias": "recolectadas"},
			],
			"group_by": ["region_pais"],
			"filters": {},
		}
		self.assertEqual(
			api._titulo_respuesta(spec, "efectividad por región en 2026"),
			"Efectividad de recolección por Región en 2026",
		)

	def test_filtros_naturales_y_valores_humanizados(self):
		casos = (
			("marca", ["=", "NISSAN"], "Piezas de la marca Nissan"),
			("id_plaza", ["=", "CDMX"], "Piezas de la plaza CDMX"),
			("taller_asignado", ["=", "CELLINI"], "Piezas del taller Cellini"),
			("estadolocalidad", ["=", "JALISCO"], "Piezas del estado Jalisco"),
			("region_pais", ["=", "NORTE"], "Piezas de la región Norte"),
			("parte_pieza", ["=", "MOTOR"], "Piezas de tipo Motor"),
		)
		for campo, cond, esperado in casos:
			with self.subTest(campo=campo):
				spec = {
					"aggregations": [
						{"func": "count", "field": "*", "alias": "piezas"}
					],
					"group_by": [],
					"filters": {campo: cond},
				}
				titulo = api._titulo_respuesta(spec, f"piezas {campo}")
				self.assertEqual(titulo, esperado)
				self.assertNotIn("MOTOR", titulo)
				self.assertNotIn("CELLINI", titulo)

	def test_filtros_multiples_y_sin_alias_internos(self):
		spec = {
			"aggregations": [
				{"func": "count", "field": "*", "alias": "recolectadas"}
			],
			"group_by": [],
			"filters": {
				"taller_asignado": ["=", "CELLINI"],
				"marca": ["=", "NISSAN"],
				"parte_pieza": ["=", "MOTOR"],
			},
		}
		titulo = api._titulo_respuesta(spec, "recolectadas en 2026")
		self.assertEqual(
			titulo,
			"Piezas recolectadas del taller Cellini, de la marca Nissan y de tipo Motor en 2026",
		)
		self.assertNotIn("_", titulo)
		self.assertNotIn("NISSAN", titulo)
		self.assertNotIn("CELLINI", titulo)

	def test_top_descendente_y_ascendente(self):
		base = {
			"aggregations": [
				{
					"func": "count_distinct",
					"field": "siniestro",
					"alias": "siniestros",
				}
			],
			"group_by": ["marca"],
			"order_by": [{"field": "siniestros", "dir": "desc"}],
			"limit": 10,
			"filters": {},
		}
		desc = api._titulo_respuesta(base, "las 10 marcas con más siniestros en 2026")
		self.assertEqual(desc, "Marcas con más siniestros en 2026 (Top 10)")
		asc_spec = {
			**base,
			"order_by": [{"field": "siniestros", "dir": "asc"}],
		}
		asc = api._titulo_respuesta(
			asc_spec, "las 10 marcas con menos siniestros en 2026"
		)
		self.assertEqual(
			asc,
			"Marcas con menos siniestros en 2026 (Top 10, de menor a mayor)",
		)

	def test_top_uno_no_anuncia_top_1(self):
		spec = {
			"aggregations": [
				{"func": "count_distinct", "field": "siniestro", "alias": "siniestros"}
			],
			"group_by": ["marca"],
			"limit": 1,
			"filters": {},
		}
		titulo = api._titulo_respuesta(
			spec, "la marca con más siniestros en 2026"
		)
		self.assertNotIn("Top 1", titulo)
		self.assertIn("en 2026", titulo)

	def test_periodo_corto_en_diferentes_formas(self):
		self.assertEqual(titulos.periodo_corto(pregunta="en 2026"), "en 2026")
		self.assertEqual(
			titulos.periodo_corto(pregunta="en septiembre"), "en septiembre"
		)
		self.assertEqual(
			titulos.periodo_corto(pregunta="en septiembre de 2026"),
			"en septiembre de 2026",
		)
		self.assertEqual(
			titulos.periodo_corto(pregunta="del 1 al 15 de septiembre de 2026"),
			"del 1 al 15 de septiembre de 2026",
		)
		self.assertEqual(titulos.periodo_corto(pregunta="piezas sin período"), "")

	def test_compositor_puro_con_medidas_dimensiones_y_filtros(self):
		titulo = titulos.componer_titulo(
			medidas=["recolectadas"],
			dimensiones=["taller_asignado"],
			filtros=[{"concepto": "marca", "valor": "NISSAN"}],
			periodo="en 2026",
			top=5,
			direccion="asc",
		)
		self.assertEqual(
			titulo,
			"Piezas recolectadas por Taller de la marca Nissan en 2026 "
			"(Top 5, de menor a mayor)",
		)
