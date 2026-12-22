"""Motor semántico declarativo: fórmulas entre medidas del catálogo.

Pruebas puras (motor, detección, tabla calculada, conclusión) y de flujo
(`_pide_formula`, `_completar_formula`, `ask` sin modelo).
"""

from unittest.mock import patch

import frappe
from frappe.tests.utils import FrappeTestCase

from fc_molduplastic_frappe_ia.molduplastic_ia import api, motor_semantico
from fc_molduplastic_frappe_ia.molduplastic_ia.validate_spec import validar_spec

INFO = {
	"proveedor": "DeepSeek",
	"modelo": "deepseek-chat",
	"tokens_entrada": 10,
	"tokens_salida": 20,
	"latencia_ms": 100,
	"costo_estimado_usd": 0.0,
	"es_fallback": False,
	"motivo_fallback": "",
}


class TestMotorSemanticoPuro(FrappeTestCase):
	def test_detecta_porcentaje_entre_medidas(self):
		plan = motor_semantico.detectar_formula(
			"¿Cuál es el porcentaje de pendientes sobre ingresadas?"
		)
		self.assertTrue(plan)
		self.assertEqual(plan["operacion"], "porcentaje")
		self.assertEqual(plan["operandos"], ["pendientes", "ingresadas"])
		self.assertEqual(plan["etiqueta"], "Porcentaje de pendientes sobre ingresadas")

	def test_detecta_razon_diferencia_suma_y_promedio(self):
		razon = motor_semantico.detectar_formula("razón de siniestros a piezas")
		self.assertEqual(razon["operacion"], "razon")
		self.assertEqual(razon["operandos"], ["siniestros", "ingresadas"])

		dif = motor_semantico.detectar_formula(
			"diferencia entre ingresadas y recolectadas"
		)
		self.assertEqual(dif["operacion"], "diferencia")
		self.assertEqual(dif["operandos"], ["ingresadas", "recolectadas"])

		suma = motor_semantico.detectar_formula(
			"suma de recolectadas y pendientes por marca"
		)
		self.assertEqual(suma["operacion"], "suma")
		self.assertEqual(suma["operandos"], ["recolectadas", "pendientes"])

		prom = motor_semantico.detectar_formula(
			"promedio de piezas y siniestros"
		)
		self.assertEqual(prom["operacion"], "promedio")
		self.assertEqual(prom["operandos"], ["ingresadas", "siniestros"])

	def test_no_es_formula_una_pregunta_normal(self):
		self.assertIsNone(motor_semantico.detectar_formula("¿cuántas piezas hay?"))
		self.assertIsNone(motor_semantico.detectar_formula("efectividad por taller"))

	def test_tabla_de_formula_calcula_porcentaje_y_ordena(self):
		plan = motor_semantico.detectar_formula(
			"porcentaje de pendientes sobre ingresadas por marca"
		)
		resultado = {
			"columnas": ["marca", "ingresadas", "pendientes"],
			"filas": [
				["NISSAN", 100, 25],
				["TOYOTA", 200, 10],
				["VW", 50, 50],
				["CERO", 0, 0],
			],
		}
		tabla = motor_semantico.tabla_de_formula(
			plan, resultado, dimensiones=["marca"], etiquetas_dimension=["Marca"]
		)
		self.assertEqual(tabla["columnas"], ["Marca", "Porcentaje"])
		self.assertEqual(tabla["filas"][0], ["VW", "100.0%"])
		self.assertEqual(tabla["filas"][1], ["NISSAN", "25.0%"])
		self.assertEqual(tabla["filas"][2], ["TOYOTA", "5.0%"])
		# El grupo 0/0 no es un dato para la fórmula.
		self.assertEqual(tabla["total"], 3)

	def test_tabla_respeta_limite_y_ascendente(self):
		plan = motor_semantico.detectar_formula(
			"diferencia entre ingresadas y pendientes por marca"
		)
		resultado = {
			"columnas": ["marca", "ingresadas", "pendientes"],
			"filas": [
				["A", 100, 10],
				["B", 50, 40],
				["C", 30, 0],
			],
		}
		tabla = motor_semantico.tabla_de_formula(
			plan, resultado, dimensiones=["marca"], limite=2, ascendente=True
		)
		self.assertEqual(tabla["filas"], [["B", "10"], ["C", "30"]])
		self.assertEqual(tabla["mostradas"], 2)
		self.assertEqual(tabla["total"], 3)

	def test_formula_sin_dimension_es_un_solo_valor(self):
		plan = motor_semantico.detectar_formula(
			"porcentaje de pendientes sobre ingresadas"
		)
		resultado = {"columnas": ["ingresadas", "pendientes"], "filas": [[200, 50]]}
		tabla = motor_semantico.tabla_de_formula(plan, resultado)
		self.assertEqual(tabla["columnas"], ["Porcentaje"])
		self.assertEqual(tabla["filas"], [["25.0%"]])
		frase = motor_semantico.conclusion(
			plan, tabla["filas"], tabla["columnas"]
		)
		self.assertIn("25.0%", frase)

	def test_sin_datos_lo_dice(self):
		plan = motor_semantico.detectar_formula(
			"porcentaje de pendientes sobre ingresadas"
		)
		tabla = motor_semantico.tabla_de_formula(
			plan, {"columnas": ["ingresadas", "pendientes"], "filas": [[0, 0]]}
		)
		self.assertTrue(tabla["sin_datos"])
		self.assertEqual(tabla["filas"], [])


