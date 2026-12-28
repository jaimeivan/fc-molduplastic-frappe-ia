"""Tendencia de efectividad: serie mensual, período y fórmulas del cambio."""

import json
from unittest.mock import patch

import frappe
from frappe.tests.utils import FrappeTestCase

from fc_molduplastic_frappe_ia.molduplastic_ia import (
	analisis, api, hallazgos, tendencias,
)

USUARIO_GNP = "pruebas.gnp@molduplastic.test"
INFO = {
	"proveedor": "mock",
	"modelo": "mock",
	"prompt": "p",
	"respuesta": "r",
	"tokens_entrada": 0,
	"tokens_salida": 0,
	"latencia_ms": 0,
	"costo_estimado_usd": 0.0,
	"es_fallback": False,
	"motivo_fallback": "",
}


def _base():
	return {
		"doctype": "Pieza",
		"fields": [],
		"filters": {},
		"aggregations": [{"func": "count", "field": "*", "alias": "piezas"}],
		"group_by": [],
		"order_by": [],
		"limit": 1,
		"render_chart": None,
		"out_of_scope": False,
	}


def _resultado_meses():
	return {
		"columnas": [
			"mes", "total", "recolectadas",
			"recolectadas_inconsistentes", "recolectadas_periodo",
		],
		"filas": [
			["2026-01", 100, 20, 0, 0],
			["2026-02", 100, 30, 0, 0],
			["2026-03", 100, 25, 0, 0],
		],
		"cobertura": {},
	}


def _resultado_serie(valores, anio=2026):
	filas = []
	for i, pct in enumerate(valores):
		mes = i + 1
		total = 1000
		filas.append([
			f"{anio}-{mes:02d}", total, round(total * pct / 100), 0, 0,
		])
	return {
		"columnas": [
			"mes", "total", "recolectadas",
			"recolectadas_inconsistentes", "recolectadas_periodo",
		],
		"filas": filas,
		"cobertura": {},
	}


def _spec_tendencia(desde, hasta):
	q = "tendencia de efectividad"
	return api._preparar_spec(
		_base(), api._pregunta_det(q), "personalizado", q, desde, hasta,
	)


