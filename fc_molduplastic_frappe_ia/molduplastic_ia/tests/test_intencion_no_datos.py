"""Detección de preguntas de ayuda, explicación y sugerencia (no datos)."""

from unittest.mock import patch

import frappe
from frappe.tests.utils import FrappeTestCase

from fc_molduplastic_frappe_ia.molduplastic_ia import (
	api,
	ayuda,
	intencion_no_datos,
)


class TestIntencionNoDatos(FrappeTestCase):
	def test_capacidades_por_objeto_meta_y_modal(self):
		for pregunta in (
			"que medidas puedo consultar",
			"¿Qué medidas puedo consultar?",
			"que datos puedo consultar",
			"que indicadores tiene el asistente",
			"que informacion manejas",
			"que tipos de medidas existen",
			"que preguntas puedo hacer",
			"cuales son mis opciones de analisis",
			"explicame que medidas puedo consultar",
			"¿Qué puedes hacer?",
			"¿Qué puedes consultar?",
		):
			with self.subTest(pregunta=pregunta):
				self.assertEqual(ayuda.detectar_tipo(pregunta), "capacidades", pregunta)
				self.assertEqual(
					intencion_no_datos.tipo(pregunta), "capacidades", pregunta
				)
				self.assertEqual(api.intencion_de_pregunta(pregunta), "capacidades", pregunta)

	def test_sugerencias_de_consulta(self):
		for pregunta in (
			"dame ideas de que analizar",
			"que me recomiendas consultar",
			"que preguntas me sugieres hacer",
			"dame ejemplos de preguntas para consultar",
			"¿por dónde puedo empezar?",
		):
			with self.subTest(pregunta=pregunta):
				self.assertEqual(ayuda.detectar_tipo(pregunta), "sugerencia", pregunta)
				self.assertEqual(
					intencion_no_datos.tipo(pregunta), "sugerencia", pregunta
				)
				res = ayuda.responder(pregunta, user="Administrator")
				self.assertEqual(res["tipo"], "sugerencia")
				self.assertIn("Sugerencias para consultar", res["texto"])
				self.assertEqual(res["sugerencias"], [])

	def test_no_confunde_consultas_de_datos_ni_de_negocio(self):
		for pregunta in (
			"cuantas piezas ingresaron en septiembre",
			"que es la efectividad por taller en septiembre",
			"efectividad por taller en septiembre",
			"que talleres me recomiendas revisar",
			"que medidas hay por plaza",
			"cuantas medidas de puerta hay en el inventario",
			"que es efectividad",
			"como se calcula la efectividad",
			"hola",
		):
			with self.subTest(pregunta=pregunta):
				self.assertIsNone(intencion_no_datos.tipo(pregunta), pregunta)
		# Las de negocio siguen su flujo existente.
		self.assertIsNone(ayuda.detectar_tipo("que medidas hay por plaza"))
		self.assertIsNone(ayuda.detectar_tipo("que talleres me recomiendas revisar"))
		self.assertEqual(ayuda.detectar_tipo("que es efectividad"), "definicion")
		self.assertEqual(
			ayuda.detectar_tipo("como se calcula la efectividad"), "metodologia"
		)

	def test_capacidades_incluye_medidas_del_catalogo(self):
		res = ayuda.responder("que medidas puedo consultar", user="Administrator")
		self.assertEqual(res["tipo"], "capacidades")
		self.assertEqual(res["clave"], "capacidades_medidas")
		self.assertIn("**Ingresadas**", res["texto"])
		self.assertIn("**Efectividad**", res["texto"])
		self.assertIn("**Precio promedio**", res["texto"])
		# Solo el listado de medidas: sin el texto general de capacidades.
		self.assertNotIn("Puedo ayudarle", res["texto"])
		self.assertNotIn("Medir y resumir", res["texto"])
		self.assertNotIn("Medidas disponibles", res["texto"])

	def test_capacidades_de_dimensiones_solo_lista_dimensiones(self):
		res = ayuda.responder("que dimensiones puedo consultar", user="Administrator")
		self.assertEqual(res["clave"], "capacidades_dimensiones")
		self.assertIn("**Taller**:", res["texto"])
		self.assertIn("**Plaza**:", res["texto"])
		self.assertIn("centro de reparación", res["texto"].lower())
		self.assertNotIn("Puedo ayudarle", res["texto"])

	def test_ask_responde_ayuda_sin_modelo_ni_bd(self):
		frappe.set_user("Administrator")
		self.addCleanup(frappe.set_user, "Administrator")
		with patch.object(api, "generate_spec") as generar, \
			patch.object(api, "ejecutar") as ejecutar, \
			patch.object(
				api, "_llamada_normalizacion_lexica",
				side_effect=RuntimeError("sin modelo"),
			), \
			patch.object(
				ayuda, "_texto_de_catalogo",
				side_effect=AssertionError("no debe leer IA Ayuda"),
			):
			res = api.ask("que medidas puedo consultar", universo="TODAS")
		self.assertTrue(res.get("ok"), res)
		self.assertTrue(res.get("sin_consulta"))
		self.assertEqual(res.get("intencion"), "capacidades")
		self.assertEqual(res.get("ayuda_tipo"), "capacidades")
		self.assertEqual(res.get("ayuda_origen"), "codigo")
		self.assertEqual(res.get("ayuda_clave"), "capacidades_medidas")
		self.assertIn("**Ingresadas**", res["respuesta"])
		self.assertIn("**Efectividad**", res["respuesta"])
		self.assertNotIn("Puedo ayudarle", res["respuesta"])
		self.assertNotIn("Medir y resumir", res["respuesta"])
		generar.assert_not_called()
		ejecutar.assert_not_called()
