"""Fase 11: máquina virtual de cálculo declarativa y plan_calculo."""

import json
from unittest.mock import patch

import frappe
from frappe.tests.utils import FrappeTestCase

from fc_molduplastic_frappe_ia.molduplastic_ia import (
	api,
	observabilidad,
	query_ir,
	vm_calculo,
)


def _tabla(columnas, filas):
	return vm_calculo.resultado_a_tabla({"columnas": columnas, "filas": filas})


def _spec_plan():
	return {
		"doctype": "Pieza",
		"fields": [],
		"filters": {
			"fecha_hora_carga": [
				"between", "2026-09-01 00:00:00", "2026-09-30 23:59:59",
			]
		},
		"aggregations": [
			{"func": "count", "field": "*", "alias": "piezas"},
			{
				"func": "count", "field": "*", "alias": "recolectadas",
				"filtros": {"id_estatus": "100"},
			},
		],
		"group_by": ["taller_asignado"],
		"order_by": [],
		"limit": 10,
		"plan_calculo": {
			"version": 1,
			"consultas": [
				{
					"id": "total",
					"etiqueta": "Total de piezas",
					"spec": {
						"doctype": "Pieza",
						"fields": [],
						"filters": {
							"fecha_hora_carga": [
								"between", "2026-09-01 00:00:00",
								"2026-09-30 23:59:59",
							]
						},
						"aggregations": [
							{"func": "count", "field": "*", "alias": "piezas"}
						],
						"group_by": [],
						"order_by": [],
						"limit": 1,
					},
				}
			],
			"pasos": [
				{
					"id": "tabla",
					"expr": {"op": "consulta", "id": "principal"},
				},
				{
					"id": "total_piezas",
					"expr": {
						"op": "primero",
						"args": [
							{
								"op": "columna",
								"de": "total",
								"campo": "piezas",
							}
						],
					},
				},
				{
					"id": "altos",
					"expr": {
						"op": "filtrar",
						"tabla": {"op": "ref", "id": "tabla"},
						"param": "fila",
						"cond": {
							"op": "mayor_igual",
							"args": [
								{
									"op": "dividir",
									"args": [
										{"op": "campo", "campo": "recolectadas"},
										{"op": "campo", "campo": "piezas"},
									],
								},
								{"op": "lit", "valor": 0.5},
							],
						},
					},
				},
				{
					"id": "resumen",
					"expr": {
						"op": "mapear",
						"lista": {"op": "ref", "id": "altos"},
						"param": "fila",
						"expr": {
							"op": "lista",
							"args": [
								{"op": "campo", "campo": "taller_asignado"},
								{
									"op": "redondear",
									"args": [
										{
											"op": "multiplicar",
											"args": [
												{
													"op": "dividir",
													"args": [
														{"op": "campo", "campo": "recolectadas"},
														{"op": "campo", "campo": "piezas"},
													],
												},
												{"op": "lit", "valor": 100},
											],
										},
										{"op": "lit", "valor": 1},
									],
								},
							],
						},
					},
				},
			],
			"salida": {
				"expr": {"op": "ref", "id": "resumen"},
				"etiqueta": "Talleres con alta recolección",
				"columnas": ["Taller", "Recolectadas sobre piezas"],
				"unidad": "Porcentaje",
			},
			"supuestos": ["Se comparan talleres con proporción >= 50%."],
		},
	}


