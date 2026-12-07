"""3C: cobertura del análisis por modo e intención (solo administrador)."""

from unittest.mock import patch

import frappe
from frappe.tests.utils import FrappeTestCase

from fc_molduplastic_frappe_ia.molduplastic_ia import api

FILAS = [
	{
		"modo": "Analítico",
		"intencion": "efectividad",
		"respuestas": 10,
		"con_analisis": 8,
		"omitidas": 1,
		"analizables": 10,
		"latencia_media": 200.0,
		"consultas_media": 3.5,
		"tokens": 1000,
		"costo": 0.01,
	},
	{
		"modo": "Código",
		"intencion": "mapa_efectividad",
		"respuestas": 4,
		"con_analisis": 4,
		"omitidas": 0,
		"analizables": 4,
		"latencia_media": 100.0,
		"consultas_media": 4.0,
		"tokens": 0,
		"costo": 0.0,
	},
	{
		"modo": "Breve",
		"intencion": "general",
		"respuestas": 6,
		"con_analisis": 0,
		"omitidas": 0,
		"analizables": 0,
		"latencia_media": None,
		"consultas_media": 0.0,
		"tokens": 500,
		"costo": 0.005,
	},
]

GLOSARIO = [
	frappe._dict(estado="Validado", accion="Revisa la efectividad."),
	frappe._dict(estado="Validado", accion="[pendiente de validación del administrador]"),
	frappe._dict(estado="Borrador", accion=""),
]


class TestCoberturaAnalisis(FrappeTestCase):
	def _datos(self):
		with patch.object(frappe.db, "sql", return_value=FILAS), patch.object(
			api.frappe,
			"get_cached_doc",
			return_value=frappe._dict(glosario=GLOSARIO),
		):
			return api.cobertura_analisis("este_mes")

	def test_resumen_y_porcentajes(self):
		res = self._datos()
		self.assertTrue(res["ok"])
		resumen = res["resumen"]
		self.assertEqual(resumen["respuestas"], 20)
		self.assertEqual(resumen["con_analisis"], 12)
		self.assertEqual(resumen["omitidas"], 1)
		self.assertEqual(resumen["analizables"], 14)
		self.assertEqual(resumen["cobertura_pct"], 85.7)
		self.assertEqual(resumen["sin_analisis"], 2)
		self.assertEqual(resumen["tokens"], 1500)
		self.assertAlmostEqual(resumen["costo"], 0.015)
		self.assertAlmostEqual(resumen["latencia_media"], 166.7, places=1)
		self.assertAlmostEqual(resumen["consultas_media"], 2.55, places=2)

	def test_desglose_por_intencion_y_modo(self):
		res = self._datos()
		intenciones = {fila["intencion"]: fila for fila in res["por_intencion"]}
		self.assertEqual(intenciones["efectividad"]["cobertura_pct"], 80.0)
		self.assertEqual(intenciones["mapa_efectividad"]["cobertura_pct"], 100.0)
		self.assertIsNone(intenciones["general"]["cobertura_pct"])
		modos = {fila["modo"]: fila for fila in res["por_modo"]}
		self.assertEqual(modos["Analítico"]["respuestas"], 10)
		self.assertEqual(modos["Código"]["con_analisis"], 4)
		self.assertNotIn("latencia_suma", modos["Código"])
		self.assertNotIn("consultas_suma", modos["Código"])

	def test_glosario_cuenta_borradores_y_acciones_pendientes(self):
		glosario = self._datos()["glosario"]
		self.assertEqual(glosario["total"], 3)
		self.assertEqual(glosario["validadas"], 2)
		self.assertEqual(glosario["borradores"], 1)
		self.assertEqual(glosario["acciones_pendientes"], 1)
		self.assertIn("/app/molduplastic-ia-settings", glosario["settings_url"])

	def test_endpoint_whitelisteado(self):
		self.assertIn(api.cobertura_analisis, frappe.whitelisted)

	def test_solo_administrador(self):
		frappe.set_user("pruebas.gnp@molduplastic.test")
		self.addCleanup(frappe.set_user, "Administrator")
		with self.assertRaises(frappe.PermissionError):
			api.cobertura_analisis("este_mes")

	def test_la_pagina_existe(self):
		self.assertTrue(frappe.db.exists("Page", "cobertura-ia"))
