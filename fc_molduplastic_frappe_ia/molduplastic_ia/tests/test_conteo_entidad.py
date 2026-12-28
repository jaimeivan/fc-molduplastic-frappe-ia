"""Conteos de entidades del catálogo (Taller/Plaza) sin caer en lista de plazas.

Regresión: “Cuantos centros de reparación existen por plaza” respondía con la
lista de 38 plazas porque `_pide_catalogo` veía la palabra `plaza` al final.
"""

from unittest.mock import patch

import frappe
from frappe.tests.utils import FrappeTestCase

from fc_molduplastic_frappe_ia.molduplastic_ia import api, descomposicion

INFO = {
	"proveedor": "Falso", "modelo": "simulado", "tokens_entrada": 1,
	"tokens_salida": 1, "latencia_ms": 1, "costo_estimado_usd": 0.0,
	"es_fallback": False, "motivo_fallback": "",
}


class TestConteoEntidad(FrappeTestCase):
	def test_detecta_conteo_de_talleres_por_plaza_y_no_lista_plazas(self):
		pregunta = "Cuantos centros de reparación existen por plaza"
		pregunta_det = api._pregunta_det(pregunta)
		self.assertEqual(pregunta_det, "Cuantos talleres existen por plaza")
		info = api._pide_conteo_entidad(pregunta_det)
		self.assertEqual(info["entidad"], "talleres")
		self.assertEqual(info["dimension"], "plaza")
		self.assertIsNone(api._pide_catalogo(pregunta))
		self.assertIsNone(api._pide_catalogo(pregunta_det))
		self.assertEqual(
			api.intencion_de_pregunta(pregunta_det), "conteo_entidad"
		)
		des = descomposicion.descomponer(pregunta_det)
		self.assertEqual(des["intencion"], "conteo_agrupado")
		# Los listados/existencias reales de catálogo siguen funcionando.
		self.assertEqual(api._pide_catalogo("lista las plazas")[0], "lista_plazas")
		self.assertEqual(api._pide_catalogo("existe la plaza MTY")[0], "existe")

	def test_cuantas_plazas_hay_es_conteo_y_no_listado(self):
		info = api._pide_conteo_entidad(api._pregunta_det("cuantas plazas hay"))
		self.assertEqual(info["entidad"], "plazas")
		self.assertIsNone(api._pide_catalogo("cuantas plazas hay"))
		self.assertEqual(
			api.intencion_de_pregunta(api._pregunta_det("cuantas plazas hay")),
			"conteo_entidad",
		)

	def test_datos_talleres_por_plaza_cuentan_distintos_y_aplican_tenant(self):
		info = api._pide_conteo_entidad(
			api._pregunta_det("Cuantos centros de reparación existen por plaza")
		)
		with patch.object(
			api,
			"get_tenant_scope",
			return_value=(
				"`tabTaller`.`name` IN (SELECT DISTINCT `taller_asignado` "
				"FROM `tabPieza` WHERE `aseguradora` IN (%s))",
				["6"],
			),
		) as scope, patch.object(
			frappe.db, "sql", return_value=[["CDMX", 3], ["MTY", 2]]
		) as sql:
			datos = api._conteo_entidad_datos(info, "Administrator", "6")
		scope.assert_called_once_with("Taller", "Administrator", "6")
		consultado = sql.call_args[0][0]
		self.assertIn("COUNT(DISTINCT rt.`id_taller`)", consultado)
		self.assertIn("tabRecolector-Talleres", consultado)
		self.assertIn("tabPieza", consultado)
		self.assertIn("GROUP BY", consultado)
		self.assertEqual(sql.call_args[0][1], ("6",))
		self.assertEqual(datos["columnas"], ["Plaza", "Centros de reparación"])
		self.assertEqual(datos["filas"], [["CDMX", 3], ["MTY", 2]])
		self.assertTrue(
			any("alcance del tenant" in s for s in datos["supuestos"])
		)
		self.assertNotIn(
			api.SUPUESTO_TERMINOLOGIA_RECOLECTABLE, datos["supuestos"]
		)

	def test_respuesta_directa_es_tabla_con_supuestos_y_no_lista_de_plazas(self):
		pregunta = "Cuantos centros de reparación existen por plaza"
		datos = {
			"titulo": "Centros de reparación por plaza",
			"columnas": ["Plaza", "Centros de reparación"],
			"filas": [["CDMX", 1025], ["MTY", 397]],
			"supuestos": [
				"Se cuentan centros de reparación distintos por plaza dentro del alcance del tenant.",
			],
		}
		with patch.object(api, "_conteo_entidad_datos", return_value=datos), \
			patch.object(
				api, "_get_conversacion", return_value=(type("C", (), {"name": "conv"})(), False)
			), \
			patch.object(api, "_guardar_mensajes", return_value="msg-1"), \
			patch.object(api, "_log_llamada"), \
			patch.object(api, "_nombre_aseguradora", return_value="Afirme"):
			res = api._responder_conteo_entidad(
				pregunta, api._pregunta_det(pregunta), "Administrator", "Afirme",
				"Afirme", "6", "cid", None, "conv", "", [], "", "personalizado",
				"conteo_entidad", None,
			)
		self.assertTrue(res["ok"])
		self.assertEqual(res["columnas"], ["Plaza", "Centros de reparación"])
		self.assertEqual(res["filas"], [["CDMX", "1,025"], ["MTY", "397"]])
		self.assertNotIn("Hay 38 plazas", res["respuesta"])
		self.assertIn("**Supuestos**", res["respuesta"])
		self.assertNotIn(api.SUPUESTO_TERMINOLOGIA_RECOLECTABLE, res["respuesta"])
		self.assertEqual(res["metodologia"]["intencion"], "conteo_entidad")
		self.assertEqual(res["metodologia"]["consulta"]["alcance"], "tenant")
