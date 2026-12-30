"""Listado de entidades con atributos y medidas (talleres + plaza + pendientes)."""

from unittest.mock import patch

import frappe
from frappe.tests.utils import FrappeTestCase

from fc_molduplastic_frappe_ia.molduplastic_ia import (
	api,
	listados_entidad,
)

USUARIO_GNP = "pruebas.gnp@molduplastic.test"


class TestListadosEntidad(FrappeTestCase):
	def test_detecta_talleres_con_plaza_y_pendientes(self):
		for pregunta in (
			"dame los talleres con plaza y pendientes",
			"dame talleres con su plaza y sus pendientes",
			"lista los talleres con plaza, pendientes",
			"muéstrame los talleres con pendientes y plaza",
		):
			with self.subTest(pregunta=pregunta):
				info = listados_entidad.detectar(pregunta)
				self.assertIsNotNone(info, pregunta)
				self.assertEqual(info["entidad"], "Taller")
				self.assertEqual(info["atributos"], ["plaza"], pregunta)
				self.assertEqual(info["medidas"], ["pendientes"], pregunta)
				if pregunta == "dame los talleres con plaza y pendientes":
					self.assertEqual(
						info["titulo"], "Talleres con plaza y pendientes", pregunta
					)
				else:
					self.assertTrue(info["titulo"].startswith("Talleres con "), pregunta)

	def test_detecta_top_10_y_lo_lleva_a_la_lectura(self):
		for pregunta in (
			"dame los 10 talleres con plaza y pendientes",
			"top 10 talleres con plaza y pendientes",
			"dame 10 talleres con plaza y pendientes",
			"dame los primeros 10 talleres con plaza y pendientes",
			"dame los 10 primeros talleres con plaza y pendientes",
		):
			with self.subTest(pregunta=pregunta):
				info = listados_entidad.detectar(pregunta)
				self.assertIsNotNone(info, pregunta)
				self.assertEqual(info["limite"], 10, pregunta)
				self.assertEqual(info["top_texto"], "Top 10", pregunta)
				self.assertEqual(
					info["titulo"],
					"Talleres con plaza y pendientes (Top 10)",
					pregunta,
				)
		self.assertIsNone(
			api._pide_valor_inexistente(
				"dame los 10 talleres con plaza y pendientes"
			)
		)

	def test_sql_top_10_aplica_limite(self):
		info = listados_entidad.detectar(
			"dame los 10 talleres con plaza y pendientes"
		)
		sql, _params, etiquetas = api._listado_entidad_sql(
			info, "Administrator", "TODAS",
			"2026-12-01 00:00:00", "2026-12-31 23:59:59",
		)
		self.assertEqual(etiquetas, ["Taller", "Plaza", "Pendientes"])
		self.assertTrue(sql.endswith("LIMIT 10"), sql[-40:])

	def test_top_sin_numero_usa_configuracion_y_direccion(self):
		info = listados_entidad.detectar(
			"dame el top de talleres con plaza y pendientes"
		)
		self.assertIsNotNone(info)
		self.assertEqual(info["limite"], 10)
		self.assertEqual(info["origen_limite"], "configurado")
		self.assertEqual(info["direccion"], "desc")
		self.assertEqual(
			info["titulo"], "Talleres con plaza y pendientes (Top 10)"
		)
		configurado = listados_entidad._restricciones.leer_pregunta(
			"dame el top de talleres con plaza y pendientes", top_defecto=7
		)
		self.assertEqual(configurado["limite"], 7)
		self.assertEqual(configurado["origen_limite"], "configurado")

	def test_top_con_menos_ordena_ascendente(self):
		pregunta = "dame los 10 talleres con menos pendientes y plaza"
		info = listados_entidad.detectar(pregunta)
		self.assertIsNotNone(info)
		self.assertEqual(info["limite"], 10)
		self.assertEqual(info["direccion"], "asc")
		self.assertIn("de menor a mayor", info["titulo"])
		sql, _params, _etiquetas = api._listado_entidad_sql(
			info, "Administrator", "TODAS",
			"2026-12-01 00:00:00", "2026-12-31 23:59:59",
		)
		self.assertIn(f"medida_0 ASC, `tabTaller`.`nombre` ASC", sql)
		self.assertTrue(sql.endswith("LIMIT 10"))

	def test_no_pisa_catalogo_conteo_ni_consultas_de_pieza(self):
		for pregunta in (
			"lista los talleres",
			"lista los talleres de la marca Nissan",
			"cuantos talleres hay por plaza",
			"lista las piezas pendientes por taller",
			"piezas pendientes por taller",
		):
			self.assertIsNone(listados_entidad.detectar(pregunta), pregunta)
		self.assertIsNone(api._pide_valor_inexistente(
			"dame los talleres con plaza y pendientes"
		))

	def test_sql_incluye_plaza_pendientes_y_universo(self):
		pregunta = "dame los talleres con plaza y pendientes"
		info = listados_entidad.detectar(pregunta)
		sql, params, etiquetas = api._listado_entidad_sql(
			info, "Administrator", "TODAS",
			"2026-12-01 00:00:00", "2026-12-31 23:59:59",
		)
		self.assertEqual(etiquetas, ["Taller", "Plaza", "Pendientes"])
		self.assertIn("`tabTaller`.`nombre`", sql)
		self.assertIn("tabRecolector-Talleres", sql)
		self.assertIn("GROUP_CONCAT", sql)
		self.assertIn("tabPieza", sql)
		self.assertIn("id_estatus", sql)
		self.assertIn("fecha_hora_recoleccion", sql)
		self.assertIn("rutas_validas", sql)
		self.assertIn("BETWEEN %s AND %s", sql)
		self.assertIn("2026-12-01 00:00:00", params)
		self.assertIn("2026-12-31 23:59:59", params)

	def test_datos_normaliza_sin_plaza(self):
		lectura = {
			"listado_entidad": listados_entidad.detectar(
				"dame los talleres con plaza y pendientes"
			)
		}
		with patch.object(
			frappe.db, "sql",
			return_value=[["TALLER A", "MTY", 4], ["TALLER B", None, 0]],
		):
			datos = api._listado_entidad_datos(
				lectura, "dame los talleres con plaza y pendientes",
				"Administrator", "TODAS",
				"2026-12-01 00:00:00", "2026-12-31 23:59:59",
			)
		self.assertEqual(datos["columnas"], ["Taller", "Plaza", "Pendientes"])
		self.assertEqual(datos["filas"][0], ["TALLER A", "MTY", 4])
		self.assertEqual(datos["filas"][1], ["TALLER B", "Sin plaza", 0])

	def test_planificador_elige_listado_entidad(self):
		q = "dame los talleres con plaza y pendientes"
		plan = api._planificar_turno(q, api._pregunta_det(q))
		self.assertEqual(plan["accion"], "responder_listado_entidad")
		self.assertEqual(plan["fuente"], "listado_entidad")
		self.assertEqual(plan["lectura"]["entidad"], "Taller")

	def test_ask_responde_listado_sin_modelo(self):
		frappe.set_user(USUARIO_GNP)
		self.addCleanup(frappe.set_user, "Administrator")
		info = listados_entidad.detectar("dame los talleres con plaza y pendientes")
		datos = {
			"titulo": info["titulo"],
			"columnas": ["Taller", "Plaza", "Pendientes"],
			"filas": [["TALLER A", "MTY", 4], ["TALLER B", "GDL", 0]],
			"supuestos": [],
			"info": info,
		}
		with patch.object(api, "_listado_entidad_datos", return_value=datos), \
			patch.object(api, "generate_spec") as generar, \
			patch.object(api, "ejecutar") as ejecutar, \
			patch.object(
				api,
				"_llamada_normalizacion_lexica",
				side_effect=RuntimeError("sin modelo"),
			):
			res = api.ask("dame los talleres con plaza y pendientes")
		self.assertTrue(res.get("ok"), res)
		self.assertEqual(res["columnas"], ["Taller", "Plaza", "Pendientes"])
		self.assertEqual(
			res["filas"],
			[["TALLER A", "MTY", "4"], ["TALLER B", "GDL", "0"]],
		)
		self.assertIn("Talleres con plaza y pendientes", res["respuesta"])
		self.assertIn(
			"Orden: Pendientes de mayor a menor y Taller de A a Z.",
			res["respuesta"],
		)
		self.assertEqual(res["metodologia"]["titulo"], "Talleres con plaza y pendientes")
		self.assertEqual(
			res["metodologia"]["orden"]["texto"],
			"Pendientes de mayor a menor y Taller de A a Z",
		)
		self.assertEqual(res["modo_respuesta"], "Código")
		generar.assert_not_called()
		ejecutar.assert_not_called()

	def test_ask_top_10_respeta_limite_titulo_y_metodologia(self):
		frappe.set_user(USUARIO_GNP)
		self.addCleanup(frappe.set_user, "Administrator")
		q = "dame los 10 talleres con plaza y pendientes"
		info = listados_entidad.detectar(q)
		datos = {
			"titulo": info["titulo"],
			"columnas": ["Taller", "Plaza", "Pendientes"],
			"filas": [["TALLER A", "MTY", 4]],
			"supuestos": [],
			"info": info,
		}
		with patch.object(api, "_listado_entidad_datos", return_value=datos), \
			patch.object(api, "generate_spec") as generar, \
			patch.object(api, "ejecutar") as ejecutar, \
			patch.object(
				api,
				"_llamada_normalizacion_lexica",
				side_effect=RuntimeError("sin modelo"),
			):
			res = api.ask(q)
		self.assertTrue(res.get("ok"), res)
		self.assertIn(
			"Talleres con plaza y pendientes (Top 10)", res["respuesta"]
		)
		self.assertEqual(res["metodologia"]["limite"], 10)
		self.assertEqual(res["metodologia"]["top_texto"], "Top 10")
		self.assertEqual(
			res["metodologia"]["orden"]["texto"],
			"Pendientes de mayor a menor y Taller de A a Z",
		)
		self.assertEqual(res["columnas"], ["Taller", "Plaza", "Pendientes"])
		generar.assert_not_called()
		ejecutar.assert_not_called()
