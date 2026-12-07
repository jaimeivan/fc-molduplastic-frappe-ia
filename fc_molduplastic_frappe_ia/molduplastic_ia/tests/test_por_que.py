"""Preguntas causales: "¿Por qué bajó la recolección en Chihuahua en noviembre?"."""

from unittest.mock import patch

import frappe
from frappe.tests.utils import FrappeTestCase

from fc_molduplastic_frappe_ia.molduplastic_ia import api, llm_factory

USUARIO_GNP = "pruebas.gnp@molduplastic.test"
INFO = {
	"proveedor": "GLM pro (zen)",
	"modelo": "glm-5.3",
	"prompt": "p",
	"respuesta": "r",
	"tokens_entrada": 10,
	"tokens_salida": 20,
	"latencia_ms": 100,
	"costo_estimado_usd": 0.0,
	"es_fallback": False,
	"motivo_fallback": "",
}
COLS_EFECTIVIDAD = [
	"total",
	"recolectadas",
	"recolectadas_inconsistentes",
	"recolectadas_periodo",
]


class TestPreguntaPorQue(FrappeTestCase):
	def test_detecta_la_pregunta_causal(self):
		pregunta = "¿Por qué bajó la recolección en Chihuahua en noviembre?"
		self.assertTrue(api._pide_por_que(pregunta))
		self.assertEqual(api._medida_de_por_que(pregunta), "recolectadas")
		self.assertEqual(api._titulo_por_que(pregunta), "Recolección en Chihuahua")
		self.assertEqual(api.intencion_de_pregunta(pregunta), "por_que")

	def test_no_se_confunde_con_el_listado_de_recolecciones(self):
		pregunta = "¿Por qué bajó la recolección en Chihuahua en noviembre?"
		self.assertFalse(api._pide_recolecciones_del_periodo(pregunta))
		self.assertFalse(api._pide_conteo_recolecciones(pregunta))
		self.assertTrue(api._pide_recolecciones_del_periodo("lista las recolecciones de noviembre"))

	def test_no_dispara_sin_cambio_ni_medida(self):
		for pregunta in (
			"¿Por qué hay piezas pendientes?",
			"¿Por qué el taller CELLINI no entrega?",
			"¿Cuántas piezas hay en noviembre?",
			"dame las recolecciones de noviembre",
		):
			self.assertFalse(api._pide_por_que(pregunta), pregunta)

	def test_reconoce_las_medidas(self):
		casos = {
			"¿Por qué subió la efectividad en Jalisco?": "efectividad",
			"¿Por qué bajaron las no recolectadas en Chihuahua?": "no_recolectadas",
			"¿Por qué aumentaron las piezas pendientes en Sonora?": "pendientes",
			"¿Por qué bajó el volumen de piezas en Chihuahua?": "ingresadas",
		}
		for pregunta, medida in casos.items():
			self.assertTrue(api._pide_por_que(pregunta), pregunta)
			self.assertEqual(api._medida_de_por_que(pregunta), medida, pregunta)

	def test_el_spec_se_arma_en_codigo_con_el_filtro_y_el_periodo(self):
		pregunta = "¿Por qué bajó la recolección en Chihuahua en noviembre?"
		det = api._pregunta_det(pregunta)
		base = api._spec_sin_modelo(det)
		self.assertIsNotNone(base)
		spec = api._preparar_spec(base, det, "este_mes", pregunta, None, None)
		self.assertEqual(spec["filters"].get("estadolocalidad"), ["=", "Chihuahua"])
		self.assertEqual(
			[a["alias"] for a in spec["aggregations"]],
			["total", "recolectadas", "recolectadas_inconsistentes", "recolectadas_periodo"],
		)
		self.assertEqual(api._rango_del_spec(spec)[0], "2026-11-01 00:00:00")

	def test_ask_no_devuelve_el_listado_de_recolecciones(self):
		frappe.set_user(USUARIO_GNP)
		self.addCleanup(frappe.set_user, "Administrator")
		spec = api._preparar_spec(
			api._spec_sin_modelo(
				api._pregunta_det("¿Por qué bajó la recolección en Chihuahua en noviembre?")
			),
			api._pregunta_det("¿Por qué bajó la recolección en Chihuahua en noviembre?"),
			"este_mes",
			"¿Por qué bajó la recolección en Chihuahua en noviembre?",
			None,
			None,
		)
		with patch.object(api, "generate_spec", return_value=(spec, INFO)) as generar, \
			patch.object(
				api,
				"ejecutar",
				return_value={
					"columnas": COLS_EFECTIVIDAD,
					"filas": [[1438, 538, 0, 1003]],
					"cobertura": {},
				},
			), \
			patch.object(api, "_analisis_completo", return_value=None), \
			patch.object(api, "_veredicto_efectividad", return_value=None), \
			patch.object(
				api,
				"explain",
				return_value=(
					"Recolección en Chihuahua\n\n"
					"Del 1 de noviembre de 2026 al 30 de noviembre de 2026\n\n"
					"Contra noviembre del año pasado la efectividad bajó 6.2 puntos.",
					INFO,
				),
			) as explicar:
			res = api.ask(
				"¿Por qué bajó la recolección en Chihuahua en noviembre?",
				periodo="este_mes",
			)
		self.assertTrue(res["ok"], res)
		generar.assert_not_called()
		explicar.assert_called()
		self.assertIn("Recolección en Chihuahua", res["respuesta"])
		self.assertNotIn("Recolecciones del período", res["respuesta"])
		# La respuesta habla de la medida, no de un listado de recolecciones.
		self.assertNotIn("Fecha inicio", res["respuesta"])

	def test_la_explicacion_causal_usa_el_rol_profundo(self):
		self.assertTrue(
			llm_factory._pide_explicacion_profunda(
				"¿Por qué bajó la recolección en Chihuahua en noviembre?"
			)
		)
		self.assertTrue(llm_factory._pide_explicacion_profunda("porque bajó la recolección"))
		self.assertFalse(llm_factory._pide_explicacion_profunda("¿Cuántas piezas hay?"))
		self.assertFalse(llm_factory._pide_explicacion_profunda("dame el resumen de piezas"))
