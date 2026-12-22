"""Análisis de cierre tipo «Seguimiento»: cálculo puro y lectura en código."""

from unittest.mock import patch

import frappe
from frappe.tests.utils import FrappeTestCase

from fc_molduplastic_frappe_ia.molduplastic_ia import api, seguimiento
from fc_molduplastic_frappe_ia.molduplastic_ia import catalogo_metas, catalogo_presupuestos

PREFIJO = "prueba_seguimiento_"


def _pack(seguimiento_dict=None, **cambios):
	analisis = {
		"tipo": "conteo",
		"medida": "piezas",
		"func": "count",
		"periodo": {"desde": "2026-12-01 00:00:00", "hasta": "2026-12-20 23:59:59"},
		"periodo_parcial": True,
		"total": {"valor": 1800},
		"comparativos": {
			"periodo_anterior": {
				"sin_datos": False,
				"valor": 1500,
				"variacion": 300,
				"variacion_pct": 20.0,
			},
			"mismo_periodo_ano_anterior": {"sin_datos": True, "desactivado": True},
		},
		"objetivo": None,
		"extremos": {},
		"concentracion": None,
		"pronostico": {
			"total_estimado": 2790.0,
			"dias_transcurridos": 20,
			"dias_del_periodo": 31,
		},
		"tendencia": [],
		"seguimiento": seguimiento_dict,
	}
	analisis.update(cambios)
	return {
		"analisis": analisis,
		"hallazgos": [{"severidad": "alta", "texto_base": "Algo para revisar."}],
		"sugerencias": [],
	}


class TestSeguimientoPuro(FrappeTestCase):
	def test_corte_usa_dias_con_datos_y_marca_rezago(self):
		corte = seguimiento.evaluar_corte(
			("2026-12-01", "2026-12-31"),
			hoy="2026-12-20",
			fecha_corte="2026-12-11",
		)
		self.assertTrue(corte["en_curso"])
		self.assertEqual(corte["dias_del_periodo"], 31)
		self.assertEqual(corte["dias_transcurridos"], 20)
		self.assertEqual(corte["dias_con_datos"], 11)
		self.assertEqual(corte["dias_restantes"], 11)
		self.assertEqual(corte["rezago_dias"], 9)
		self.assertEqual(corte["fecha_corte"], "2026-12-11")
		self.assertEqual(corte["confianza"], "Baja")
		self.assertFalse(corte["proyeccion_confiable"])
		self.assertIn("rezago", corte["motivo"])

	def test_proyeccion_usa_dias_con_datos_no_calendario(self):
		seg = seguimiento.construir(
			tipo="conteo",
			unidad="Número",
			direccion="Mayor es mejor",
			actual=1100,
			rango=("2026-12-01", "2026-12-31"),
			hoy="2026-12-20",
			fecha_corte="2026-12-11",
			meta={"valor_meta": 3100, "tolerancia": 0},
			es_aditiva=True,
		)
		self.assertEqual(seg["proyeccion"]["valor"], 3100.0)  # 1,100 / 11 * 31
		self.assertFalse(seg["proyeccion"]["confiable"])
		self.assertEqual(seg["corte"]["dias_con_datos"], 11)

	def test_proyeccion_confiable_rango_ritmo_y_alcanza_meta(self):
		seg = seguimiento.construir(
			tipo="conteo",
			unidad="Número",
			direccion="Mayor es mejor",
			actual=1800,
			rango=("2026-12-01", "2026-12-31"),
			hoy="2026-12-20",
			fecha_corte="2026-12-18",
			meta={"valor_meta": 3100, "tolerancia": 0},
			es_aditiva=True,
		)
		self.assertEqual(seg["corte"]["confianza"], "Media")
		self.assertTrue(seg["corte"]["proyeccion_confiable"])
		self.assertTrue(seg["proyeccion"]["disponible"])
		self.assertTrue(seg["proyeccion"]["confiable"])
		self.assertEqual(seg["proyeccion"]["valor"], 3100.0)  # 1,800 / 18 * 31
		self.assertEqual(seg["proyeccion"]["rango"], [2790.0, 3100.0])
		self.assertTrue(seg["proyeccion"]["alcanza"])
		self.assertEqual(seg["meta"]["cumplimiento"], "No cumple")
		self.assertEqual(seg["ritmo"]["faltante"], 1300.0)
		self.assertEqual(seg["ritmo"]["dias_restantes"], 11)
		self.assertAlmostEqual(seg["ritmo"]["requiere_por_dia"], 118.18, places=2)
		self.assertEqual(seg["ritmo"]["ritmo_actual_por_dia"], 100.0)

	def test_sin_proyeccion_con_base_cero_o_periodo_cerrado(self):
		abierto = seguimiento.construir(
			tipo="conteo", actual=0, rango=("2026-12-01", "2026-12-31"),
			hoy="2026-12-20", fecha_corte="2026-12-18", es_aditiva=True,
		)
		self.assertFalse(abierto["proyeccion"]["disponible"])
		self.assertIn("sin avance", abierto["proyeccion"]["motivo"])
		cerrado = seguimiento.construir(
			tipo="conteo", actual=100, rango=("2026-09-01", "2026-09-30"),
			hoy="2026-12-20", fecha_corte="2026-09-30", es_aditiva=True,
			meta={"valor_meta": 100, "tolerancia": 0},
		)
		self.assertFalse(cerrado["en_curso"])
		self.assertFalse(cerrado["proyeccion"]["disponible"])

	def test_presupuesto_esperado_y_forecast_con_dias_con_datos(self):
		pres = {
			"etiqueta": "Presupuesto mes",
			"periodo": "Mes",
			"anio": 2026,
			"periodo_numero": 12,
			"valor_presupuestado": 8000,
			"tolerancia_pct": 5,
			"unidad": "Número",
			"direccion": "Mayor es mejor",
		}
		seg = seguimiento.construir(
			tipo="conteo", actual=3200, rango=("2026-12-01", "2026-12-31"),
			hoy="2026-12-20", fecha_corte="2026-12-11", presupuesto=pres,
			es_aditiva=True,
		)
		ev = seg["presupuesto"]
		self.assertAlmostEqual(ev["avance_datos_pct"], 35.5, places=1)
		self.assertAlmostEqual(ev["esperado"], 2838.71, places=2)
		self.assertAlmostEqual(ev["forecast"], 9018.2, places=1)
		self.assertFalse(seg["proyeccion"]["confiable"])

	def test_periodo_cerrado_restatement_y_sostenibilidad(self):
		base = dict(
			tipo="conteo", actual=110, rango=("2026-09-01", "2026-09-30"),
			hoy="2026-12-20", fecha_corte="2026-09-30", es_aditiva=True,
			meta={"valor_meta": 100, "tolerancia": 0},
			cierre={"restatement": True, "valor_anterior": 90, "valor": 110},
		)
		sostenido = seguimiento.construir(
			**base,
			serie=[{"periodo": "agosto", "valor": 120}, {"periodo": "septiembre", "valor": 110}],
		)
		self.assertEqual(sostenido["cierre"]["sostenibilidad"], "sostenido")
		puntual = seguimiento.construir(
			**base,
			serie=[{"periodo": "agosto", "valor": 90}, {"periodo": "septiembre", "valor": 110}],
		)
		self.assertEqual(puntual["cierre"]["sostenibilidad"], "puntual")


