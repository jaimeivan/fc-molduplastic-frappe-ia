"""Fase 3-4: causas gobernadas de rezago, evidencia, catálogo y lectura."""

from unittest.mock import patch

import frappe
from frappe.tests.utils import FrappeTestCase

from fc_molduplastic_frappe_ia.molduplastic_ia import (
	api,
	causas,
	causas_rezago,
	rezago,
)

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

SPEC = {
	"doctype": "Pieza",
	"filters": {
		"fecha_hora_carga": [
			"between", "2026-09-01 00:00:00", "2026-09-30 23:59:59",
		],
	},
	"aggregations": [],
}


def _evidencia(**cambios):
	puente = rezago.puente_cohorte(
		ingresadas=1000,
		recolectadas=200,
		recuperadas_posteriores=500,
		pendientes=250,
		no_recolectadas=50,
		fecha_corte="2026-12-21 10:00:00",
		fuente="IA Corte Metrica",
	)
	base = {
		"periodo": "2026-09",
		"rango": {"desde": "2026-09-01 00:00:00", "hasta": "2026-09-30 23:59:59"},
		"fecha_corte": "2026-12-21 10:00:00",
		"periodo_cerrado": True,
		"madurez_dias": 82,
		"cohorte": {**puente, "fuente": "IA Corte Metrica"},
		"arrastre": {
			"ingresadas": 1000.0,
			"recolectadas": 200.0,
			"rezagadas_recolectadas": 300.0,
			"rezagadas_no_recolectadas": 20.0,
			"no_recolectadas": 50.0,
			"total_recolecciones": 500.0,
			"participacion_pct": 60.0,
			"fuente": "IA Corte Metrica",
			"fecha_corte": "2026-12-21 10:00:00",
		},
		"no_recolectado": {
			"rezagadas_no_recolectadas": 80.0,
			"rezagadas_recolectadas": 20.0,
			"total_rezagadas": 100.0,
			"participacion_pct": 80.0,
			"cohorte_no_recolectadas_posteriores": 0.0,
			"fuente": "IA Corte Metrica",
		},
		"dimension": {
			"dimension": "plaza",
			"etiqueta_dimension": "Plaza",
			"principal": "CDMX",
			"principal_valor": 300.0,
			"total_recuperadas_posteriores": 400.0,
			"participacion_pct": 75.0,
			"fuente": "IA Corte Dimension",
			"fecha_corte": "2026-11-16 00:00:00",
		},
		"restatement_dimension": {
			"hay_restatement": True,
			"dimension": "plaza",
			"etiqueta_dimension": "Plaza",
			"principal": "CDMX",
			"principal_cambio_abs": 25.0,
			"principal_cambio_neto": 25.0,
			"total_cambio_abs": 30.0,
			"participacion_pct": 83.33,
			"restatements": 2,
			"fecha_corte": "2026-11-01 00:00:00",
			"fuente": "IA Corte Dimension",
		},
	}
	base.update(cambios)
	return base