class TestVmCalculoPuro(FrappeTestCase):
	def test_aritmetica_y_redondeo(self):
		plan = {
			"version": 1,
			"salida": {
				"expr": {
					"op": "redondear",
					"args": [
						{
							"op": "multiplicar",
							"args": [
								{"op": "dividir", "args": [{"op": "lit", "valor": 2}, {"op": "lit", "valor": 3}]},
								{"op": "lit", "valor": 100},
							],
						},
						{"op": "lit", "valor": 2},
					],
				},
				"etiqueta": "Porcentaje",
			},
		}
		res = vm_calculo.ejecutar_plan(plan, {"principal": []})
		self.assertEqual(res["filas"], [[66.67]])
		self.assertIn("100", res["formula"])

	def test_division_por_cero_es_nula_y_no_rompe(self):
		plan = {
			"version": 1,
			"salida": {
				"expr": {
					"op": "dividir", "args": [{"op": "lit", "valor": 10}, {"op": "lit", "valor": 0}]
				},
				"etiqueta": "Indefinido",
			},
		}
		res = vm_calculo.ejecutar_plan(plan, {"principal": []})
		self.assertEqual(res["filas"], [[None]])

	def test_plan_invalido_rechaza_operador_y_limites(self):
		mal = {
			"version": 1,
			"salida": {"expr": {"op": "eval", "args": ["import os"]}, "etiqueta": "X"},
		}
		with self.assertRaises(vm_calculo.ErrorCalculo):
			vm_calculo.validar_plan(mal)
		profundo = {"op": "lit", "valor": 1}
		for _ in range(35):
			profundo = {"op": "negativo", "args": [profundo]}
		with self.assertRaises(vm_calculo.ErrorCalculo):
			vm_calculo.validar_plan(
				{"version": 1, "salida": {"expr": profundo, "etiqueta": "X"}}
			)

	def test_referencia_inexistente_o_variable_no_ligada(self):
		for expr in (
			{"op": "ref", "id": "no_existe"},
			{"op": "variable", "nombre": "fantasma"},
			{"op": "campo", "campo": "piezas"},
		):
			with self.subTest(expr=expr):
				with self.assertRaises(vm_calculo.ErrorCalculo):
					vm_calculo.validar_plan(
						{"version": 1, "salida": {"expr": expr, "etiqueta": "X"}}
					)

	def test_agregados_listas_y_ventanas(self):
		plan = {
			"version": 1,
			"salida": {
				"expr": {
					"op": "lista",
					"args": [
						{"op": "suma", "args": [{"op": "lista", "args": [1, 2, None, 3]}]},
						{"op": "promedio", "args": [{"op": "lista", "args": [2, 4, 6]}]},
						{"op": "mediana", "args": [{"op": "lista", "args": [1, 5, 2, 9]}]},
						{
							"op": "acumulado",
							"lista": {"op": "lista", "args": [1, 2, 3]},
						},
						{
							"op": "desplazar",
							"lista": {"op": "lista", "args": [10, 20, 30]},
							"n": 1,
						},
						{
							"op": "movil",
							"lista": {"op": "lista", "args": [1, 2, 3, 4]},
							"n": 2,
						},
						{
							"op": "participacion",
							"lista": {"op": "lista", "args": [1, 3]},
						},
					],
				},
				"etiqueta": "Varias",
			},
		}
		res = vm_calculo.ejecutar_plan(plan, {"principal": []})
		self.assertEqual(res["columnas"], ["Varias"])
		# Una lista escalar sale como una fila por elemento.
		self.assertEqual(
			res["filas"],
			[
				[6], [4], [3.5], [[1, 3, 6]], [[None, 10, 20]],
				[[None, 1.5, 2.5, 3.5]], [[0.25, 0.75]],
			],
		)

	def test_filtrar_ordenar_y_tabla_de_salida(self):
		plan = {
			"version": 1,
			"salida": {
				"expr": {
					"op": "ordenar",
					"lista": {
						"op": "filtrar",
						"tabla": {"op": "consulta", "id": "principal"},
						"cond": {
							"op": "mayor",
							"args": [{"op": "campo", "campo": "efectividad"}, 50],
						},
					},
					"clave": {"op": "campo", "campo": "efectividad"},
					"direccion": "desc",
				},
				"etiqueta": "Grupos",
				"columnas": ["taller_asignado", "efectividad"],
			},
		}
		principal = _tabla(
			["taller_asignado", "efectividad"],
			[["A", 40], ["B", 80], ["C", 60]],
		)
		res = vm_calculo.ejecutar_plan(plan, {"principal": principal})
		self.assertEqual(res["columnas"], ["taller_asignado", "efectividad"])
		self.assertEqual(res["filas"], [["B", 80], ["C", 60]])

	def test_multi_consulta_y_salida_escalar(self):
		plan = {
			"version": 1,
			"consultas": [{"id": "q2", "spec": {"doctype": "Pieza"}}],
			"pasos": [
				{"id": "total_principal", "expr": {"op": "suma", "args": [{"op": "columna", "de": "principal", "campo": "piezas"}]}},
				{"id": "total_extra", "expr": {"op": "suma", "args": [{"op": "columna", "de": "q2", "campo": "piezas"}]}},
			],
			"salida": {
				"expr": {
					"op": "dividir",
					"args": [{"op": "ref", "id": "total_extra"}, {"op": "ref", "id": "total_principal"}],
				},
				"etiqueta": "Proporción",
			},
		}
		res = vm_calculo.ejecutar_plan(
			plan,
			{
				"principal": _tabla(["piezas"], [[10]]),
				"q2": _tabla(["piezas"], [[25]]),
			},
		)
		self.assertEqual(res["filas"], [[2.5]])
		self.assertEqual(res["etiqueta"], "Proporción")

	def test_ir_acepta_plan_y_rechaza_plan_anidado_o_operador_invalido(self):
		spec = _spec_plan()
		self.assertIs(query_ir.validar_ir(spec), spec)
		malo = _spec_plan()
		malo["plan_calculo"]["salida"]["expr"] = {"op": "exec", "args": []}
		with self.assertRaises(query_ir.IrInvalida):
			query_ir.validar_ir(malo)
		anidado = _spec_plan()
		anidado["plan_calculo"]["consultas"][0]["spec"]["plan_calculo"] = {
			"version": 1, "salida": {"expr": 1, "etiqueta": "X"}
		}
		with self.assertRaises(query_ir.IrInvalida):
			query_ir.validar_ir(anidado)