class TestLecturaSeguimiento(FrappeTestCase):
	def _seg(self, **cambios):
		base = dict(
			tipo="conteo", unidad="Número", direccion="Mayor es mejor",
			actual=1800, rango=("2026-12-01", "2026-12-31"),
			hoy="2026-12-20", fecha_corte="2026-12-18",
			meta={"valor_meta": 3100, "tolerancia": 0, "etiqueta": "Meta mensual"},
			presupuesto={
				"etiqueta": "Presupuesto mensual", "periodo": "Mes", "anio": 2026,
				"periodo_numero": 12, "valor_presupuestado": 3200,
				"tolerancia_pct": 5,
			},
			serie=[{"periodo": "octubre", "valor": 1400}, {"periodo": "noviembre", "valor": 1600}],
			es_aditiva=True,
		)
		base.update(cambios)
		return seguimiento.construir(**base)

	def test_orden_y_contenido_del_bloque(self):
		texto = api._lectura_en_codigo(_pack(self._seg()))
		self.assertIn("**Lo que veo**", texto)
		self.assertIn("**Seguimiento**", texto)
		self.assertIn("**Ojo con esto**", texto)
		self.assertNotIn("**En palabras simples**", texto)
		self.assertLess(texto.index("**Lo que veo**"), texto.index("**Seguimiento**"))
		self.assertLess(texto.index("**Seguimiento**"), texto.index("**Ojo con esto**"))
		self.assertIn("Meta (Meta mensual)", texto)
		self.assertIn("Presupuesto (Presupuesto mensual)", texto)
		self.assertIn("Corte de datos al 18 de diciembre de 2026", texto)
		self.assertIn("18 días con datos", texto)
		self.assertIn("por día", texto)
		self.assertIn("tendencia de los últimos 2 períodos", texto)
		# La proyección sale de Seguimiento y no se repite en Lo que veo.
		lo_que_veo = texto.split("**Seguimiento**", 1)[0]
		self.assertNotIn("Al ritmo actual (20 días)", lo_que_veo)
		self.assertIn("Al ritmo actual, el cierre estimado es 3,100", texto)

	def test_proyeccion_no_confiable_no_presenta_cierre_como_certeza(self):
		seg = self._seg(
			fecha_corte="2026-12-11",
			meta=None,
			presupuesto=None,
			serie=[],
		)
		texto = api._lectura_en_codigo(_pack(seg))
		self.assertIn("Proyección no confiable", texto)
		self.assertIn("9 días de rezago", texto)
		self.assertNotIn("cierre estimado es", texto)

	def test_periodo_cerrado_muestra_restatement_y_sostenibilidad(self):
		seg = seguimiento.construir(
			tipo="conteo", unidad="Número", direccion="Mayor es mejor",
			actual=110, rango=("2026-09-01", "2026-09-30"),
			hoy="2026-12-20", fecha_corte="2026-09-30",
			meta={"valor_meta": 100, "tolerancia": 0},
			serie=[{"periodo": "agosto", "valor": 120}, {"periodo": "septiembre", "valor": 110}],
			cierre={"restatement": True, "valor_anterior": 90, "valor": 110},
			es_aditiva=True,
		)
		texto = api._lectura_en_codigo(_pack(seg))
		self.assertIn("restatement", texto)
		self.assertIn("sostenido", texto)
		self.assertNotIn("cierre estimado", texto)