class TestTendenciaEfectividad(FrappeTestCase):
	def test_detecta_tendencia_y_no_confunde_familias(self):
		for pregunta in (
			"tendencia",
			"tendencia de efectividad",
			"tendencia de la recolección",
			"cambio de efectividad en septiembre",
			"evolución de la efectividad en 2026",
		):
			self.assertTrue(api._pide_tendencia_efectividad(pregunta), pregunta)
		for pregunta in (
			"efectividad por taller en septiembre",
			"crecimiento de piezas por trimestre con tendencia",
			"efectividad del primer trimestre contra el segundo trimestre",
			"tendencia de siniestros",
			"tendencia de piezas",
		):
			self.assertFalse(api._pide_tendencia_efectividad(pregunta), pregunta)
		self.assertEqual(
			api.intencion_de_pregunta("tendencia de efectividad"),
			"tendencia_efectividad",
		)

	def test_spec_mensual_con_periodo_explicito_del_selector(self):
		q = "tendencia de efectividad"
		spec = api._preparar_spec(
			_base(), api._pregunta_det(q), "personalizado", q,
			"2026-01-01", "2026-09-30",
		)
		self.assertEqual(spec["group_by"], ["mes"])
		self.assertEqual(spec["order_by"], [{"field": "mes", "dir": "asc"}])
		self.assertEqual(api._rango_del_spec(spec)[:2], (
			"2026-01-01 00:00:00", "2026-09-30 23:59:59",
		))
		self.assertEqual(
			{a["alias"] for a in spec["aggregations"]},
			{
				"total", "recolectadas", "recolectadas_inconsistentes",
				"recolectadas_periodo",
			},
		)
		self.assertTrue(api._es_spec_efectividad(spec))
		self.assertNotIn("min_ingresadas", spec)

	def test_selector_por_defecto_respeta_el_periodo_recibido(self):
		q = "tendencia de efectividad"
		with patch.object(api.frappe.utils, "nowdate", return_value="2026-12-26"):
			spec = api._preparar_spec(
				_base(), api._pregunta_det(q), "este_mes", q, None, None
			)
		desde, hasta = api._rango_del_spec(spec)
		self.assertEqual(desde[:10], "2026-12-01")
		self.assertEqual(hasta[:10], "2026-12-26")

	def test_selector_o_texto_de_un_mes_no_se_amplia_en_silencio(self):
		q = "tendencia de efectividad"
		with patch.object(api.frappe.utils, "nowdate", return_value="2026-12-26"):
			por_selector = api._preparar_spec(
				_base(), api._pregunta_det(q), "mes_pasado", q, None, None
			)
		desde_s, hasta_s = api._rango_del_spec(por_selector)
		self.assertEqual(desde_s[:10], "2026-11-01")
		self.assertEqual(hasta_s[:10], "2026-11-30")
		q2 = "tendencia de efectividad en septiembre de 2026"
		por_texto = api._preparar_spec(
			_base(), api._pregunta_det(q2), "este_mes", q2, None, None
		)
		desde_t, hasta_t = api._rango_del_spec(por_texto)
		self.assertEqual(desde_t[:10], "2026-09-01")
		self.assertEqual(hasta_t[:10], "2026-09-30")

	def test_texto_relativo_de_la_pregunta_manda_sobre_el_selector(self):
		for q in (
			"tendencia de efectividad el mes pasado",
			"tendencia de efectividad de los últimos 6 meses",
			"tendencia de efectividad de las últimas 12 semanas",
		):
			esperado = api._periodo_temporal.parsear(api._sin_acentos(q))
			self.assertTrue(esperado, q)
			spec = api._preparar_spec(
				_base(), api._pregunta_det(q), "este_mes", q, None, None
			)
			self.assertEqual(
				api._rango_del_spec(spec)[:2],
				(esperado["desde"], esperado["hasta"]),
				q,
			)

	def test_tabla_mensual_incluye_meses_efectividad_y_variacion(self):
		spec = {"group_by": ["mes"]}
		resultado = _resultado_meses()
		columnas, filas = api._tabla_tendencia_efectividad(spec, resultado)
		self.assertEqual(
			columnas,
			[
				"Mes", "Ingresadas", "Recolectadas", "Efectividad",
				"Variación (pp)", "Objetivo",
			],
		)
		self.assertEqual([f[0] for f in filas], ["ene 2026", "feb 2026", "mar 2026"])
		self.assertEqual([f[3] for f in filas], ["20.0%", "30.0%", "25.0%"])
		self.assertEqual([f[4] for f in filas], ["—", "+10.0 pp", "-5.0 pp"])
		self.assertTrue(all(f[5] for f in filas))

	def test_ask_con_un_solo_mes_avisa_que_no_hay_tendencia(self):
		frappe.set_user(USUARIO_GNP)
		self.addCleanup(frappe.set_user, "Administrator")
		q = "tendencia de efectividad"
		un_mes = {
			"columnas": _resultado_meses()["columnas"],
			"filas": [["2026-01", 100, 20, 0, 0]],
			"cobertura": {},
		}
		with patch.object(api, "generate_spec") as generar, \
			patch.object(api, "explain") as explicar, \
			patch.object(api, "ejecutar", return_value=un_mes), \
			patch.object(api, "_analisis_completo", return_value=None), \
			patch.object(api, "_modo_de_respuesta", return_value="Analítico"), \
			patch.object(
				api, "_llamada_normalizacion_lexica",
				side_effect=RuntimeError("sin modelo"),
			):
			res = api.ask(
				q, periodo="personalizado",
				desde="2026-01-01", hasta="2026-01-31",
			)
		self.assertTrue(res["ok"], res)
		generar.assert_not_called()
		explicar.assert_not_called()
		self.assertEqual(len(res["filas"]), 1)
		self.assertIn("Con un solo mes no se puede concluir una tendencia", res["respuesta"])

	def test_ask_tendencia_devuelve_varias_filas_sin_modelo(self):
		frappe.set_user(USUARIO_GNP)
		self.addCleanup(frappe.set_user, "Administrator")
		q = "tendencia de efectividad"
		resultado = _resultado_meses()
		resultado["filas"].append(["2025-10", 0, 0, 0, 5])
		with patch.object(api, "generate_spec") as generar, \
			patch.object(api, "explain") as explicar, \
			patch.object(api, "ejecutar", return_value=resultado) as ejecutar, \
			patch.object(api, "_analisis_completo", return_value=None), \
			patch.object(api, "_modo_de_respuesta", return_value="Analítico"), \
			patch.object(
				api, "_llamada_normalizacion_lexica",
				side_effect=RuntimeError("sin modelo"),
			):
			res = api.ask(
				q, periodo="personalizado",
				desde="2026-01-01", hasta="2026-03-31",
			)
		self.assertTrue(res["ok"], res)
		generar.assert_not_called()
		explicar.assert_not_called()
		ejecutar.assert_called()
		self.assertEqual(res["intencion"], "tendencia_efectividad")
		self.assertEqual(
			res["columnas"],
			[
				"Mes", "Ingresadas", "Recolectadas", "Efectividad",
				"Variación (pp)", "Objetivo",
			],
		)
		self.assertEqual(len(res["filas"]), 3)
		self.assertEqual([f[0] for f in res["filas"]], ["ene 2026", "feb 2026", "mar 2026"])
		self.assertEqual([f[4] for f in res["filas"]], ["—", "+10.0 pp", "-5.0 pp"])
		self.assertIn("Tendencia de efectividad", res["respuesta"])
		self.assertNotIn("Solo se muestra una fila", res["respuesta"])
		spec = ejecutar.call_args.args[0]
		self.assertEqual(spec["group_by"], ["mes"])
		self.assertEqual(spec["order_by"], [{"field": "mes", "dir": "asc"}])

	def test_formulas_de_tendencia_en_serie(self):
		serie = analisis.serie_efectividad(
			[
				{"periodo": "2026-01", "total": 100, "recuperadas": 20},
				{"periodo": "2026-02", "total": 100, "recuperadas": 30},
				{"periodo": "2026-03", "total": 100, "recuperadas": 25},
			],
			min_base=0,
			granularidad="mes",
			umbral_pp=5,
		)
		t = serie["tendencia"]
		self.assertEqual(t["cambio_pp"], 5.0)
		self.assertEqual(t["cambio_promedio_pp"], 2.5)
		self.assertEqual(t["pendiente_pp_periodo"], 2.5)
		self.assertEqual(t["direccion"], "creciente")
		self.assertTrue(t["relevante"])
		self.assertEqual([p["variacion_pp"] for p in serie["puntos"]], [None, 10.0, -5.0])

	def test_analisis_de_tendencia_tiene_tipo_propio_y_formulas_registradas(self):
		spec = _spec_tendencia("2026-01-01", "2026-09-30")
		resultado = _resultado_serie([84.5, 87.0, 84.0, 83.2, 81.8, 76.3, 77.8, 76.9, 1.1])
		analisis_tendencia = api._calcular_tendencia_efectividad(
			spec, resultado, api._config_analisis()
		)
		self.assertIsNotNone(analisis_tendencia)
		self.assertEqual(analisis_tendencia["tipo"], "tendencia")
		self.assertEqual(analisis_tendencia["medida"], "efectividad")
		self.assertEqual(analisis_tendencia["comparativos"], {})
		self.assertIsNone(analisis_tendencia["objetivo"])
		self.assertEqual(
			[s["periodo"] for s in analisis_tendencia["seguimiento"]["cambios_elegibles"]],
			[f"2026-{m:02d}" for m in range(2, 10)],
		)
		ids = {f["id"] for f in analisis_tendencia["formulas"]}
		for esperado in (
			"regresion_lineal", "regresion_polinomica", "sma", "ema",
			"cagr", "stl", "volatilidad", "theil_sen",
		):
			self.assertIn(esperado, ids)
		self.assertEqual(analisis_tendencia["seguimiento"]["tipo"], "tendencia")
		sugerencias = tendencias.sugerencias_tendencia(
			analisis_tendencia,
			hallazgos.desde_analisis(analisis_tendencia, api._config_analisis()),
		)
		self.assertTrue(sugerencias)
		self.assertIn("caída", sugerencias[0]["accion"])

	def test_lectura_analitica_de_tendencia_adapta_las_cuatro_secciones(self):
		spec = _spec_tendencia("2026-01-01", "2026-09-30")
		resultado = _resultado_serie([84.5, 87.0, 84.0, 83.2, 81.8, 76.3, 77.8, 76.9, 1.1])
		cfg = api._config_analisis()
		analisis_tendencia = api._calcular_tendencia_efectividad(
			spec, resultado, cfg
		)
		hallazgos_tendencia = hallazgos.desde_analisis(
			analisis_tendencia, cfg
		)
		pack = {
			"analisis": analisis_tendencia,
			"hallazgos": hallazgos_tendencia,
			"sugerencias": tendencias.sugerencias_tendencia(
				analisis_tendencia, hallazgos_tendencia
			),
			"causas": [],
		}
		texto = api._lectura_en_codigo(pack)
		for seccion in (
			"**Lo que veo**", "**Seguimiento**", "**Ojo con esto**",
			"**Qué te sugiero**",
		):
			self.assertIn(seccion, texto)
		self.assertIn("La tendencia se calcula", texto)
		self.assertIn("regresión lineal", texto.lower())
		self.assertIn("cagr", texto.lower())
		self.assertIn("promedio móvil simple", texto.lower())
		self.assertIn("promedio móvil exponencial", texto.lower())
		self.assertIn("regresión polinómica", texto.lower())
		self.assertIn("descomposición stl", texto.lower())
		self.assertIn("volatilidad", texto.lower())
		self.assertIn("ajuste lineal es débil", texto.lower())
		self.assertNotIn("Meta (", texto)
		self.assertNotIn("Proyección de cierre", texto)
		self.assertNotIn("concentran el", texto.lower())

	def test_hallazgos_y_sugerencias_de_tendencia_con_mes_parcial(self):
		spec = _spec_tendencia("2026-10-01", "2026-12-26")
		resultado = {
			"columnas": _resultado_serie([50, 60, 20])["columnas"],
			"filas": [
				["2026-10", 1000, 500, 0, 0],
				["2026-11", 1000, 600, 0, 0],
				["2026-12", 1000, 200, 0, 0],
			],
			"cobertura": {},
		}
		with patch.object(api.frappe.utils, "nowdate", return_value="2026-12-26"):
			analisis_tendencia = api._calcular_tendencia_efectividad(
				spec, resultado, api._config_analisis()
			)
		self.assertTrue(
			any(p.get("parcial") for p in analisis_tendencia["serie"]["puntos"])
		)
		cfg = api._config_analisis()
		codigos = {
			h["codigo"] for h in hallazgos.desde_analisis(analisis_tendencia, cfg)
		}
		self.assertIn("tendencia_mes_parcial", codigos)
		sugerencias = tendencias.sugerencias_tendencia(
			analisis_tendencia, hallazgos.desde_analisis(analisis_tendencia, cfg)
		)
		self.assertTrue(
			any("parciales" in s["accion"] for s in sugerencias),
			sugerencias,
		)

	def test_formulas_estadisticas_y_registro_extensible(self):
		valores = [10.0, 20.0, 30.0, 40.0, 50.0]
		sma = tendencias.promedio_movil_simple(valores, 3)
		self.assertTrue(sma["aplicable"])
		self.assertEqual(sma["ultimo"], 40.0)
		self.assertEqual(sma["diferencia_ultimo_pp"], 10.0)
		ema = tendencias.promedio_movil_exponencial(valores, 3)
		self.assertTrue(ema["aplicable"])
		self.assertEqual(ema["serie"][-1], 40.62)
		lineal = tendencias.regresion_lineal([10, 20, 30])
		self.assertEqual(lineal["pendiente_pp_periodo"], 10.0)
		self.assertEqual(lineal["r2"], 1.0)
		polinomica = tendencias.regresion_polinomica([1, 4, 9, 16, 25], 2)
		self.assertTrue(polinomica["aplicable"])
		self.assertEqual(polinomica["curvatura"], "convexa")
		self.assertEqual(polinomica["r2"], 1.0)
		cagr = tendencias.calcular_cagr([100, 121], periodos_por_anio=1)
		self.assertTrue(cagr["aplicable"])
		self.assertEqual(cagr["pct_anual"], 21.0)
		base = [10 + i * 0.5 for i in range(24)]
		patron = [2, 1, 0, -1, -2, -1, 0, 1, 2, 1, 0, -1]
		estacional = [base[i] + patron[i % 12] for i in range(24)]
		stl = tendencias.descomposicion_stl(estacional, 12)
		self.assertTrue(stl["aplicable"])
		self.assertGreater(stl["fuerza_estacional"], 0.4)
		volatilidad = tendencias.volatilidad_cambios(valores)
		self.assertTrue(volatilidad["aplicable"])

		def formula_prueba(datos):
			return {"aplicable": True, "valor": 7}

		def lectura_prueba(resultado):
			return f"Fórmula nueva: {resultado['valor']}."

		tendencias.registrar_formula(
			"prueba_extensible", "Fórmula de prueba", "Prueba del registro",
			formula_prueba, lectura_prueba, seccion="ojo", prioridad=99,
		)
		try:
			resultados = tendencias.evaluar_formulas({
				"puntos": [
					{"periodo": "2026-01", "valor": 10},
					{"periodo": "2026-02", "valor": 20},
				],
				"valores": [10, 20],
			})
			nueva = next(r for r in resultados if r["id"] == "prueba_extensible")
			self.assertTrue(nueva["aplicable"])
			self.assertIn("Fórmula nueva: 7", nueva["lectura"])
		finally:
			tendencias.FORMULAS.pop("prueba_extensible", None)

	def test_ask_tendencia_incluye_lectura_analitica_por_secciones(self):
		frappe.set_user(USUARIO_GNP)
		self.addCleanup(frappe.set_user, "Administrator")
		q = "tendencia de efectividad"
		resultado = _resultado_serie(
			[84.5, 87.0, 84.0, 83.2, 81.8, 76.3, 77.8, 76.9, 1.1]
		)
		with patch.object(api, "generate_spec") as generar, \
			patch.object(api, "explain") as explicar, \
			patch.object(api, "ejecutar", return_value=resultado), \
			patch.object(api, "_modo_de_respuesta", return_value="Analítico"), \
			patch.object(
				api, "_llamada_normalizacion_lexica",
				side_effect=RuntimeError("sin modelo"),
			):
			res = api.ask(
				q, periodo="personalizado",
				desde="2026-01-01", hasta="2026-09-30",
			)
		self.assertTrue(res["ok"], res)
		generar.assert_not_called()
		explicar.assert_not_called()
		for seccion in (
			"**Lo que veo**", "**Seguimiento**", "**Ojo con esto**",
			"**Qué te sugiero**",
		):
			self.assertIn(seccion, res["respuesta"])
		self.assertIn("promedio móvil simple", res["respuesta"].lower())
		self.assertNotIn("Meta (", res["respuesta"])
		self.assertNotIn("Proyección de cierre", res["respuesta"])

	def test_pregunta_tendencia_sola_no_pide_aclaracion_ni_llama_al_modelo(self):
		"""«tendencia» es una familia determinista: no debe caer en consulta sin sentido."""
		frappe.set_user(USUARIO_GNP)
		self.addCleanup(frappe.set_user, "Administrator")
		resultado = _resultado_serie(
			[84.5, 87.0, 84.0, 83.2, 81.8, 76.3, 77.8, 76.9, 1.1]
		)
		lectura_abierta = {
			"entidad": "Pieza",
			"operacion": "aclaracion",
			"medida": "",
			"dimensiones": [],
			"agrupacion": [],
			"filtros": [],
			"periodo": {"tipo": "otro", "texto": "tendencia"},
			"confianza": 0.28,
			"terminos_no_resueltos": ["tendencia"],
			"supuestos": [],
		}
		with patch.object(api, "_permitir_lectura_abierta", return_value=True), \
			patch.object(
				api, "_llamada_lectura_abierta",
				return_value=(json.dumps(lectura_abierta), {"proveedor": "Falso"}),
			) as llamada_abierta, \
			patch.object(api, "generate_spec") as generar, \
			patch.object(api, "explain") as explicar, \
			patch.object(api, "ejecutar", return_value=resultado), \
			patch.object(api, "_modo_de_respuesta", return_value="Analítico"), \
			patch.object(
				api, "_llamada_normalizacion_lexica",
				side_effect=RuntimeError("sin modelo"),
			):
			res = api.ask(
				"tendencia", periodo="personalizado",
				desde="2026-01-01", hasta="2026-09-30",
			)
		self.assertTrue(res["ok"], res)
		self.assertNotIn("No entendí", res["respuesta"])
		self.assertEqual(len(res["filas"]), 9)
		self.assertIn("Tendencia de efectividad", res["respuesta"])
		self.assertIn("**Lo que veo**", res["respuesta"])
		llamada_abierta.assert_not_called()
		generar.assert_not_called()
		explicar.assert_not_called()
		# Defensa adicional: aunque una lectura abierta llegue con «tendencia»
		# como no resuelta, no se convierte en una aclaración sin sentido.
		plan = {
			"fuente": "modelo_abierto",
			"lectura": {"terminos_no_resueltos": ["tendencia"]},
		}
		self.assertIsNone(api._aclaracion_sin_sentido("tendencia", plan))

