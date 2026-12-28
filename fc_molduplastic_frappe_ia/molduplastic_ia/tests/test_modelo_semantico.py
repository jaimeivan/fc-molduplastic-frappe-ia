"""Modelo semántico formal (Fase 1) e IR cerrado (Fase 2)."""

import json

from frappe.tests.utils import FrappeTestCase

from fc_molduplastic_frappe_ia.molduplastic_ia import (
	contrato,
	interpretacion_semantica,
	medidas,
	modelo_semantico,
	morfologia,
	query_ir,
	reglas,
)
from fc_molduplastic_frappe_ia.molduplastic_ia.validate_spec import (
	SpecInvalida,
	validar_spec,
)


class TestModeloSemantico(FrappeTestCase):
	def test_modelo_es_consistente_y_versionado(self):
		self.assertEqual(modelo_semantico.validar_modelo(), [])
		self.assertTrue(modelo_semantico.VERSION_MODELO_SEMANTICO)
		self.assertTrue(modelo_semantico.metricas())
		for nombre in modelo_semantico.MEDIDAS_PROTEGIDAS:
			datos = modelo_semantico.metrica(nombre)
			self.assertIsNotNone(datos, nombre)
			self.assertTrue(datos["protegida"], nombre)
			self.assertTrue(datos["definicion"], nombre)
			self.assertTrue(datos["patron_morfologico"], nombre)
			self.assertTrue(datos["dimensiones_permitidas"], nombre)

	def test_consumidores_usan_el_mismo_modelo(self):
		self.assertIs(medidas.MEDIDAS, modelo_semantico.MEDIDAS)
		self.assertEqual(medidas.VERSION_METODOLOGIA, modelo_semantico.VERSION_METODOLOGIA)
		self.assertIs(reglas.DIMENSIONES_TEXTO, modelo_semantico.DIMENSIONES_TEXTO)
		self.assertIs(reglas.CONCEPTO_A_CAMPO, modelo_semantico.CONCEPTO_A_CAMPO)
		self.assertIs(
			reglas.CONCEPTO_A_CAMPO_POR_DOCTYPE,
			modelo_semantico.CONCEPTO_A_CAMPO_POR_DOCTYPE,
		)
		self.assertIs(
			morfologia.PATRON_POR_MEDIDA, modelo_semantico.PATRON_POR_MEDIDA
		)
		self.assertIs(
			interpretacion_semantica.MEDIDAS_PROTEGIDAS,
			modelo_semantico.MEDIDAS_PROTEGIDAS,
		)
		self.assertIs(
			interpretacion_semantica.ALIASES_CANONICOS,
			modelo_semantico.ALIASES_CANONICOS,
		)
		self.assertIs(contrato.ALIAS_MEDIDA, modelo_semantico.ALIAS_MEDIDA)
		self.assertIs(contrato.MEDIDAS_RESUMEN, modelo_semantico.MEDIDAS_RESUMEN)

	def test_contrato_y_prompt_se_generan_del_modelo(self):
		for nombre, datos in modelo_semantico.metricas().items():
			if datos.get("tipo") == "paraguas":
				continue
			self.assertIn(nombre, modelo_semantico.resumen_prompt())
		prompt = modelo_semantico.resumen_prompt()
		self.assertIn("OPERADORES DE FILTRO", prompt.upper())
		self.assertIn("Entidades y grano", prompt)
		self.assertIn("Relaciones principales", prompt)
		for nombre in modelo_semantico.MEDIDAS_PROTEGIDAS:
			self.assertIn(nombre, contrato.ALIAS_MEDIDA)
		ayuda = modelo_semantico.resumen_ayuda()
		self.assertIn("## Modelo semántico", ayuda)
		self.assertIn("Pieza", ayuda)
		self.assertIn("Entidades y grano", ayuda)

	def test_catalogos_y_relaciones_tienen_grano(self):
		self.assertIn("parte_pieza", modelo_semantico.catalogos())
		self.assertIn("estadolocalidad", modelo_semantico.catalogos())
		for nombre, datos in modelo_semantico.entidades().items():
			self.assertTrue(datos.get("grano"), nombre)
		for relacion in modelo_semantico.relaciones():
			self.assertIn(relacion["desde"], modelo_semantico.entidades())
			self.assertIn(relacion["hacia"], modelo_semantico.entidades())


class TestQueryIR(FrappeTestCase):
	def _spec(self, **cambios):
		spec = {
			"doctype": "Pieza",
			"fields": [],
			"filters": {
				"fecha_hora_carga": ["between", "2026-09-01 00:00:00", "2026-09-30 23:59:59"],
				"marca": ["=", "Nissan"],
			},
			"aggregations": [
				{"func": "count", "field": "*", "alias": "piezas",
				 "filtros": {"recolectable": ["=", 1]}}
			],
			"group_by": ["taller_asignado"],
			"order_by": [{"field": "piezas", "dir": "desc"}],
			"limit": 10,
			"render_chart": None,
			"out_of_scope": False,
		}
		spec.update(cambios)
		return spec

	def test_ir_valido_y_schema_json_serializable(self):
		spec = self._spec()
		self.assertIs(query_ir.validar_ir(spec), spec)
		schema = query_ir.esquema_json()
		self.assertEqual(schema["properties"]["doctype"]["enum"], ["Pieza", "Recoleccion", "Taller"])
		self.assertIn("aggregations", schema["properties"])
		self.assertIn("filters", schema["properties"])
		json.dumps(schema)
		resumen = query_ir.resumen_prompt()
		for operador in modelo_semantico.OPERADORES_FILTRO:
			self.assertIn(operador, resumen)

	def test_ir_rechaza_claves_operadores_y_formas_invalidas(self):
		with self.assertRaises(query_ir.IrInvalida):
			query_ir.validar_ir({**self._spec(), "sql": "DROP TABLE x"})
		with self.assertRaises(query_ir.IrInvalida):
			query_ir.validar_ir(
				self._spec(filters={"marca": ["regexp", ".*"]})
			)
		with self.assertRaises(query_ir.IrInvalida):
			query_ir.validar_ir(
				self._spec(filters={"marca": {"$ne": "Nissan"}})
			)
		with self.assertRaises(query_ir.IrInvalida):
			query_ir.validar_ir(
				self._spec(
					aggregations=[
						{"func": "drop", "field": "*", "alias": "n"}
					]
				)
			)
		with self.assertRaises(query_ir.IrInvalida):
			query_ir.validar_ir(
				self._spec(
					aggregations=[
						{"func": "count", "field": "*", "alias": "n"},
						{"func": "count", "field": "*", "alias": "n"},
					]
				)
			)
		with self.assertRaises(query_ir.IrInvalida):
			query_ir.validar_ir(self._spec(limit=0))
		with self.assertRaises(query_ir.IrInvalida):
			query_ir.validar_ir(self._spec(order_by=[{"field": "x", "dir": "sideways"}]))

	def test_validar_spec_integra_la_puerta_del_ir(self):
		valido = validar_spec(self._spec())
		self.assertEqual(valido["doctype"], "Pieza")
		with self.assertRaises(SpecInvalida):
			validar_spec({**self._spec(), "sql": "SELECT 1"})
		with self.assertRaises(SpecInvalida):
			validar_spec(self._spec(filters={"marca": ["regexp", ".*"]}))