class TestSeguimientoIntegracion(FrappeTestCase):
	def setUp(self):
		self._limpiar()
		frappe.set_user("Administrator")
		self.addCleanup(frappe.set_user, "Administrator")
		self.addCleanup(self._limpiar)

	def _limpiar(self):
		for name in frappe.get_all(
			"IA Presupuesto", filters={"etiqueta": ["like", PREFIJO + "%"]}, pluck="name"
		):
			frappe.delete_doc("IA Presupuesto", name, force=True, ignore_permissions=True)
		for name in frappe.get_all(
			"IA Meta", filters={"etiqueta": ["like", PREFIJO + "%"]}, pluck="name"
		):
			frappe.delete_doc("IA Meta", name, force=True, ignore_permissions=True)
		catalogo_presupuestos.limpiar_cache()
		catalogo_metas.limpiar_cache()

	def test_calcular_medida_agrega_meta_presupuesto_y_corte(self):
		metrica = frappe.db.get_value("IA Metrica", {"clave": "ingresadas"}, "name")
		self.assertTrue(metrica)
		meta = frappe.get_doc(
			{
				"doctype": "IA Meta",
				"etiqueta": PREFIJO + "meta",
				"metrica": metrica,
				"periodo": "Mes",
				"anio": 2026,
				"periodo_numero": 12,
				"meta_valor": 3100,
				"tolerancia": 0,
				"estado": "Activa",
			}
		).insert(ignore_permissions=True)
		presupuesto = frappe.get_doc(
			{
				"doctype": "IA Presupuesto",
				"etiqueta": PREFIJO + "presupuesto",
				"metrica": metrica,
				"periodo": "Mes",
				"anio": 2026,
				"periodo_numero": 12,
				"valor_presupuestado": 3200,
				"tolerancia_pct": 5,
				"estado": "Activo",
			}
		).insert(ignore_permissions=True)
		catalogo_metas.limpiar_cache()
		catalogo_presupuestos.limpiar_cache()
		self.assertTrue(meta.name and presupuesto.name)
		spec = {
			"doctype": "Pieza",
			"fields": [],
			"filters": {
				"fecha_hora_carga": [
					"between", "2026-12-01 00:00:00", "2026-12-20 23:59:59",
				],
			},
			"aggregations": [{"func": "count", "field": "*", "alias": "piezas"}],
			"group_by": [],
			"order_by": [],
			"limit": 1,
		}
		medida = api._medida_analizable(spec)
		cfg = {
			"min_base": 50, "umbral_pp": 5, "umbral_concentracion": 60,
			"tendencia_periodos": 0, "comparar_ano_anterior": False,
		}
		with patch.object(api.frappe.utils, "nowdate", return_value="2026-12-20"), \
			patch.object(api, "_inicio_de_datos", return_value=None), \
			patch.object(api, "_frescura_metodologia", return_value={"hasta": "2026-12-18"}), \
			patch.object(api, "_medir_total_de_medida", side_effect=[1800, 1500]):
			res = api._calcular_medida(
				spec, {"columnas": ["piezas"], "filas": [[1800]]}, medida,
				None, "Administrator", "TODAS", None, cfg, [],
			)
		seg = res.get("seguimiento") or {}
		self.assertTrue(seg, res)
		self.assertEqual(seg["corte"]["dias_con_datos"], 18)
		self.assertEqual(seg["meta"]["valor_meta"], 3100.0)
		self.assertEqual(seg["presupuesto"]["presupuestado"], 3200.0)
		self.assertEqual(seg["proyeccion"]["valor"], 3100.0)
		texto = api._lectura_en_codigo({"analisis": res})
		self.assertIn("**Seguimiento**", texto)
