"""Mapa/semáforo de efectividad: piso de ingresadas y sinónimo “semáforo”."""

from unittest.mock import patch

import frappe
from frappe.tests.utils import FrappeTestCase

from fc_molduplastic_frappe_ia.molduplastic_ia import api


def _spec(**cambios):
	base = {
		"doctype": "Pieza",
		"fields": [],
		"filters": {},
		"group_by": ["taller_asignado"],
		"aggregations": api._aggs_efectividad(
			"2026-09-01 00:00:00", "2026-09-30 23:59:59"
		),
		"order_by": [],
		"limit": 50,
	}
	base.update(cambios)
	return base


def _resultado():
	return {
		"columnas": [
			"taller_asignado", "total", "recolectadas",
			"recolectadas_inconsistentes", "recolectadas_periodo",
		],
		"filas": [
			["TALLER_A", 100, 30, 0, 0],   # 30% se queda
			["TALLER_BAJO", 49, 49, 0, 0],  # 100% pero < 50: se excluye
			["TALLER_B", 50, 25, 0, 0],   # 50% entra (50 >= 50)
			["TALLER_C", 200, 100, 0, 0],  # 50% entra
			["TALLER_CERO", 0, 5, 0, 0],  # sin ingresadas: excluido
		],
		"cobertura": {},
	}


