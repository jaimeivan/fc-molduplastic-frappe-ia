"""Fase 2: rezago, maduración de cohortes, operaciones y evolución por dimensión."""

from unittest.mock import patch

import frappe
from frappe.tests.utils import FrappeTestCase

from fc_molduplastic_frappe_ia.molduplastic_ia import (
	api,
	calidad_datos,
	llm_factory,
	medidas,
	rezago,
	rezago_datos,
)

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

VALORES = {
	"ingresadas": 1000.0,
	"recolectadas": 200.0,
	"no_recolectadas": 50.0,
	"rezagadas_recolectadas": 300.0,
	"rezagadas_no_recolectadas": 20.0,
	"cohorte_ingresadas": 1000.0,
	"cohorte_recolectadas_en_periodo": 200.0,
	"cohorte_recolectadas_acumuladas": 700.0,
	"cohorte_pendientes": 250.0,
	"cohorte_no_recolectadas": 50.0,
	"cohorte_no_recolectadas_posteriores": 10.0,
}


class TestRezagoPuro(FrappeTestCase):
	def test_puente_cohorte_calcula_faltante_y_efectividad_madura(self):
		puente = rezago.puente_cohorte(
			ingresadas=1000,
			recolectadas=200,
			recuperadas_posteriores=500,
			pendientes=250,
			no_recolectadas=50,
			no_recolectadas_posteriores=10,
			fecha_corte="2026-12-21 10:00:00",
			fuente="IA Corte Metrica",
		)
		self.assertEqual(puente["faltante_inicial"], 800.0)
		self.assertEqual(puente["faltante_restante"], 300.0)
		self.assertEqual(puente["rezago_neto"], 300.0)
		self.assertEqual(puente["efectividad_observada"], 20.0)
		self.assertEqual(puente["efectividad_madura"], 70.0)
		self.assertEqual(puente["puntos_recuperados"], 50.0)
		self.assertEqual(puente["pct_faltante_recuperado"], 62.5)
		self.assertEqual(puente["fecha_corte"], "2026-12-21 10:00:00")
		self.assertEqual(puente["fuente"], "IA Corte Metrica")

	def test_puente_cohorte_sin_ingresadas_no_divide_entre_cero(self):
		puente = rezago.puente_cohorte(0, 0, 0)
		self.assertEqual(puente["ingresadas"], 0.0)
		self.assertIsNone(puente["efectividad_observada"])
		self.assertIsNone(puente["efectividad_madura"])
		self.assertIsNone(puente["pct_faltante_recuperado"])

	def test_operaciones_suma_resta_razon_porcentaje_delta(self):
		base = {"Recolectadas": 200, "Rezagadas": 300}
		suma = rezago.calcular_operacion("suma", base)
		self.assertTrue(suma["ok"])
		self.assertEqual(suma["valor"], 500.0)
		self.assertEqual(suma["unidad"], "Número")
		resta = rezago.calcular_operacion("resta", base)
		self.assertEqual(resta["valor"], -100.0)
		sobre_reco = {"Rezagadas": 300, "Recolectadas": 200}
		razon = rezago.calcular_operacion("razon", sobre_reco)
		self.assertEqual(razon["valor"], 1.5)
		self.assertEqual(razon["unidad"], "Razón")
		pct = rezago.calcular_operacion("porcentaje", sobre_reco)
		self.assertEqual(pct["valor"], 150.0)
		self.assertEqual(pct["unidad"], "Porcentaje")
		participacion = rezago.calcular_operacion("participacion", sobre_reco)
		self.assertEqual(participacion["valor"], 150.0)
		delta = rezago.calcular_operacion(
			"delta", [("Corte 1", 100), ("Corte 2", 125)]
		)
		self.assertTrue(delta["ok"])
		self.assertEqual(delta["valor"], 25.0)
		self.assertEqual(delta["variacion_pct"], 25.0)

	def test_operaciones_denominador_cero_y_sin_datos_no_inventan(self):
		cero = rezago.calcular_operacion(
			"porcentaje", {"Recolectadas": 100, "Rezagadas": 0}
		)
		self.assertFalse(cero["ok"])
		self.assertIsNone(cero["valor"])
		self.assertEqual(cero["motivo"], "denominador_cero")
		falta = rezago.calcular_operacion("suma", {"A": 10, "B": None})
		self.assertFalse(falta["ok"])
		self.assertEqual(falta["motivo"], "sin_datos")
		invalida = rezago.calcular_operacion(" potencia", {"A": 1})
		self.assertFalse(invalida["ok"])
		self.assertEqual(invalida["motivo"], "operacion_desconocida")
		cero_delta = rezago.calcular_operacion(
			"delta", [("Corte 1", 0), ("Corte 2", 5)]
		)
		self.assertTrue(cero_delta["ok"])
		self.assertIsNone(cero_delta["variacion_pct"])

	def test_relacion_medidas_y_transiciones_cortes(self):
		rel = rezago.relacion_medidas(200, 300, 20, ingresadas=1000)
		self.assertEqual(rel["total_recolectadas_con_rezagadas"], 500.0)
		self.assertEqual(rel["rezagadas_totales"], 320.0)
		self.assertEqual(rel["porcentaje_rezagadas_recolectadas_sobre_recolectadas"], 150.0)
		self.assertEqual(rel["razon_rezagadas_recolectadas_a_recolectadas"], 1.5)
		self.assertEqual(rel["participacion_rezagadas_recolectadas_en_total"], 60.0)
		self.assertEqual(rel["porcentaje_rezagadas_totales_sobre_recolectadas"], 160.0)
		trans = rezago.transiciones_cortes(
			[
				{"fecha_corte": "2026-11-16", "valor": 120, "name": "b"},
				{"fecha_corte": "2026-11-01", "valor": 100, "name": "a"},
				{"fecha_corte": "2026-12-01", "valor": 126, "name": "c"},
			]
		)
		self.assertTrue(trans[0]["inicial"])
		self.assertIsNone(trans[0]["delta"])
		self.assertEqual(trans[1]["valor_anterior"], 100.0)
		self.assertEqual(trans[1]["delta"], 20.0)
		self.assertEqual(trans[1]["delta_pct"], 20.0)
		self.assertEqual(trans[2]["delta"], 6.0)
		self.assertEqual(trans[2]["delta_pct"], 5.0)

	def test_medidas_nuevas_y_prompts(self):
		for clave in (
			"recuperadas_posteriores", "faltante_inicial", "faltante_restante",
			"efectividad_madura", "rezago_neto",
		):
			self.assertIn(clave, medidas.MEDIDAS)
		for texto in (
			"recuperadas posteriores", "faltante inicial", "faltante restante",
			"efectividad madura", "rezago neto", "cohortes distintas",
		):
			self.assertIn(texto, llm_factory.SYSTEM_SPEC.lower())
		self.assertIn("recuperadas posteriores", llm_factory.SYSTEM_EXPLAIN.lower())

	def test_clave_periodo_solo_mes_completo(self):
		self.assertEqual(
			rezago_datos.clave_periodo("2026-11-01 00:00:00", "2026-11-30 23:59:59"),
			"2026-11",
		)
		self.assertIsNone(
			rezago_datos.clave_periodo("2026-11-01 00:00:00", "2026-11-16 23:59:59")
		)
		self.assertIsNone(
			rezago_datos.clave_periodo("2026-11-01 00:00:00", "2026-12-31 23:59:59")
		)

	def test_detector_de_consultas_de_rezago(self):
		positivas = {
			"¿Cuántas piezas de septiembre de 2026 se recolectaron después?": "cohorte",
			"¿Cuánto del faltante de septiembre se recuperó después?": "cohorte",
			"efectividad madura de septiembre de 2026 a hoy": "cohorte",
			"suma de recolectadas y rezagadas en septiembre de 2026": "operacion",
			"diferencia entre recolectadas y rezagadas en octubre": "operacion",
			"porcentaje de rezagadas sobre recolectadas en septiembre": "operacion",
			"¿Cuántas piezas se recolectaron y cuántas fueron rezagadas en octubre?": "operacion",
			"evolución de rezagadas recolectadas por plaza entre cortes en noviembre de 2026": "evolucion",
			"¿cuántas rezagadas de septiembre de 2026?": "ambigua",
		}
		for pregunta, esperado in positivas.items():
			self.assertEqual(api._detectar_consulta_rezago(pregunta), esperado, pregunta)
		negativas = (
			"promedio de precio por marca en septiembre",
			"resumen por marca (ingresadas, recolectadas, inconsistentes y rezagadas)",
			"lista las piezas rezagadas del taller CELLINI en septiembre",
			"porcentaje de efectividad en septiembre",
			"dame las piezas pendientes más caras",
		)
		for pregunta in negativas:
			self.assertIsNone(api._detectar_consulta_rezago(pregunta), pregunta)


