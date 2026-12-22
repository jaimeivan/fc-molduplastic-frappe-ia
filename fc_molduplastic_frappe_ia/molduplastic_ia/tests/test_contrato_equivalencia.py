"""Pruebas de equivalencia y trazabilidad del contrato semántico (fase 6)."""

from unittest.mock import patch

from frappe.tests.utils import FrappeTestCase

from fc_molduplastic_frappe_ia.molduplastic_ia import api, descomposicion
from fc_molduplastic_frappe_ia.molduplastic_ia.validate_spec import SpecInvalida


class TestContratoEquivalencia(FrappeTestCase):
	def _spec(self):
		return {
			"doctype": "Pieza",
			"fields": [],
			"filters": {
				"fecha_hora_carga": [
					"between", "2026-09-01 00:00:00", "2026-09-30 23:59:59",
				],
			},
			"aggregations": [
				{"func": "count", "field": "*", "alias": "total"},
				{"func": "count", "field": "*", "alias": "recolectadas"},
				{"func": "count", "field": "*", "alias": "siniestros"},
			],
			"group_by": ["region_pais"],
			"order_by": [],
			"limit": 50,
		}

	def test_reparacion_segura_conserva_medidas_y_agrupacion(self):
		spec = self._spec()
		reparado = api._reparar_spec_para_contrato(
			spec,
			{"medidas": ["recolectadas"]},
			{
				"faltantes": [
					{
						"tipo": "filtro", "concepto": "marca",
						"valor": "NISSAN", "operador": "incluir",
					},
				],
			},
			pregunta="piezas de la marca Nissan por región",
		)
		self.assertEqual(reparado["filters"].get("marca"), ["=", "NISSAN"])
		for campo in ("aggregations", "group_by", "limit", "fields"):
			self.assertEqual(reparado.get(campo), spec.get(campo), campo)
		self.assertEqual(reparado.get("order_by"), spec.get("order_by"))

	def test_reparacion_de_orden_usa_la_medida_explicita(self):
		spec = self._spec()
		reparado = api._reparar_spec_para_contrato(
			spec,
			{"medidas": ["recolectadas"]},
			{"faltantes": [{"tipo": "orden", "valor": "asc"}]},
			pregunta="efectividad por región, ordena por siniestros de menor a mayor",
		)
		self.assertEqual(
			reparado["order_by"], [{"field": "siniestros", "dir": "asc"}]
		)
		self.assertEqual(reparado["group_by"], spec["group_by"])
		self.assertEqual(reparado["aggregations"], spec["aggregations"])

	def test_columna_sobre_campo_de_agregacion_no_repara_ni_cambia_agrupacion(self):
		spec = self._spec()
		spec["aggregations"][-1] = {
			"func": "count_distinct", "field": "siniestro", "alias": "siniestros",
		}
		reparado = api._reparar_spec_para_contrato(
			spec,
			{},
			{"faltantes": [{"tipo": "columna", "valor": "siniestro"}]},
			pregunta="efectividad por región y agrega el total de piezas y siniestros",
		)
		self.assertEqual(reparado["group_by"], ["region_pais"])

	def test_si_no_hay_reparacion_segura_falla_explicito_y_no_ejecuta(self):
		spec = self._spec()
		spec["aggregations"][-1] = {
			"func": "count", "field": "parte_pieza", "alias": "partes",
		}
		obligaciones = [
			{
				"id": "columna:parte_pieza", "tipo": "columna",
				"valor": "parte_pieza", "descripcion": "columna parte_pieza",
			},
		]
		with patch.object(
			api,
			"_marco_contrato",
			return_value=(
				{"medidas": ["recolectadas"], "agrupacion": ["region"], "columnas": ["parte_pieza"]},
				obligaciones,
			),
		), patch.object(api, "_candidato_generico_contrato", return_value=None):
			with self.assertRaises(SpecInvalida):
				api._verificar_contrato_spec(
					spec,
					"efectividad por región y agrega siniestro",
					descomposicion=descomposicion.descomponer(
						"efectividad por región y agrega siniestro"
					),
					pregunta_det="efectividad por región y agrega siniestro",
				)

	def test_generico_parcial_no_reemplaza_el_spec_original(self):
		spec = self._spec()
		obligaciones = [
			{"id": "medida:pendientes", "tipo": "medida", "valor": "pendientes"},
			{"id": "agrupacion:marca", "tipo": "agrupacion", "valor": "marca"},
		]
		marco = {
			"medidas": ["pendientes"],
			"agrupacion": ["marca"],
			"columnas": [],
		}
		generico = {
			**spec,
			"group_by": ["marca"],  # cubre agrupación pero no la medida pendientes
		}
		with patch.object(api, "_marco_contrato", return_value=(marco, obligaciones)), \
			patch.object(
				api, "_candidato_generico_contrato",
				return_value={"spec": generico},
			), \
			patch.object(api, "_spec_pasa_whitelist", return_value=True):
			with self.assertRaises(SpecInvalida):
				api._verificar_contrato_spec(
					spec, "pregunta", descomposicion={}, pregunta_det="pregunta"
				)

	def test_trazabilidad_marca_reparacion_y_faltantes(self):
		spec = self._spec()
		pregunta = "piezas de la marca Nissan por región en septiembre"
		des = descomposicion.descomponer(pregunta)
		des["filtros"] = [
			{"concepto": "marca", "valor": "Nissan", "operador": "incluir"}
		]
		spec_final, marco, resultado, reparado = api._verificar_contrato_spec(
			spec, pregunta, descomposicion=des, pregunta_det=pregunta,
		)
		self.assertTrue(resultado["cumple"], resultado)
		self.assertTrue(reparado)
		self.assertEqual(spec_final["filters"].get("marca"), ["=", "NISSAN"])
		self.assertEqual(spec_final["group_by"], ["region_pais"])
		traza = api._contrato_trazabilidad(marco, resultado, reparado=reparado)
		self.assertTrue(traza["reparado"])
		self.assertTrue(traza["cumple"])
		self.assertIn("agrupacion:region", traza["obligaciones"])
