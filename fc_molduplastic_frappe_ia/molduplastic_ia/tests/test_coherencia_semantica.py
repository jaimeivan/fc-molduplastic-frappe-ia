"""Coherencia semántica entre medida y dimensiones por grano (regresión).

“Construye una tabla que muestre número de siniestros por pieza y estatus de
recolección” no debe ejecutarse: `siniestros` es COUNT DISTINCT a nivel de
siniestro y `estatus de recolección` es un atributo de cada Pieza.
"""

from unittest.mock import patch

import frappe
from frappe.tests.utils import FrappeTestCase

from fc_molduplastic_frappe_ia.molduplastic_ia import (
	ambiguedad,
	api,
	coherencia_semantica,
	modelo_semantico,
)

USUARIO_GNP = "pruebas.gnp@molduplastic.test"
PREGUNTA = (
	"Construye una tabla que muestre número de siniestros por pieza y "
	"estatus de recolección"
)


class TestCoherenciaSemantica(FrappeTestCase):
	def test_granos_declarados_en_el_modelo(self):
		self.assertEqual(modelo_semantico.validar_modelo(), [])
		self.assertEqual(modelo_semantico.grano_medida("siniestros"), "Siniestro")
		self.assertEqual(modelo_semantico.grano_medida("piezas"), "Pieza")
		self.assertEqual(modelo_semantico.grano_dimension("id_estatus"), "Pieza")
		self.assertEqual(modelo_semantico.grano_dimension("marca"), "Siniestro")
		self.assertIn("medida_dimension_incompatible", ambiguedad.TAXONOMIA)

	def test_siniestros_incompatible_con_atributos_de_pieza(self):
		conflictos = coherencia_semantica.evaluar(
			"siniestros", ["parte_pieza", "id_estatus"]
		)
		self.assertEqual(
			[c["dimension"] for c in conflictos],
			["id_estatus"],
		)
		self.assertEqual(conflictos[0]["tipo"], "medida_dimension_incompatible")
		self.assertEqual(conflictos[0]["grano_medida"], "Siniestro")
		self.assertEqual(conflictos[0]["grano_dimension"], "Pieza")
		# `parte_pieza` se conserva como pertenencia explícita aprobada.
		self.assertEqual(
			coherencia_semantica.evaluar("siniestros", ["parte_pieza"]), []
		)
		self.assertTrue(
			coherencia_semantica.evaluar("siniestros", ["id_recoleccion"])
		)

	def test_medidas_de_pieza_si_aceptan_dimensiones_de_pieza(self):
		for medida in ("piezas", "recolectadas", "efectividad", "precio_promedio"):
			self.assertEqual(
				coherencia_semantica.evaluar(
					medida, ["parte_pieza", "id_estatus"]
				),
				[],
				medida,
			)

	def test_estatus_de_recoleccion_es_dimension_y_no_resumen(self):
		for pregunta in (
			PREGUNTA,
			"piezas por tipo de pieza y estatus de recolección",
			"siniestros por estatus de recolección",
			"muestra las piezas por tipo de pieza y estatus de recolección",
		):
			det = api._pregunta_det(pregunta)
			self.assertFalse(api._pide_resumen(det), pregunta)
			self.assertFalse(api._pide_recolecciones_del_periodo(det), pregunta)
			self.assertFalse(api._pide_conteo_recolecciones(det), pregunta)
		self.assertTrue(api._pide_resumen("¿cuál es el estado de la recolección?"))
		self.assertTrue(
			api._pide_recolecciones_del_periodo("lista las recolecciones del mes")
		)

	def test_aclaracion_explica_incoherencia_y_ofrece_chips_validos(self):
		det = api._pregunta_det(PREGUNTA)
		acl = api._aclaracion_medida_dimension_incompatible(det)
		self.assertIsNotNone(acl)
		self.assertIn("no tiene coherencia", acl["pregunta"])
		self.assertIn("Siniestros", acl["pregunta"])
		self.assertIn("Estatus de recolección", acl["pregunta"])
		chips = acl["opciones"]
		self.assertGreaterEqual(len(chips), 2)
		self.assertIn(
			"¿Cuántas piezas hay por tipo de pieza y estatus de recolección?",
			chips,
		)
		self.assertIn("¿Cuántos siniestros hay por tipo de pieza?", chips)
		for chip in chips:
			self.assertIsNone(
				api._aclaracion_medida_dimension_incompatible(
					api._pregunta_det(chip)
				),
				chip,
			)
		# Preguntas coherentes siguen sin pedir aclaración por este motivo.
		for pregunta in (
			"siniestros por pieza",
			"siniestros por tipo de pieza",
			"piezas por tipo de pieza y estatus de recolección",
			"siniestros por marca",
		):
			self.assertIsNone(
				api._aclaracion_medida_dimension_incompatible(
					api._pregunta_det(pregunta)
				),
				pregunta,
			)

	def test_ask_pide_aclaracion_antes_de_generar_spec_o_ejecutar(self):
		frappe.set_user(USUARIO_GNP)
		self.addCleanup(frappe.set_user, "Administrator")
		with patch.object(api, "generate_spec") as generar, patch.object(
			api, "ejecutar"
		) as ejecutar, patch.object(
			api,
			"_llamada_normalizacion_lexica",
			side_effect=RuntimeError("sin modelo"),
		):
			res = api.ask(PREGUNTA)
		self.assertTrue(res.get("ok"), res)
		self.assertIn("no tiene coherencia", res.get("respuesta") or "")
		self.assertEqual(res.get("sugerencias_modo"), "Aclaración")
		self.assertGreaterEqual(len(res.get("preguntas_sugeridas") or []), 2)
		self.assertIsNone(res.get("columnas"))
		self.assertIsNone(res.get("filas"))
		generar.assert_not_called()
		ejecutar.assert_not_called()