class TestCausasRezagoReglas(FrappeTestCase):
	def _evaluar(self, clave, analisis, **params):
		causa = next(c for c in causas.CAUSAS_DEFECTO if c["clave"] == clave)
		if params:
			causa = {**causa, "parametros": {**causa.get("parametros", {}), **params}}
		return causas.evaluar(analisis, [causa])

	def test_cohorte_explica_faltante_y_cohorte_inmadura(self):
		maduro = {
			"tipo": "conteo",
			"rezago": _evidencia(),
		}
		res = self._evaluar("rezago_cohorte_explica_faltante", maduro)
		self.assertEqual(len(res), 1)
		self.assertEqual(res[0]["confianza"], "Confirmada")
		self.assertEqual(res[0]["evidencia"]["faltante_inicial"], 800.0)
		self.assertEqual(res[0]["evidencia"]["recuperadas_posteriores"], 500.0)
		self.assertEqual(res[0]["evidencia"]["pct_faltante_recuperado"], 62.5)
		self.assertEqual(
			self._evaluar("cohorte_inmadura", maduro), []
		)

		inmaduro = {
			"tipo": "conteo",
			"rezago": _evidencia(periodo_cerrado=True, madurez_dias=10),
		}
		self.assertEqual(
			self._evaluar("rezago_cohorte_explica_faltante", inmaduro), []
		)
		res_inm = self._evaluar("cohorte_inmadura", inmaduro)
		self.assertEqual(len(res_inm), 1)
		self.assertEqual(res_inm[0]["confianza"], "Evidencia parcial")
		self.assertEqual(res_inm[0]["evidencia"]["madurez_dias"], 10)
		en_curso = {
			"tipo": "conteo",
			"rezago": _evidencia(periodo_cerrado=False, madurez_dias=0),
		}
		self.assertEqual(len(self._evaluar("cohorte_inmadura", en_curso)), 1)
		self.assertEqual(
			self._evaluar("rezago_cohorte_explica_faltante", en_curso), []
		)

	def test_arrastre_y_no_recolectado_altos_respetan_umbrales(self):
		analisis = {"tipo": "conteo", "rezago": _evidencia()}
		arr = self._evaluar("rezago_arrastre_alto", analisis)
		self.assertEqual(len(arr), 1)
		self.assertEqual(arr[0]["evidencia"]["rezagadas_recolectadas"], 300.0)
		self.assertEqual(arr[0]["evidencia"]["participacion_pct"], 60.0)
		bajo = {
			"tipo": "conteo",
			"rezago": _evidencia(
				arrastre={**_evidencia()["arrastre"], "participacion_pct": 30.0}
			),
		}
		self.assertEqual(self._evaluar("rezago_arrastre_alto", bajo), [])

		no_rec = self._evaluar("rezago_no_recolectado_alto", analisis)
		self.assertEqual(len(no_rec), 1)
		self.assertEqual(
			no_rec[0]["evidencia"]["rezagadas_no_recolectadas"], 80.0
		)
		poca = {
			"tipo": "conteo",
			"rezago": _evidencia(
				no_recolectado={
					**_evidencia()["no_recolectado"],
					"participacion_pct": 20.0,
				}
			),
		}
		self.assertEqual(self._evaluar("rezago_no_recolectado_alto", poca), [])

	def test_concentracion_y_restatement_por_dimension(self):
		analisis = {"tipo": "conteo", "rezago": _evidencia()}
		conc = self._evaluar("rezago_cohorte_concentrado_en_dimension", analisis)
		self.assertEqual(len(conc), 1)
		self.assertEqual(conc[0]["evidencia"]["dimension"], "plaza")
		self.assertEqual(conc[0]["evidencia"]["principal"], "CDMX")
		self.assertEqual(conc[0]["evidencia"]["participacion_pct"], 75.0)
		disperso = {
			"tipo": "conteo",
			"rezago": _evidencia(
				dimension={**_evidencia()["dimension"], "participacion_pct": 40.0}
			),
		}
		self.assertEqual(
			self._evaluar("rezago_cohorte_concentrado_en_dimension", disperso), []
		)
		rest = self._evaluar("restatement_concentrado_en_dimension", analisis)
		self.assertEqual(len(rest), 1)
		self.assertEqual(rest[0]["evidencia"]["principal"], "CDMX")
		self.assertEqual(rest[0]["evidencia"]["participacion_pct"], 83.33)
		sin_rest = {
			"tipo": "conteo",
			"rezago": _evidencia(
				restatement_dimension={
					**_evidencia()["restatement_dimension"],
					"hay_restatement": False,
				}
			),
		}
		self.assertEqual(
			self._evaluar("restatement_concentrado_en_dimension", sin_rest), []
		)


