"""Catálogos sucios: auditoría, validación al capturar y filtros genéricos."""

import frappe
from frappe.tests.utils import FrappeTestCase

from fc_molduplastic_frappe_ia.molduplastic_ia import api, catalogos


class TestCatalogosGenericos(FrappeTestCase):
	def test_detecta_valores_genericos_y_respeta_comillas(self):
		valores = ["TODAS", "Nissan", "VER", "AUTO", "Van", '"TODAS"', "Versa"]
		detectados = catalogos.valores_genericos(valores)
		self.assertEqual(detectados, ["AUTO", "TODAS", "VER", "Van"])
		self.assertFalse(catalogos.es_generico_sin_comillas('"TODAS"'))
		self.assertFalse(catalogos.es_generico_sin_comillas("'Van'"))
		self.assertTrue(catalogos.es_generico_sin_comillas("VER"))

	def test_validacion_bloquea_valor_generico_nuevo(self):
		with self.assertRaises(frappe.ValidationError):
			catalogos.validar_valor_catalogo("tipo", "TODAS", es_nuevo=True)
		with self.assertRaises(frappe.ValidationError):
			catalogos.validar_valor_catalogo(
				"name", "VER", anterior="OTRA", es_nuevo=False
			)
		# El dato histórico sucio se puede seguir editando si no cambia.
		catalogos.validar_valor_catalogo(
			"tipo", "TODAS", anterior="TODAS", es_nuevo=False
		)
		# Un valor real no genérico pasa.
		catalogos.validar_valor_catalogo("tipo", "Versa", es_nuevo=True)

	def test_limpieza_de_filtros_genericos_en_cualquier_dimension(self):
		filtros = {
			"tipo": ["like", "TODAS%"],
			"id_plaza": ["=", "VER"],
			"marca": ["=", "TODOS"],
			"taller_asignado": ["=", "TODAS"],
			"estadolocalidad": ["=", "TODO"],
			"region_pais": ["=", "CUALQUIER"],
			"pais_origen": ["=", "TODAS"],
		}
		limpio = api._limpiar_filtros_genericos(
			filtros, "muéstrame la efectividad de todas las plazas"
		)
		self.assertEqual(limpio, {})

	def test_auditoria_expone_las_fuentes(self):
		datos = catalogos.auditar_catalogos()
		self.assertIn("Pieza.tipo", datos)
		self.assertIn("Taller-Plazas.name", datos)
		self.assertIn("total", datos)
		# Los valores genéricos conocidos del catálogo se reportan (si existen).
		self.assertIn("TODAS", datos.get("Pieza.tipo") or [])
		self.assertIn("VER", datos.get("Taller-Plazas.name") or [])