class TestMapaMinimoYSinonimo(FrappeTestCase):
	def setUp(self):
		frappe.set_user("Administrator")
		self.addCleanup(frappe.set_user, "Administrator")

	def test_detecta_semaforo_como_sinonimo(self):
		for pregunta in (
			"dame el semáforo de efectividad por taller",
			"muestra el semáforo de la efectividad por región",
			"muéstrame el semáforo por taller",
			"semáforo de rendimiento",
		):
			self.assertTrue(api._pide_mapa_efectividad(pregunta), pregunta)
			self.assertTrue(api._pide_efectividad(pregunta), pregunta)
		self.assertFalse(api._pide_mapa_efectividad("efectividad por taller"))
		self.assertFalse(api._pide_mapa_efectividad("muestra el resumen de piezas"))

	def test_completar_no_aplica_piso_y_umbral_explicito(self):
		out = api._completar_mapa_efectividad(
			_spec(), "muestra el mapa de efectividad por taller"
		)
		self.assertEqual(out["group_by"], ["taller_asignado"])
		self.assertNotIn("min_ingresadas", out)
		out = api._completar_mapa_efectividad(
			_spec(), "muestra el semáforo por taller con 100 o más piezas"
		)
		self.assertEqual(out["min_ingresadas"], 100)
		self.assertEqual(out["group_by"], ["taller_asignado"])

	def test_tabla_excluye_grupos_bajo_el_piso(self):
		spec = _spec(min_ingresadas=50)
		columnas, filas = api._tabla_mapa_efectividad(spec, _resultado())
		self.assertEqual(columnas[-1], "Mapa")
		nombres = [fila[0] for fila in filas]
		self.assertEqual(nombres, ["TALLER_C", "TALLER_B", "TALLER_A"])
		self.assertNotIn("TALLER_BAJO", nombres)
		self.assertNotIn("TALLER_CERO", nombres)

	def test_ask_mapa_muestra_piso_y_excluye_bajos(self):
		resultado = _resultado()
		with patch.object(api, "_aclaracion_necesaria", return_value=None), \
			patch.object(api, "ejecutar", return_value=resultado) as ejecutar, \
			patch.object(api, "_fila_total", return_value=None), \
			patch.object(api, "_analisis_completo", return_value=None), \
			patch.object(api, "explain") as explain:
			res = api.ask(
				"mapa de efectividad por taller en septiembre",
				universo="TODAS",
			)
		self.assertTrue(res.get("ok"), res)
		self.assertFalse(explain.called)
		spec = ejecutar.call_args.args[0]
		self.assertNotIn("min_ingresadas", spec)
		self.assertEqual(res["columnas"][-1], "Mapa")
		self.assertEqual(
			[f[0] for f in res["filas"]],
			["TALLER_BAJO", "TALLER_C", "TALLER_B", "TALLER_A"],
		)
		self.assertNotIn("50 o más piezas ingresadas", res["respuesta"])
		self.assertIn("Ordenado por Efectividad de mayor a menor.", res["respuesta"])
		self.assertEqual(res["metodologia"]["orden"]["texto"], "Efectividad de mayor a menor")
		self.assertNotIn("TALLER_CERO", [f[0] for f in res["filas"]])

	def test_ordena_con_desempate_y_direccion(self):
		spec = _spec(min_ingresadas=0)
		resultado = {
			"columnas": [
				"taller_asignado", "total", "recolectadas",
				"recolectadas_inconsistentes", "recolectadas_periodo",
			],
			"filas": [
				["TALLER_B", 100, 50, 0, 0],
				["TALLER_A", 200, 100, 0, 0],
				["TALLER_C", 50, 25, 0, 0],
				["TALLER_D", 100, 30, 0, 0],
			],
		}
		_, filas = api._tabla_mapa_efectividad(spec, resultado)
		self.assertEqual(
			[f[0] for f in filas],
			["TALLER_A", "TALLER_B", "TALLER_C", "TALLER_D"],
		)
		_, filas_asc = api._tabla_mapa_efectividad(
			spec, resultado, "mapa de efectividad por taller de menor a mayor"
		)
		self.assertEqual(
			[f[0] for f in filas_asc],
			["TALLER_D", "TALLER_A", "TALLER_B", "TALLER_C"],
		)

	def test_ask_semaforo_usa_misma_tabla_y_piso(self):
		with patch.object(api, "_aclaracion_necesaria", return_value=None), \
			patch.object(api, "ejecutar", return_value=_resultado()) as ejecutar, \
			patch.object(api, "_fila_total", return_value=None), \
			patch.object(api, "_analisis_completo", return_value=None), \
			patch.object(api, "explain") as explain:
			res = api.ask(
				"dame el semáforo por taller en septiembre", universo="TODAS"
			)
		self.assertTrue(res.get("ok"), res)
		self.assertFalse(explain.called)
		self.assertNotIn("min_ingresadas", ejecutar.call_args.args[0])
		self.assertEqual(res["intencion"], "mapa_efectividad")
		self.assertEqual(res["columnas"][-1], "Mapa")
		self.assertEqual(
			[f[0] for f in res["filas"]],
			["TALLER_BAJO", "TALLER_C", "TALLER_B", "TALLER_A"],
		)
		self.assertNotIn("50 o más piezas ingresadas", res["respuesta"])
		self.assertIn("Ordenado por Efectividad de mayor a menor.", res["respuesta"])
		self.assertEqual(
			res["metodologia"]["orden"]["texto"], "Efectividad de mayor a menor"
		)

	def test_ask_mapa_respeta_direccion_de_menor_a_mayor(self):
		with patch.object(api, "_aclaracion_necesaria", return_value=None), \
			patch.object(api, "ejecutar", return_value=_resultado()), \
			patch.object(api, "_fila_total", return_value=None), \
			patch.object(api, "_analisis_completo", return_value=None), \
			patch.object(api, "explain") as explain:
			res = api.ask(
				"mapa de efectividad por taller de menor a mayor en septiembre",
				universo="TODAS",
			)
		self.assertTrue(res.get("ok"), res)
		self.assertFalse(explain.called)
		self.assertEqual(
			[f[0] for f in res["filas"]],
			["TALLER_A", "TALLER_C", "TALLER_B", "TALLER_BAJO"],
		)
		self.assertIn("Ordenado por Efectividad de menor a mayor.", res["respuesta"])
		self.assertEqual(
			res["metodologia"]["orden"]["texto"], "Efectividad de menor a mayor"
		)