class TestPlanCalculoEnAsk(FrappeTestCase):
	def test_ask_ejecuta_plan_generico_y_publica_traza(self):
		frappe.set_user("Administrator")
		self.addCleanup(frappe.set_user, "Administrator")
		spec = _spec_plan()
		info = {
			"proveedor": "falso", "modelo": "m", "tokens_entrada": 1,
			"tokens_salida": 1, "latencia_ms": 1, "costo_estimado_usd": 0.0,
			"es_fallback": False, "motivo_fallback": "",
		}
		llamadas = []

		def ejecutar_falso(spec_ejecutado, user=None, alcance=None):
			llamadas.append(spec_ejecutado)
			if spec_ejecutado.get("group_by") == ["taller_asignado"]:
				return {
					"columnas": ["taller_asignado", "piezas", "recolectadas"],
					"filas": [["A", 10, 2], ["B", 20, 15], ["C", 10, 8]],
					"cobertura": {"piezas": 100.0},
				}
			return {
				"columnas": ["piezas"],
				"filas": [[40]],
				"cobertura": {"piezas": 100.0},
			}

		with patch.object(api, "_spec_sin_modelo", return_value=None), \
			patch.object(api, "_aclaracion_necesaria", return_value=None), \
			patch.object(api, "_aclaracion_formal", return_value=None), \
			patch.object(api, "generate_spec", return_value=(spec, info)), \
			patch.object(api, "ejecutar", side_effect=ejecutar_falso), \
			patch.object(api, "explain", side_effect=AssertionError("no debe usar explain")), \
			patch.object(api, "_analisis_completo", return_value=None), \
			patch.object(observabilidad, "registrar_evento") as evento:
			res = api.ask(
				"calcula el porcentaje de recolección por taller de piezas de Nissan en septiembre",
				universo="TODAS",
			)
		self.assertTrue(res.get("ok"), res)
		self.assertEqual(len(llamadas), 2)
		self.assertEqual(res.get("columnas"), ["Taller", "Recolectadas sobre piezas"])
		self.assertEqual(res.get("filas"), [["B", "75"], ["C", "80"]])
		self.assertIn("**Fórmula interpretada**", res["respuesta"])
		self.assertIn("proporción >= 50%", res["respuesta"])
		self.assertIn("plan_calculo", res["metodologia"])
		self.assertEqual(res["plan_calculo"]["version"], 1)
		self.assertIn("formula", res["plan_calculo"])
		self.assertTrue(
			any(
				call.args and call.args[0] == "plan_calculo_ejecutado"
				for call in evento.call_args_list
			)
		)
		# El spec y el estado conversacional quedan persistidos en el mensaje.
		fila = frappe.get_doc("IA Mensaje", res["mensaje_id"])
		datos = json.loads(fila.datos_json)
		self.assertIn("plan_calculo", datos["contexto"]["spec"])
		self.assertIn("estado_conversacional", datos["contexto"])
