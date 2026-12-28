"""Fases 19-20: planificador semántico y pruebas metamórficas por capacidad."""

from datetime import date
from unittest.mock import patch

import frappe
from frappe.tests.utils import FrappeTestCase

from fc_molduplastic_frappe_ia.molduplastic_ia import api, planificador_semantico


class TestPlanificadorSemantico(FrappeTestCase):
	def test_acciones_del_plan_para_entidad_catalogo_y_pieza(self):
		entidad = api._planificar_turno(
			"Cuantos centros de reparación existen por plaza",
			api._pregunta_det("Cuantos centros de reparación existen por plaza"),
		)
		self.assertEqual(entidad["accion"], "responder_conteo_entidad")
		self.assertEqual(entidad["fuente"], "conteo_entidad")
		self.assertEqual(entidad["lectura"]["entidad"], "Taller")
		self.assertEqual(entidad["lectura"]["agrupacion"], ["plaza"])

		catalogo = api._planificar_turno(
			"lista las plazas", api._pregunta_det("lista las plazas")
		)
		self.assertEqual(catalogo["accion"], "responder_catalogo")
		self.assertEqual(catalogo["fuente"], "catalogo")

		pieza = api._planificar_turno(
			"efectividad por taller en septiembre",
			api._pregunta_det("efectividad por taller en septiembre"),
		)
		self.assertEqual(pieza["accion"], "continuar_flujo")
		self.assertEqual(pieza["fuente"], "pieza")

	def test_periodo_puro_en_seguimiento_planifica_aplicar_periodo(self):
		contexto = {"pregunta": "piezas por taller en septiembre", "spec": {}}
		plan = api._planificar_turno(
			"y entre septiembre y octubre",
			api._pregunta_det("y entre septiembre y octubre"),
			contexto,
		)
		self.assertEqual(plan["accion"], "aplicar_periodo")
		self.assertEqual(plan["fuente"], "periodo")
		self.assertEqual(plan["lectura"]["periodo"]["tipo"], "rango")

	def test_resumen_plan_serializable(self):
		plan = api._planificar_turno(
			"efectividad por taller en septiembre",
			api._pregunta_det("efectividad por taller en septiembre"),
		)
		resumen = planificador_semantico.resumen_plan(plan)
		self.assertEqual(resumen["accion"], "continuar_flujo")
		self.assertIn("lectura", resumen)
		self.assertTrue(planificador_semantico.lecturas_validas(plan["candidatos"]))

	def test_catalogo_semantico_conserva_sin_consulta(self):
		frappe.set_user("Administrator")
		with patch.object(api, "generate_spec") as generar, \
			patch.object(api, "ejecutar") as ejecutar:
			res = api.ask("existe la plaza monterrey?", universo="TODAS")
		self.assertTrue(res["ok"], res)
		self.assertTrue(res.get("sin_consulta"))
		self.assertIn("MTY", res["respuesta"])
		self.assertIn("Monterrey", res["respuesta"])
		self.assertIsNone(res.get("columnas"))
		generar.assert_not_called()
		ejecutar.assert_not_called()


class TestPruebasMetamorficas(FrappeTestCase):
	def test_mismas_entidad_operacion_y_agrupacion_en_parafrasis(self):
		firmas = set()
		for pregunta in (
			"Cuantos centros de reparación existen por plaza",
			"cuántos CDR hay por plaza",
			"número de talleres por plaza",
			"cuantas plazas hay",
		):
			if "plazas" in pregunta:
				# “cuantas plazas hay” es conteo total de plazas, otra capacidad.
				plan = api._planificar_turno(
					pregunta, api._pregunta_det(pregunta)
				)
				self.assertEqual(plan["accion"], "responder_conteo_entidad")
				self.assertEqual(plan["lectura"]["entidad"], "Plaza")
				self.assertEqual(plan["lectura"]["agrupacion"], [])
				continue
			plan = api._planificar_turno(pregunta, api._pregunta_det(pregunta))
			firmas.add(
				(
					plan["accion"],
					plan["lectura"]["entidad"],
					plan["lectura"]["medida"],
					tuple(plan["lectura"]["agrupacion"]),
				)
			)
		self.assertEqual(
			firmas,
			{
				(
					"responder_conteo_entidad",
					"Taller",
					"talleres_distintos",
					("plaza",),
				)
			},
		)

	def test_parafrasis_de_periodo_dan_el_mismo_rango(self):
		anio = date.today().year
		esperado = (
			f"{anio}-09-01 00:00:00",
			f"{anio}-10-31 23:59:59",
		)
		for pregunta in (
			"y entre septiembre y octubre",
			"entre septiembre y octubre",
			"de septiembre a octubre",
			"desde septiembre hasta octubre",
		):
			plan = api._planificar_turno(pregunta, api._pregunta_det(pregunta))
			self.assertEqual(plan["fuente"], "periodo", pregunta)
			periodo = plan["lectura"]["periodo"]
			self.assertEqual((periodo["desde"], periodo["hasta"]), esperado, pregunta)

	def test_variantes_de_rol_no_generan_aclaracion_falsa(self):
		for pregunta in (
			"cuantas piezas no han sido recolectadas por taller en septiembre",
			"cuantos faros no han sido recolectados por taller en septiembre",
		):
			plan = api._planificar_turno(
				api._pregunta_det(pregunta), api._pregunta_det(pregunta)
			)
			self.assertEqual(plan["accion"], "continuar_flujo", pregunta)
			self.assertFalse(plan["requiere_aclaracion"], pregunta)
			self.assertEqual(plan["lectura"]["medida"], "no_recolectadas", pregunta)