class TestRezagoChat(FrappeTestCase):
	def setUp(self):
		frappe.set_user("Administrator")
		self.addCleanup(frappe.set_user, "Administrator")

	def _doc(self):
		return type("DocFake", (), {"name": "conv-rezago-test"})()

	def _patches(self, valores=None, **extra):
		valores = dict(valores or VALORES)
		pila = [
			patch.object(api, "_log_llamada", return_value=None),
			patch.object(api, "_get_conversacion", return_value=(self._doc(), None)),
			patch.object(api, "_guardar_mensajes", return_value="msg-rezago"),
			patch.object(api, "generate_spec", side_effect=AssertionError("no debe llamar al modelo")),
			patch.object(api, "explain", side_effect=AssertionError("no debe llamar al modelo")),
			patch.object(
				api._rezago_datos, "historial_cohorte_snapshots", return_value=[]
			),
			patch.object(
				api._rezago_datos, "historial_dimension_snapshots", return_value=[]
			),
			patch.object(
				api._rezago_datos, "ultimos_valores_snapshots", return_value=None
			),
			patch.object(
				api._rezago_datos,
				"medir_periodo",
				return_value={
					"fecha_corte": "2026-12-21 10:00:00",
					"dimension": None,
					"valores": valores,
					"filas": [],
				},
			),
		]
		for obj, nombre, valor in extra.get("mocks", []):
			pila.append(patch.object(obj, nombre, **valor))
		return pila

	def _ask(self, pregunta, **kwargs):
		pila = self._patches(**kwargs)
		for p in pila:
			p.start()
		self.addCleanup(lambda: [p.stop() for p in pila])
		return api.ask(pregunta, universo="TODAS")

	def test_puente_cohorte_en_chat_sin_llm(self):
		res = self._ask("¿Cuántas piezas de septiembre de 2026 se recolectaron después?")
		self.assertTrue(res["ok"])
		self.assertEqual(res["modo_respuesta"], "Código")
		self.assertEqual(res["rezago_tipo"], "cohorte")
		puente = res["rezago"]["puente"]
		self.assertEqual(puente["recuperadas_posteriores"], 500.0)
		self.assertEqual(puente["faltante_inicial"], 800.0)
		self.assertEqual(puente["faltante_restante"], 300.0)
		self.assertEqual(puente["efectividad_madura"], 70.0)
		self.assertNotIn("**En palabras simples**", res["respuesta"])
		self.assertIn("**Ojo con esto**", res["respuesta"])
		self.assertIn("no cambia", res["respuesta"])
		self.assertIn("Reconstruido", res["respuesta"])
		self.assertEqual(res["columnas"], ["Concepto", "Piezas", "% sobre ingresadas"])
		self.assertTrue(len(res["filas"]) >= 6)
		self.assertEqual(res["metodologia"]["modo_respuesta"], "Código")

	def test_puente_cohorte_usa_snapshot_si_existe(self):
		hist = [
			{
				"fecha_corte": "2026-11-16 12:00:00",
				"valores": {
					"cohorte_ingresadas": 1000.0,
					"cohorte_recolectadas_en_periodo": 200.0,
					"cohorte_recolectadas_acumuladas": 800.0,
					"cohorte_pendientes": 150.0,
					"cohorte_no_recolectadas": 50.0,
					"cohorte_no_recolectadas_posteriores": 10.0,
				},
				"origen": "Automatico",
			}
		]
		mocks = [(
			api._rezago_datos, "historial_cohorte_snapshots",
			{"return_value": hist},
		)]
		res = self._ask(
			"efectividad madura de septiembre de 2026 a hoy", mocks=mocks
		)
		self.assertEqual(res["rezago"]["puente"]["recuperadas_posteriores"], 600.0)
		self.assertIn("IA Corte Metrica", res["rezago"]["puente"]["fuente"])
		self.assertIn("IA Corte Metrica", res["respuesta"])

	def test_suma_y_porcentaje_de_recolectadas_y_rezagadas(self):
		suma = self._ask("suma de recolectadas y rezagadas en septiembre de 2026")
		self.assertEqual(suma["rezago"]["operacion"], "suma")
		self.assertEqual(suma["rezago"]["resultado"]["valor"], 500.0)
		self.assertIn("**Ojo con esto**", suma["respuesta"])
		self.assertIn("no es una tasa de efectividad", suma["respuesta"])
		self.assertNotIn("En palabras simples", suma["respuesta"])

		pct = self._ask(
			"porcentaje de rezagadas recolectadas sobre recolectadas en septiembre de 2026"
		)
		self.assertEqual(pct["rezago"]["operacion"], "porcentaje")
		self.assertEqual(pct["rezago"]["resultado"]["valor"], 150.0)
		self.assertIn("150.00%", str(pct.get("filas")))

		no_rec = self._ask(
			"porcentaje de rezagadas no recolectadas sobre no recolectadas en septiembre de 2026"
		)
		self.assertEqual(no_rec["rezago"]["par"]["primaria"], "no_recolectadas")
		self.assertEqual(no_rec["rezago"]["par"]["secundaria"], "rezagadas_no_recolectadas")
		self.assertEqual(no_rec["rezago"]["resultado"]["valor"], 40.0)

		dif = self._ask("diferencia entre recolectadas y rezagadas en septiembre de 2026")
		self.assertEqual(dif["rezago"]["operacion"], "resta")
		self.assertEqual(dif["rezago"]["resultado"]["valor"], -100.0)

		rel = self._ask("recolectadas y rezagadas en septiembre de 2026")
		self.assertEqual(rel["rezago"]["operacion"], "relacion")
		self.assertIn("relación", str(rel.get("filas")).lower())
		self.assertIn("no se suman", rel["respuesta"].lower())

	def test_ambigua_muestra_arrastre_y_cohorte(self):
		res = self._ask("¿cuántas rezagadas de septiembre de 2026?")
		self.assertEqual(res["rezago_tipo"], "ambigua")
		self.assertIn("dos lecturas", res["respuesta"])
		lecturas = [f[0] for f in res["filas"]]
		self.assertTrue(any("Arrastre" in x for x in lecturas))
		self.assertTrue(any("Cohorte" in x for x in lecturas))

	def test_evolucion_por_dimension_entre_cortes(self):
		snap = [
			{
				"fecha_corte": "2026-11-01 00:00:00", "tipo_corte": "Seguimiento",
				"valor_dimension": "CDMX", "valor_legible": "CDMX", "valor": 100.0,
			},
			{
				"fecha_corte": "2026-11-01 00:00:00", "tipo_corte": "Seguimiento",
				"valor_dimension": "GDL", "valor_legible": "GDL", "valor": 50.0,
			},
			{
				"fecha_corte": "2026-11-16 00:00:00", "tipo_corte": "Seguimiento",
				"valor_dimension": "CDMX", "valor_legible": "CDMX", "valor": 120.0,
			},
			{
				"fecha_corte": "2026-11-16 00:00:00", "tipo_corte": "Seguimiento",
				"valor_dimension": "GDL", "valor_legible": "GDL", "valor": 45.0,
			},
		]
		mocks = [(
			api._rezago_datos, "historial_dimension_snapshots",
			{"return_value": snap},
		)]
		res = self._ask(
			"evolución de rezagadas recolectadas por plaza entre cortes en noviembre de 2026",
			mocks=mocks,
		)
		self.assertEqual(res["rezago_tipo"], "evolucion")
		self.assertEqual(res["rezago"]["dimension"], "plaza")
		self.assertEqual(res["rezago"]["metrica"], "rezagadas_recolectadas")
		self.assertIn("IA Corte Dimension", res["respuesta"])
		self.assertEqual(res["columnas"][0], "Plaza")
		self.assertIn("Corte 2026-11-01", res["columnas"])
		self.assertIn("Variación", res["columnas"])
		self.assertEqual(res["filas"][0][0], "CDMX")
		self.assertEqual(res["filas"][0][1], "100")
		self.assertEqual(res["filas"][0][2], "120")
		self.assertEqual(res["filas"][0][3], "+20")

	def test_evolucion_sin_historial_reconstruye_actual(self):
		actual = [
			{
				"fecha_corte": "2026-12-21 10:00:00", "tipo_corte": "Actual",
				"valor_dimension": "CDMX", "valor_legible": "CDMX", "valor": 120.0,
			},
			{
				"fecha_corte": "2026-12-21 10:00:00", "tipo_corte": "Actual",
				"valor_dimension": "GDL", "valor_legible": "GDL", "valor": 45.0,
			},
		]
		mocks = [(
			api._rezago_datos, "medir_dimension_actual",
			{"return_value": actual},
		)]
		res = self._ask(
			"evolución de rezagadas recolectadas por plaza entre cortes en noviembre de 2026",
			mocks=mocks,
		)
		self.assertIn("Reconstruido", res["respuesta"])
		self.assertIn("Todavía no hay cortes históricos", res["respuesta"])
		self.assertEqual(res["columnas"], ["Plaza", "Valor actual"])
		self.assertEqual(res["filas"][0], ["CDMX", "120"])
