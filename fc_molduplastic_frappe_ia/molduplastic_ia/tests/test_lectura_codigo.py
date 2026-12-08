"""Bloque 3B: lectura analítica para las respuestas que arma el código."""

from unittest.mock import patch

import frappe
from frappe.tests.utils import FrappeTestCase

from fc_molduplastic_frappe_ia.molduplastic_ia import api

SETTINGS = "Molduplastic IA Settings"
USUARIO_GNP = "pruebas.gnp@molduplastic.test"


def _pack_conteo():
	return {
		"analisis": {
			"tipo": "conteo",
			"medida": "piezas",
			"func": "count",
			"total": {"valor": 150},
			"comparativos": {
				"periodo_anterior": {
					"sin_datos": False,
					"valor": 120,
					"variacion": 30,
					"variacion_pct": 25.0,
				},
				"mismo_periodo_ano_anterior": {
					"sin_datos": False,
					"valor": 100,
					"variacion": 50,
					"variacion_pct": 50.0,
				},
			},
			"concentracion": {
				"participacion_pct": 66.7,
				"principales": ["A", "B", "C"],
			},
			"extremos": {
				"mejor": {"grupo": "A", "valor": 100, "base": 1},
				"peor": {"grupo": "B", "valor": 50, "base": 1},
				"atipicos": [],
			},
			"variaciones": [
				{
					"grupo": "A",
					"valor": 100,
					"anterior": 80,
					"variacion": 20,
					"variacion_pct": 25.0,
				}
			],
			"tendencia": [],
		},
		"hallazgos": [],
		"sugerencias": [],
	}


def _pack_efectividad():
	return {
		"analisis": {
			"tipo": "efectividad",
			"total": {"ingresadas": 4064, "recolectadas": 1206, "pct": 29.7},
			"comparativos": {
				"periodo_anterior": {
					"sin_datos": False,
					"pct": 3.5,
					"variacion_pp": 26.2,
				},
				"mismo_periodo_ano_anterior": {
					"sin_datos": True,
					"pct": None,
					"variacion_pp": None,
				},
			},
			"objetivo": {"valor": 75, "brecha_pp": -45.3},
			"extremos": {
				"mejor": {"grupo": "A", "pct": 80.0},
				"peor": {"grupo": "B", "pct": 10.0},
			},
			"concentracion": {
				"participacion_pct": 70.0,
				"principales": ["X", "Y", "Z"],
			},
		},
		"hallazgos": [],
		"sugerencias": [],
	}


class TestLecturaEnCodigo(FrappeTestCase):
	def test_conteo_arma_total_comparativos_concentracion_y_extremos(self):
		texto = api._lectura_en_codigo(_pack_conteo())
		self.assertIn("**Lo que veo**", texto)
		self.assertIn("El total de piezas del período fue 150.", texto)
		self.assertIn("Frente al período anterior (120), subió 25.0%.", texto)
		self.assertIn("A, B y C concentran el 66.7% del total.", texto)
		self.assertIn("El grupo con más piezas fue A (100)", texto)
		self.assertIn("**Qué infiero**", texto)
		self.assertIn("**Qué conclusión saco**", texto)

	def test_efectividad_sin_comparativo_no_repite_el_veredicto(self):
		texto = api._lectura_en_codigo(_pack_efectividad(), con_comparativo=False)
		self.assertIn("La efectividad del período fue 29.7% (1,206 de 4,064 piezas).", texto)
		self.assertIn("45.3 pp por debajo del objetivo de 75%", texto)
		self.assertNotIn("Frente al período anterior", texto)
		self.assertIn("**Qué infiero**", texto)
		self.assertIn("**Qué conclusión saco**", texto)
		self.assertIn("por debajo de la meta", texto)

	def test_sin_total_no_hay_lectura(self):
		self.assertEqual(api._lectura_en_codigo({"analisis": {"tipo": "efectividad"}}), "")

	def test_hallazgos_y_sugerencias_se_agregan(self):
		pack = _pack_conteo()
		pack["hallazgos"] = [
			{"severidad": "alta", "texto_base": "La marca A concentra el 70%."}
		]
		pack["sugerencias"] = [{"accion": "Revisa la marca A."}]
		texto = api._lectura_en_codigo(pack)
		self.assertIn("**Ojo con esto**", texto)
		self.assertIn("La marca A concentra el 70%.", texto)
		self.assertIn("**Qué te sugiero**", texto)
		self.assertIn("Revisa la marca A.", texto)

	def test_una_seccion_de_sugerencias_vacia_se_quita(self):
		texto = api._sin_sugerencias_vacias(
			"**Lo que veo**\n- Algo.\n\n**Qué te sugiero** No hay sugerencias registradas para este corte."
		)
		self.assertNotIn("Qué te sugiero", texto)
		self.assertIn("**Lo que veo**", texto)

	def test_familias_que_no_deben_llevar_lectura(self):
		spec = {"doctype": "Pieza", "group_by": [], "aggregations": [], "fields": []}
		self.assertFalse(
			api._permite_lectura_en_codigo(spec, "ficha del taller CELLINI")
		)
		self.assertFalse(
			api._permite_lectura_en_codigo(
				spec, "porcentaje de no entregadas por taller"
			)
		)
		crecimiento = {
			"doctype": "Pieza",
			"group_by": ["marca", "mes"],
			"aggregations": [{"func": "count", "field": "*", "alias": "piezas"}],
			"fields": [],
			"filters": {},
		}
		self.assertFalse(
			api._permite_lectura_en_codigo(crecimiento, "crecimiento por marca")
		)
		self.assertFalse(api._permite_lectura_en_codigo(spec, "lista los talleres"))
		self.assertTrue(api._permite_lectura_en_codigo(spec, "marcas con más siniestros"))


