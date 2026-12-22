"""Mes en curso parcial: compara contra el mes anterior completo, muestra rango
real y no redacta „0 menos”."""

from unittest.mock import patch

from frappe.tests.utils import FrappeTestCase

from fc_molduplastic_frappe_ia.molduplastic_ia import api


class TestPeriodoParcial(FrappeTestCase):
	def test_mes_en_curso_compara_contra_mes_anterior_completo(self):
		with patch.object(api.frappe.utils, "nowdate", return_value="2026-12-19"):
			self.assertEqual(
				api._periodo_anterior(
					("2026-12-01 00:00:00", "2026-12-19 23:59:59")
				),
				("2026-11-01 00:00:00", "2026-11-30 23:59:59"),
			)
			self.assertTrue(
				api._es_mes_en_curso_parcial(
					("2026-12-01 00:00:00", "2026-12-19 23:59:59")
				)
			)
		# Un mes cerrado conserva su período anterior completo.
		self.assertEqual(
			api._periodo_anterior(("2026-09-01 00:00:00", "2026-09-30 23:59:59")),
			("2026-08-01 00:00:00", "2026-08-31 23:59:59"),
		)
		self.assertFalse(
			api._es_mes_en_curso_parcial(
				("2026-09-01 00:00:00", "2026-09-30 23:59:59")
			)
		)

	def test_calcular_medida_de_diciembre_usa_noviembre_completo_y_marca_parcial(self):
		spec = {
			"doctype": "Pieza",
			"fields": [],
			"filters": {
				"fecha_hora_carga": [
					"between", "2026-12-01 00:00:00", "2026-12-19 23:59:59",
				],
			},
			"aggregations": [{"func": "count", "field": "*", "alias": "recolectadas"}],
			"group_by": [],
			"order_by": [],
			"limit": 1,
		}
		resultado = {"columnas": ["recolectadas"], "filas": [[0]]}
		medida = api._medida_analizable(spec)
		cfg = {
			"min_base": 50, "umbral_pp": 5, "umbral_concentracion": 60,
			"tendencia_periodos": 0, "comparar_ano_anterior": False,
		}
		rangos = []
		with patch.object(api.frappe.utils, "nowdate", return_value="2026-12-19"), \
			patch.object(api, "_inicio_de_datos", return_value=None), \
			patch.object(
				api, "_medir_total_de_medida",
				side_effect=lambda spec, actual, objetivo, *a, **k: (
					rangos.append(list(objetivo)) or 1611
				),
			):
			res = api._calcular_medida(
				spec, resultado, medida, None, "Administrator", "TODAS",
				None, cfg, [],
			)
		self.assertTrue(res["periodo_parcial"])
		self.assertEqual(rangos[0], ["2026-11-01 00:00:00", "2026-11-30 23:59:59"])
		comp = res["comparativos"]["periodo_anterior"]
		self.assertEqual(comp["rango"], ["2026-11-01 00:00:00", "2026-11-30 23:59:59"])
		self.assertIn("Del 1 de noviembre de 2026 al 30 de noviembre de 2026", comp["rango_texto"])

	def _comp(self, valor, variacion, pct, rango=("2026-11-01 00:00:00", "2026-11-30 23:59:59")):
		return {
			"sin_datos": False,
			"valor": valor,
			"variacion": variacion,
			"variacion_pct": pct,
			"variacion_pp": None,
			"rango": list(rango),
			"rango_texto": api._rango_texto_code(rango),
		}

	def test_lectura_cero_contra_cero_no_dice_0_menos(self):
		analisis = {
			"tipo": "recolectadas",
			"medida": "recolectadas",
			"func": "count",
			"periodo": {"desde": "2026-12-01 00:00:00", "hasta": "2026-12-19 23:59:59"},
			"periodo_parcial": True,
			"total": {"valor": 0},
			"comparativos": {
				"periodo_anterior": self._comp(0, 0, None),
				"mismo_periodo_ano_anterior": self._comp(
					0, 0, None, ("2025-12-01 00:00:00", "2025-12-19 23:59:59")
				),
			},
		}
		texto = "\n".join(api._lectura_medida_code(analisis))
		self.assertIn("El período actual es parcial", texto)
		self.assertIn("Del 1 de noviembre de 2026 al 30 de noviembre de 2026", texto)
		self.assertIn("se mantuvo igual", texto)
		self.assertNotIn("0 menos", texto)

	def test_lectura_base_cero_y_actual_positivo_lo_dice_sin_porcentaje(self):
		analisis = {
			"tipo": "recolectadas",
			"medida": "recolectadas",
			"func": "count",
			"periodo": {"desde": "2026-12-01 00:00:00", "hasta": "2026-12-19 23:59:59"},
			"periodo_parcial": True,
			"total": {"valor": 10},
			"comparativos": {
				"periodo_anterior": self._comp(0, 10, None),
				"mismo_periodo_ano_anterior": {"sin_datos": True, "desactivado": True},
			},
		}
		texto = "\n".join(api._lectura_medida_code(analisis))
		self.assertIn("aumentó 10 (sin base porcentual)", texto)
		self.assertIn("Del 1 de noviembre de 2026 al 30 de noviembre de 2026", texto)
		self.assertNotIn("0 menos", texto)

	def test_frase_compara_valores_con_y_sin_rango(self):
		comp = self._comp(120, 30, 25.0)
		self.assertEqual(
			api._frase_comparativo_code(comp, "el período anterior", False),
			"Frente al período anterior (Del 1 de noviembre de 2026 al 30 de noviembre de 2026: 120), subió 25.0%.",
		)
		comp_sin_rango = {
			"sin_datos": False, "valor": 120, "variacion": 30, "variacion_pct": 25.0,
		}
		self.assertEqual(
			api._frase_comparativo_code(comp_sin_rango, "el período anterior", False),
			"Frente al período anterior (120), subió 25.0%.",
		)

	def test_lectura_efectividad_muestra_rango_y_parcial(self):
		analisis = {
			"tipo": "efectividad",
			"periodo": {"desde": "2026-12-01 00:00:00", "hasta": "2026-12-19 23:59:59"},
			"periodo_parcial": True,
			"total": {"ingresadas": 100, "recolectadas": 20, "pct": 20.0},
			"comparativos": {
				"periodo_anterior": {
					"sin_datos": False, "pct": 10.0, "variacion_pp": 10.0,
					"rango": ["2026-11-01 00:00:00", "2026-11-30 23:59:59"],
					"rango_texto": "Del 1 de noviembre de 2026 al 30 de noviembre de 2026",
				},
				"mismo_periodo_ano_anterior": {"sin_datos": True, "desactivado": True},
			},
			"objetivo": None,
			"extremos": {},
			"concentracion": None,
		}
		texto = "\n".join(api._lectura_efectividad_code(analisis))
		self.assertIn("El período actual es parcial", texto)
		self.assertIn("Del 1 de noviembre de 2026 al 30 de noviembre de 2026", texto)
		self.assertIn("subió 10.0 pp", texto)

	def test_prompt_analitico_instruye_parcial_rango_y_cero(self):
		from fc_molduplastic_frappe_ia.molduplastic_ia import llm_factory as F

		self.assertIn('"analisis.periodo_parcial"', F.SYSTEM_EXPLAIN_ANALITICO)
		self.assertIn('"rango_texto"', F.SYSTEM_EXPLAIN_ANALITICO)
		self.assertIn("0 menos", F.SYSTEM_EXPLAIN_ANALITICO)

	def test_lectura_no_incluye_en_palabras_simples(self):
		analisis = {
			"tipo": "recolectadas",
			"medida": "recolectadas",
			"func": "count",
			"periodo": {"desde": "2026-12-01 00:00:00", "hasta": "2026-12-19 23:59:59"},
			"periodo_parcial": True,
			"total": {"valor": 0},
			"comparativos": {
				"periodo_anterior": {
					"sin_datos": False,
					"valor": 0,
					"variacion": 0,
					"variacion_pct": None,
					"rango": ["2026-11-01 00:00:00", "2026-11-30 23:59:59"],
					"rango_texto": "Del 1 de noviembre de 2026 al 30 de noviembre de 2026",
				},
				"mismo_periodo_ano_anterior": {"sin_datos": True, "desactivado": True},
			},
		}
		texto = api._lectura_en_codigo(
			{
				"analisis": analisis,
				"hallazgos": [{"severidad": "alta", "texto_base": "La caída es general."}],
				"sugerencias": [],
			}
		)
		self.assertNotIn("En resumen", texto)
		self.assertNotIn("**En palabras simples**", texto)
		self.assertIn("**Ojo con esto**", texto)
		self.assertLess(texto.index("**Lo que veo**"), texto.index("**Ojo con esto**"))