class TestFormulaEnElFlujo(FrappeTestCase):
	def test_pide_formula_y_excluye_familias_existentes(self):
		self.assertTrue(api._pide_formula(
			"porcentaje de no localizadas sobre pendientes por marca en septiembre"
		))
		self.assertTrue(api._pide_formula(
			"diferencia entre ingresadas y recolectadas"
		))
		self.assertTrue(api._pide_formula(
			"porcentaje de pendientes sobre recolectadas"
		))
		self.assertTrue(api._pide_formula(
			"diferencia entre efectividad y pendientes"
		))
		# Las familias viejas conservan su camino.
		self.assertIsNone(api._pide_formula(
			"porcentaje de piezas no entregadas con respecto a ingresadas"
		))
		self.assertIsNone(api._pide_formula(
			"porcentaje de pendientes sobre ingresadas"
		))
		self.assertIsNone(api._pide_formula("efectividad por taller"))
		self.assertIsNone(api._pide_formula("piezas de Nissan contra Chevrolet"))

	def test_completar_formula_arma_spec_con_filtro_y_dimension(self):
		spec = {
			"doctype": "Pieza",
			"fields": [],
			"filters": {"fecha_hora_carga": ["between", "2026-09-01 00:00:00", "2026-09-30 23:59:59"]},
			"aggregations": [{"func": "count", "field": "*", "alias": "piezas"}],
			"group_by": [],
			"order_by": [],
			"limit": 1,
		}
		out = api._completar_formula(
			spec,
			"porcentaje de no localizadas sobre pendientes de la marca Nissan por región en septiembre",
		)
		validar_spec(out)
		alias = {a["alias"] for a in out["aggregations"]}
		self.assertIn("pendientes", alias)
		self.assertIn("no_localizadas", alias)
		self.assertEqual(out["group_by"], ["region_pais"])
		self.assertEqual(out["filters"].get("marca"), ["=", "NISSAN"])
		self.assertEqual(out["limit"], 500)

	def test_intencion_formula(self):
		self.assertEqual(
			api.intencion_de_pregunta("porcentaje de no localizadas sobre pendientes"),
			"formula",
		)

	def test_ask_formula_responde_sin_modelo(self):
		frappe.set_user("Administrator")
		self.addCleanup(frappe.set_user, "Administrator")
		resultado = {
			"columnas": ["marca", "pendientes", "no_localizadas"],
			"filas": [
				["NISSAN", 100, 25],
				["TOYOTA", 200, 10],
			],
			"cobertura": {},
		}
		with patch.object(api, "_aclaracion_necesaria", return_value=None), \
			patch.object(api, "ejecutar", return_value=resultado), \
			patch.object(api, "_fila_total", return_value=None), \
			patch.object(api, "explain") as explain:
			res = api.ask(
				"porcentaje de no localizadas sobre pendientes por marca en septiembre",
				universo="TODAS",
			)
		self.assertTrue(res.get("ok"), res)
		self.assertFalse(explain.called)
		self.assertEqual(res["columnas"], ["Marca", "Porcentaje"])
		self.assertEqual(res["filas"][0], ["NISSAN", "25.0%"])
		self.assertEqual(res["filas"][1], ["TOYOTA", "5.0%"])
		self.assertEqual(res["intencion"], "formula")
		self.assertIn("Porcentaje de no localizadas sobre pendientes por Marca", res["respuesta"])
		self.assertIn("25.0%", res["respuesta"])
		self.assertEqual(res["metodologia"]["formula"]["operacion"], "porcentaje")
		self.assertIn("Porcentaje", res["metodologia"]["definiciones"])

	def test_ask_formula_simple_una_cifra(self):
		frappe.set_user("Administrator")
		self.addCleanup(frappe.set_user, "Administrator")
		resultado = {
			"columnas": ["pendientes", "no_localizadas"],
			"filas": [[200, 50]],
			"cobertura": {},
		}
		with patch.object(api, "_aclaracion_necesaria", return_value=None), \
			patch.object(api, "ejecutar", return_value=resultado), \
			patch.object(api, "_fila_total", return_value=None), \
			patch.object(api, "explain") as explain:
			res = api.ask(
				"porcentaje de no localizadas sobre pendientes en septiembre",
				universo="TODAS",
			)
		self.assertTrue(res.get("ok"), res)
		self.assertFalse(explain.called)
		self.assertEqual(res["columnas"], ["Porcentaje"])
		self.assertEqual(res["filas"], [["25.0%"]])
		self.assertIn("Porcentaje de no localizadas sobre pendientes: 25.0%", res["respuesta"])