class ConfigAnalisis(FrappeTestCase):
	def setUp(self):
		s = frappe.get_doc(SETTINGS)
		self.previo = {
			"modo_respuesta": s.modo_respuesta,
			"tendencia_periodos": s.tendencia_periodos,
			"comparar_ano_anterior": s.comparar_ano_anterior,
		}
		self.addCleanup(self._restaurar)
		self.configurar(modo_respuesta="Analítico", tendencia_periodos=0, comparar_ano_anterior=1)
		parche = patch.object(api, "_presupuesto_analisis_seg", return_value=600)
		parche.start()
		self.addCleanup(parche.stop)

	def _restaurar(self):
		s = frappe.get_doc(SETTINGS)
		for campo, valor in self.previo.items():
			s.set(campo, valor)
		s.save(ignore_permissions=True)
		frappe.clear_document_cache(SETTINGS, SETTINGS)

	def configurar(self, **campos):
		s = frappe.get_doc(SETTINGS)
		for campo, valor in campos.items():
			s.set(campo, valor)
		s.save(ignore_permissions=True)
		frappe.clear_document_cache(SETTINGS, SETTINGS)


class TestLecturaEnRespuestasDeCodigo(ConfigAnalisis):
	def setUp(self):
		super().setUp()
		frappe.set_user(USUARIO_GNP)
		self.addCleanup(frappe.set_user, "Administrator")

	def test_el_mapa_de_efectividad_trae_lectura_sin_llamar_al_modelo(self):
		with patch.object(api, "explain") as explain:
			res = api.ask("muestra el mapa de efectividad por región en septiembre")
		self.assertTrue(res["ok"], res)
		self.assertIn("**Lo que veo**", res["respuesta"])
		self.assertIn("La efectividad del período fue", res["respuesta"])
		explain.assert_not_called()

	def test_un_conteo_de_codigo_trae_lectura(self):
		with patch.object(api, "explain") as explain:
			res = api.ask("¿qué marcas tienen más siniestros en septiembre?")
		self.assertTrue(res["ok"], res)
		self.assertIn("**Lo que veo**", res["respuesta"])
		self.assertIn("El total de siniestros del período fue", res["respuesta"])
		explain.assert_not_called()

	def test_la_ficha_del_taller_no_duplica_la_lectura(self):
		with patch.object(api, "explain") as explain:
			res = api.ask("ficha del taller CELLINI en septiembre")
		self.assertTrue(res["ok"], res)
		self.assertNotIn("**Lo que veo**", res["respuesta"])
		explain.assert_not_called()


class TestPaqueteLigeroDeSugerencias(FrappeTestCase):
	"""El paquete ligero solo habilita chips: nunca escribe lectura (2026-12-08)."""

	def test_el_paquete_ligero_no_escribe_lectura(self):
		pack = api._pack_de_sugerencias("conteo", {"filters": {}})
		self.assertTrue(pack["solo_sugerencias"])
		self.assertEqual(pack["consultas"], 0)
		self.assertEqual(api._lectura_en_codigo(pack), "")

	def test_la_mezcla_no_permite_lectura(self):
		spec = {"doctype": "Pieza", "fields": [], "aggregations": [], "filters": {}}
		self.assertFalse(
			api._permite_lectura_en_codigo(
				spec,
				"muestrame informacion por estado,efectividad,recolectadas,"
				"no recolectadas,siniestros,total",
			)
		)