class TestCausasRezagoEvidencia(FrappeTestCase):
	def _fake_medir(self, desde, hasta, fecha_corte=None, user=None, alcance=None, dimension=None):
		if dimension:
			cdmx = {
				**VALORES,
				"cohorte_recolectadas_en_periodo": 20.0,
				"cohorte_recolectadas_acumuladas": 50.0,
			}
			gdl = {
				**VALORES,
				"cohorte_recolectadas_en_periodo": 20.0,
				"cohorte_recolectadas_acumuladas": 25.0,
			}
			return {
				"fecha_corte": "2026-12-21 10:00:00",
				"dimension": dimension,
				"valores": VALORES,
				"filas": [
					{"valor_dimension": "CDMX", "valor_legible": "CDMX", "valores": cdmx},
					{"valor_dimension": "GDL", "valor_legible": "GDL", "valores": gdl},
				],
			}
		return {
			"fecha_corte": "2026-12-21 10:00:00",
			"dimension": None,
			"valores": VALORES,
			"filas": [],
		}

	def test_evidencias_reconstruye_y_calcula_para_reglas(self):
		rest = _evidencia()["restatement_dimension"]
		with patch.object(
			causas_rezago.rezago_datos,
			"historial_cohorte_snapshots",
			return_value=[],
		), patch.object(
			causas_rezago.rezago_datos,
			"ultimos_valores_snapshots",
			return_value=None,
		), patch.object(
			causas_rezago.rezago_datos,
			"historial_dimension_snapshots",
			return_value=[],
		), patch.object(
			causas_rezago.rezago_datos,
			"medir_periodo",
			side_effect=self._fake_medir,
		), patch.object(
			causas_rezago,
			"_dimension_preferida",
			return_value="plaza",
		), patch.object(
			causas_rezago,
			"_restatement_por_dimension",
			return_value=rest,
		):
			ev = causas_rezago.evidencias(
				SPEC, user="Administrator", alcance="6",
				reglas=causas_rezago.REGLAS_REZAGO, usa_cache=False,
			)
		self.assertEqual(ev["periodo"], "2026-09")
		self.assertTrue(ev["periodo_cerrado"])
		self.assertEqual(ev["madurez_dias"], 82)
		self.assertEqual(ev["cohorte"]["faltante_inicial"], 800.0)
		self.assertEqual(ev["cohorte"]["recuperadas_posteriores"], 500.0)
		self.assertEqual(ev["cohorte"]["pct_faltante_recuperado"], 62.5)
		self.assertEqual(ev["arrastre"]["participacion_pct"], 60.0)
		self.assertEqual(ev["no_recolectado"]["participacion_pct"], 6.25)
		self.assertEqual(ev["dimension"]["principal"], "CDMX")
		self.assertEqual(ev["dimension"]["total_recuperadas_posteriores"], 35.0)
		self.assertEqual(ev["dimension"]["participacion_pct"], 85.71)
		self.assertEqual(ev["restatement_dimension"]["principal"], "CDMX")

		analisis = {"tipo": "conteo", "rezago": ev}
		claves = {c["clave"] for c in causas.evaluar(analisis)}
		self.assertIn("rezago_cohorte_explica_faltante", claves)
		self.assertIn("rezago_arrastre_alto", claves)
		self.assertIn("rezago_cohorte_concentrado_en_dimension", claves)
		self.assertNotIn("cohorte_inmadura", claves)

	def test_evidencias_usa_la_dimension_pedida_en_la_pregunta(self):
		from unittest.mock import MagicMock
		rest = _evidencia()["restatement_dimension"]
		with patch.object(
			causas_rezago.rezago_datos,
			"historial_cohorte_snapshots",
			return_value=[],
		), patch.object(
			causas_rezago.rezago_datos,
			"ultimos_valores_snapshots",
			return_value=None,
		), patch.object(
			causas_rezago.rezago_datos,
			"historial_dimension_snapshots",
			return_value=[],
		), patch.object(
			causas_rezago.rezago_datos,
			"medir_periodo",
			side_effect=self._fake_medir,
		) as medir, patch.object(
			causas_rezago,
			"_dimension_preferida",
			return_value="plaza",
		) as preferida, patch.object(
			causas_rezago,
			"_restatement_por_dimension",
			return_value=rest,
		) as restat:
			ev = causas_rezago.evidencias(
				SPEC, user="Administrator", alcance="6",
				reglas=causas_rezago.REGLAS_REZAGO, usa_cache=False,
				dimension="marca",
			)
		self.assertEqual(ev["dimension"]["dimension"], "marca")
		self.assertEqual(ev["dimension"]["principal"], "CDMX")
		preferida.assert_not_called()
		self.assertEqual(medir.call_args.kwargs.get("dimension"), "marca")
		self.assertEqual(restat.call_args.kwargs.get("dimension"), "marca")

	def test_evidencias_prioriza_snapshots_de_corte(self):
		hist = [
			{
				"fecha_corte": "2026-11-16 12:00:00",
				"valores": {
					"cohorte_ingresadas": 1000.0,
					"cohorte_recolectadas_en_periodo": 200.0,
					"cohorte_recolectadas_acumuladas": 650.0,
					"cohorte_pendientes": 300.0,
					"cohorte_no_recolectadas": 50.0,
					"cohorte_no_recolectadas_posteriores": 10.0,
				},
			}
		]
		flujo = {
			"fecha_corte": "2026-11-16 12:00:00",
			"valores": {
				"ingresadas": 1000.0, "recolectadas": 200.0,
				"no_recolectadas": 50.0,
				"rezagadas_recolectadas": 300.0,
				"rezagadas_no_recolectadas": 20.0,
			},
		}
		with patch.object(
			causas_rezago.rezago_datos,
			"historial_cohorte_snapshots",
			return_value=hist,
		), patch.object(
			causas_rezago.rezago_datos,
			"ultimos_valores_snapshots",
			return_value=flujo,
		), patch.object(
			causas_rezago.rezago_datos,
			"medir_periodo",
			side_effect=AssertionError("no debe reconstruir si hay snapshots"),
		), patch.object(
			causas_rezago,
			"_concentracion_recuperacion",
			return_value={},
		), patch.object(
			causas_rezago,
			"_restatement_por_dimension",
			return_value={},
		):
			ev = causas_rezago.evidencias(
				SPEC, user="Administrator", alcance="6",
				reglas=causas_rezago.REGLAS_REZAGO, usa_cache=False,
			)
		self.assertEqual(ev["fecha_corte"], "2026-11-16 12:00:00")
		self.assertEqual(ev["cohorte"]["fuente"], "IA Corte Metrica")
		self.assertEqual(ev["cohorte"]["recuperadas_posteriores"], 450.0)
		self.assertEqual(ev["cohorte"]["faltante_inicial"], 800.0)
		self.assertEqual(ev["arrastre"]["fuente"], "IA Corte Metrica")
		self.assertTrue(ev["periodo_cerrado"])
		self.assertEqual(ev["madurez_dias"], 47)

	def test_evaluacion_integra_evidencia_de_rezago_en_causas(self):
		ev = _evidencia()
		analisis = {"tipo": "conteo", "total": {"valor": 100}}
		catalogo = [
			c for c in causas.CAUSAS_DEFECTO
			if c["clave"] == "rezago_arrastre_alto"
		]
		with patch.object(api, "_catalogo_causas_para", return_value=catalogo), \
			patch.object(api._causas_operativas, "evidencias", return_value={}), \
			patch.object(
				api._causas_rezago,
				"evidencias",
				return_value=ev,
			) as evid:
			res = api._evaluar_causas_del_analisis(
				analisis, SPEC, None, user="Administrator", alcance="TODAS"
			)
		evid.assert_called_once()
		self.assertEqual(analisis["rezago"], ev)
		self.assertEqual([c["clave"] for c in res], ["rezago_arrastre_alto"])
		self.assertEqual(res[0]["confianza"], "Evidencia parcial")
		self.assertTrue(res[0]["accion"])

	def test_lectura_usa_causas_de_rezago_con_confianza(self):
		pack = {
			"analisis": {
				"tipo": "conteo",
				"medida": "piezas",
				"total": {"valor": 100},
				"comparativos": {},
				"objetivo": None,
				"concentracion": None,
				"extremos": {},
				"pronostico": {},
				"tendencia": [],
				"sin_base": [],
			},
			"hallazgos": [],
			"sugerencias": [],
			"causas": [
				{
					"clave": "rezago_arrastre_alto",
					"explicacion": "La carga del período incluye piezas de ingresos anteriores.",
					"confianza": "Evidencia parcial",
					"accion": "Separar el arrastre de la cohorte del período.",
				}
			],
		}
		texto = api._lectura_en_codigo(pack)
		self.assertIn("**Ojo con esto**", texto)
		self.assertIn("La carga del período incluye piezas de ingresos anteriores.", texto)
		self.assertIn("confianza: evidencia parcial", texto)
		self.assertNotIn("**En palabras simples**", texto)
		self.assertIn("**Qué te sugiero**", texto)
		self.assertIn("Separar el arrastre", texto)

	def test_catalogo_tiene_las_seis_reglas_de_rezago(self):
		claves = {c["clave"] for c in causas.CAUSAS_DEFECTO}
		for clave in (
			"rezago_cohorte_explica_faltante",
			"cohorte_inmadura",
			"rezago_arrastre_alto",
			"rezago_no_recolectado_alto",
			"rezago_cohorte_concentrado_en_dimension",
			"restatement_concentrado_en_dimension",
		):
			self.assertIn(clave, claves)
			self.assertIn(clave, causas.REGLAS)
		self.assertTrue(frappe.db.exists("IA Causa", {"clave": "rezago_arrastre_alto"}))
