"""Punto 2 de la arquitectura: analítica avanzada (robusta, drivers, forecast,
aging, estadística y análisis de fórmulas/métricas)."""

import datetime
from unittest.mock import patch

import frappe
from frappe.tests.utils import FrappeTestCase

from fc_molduplastic_frappe_ia.molduplastic_ia import analisis as calc
from fc_molduplastic_frappe_ia.molduplastic_ia import api


class TestAnaliticaRobusta(FrappeTestCase):
	def test_anomalias_robustas_mad(self):
		filas = [
			{"grupo": f"G{i}", "valor": v}
			for i, v in enumerate([10, 11, 10, 12, 11, 10, 11, 100])
		]
		res = calc.anomalias_robustas(filas, campo="valor")
		self.assertEqual([a["grupo"] for a in res], ["G7"])
		self.assertEqual(res[0]["criterio"], "mad")
		self.assertGreater(res[0]["z_robusto"], 3)

	def test_anomalias_robustas_caen_a_clasico_si_no_hay_dispersion(self):
		filas = [
			{"grupo": f"G{i}", "valor": v}
			for i, v in enumerate([70, 71, 69, 70, 70, 70, 70, 70, 70, 10])
		]
		res = calc.anomalias_robustas(filas, campo="valor")
		self.assertTrue(any(a["grupo"] == "G9" for a in res))
		self.assertIn(res[0]["criterio"], ("mad", "iqr", "clasico"))

	def test_extremos_usa_anomalias_robustas(self):
		filas = [{"grupo": f"G{i}", "pct": v, "base": 100} for i, v in enumerate(
			[10, 11, 10, 12, 11, 10, 11, 100]
		)]
		res = calc.extremos(filas)
		self.assertEqual(res["atipicos"][0]["grupo"], "G7")
		self.assertIn("criterio", res["atipicos"][0])

	def test_drivers_de_cambio(self):
		res = calc.drivers_de_cambio(
			{"A": 150, "B": 80, "Nuevo": 10},
			{"A": 100, "B": 100},
		)
		self.assertEqual(res["delta_total"], 40)
		self.assertEqual(res["principales"][0], "A")
		self.assertEqual(res["drivers"][0]["grupo"], "A")
		self.assertEqual(res["drivers"][0]["delta"], 50)
		self.assertEqual(res["drivers"][0]["contribucion_pct"], 125.0)
		nuevo = next(d for d in res["drivers"] if d["grupo"] == "Nuevo")
		self.assertEqual(nuevo["delta"], 10)
		self.assertEqual(nuevo["peso_cambio_pct"], 12.5)

	def test_descomposicion_tasa_identidad_y_mezcla(self):
		# Mismo peso, sube la tasa de A: todo es efecto tasa.
		solo_tasa = calc.descomposicion_tasa(
			{"A": {"numerador": 20, "denominador": 100}, "B": {"numerador": 30, "denominador": 100}},
			{"A": {"numerador": 10, "denominador": 100}, "B": {"numerador": 30, "denominador": 100}},
		)
		self.assertAlmostEqual(solo_tasa["diferencia_pp"], 5.0, places=1)
		self.assertAlmostEqual(solo_tasa["efecto_tasa_pp"], 5.0, places=1)
		self.assertAlmostEqual(solo_tasa["efecto_mezcla_pp"], 0.0, places=1)
		# Cambia el peso hacia B (mayor tasa), mismas tasas por grupo: mezcla.
		con_mezcla = calc.descomposicion_tasa(
			{"A": {"numerador": 10, "denominador": 100}, "B": {"numerador": 60, "denominador": 200}},
			{"A": {"numerador": 10, "denominador": 100}, "B": {"numerador": 30, "denominador": 100}},
		)
		self.assertAlmostEqual(
			con_mezcla["cuadre_pp"], con_mezcla["diferencia_pp"], places=1
		)
		self.assertGreater(con_mezcla["efecto_mezcla_pp"], 0)

	def test_estadistica_basica_y_benjamini(self):
		z, p = calc.prueba_dos_proporciones(80, 100, 50, 100)
		self.assertGreater(z, 4)
		self.assertLess(p, 0.001)
		self.assertEqual(calc.prueba_dos_proporciones(1, 0, 1, 10), (None, None))
		t, p_med = calc.prueba_medias_welch(10, 2, 30, 7, 2, 30)
		self.assertGreater(t, 4)
		self.assertLess(p_med, 0.001)
		ajustado = calc.ajuste_benjamini_hochberg([0.01, 0.04, 0.2], alpha=0.05)
		self.assertTrue(ajustado[0]["significativo"])
		self.assertFalse(ajustado[1]["significativo"])
		self.assertAlmostEqual(ajustado[0]["p_ajustado"], 0.03, places=3)
		self.assertAlmostEqual(ajustado[1]["p_ajustado"], 0.06, places=3)
		self.assertAlmostEqual(ajustado[2]["p_ajustado"], 0.2, places=3)

	def test_pronostico_run_rate_y_lineal(self):
		cierre = calc.estimacion_cierre(150, 10, 30)
		self.assertEqual(cierre["total_estimado"], 450.0)
		self.assertEqual(cierre["promedio_por_dia"], 15.0)
		self.assertIsNone(calc.estimacion_cierre(100, 0, 30))
		self.assertIsNone(calc.estimacion_cierre(100, 31, 30))
		lineal = calc.pronostico_lineal([(f"p{i}", 10 + 3 * i) for i in range(5)])
		self.assertAlmostEqual(lineal["prediccion"], 25.0, places=2)
		self.assertAlmostEqual(lineal["pendiente"], 3.0, places=2)
		self.assertEqual(lineal["tendencia"], "creciente")
		self.assertIn("bajo", lineal["confianza"])
		movil = calc.promedio_movil([1, 2, 3, 4, 5], ventana=3)
		self.assertIsNone(movil[1]["promedio_movil"])
		self.assertEqual(movil[2]["promedio_movil"], 2.0)
		self.assertEqual(movil[-1]["promedio_movil"], 4.0)

	def test_factores_estacionales(self):
		historial = [100, 110, 90, 200, 220, 180]
		res = calc.factores_estacionales(historial, estacionalidad=3)
		self.assertEqual(res["estacionalidad"], 3)
		self.assertEqual(res["posiciones"][0]["promedio"], 150.0)
		self.assertEqual(res["posiciones"][1]["promedio"], 165.0)
		self.assertGreater(res["posiciones"][2]["factor"], 0.8)

	def test_resumen_antiguedad_ponderado(self):
		res = calc.resumen_antiguedad_desde_conteos(
			[{"edad": 2, "cantidad": 3}, {"edad": 20, "cantidad": 1}, {"edad": 70, "cantidad": 1}]
		)
		self.assertEqual(res["total"], 5)
		self.assertEqual(res["mediana_dias"], 2)
		self.assertEqual(res["p90_dias"], 70)
		self.assertEqual(res["minimo_dias"], 2)
		self.assertEqual(res["maximo_dias"], 70)
		por_rango = {b["rango"]: b["cantidad"] for b in res["buckets"]}
		self.assertEqual(por_rango["0-7 días"], 3)
		self.assertEqual(por_rango["16-30 días"], 1)
		self.assertEqual(por_rango["61+ días"], 1)
		self.assertEqual(calc.resumen_antiguedad([])["total"], 0)


class TestIntegracionAnalitica(FrappeTestCase):
	def setUp(self):
		frappe.set_user("Administrator")
		self.addCleanup(frappe.set_user, "Administrator")

	def test_pronostico_solo_en_mes_actual_parcial(self):
		espec = {
			"doctype": "Pieza",
			"fields": [],
			"filters": {
				"fecha_hora_carga": [
					"between", "2026-12-01 00:00:00", "2026-12-18 23:59:59",
				],
			},
			"aggregations": [{"func": "count", "field": "*", "alias": "piezas"}],
			"group_by": [],
			"order_by": [],
			"limit": 1,
		}
		with patch.object(api.frappe.utils, "nowdate", return_value="2026-12-18"):
			pron = api._pronostico_periodo(espec, 180)
		self.assertTrue(pron)
		self.assertEqual(pron["total_estimado"], 310.0)  # 180/18*31
		# Un mes cerrado no lleva pronóstico.
		cerrado = {
			**espec,
			"filters": {
				"fecha_hora_carga": [
					"between", "2026-09-01 00:00:00", "2026-09-30 23:59:59",
				],
			},
		}
		self.assertIsNone(api._pronostico_periodo(cerrado, 100))

	def test_calcular_medida_trae_drivers(self):
		espec = {
			"doctype": "Pieza",
			"fields": [],
			"filters": {
				"fecha_hora_carga": [
					"between", "2026-09-01 00:00:00", "2026-09-30 23:59:59",
				],
			},
			"aggregations": [{"func": "count", "field": "*", "alias": "piezas"}],
			"group_by": ["taller_asignado"],
			"order_by": [],
			"limit": 10,
		}
		resultado = {
			"columnas": ["taller_asignado", "piezas"],
			"filas": [["A", 100], ["B", 50]],
		}
		medida = api._medida_analizable(espec)
		cfg = {
			"min_base": 50, "umbral_pp": 5, "umbral_concentracion": 60,
			"tendencia_periodos": 0, "comparar_ano_anterior": False,
		}
		with patch.object(api, "_inicio_de_datos", return_value=None), \
			patch.object(api, "_medir_total_de_medida", side_effect=[150, 130]), \
			patch.object(api, "_medir_grupos_de_medida", return_value={"A": 80, "B": 50}):
			res = api._calcular_medida(
				espec, resultado, medida, None, "Administrator", "TODAS",
				None, cfg, [],
			)
		self.assertTrue(res)
		self.assertEqual(res["drivers"]["delta_total"], 20)
		self.assertEqual(res["drivers"]["principales"][0], "A")
		self.assertEqual(res["drivers"]["drivers"][0]["delta"], 20)

	def test_analisis_compuesto_formula_compara_y_formatea(self):
		formula = api._motor.detectar_formula(
			"porcentaje de pendientes sobre ingresadas"
		)
		espec = {
			"doctype": "Pieza",
			"fields": [],
			"filters": {
				"fecha_hora_carga": [
					"between", "2026-09-01 00:00:00", "2026-09-30 23:59:59",
				],
			},
			"aggregations": api._aggs_genericas_de_medida(
				"pendientes", "2026-09-01 00:00:00", "2026-09-30 23:59:59"
			) + [
				{
					"func": "count", "field": "*", "alias": "ingresadas",
					"filtros": {
						"fecha_hora_carga": [
							"between", "2026-09-01 00:00:00", "2026-09-30 23:59:59",
						],
						"recolectable": ["=", 1],
					},
				}
			],
			"group_by": [],
			"order_by": [],
			"limit": 1,
		}
		respuestas = {
			"total de la métrica del período": {
				"columnas": ["ingresadas", "pendientes"], "filas": [[200, 50]],
			},
			"total de la métrica del período anterior": {
				"columnas": ["ingresadas", "pendientes"], "filas": [[100, 20]],
			},
			"total de la métrica del mismo período del año anterior": {
				"columnas": ["ingresadas", "pendientes"], "filas": [[100, 10]],
			},
		}

		def fake_ejecutar(spec, user, alcance, deadline, consultas, registro=None, motivo="", **kwargs):
			consultas.append(spec)
			return respuestas[motivo]

		with patch.object(api, "_ejecutar_complementaria", side_effect=fake_ejecutar), \
			patch.object(api, "_inicio_de_datos", return_value=None):
			pack = api._analisis_compuesto_en_codigo(
				espec, None, formula, None, None, None, None,
				"Administrator", "TODAS", None,
			)
		self.assertTrue(pack, pack)
		analisis = pack["analisis"]
		self.assertEqual(analisis["tipo"], "formula")
		self.assertEqual(analisis["unidad"], "Porcentaje")
		self.assertEqual(analisis["total"]["valor"], 25.0)
		self.assertEqual(analisis["comparativos"]["periodo_anterior"]["valor"], 20.0)
		self.assertEqual(
			analisis["comparativos"]["periodo_anterior"]["variacion_pp"], 5.0
		)
		lectura = api._lectura_compuesta_code(analisis)
		self.assertTrue(any("25.0%" in texto for texto in lectura), lectura)
		self.assertTrue(any("subió" in texto and "pp" in texto for texto in lectura), lectura)

	def test_endpoint_antiguedad_pendientes(self):
		hoy = frappe.utils.getdate()
		filas = [
			{"fecha": hoy - datetime.timedelta(days=3), "cantidad": 5},
			{"fecha": hoy - datetime.timedelta(days=20), "cantidad": 2},
		]
		with patch.object(api.frappe.db, "sql", return_value=filas):
			res = api.antiguedad_pendientes(universo="TODAS")
		self.assertTrue(res["ok"], res)
		self.assertEqual(res["total"], 7)
		self.assertEqual(res["minimo_dias"], 3)
		self.assertEqual(res["maximo_dias"], 20)
		self.assertTrue(res["buckets"])
