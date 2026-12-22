"""Punto 5: caché semántica, agregados materializados e invalidación."""

import json
from unittest.mock import patch

import frappe
from frappe.tests.utils import FrappeTestCase

from fc_molduplastic_frappe_ia.molduplastic_ia import agregados, api, query_executor

USUARIO_GNP = "pruebas.gnp@molduplastic.test"
MARCA_TEST = "PRUEBA_CACHE_UNICA"


def _spec(alias="piezas", extra_filtros=None, filtros=None):
	datos = {
		"doctype": "Pieza",
		"fields": [],
		"filters": {
			"fecha_hora_carga": ["between", "2026-09-01 00:00:00", "2026-09-30 23:59:59"],
			"taller_asignado": ["=", MARCA_TEST],
			**(extra_filtros or {}),
		},
		"aggregations": [{"func": "count", "field": "*", "alias": alias, "filtros": {}}],
		"group_by": [],
		"order_by": [],
		"limit": 1,
	}
	if filtros:
		datos["filters"] = filtros
	return datos


class TestCacheSemanticoPuro(FrappeTestCase):
	def test_normalizar_spec_ignora_orden_de_filtros_y_valores_in(self):
		a = {
			"doctype": "Pieza",
			"fields": [],
			"filters": {
				"marca": ["in", ["Nissan", "Toyota"]],
				"fecha_hora_carga": ["between", "2026-09-01", "2026-09-30"],
			},
			"aggregations": [
				{
					"func": "count", "field": "*", "alias": "piezas",
					"filtros": {"recolectable": ["=", 1], "id_estatus": ["=", 100]},
				}
			],
			"group_by": ["marca"],
			"order_by": [{"field": "piezas", "dir": "DESC"}],
			"limit": 10,
			"render_chart": {"type": "bar"},
		}
		b = {
			"doctype": "Pieza",
			"fields": [],
			"filters": {
				"fecha_hora_carga": ["between", "2026-09-01", "2026-09-30"],
				"marca": ["in", ["Toyota", "Nissan"]],
			},
			"aggregations": [
				{
					"func": "COUNT", "field": "*", "alias": "piezas",
					"filtros": {"id_estatus": ["=", 100], "recolectable": ["=", 1]},
				}
			],
			"group_by": ["marca"],
			"order_by": [{"field": "piezas", "dir": "desc"}],
			"limit": 10,
		}
		with patch.object(agregados, "epoch", return_value="epoca-fija"):
			clave_a = agregados.clave_semantica(a, "Administrator", "1")
			clave_b = agregados.clave_semantica(b, "Administrator", "1")
			clave_otro_tenant = agregados.clave_semantica(a, "Administrator", "2")
			otro = dict(a)
			otro["group_by"] = ["tipo"]
			clave_otro_grupo = agregados.clave_semantica(otro, "Administrator", "1")
		self.assertEqual(clave_a, clave_b)
		self.assertNotEqual(clave_a, clave_otro_tenant)
		self.assertNotEqual(clave_a, clave_otro_grupo)
		norm = agregados.normalizar_spec(b)
		self.assertEqual(norm["filters"]["marca"][1], ["Nissan", "Toyota"])
		self.assertEqual(norm["aggregations"][0]["func"], "count")
		self.assertNotIn("render_chart", norm)

	def test_estado_reporta_version_y_config(self):
		datos = agregados.estado()
		self.assertTrue(datos["ok"])
		self.assertEqual(datos["version"], agregados.VERSION_CAPA)
		self.assertIn("config", datos)
		self.assertIn("stats", datos)
		self.assertIn("materializados", datos)


class TestCacheSemanticoFrappe(FrappeTestCase):
	def setUp(self):
		frappe.set_user("Administrator")
		self.addCleanup(frappe.set_user, "Administrator")
		frappe.flags.ia_cache_agregados = True
		self.addCleanup(lambda: setattr(frappe.flags, "ia_cache_agregados", False))
		self._claves = []
		self.addCleanup(self._limpiar)
		agregados.invalidar_cache("prueba")

	def _limpiar(self):
		for clave in self._claves:
			try:
				frappe.cache().delete_value(agregados.PREFIJO_CACHE + clave)
			except Exception:
				pass
			try:
				frappe.db.sql("DELETE FROM `tabIA Agregado` WHERE name = %s", (clave,))
			except Exception:
				pass
		try:
			frappe.db.sql(
				"DELETE FROM `tabIA Agregado` WHERE spec_json LIKE %s", (f"%{MARCA_TEST}%",)
			)
		except Exception:
			pass

	def test_cache_desactivada_en_pruebas_salvo_bandera(self):
		frappe.flags.ia_cache_agregados = False
		spec = _spec()
		falso = {"columnas": ["piezas"], "filas": [[5]], "cobertura": {}}
		with patch.object(query_executor, "_ejecutar_spec", return_value=dict(falso)) as ejecutar:
			r1 = query_executor.ejecutar(spec, "Administrator", alcance="1")
			r2 = query_executor.ejecutar(spec, "Administrator", alcance="1")
		self.assertEqual(ejecutar.call_count, 2)
		self.assertNotIn("cache", r1)
		self.assertNotIn("cache", r2)

	def test_acierto_semantico_y_materializado_tras_limpiar_redis(self):
		spec = _spec()
		falso = {"columnas": ["piezas"], "filas": [[7]], "cobertura": {"universo": 7}}
		with patch.object(query_executor, "_ejecutar_spec", return_value=dict(falso)) as ejecutar:
			r1 = query_executor.ejecutar(spec, "Administrator", alcance="1")
			r2 = query_executor.ejecutar(spec, "Administrator", alcance="1")
		self.assertEqual(ejecutar.call_count, 1)
		self.assertFalse(r1["cache"]["hit"])
		self.assertTrue(r2["cache"]["hit"])
		self.assertEqual(r2["cache"]["capa"], "semantica")
		self.assertEqual(r2["filas"], [[7]])
		clave = r1["cache"]["clave"]
		self._claves.append(clave)
		# El agregado quedó en la tabla materializada.
		mat = agregados._leer_materializado(clave)
		self.assertIsNotNone(mat)
		self.assertEqual(mat["resultado"]["filas"], [[7]])
		# Si Redis se pierde (clave borrada), se sirve desde la base.
		frappe.cache().delete_value(agregados.PREFIJO_CACHE + clave)
		with patch.object(query_executor, "_ejecutar_spec", return_value=dict(falso)) as ejecutar2:
			r3 = query_executor.ejecutar(spec, "Administrator", alcance="1")
		self.assertEqual(ejecutar2.call_count, 0)
		self.assertTrue(r3["cache"]["hit"])
		self.assertEqual(r3["cache"]["capa"], "materializado")
		self.assertEqual(r3["filas"], [[7]])
		# La fila materializada conserva el JSON del resultado y el hit.
		estado = agregados.estado()
		self.assertGreaterEqual(estado["materializados"]["total"], 1)
		self.assertGreaterEqual(estado["stats"]["hits_semantica"], 1)
		self.assertGreaterEqual(estado["stats"]["hits_materializado"], 1)

	def test_invalidacion_cambia_epoca_y_fuerza_reconsulta(self):
		spec = _spec(alias="piezas", extra_filtros={"marca": ["=", "Nissan"]})
		falso = {"columnas": ["piezas"], "filas": [[3]], "cobertura": {}}
		with patch.object(query_executor, "_ejecutar_spec", return_value=dict(falso)) as ejecutar:
			r1 = query_executor.ejecutar(spec, "Administrator", alcance="1")
			r2 = query_executor.ejecutar(spec, "Administrator", alcance="1")
		self.assertEqual(ejecutar.call_count, 1)
		clave_vieja = r1["cache"]["clave"]
		self._claves.append(clave_vieja)
		epoca_vieja = agregados.epoch()
		inv = agregados.invalidar_cache("prueba")
		self.assertTrue(inv["ok"])
		self.assertNotEqual(inv["epoch"], epoca_vieja)
		with patch.object(query_executor, "_ejecutar_spec", return_value=dict(falso)) as ejecutar3:
			r3 = query_executor.ejecutar(spec, "Administrator", alcance="1")
		self.assertEqual(ejecutar3.call_count, 1)
		self.assertFalse(r3["cache"]["hit"])
		self.assertNotEqual(r3["cache"]["clave"], clave_vieja)
		self._claves.append(r3["cache"]["clave"])
		# Limpiar conserva la época vigente y borra la fila vieja.
		limpieza = agregados.limpiar_materializados(conservar_vigentes=True)
		self.assertTrue(limpieza["ok"])
		self.assertGreaterEqual(limpieza["eliminados"], 1)

	def test_listados_no_se_materializan(self):
		spec = {
			"doctype": "Pieza",
			"fields": ["marca"],
			"filters": {
				"fecha_hora_carga": ["between", "2026-09-01 00:00:00", "2026-09-30 23:59:59"],
				"taller_asignado": ["=", MARCA_TEST],
			},
			"aggregations": [],
			"group_by": [],
			"order_by": [],
			"limit": 1,
		}
		falso = {"columnas": ["marca"], "filas": [["Nissan"]], "cobertura": {}}
		with patch.object(query_executor, "_ejecutar_spec", return_value=dict(falso)):
			res = query_executor.ejecutar(spec, "Administrator", alcance="1")
		clave = res["cache"]["clave"]
		self._claves.append(clave)
		self.assertIsNone(agregados._leer_materializado(clave))
		self.assertTrue(res["cache"]["hit"] is False)

	def test_endpoints_y_permisos(self):
		self.assertIn(api.cache_agregados_estado, frappe.whitelisted)
		self.assertIn(api.invalidar_cache_agregados, frappe.whitelisted)
		self.assertIn(api.limpiar_agregados_materializados, frappe.whitelisted)
		estado = api.cache_agregados_estado()
		self.assertTrue(estado["ok"])
		inv = api.invalidar_cache_agregados("endpoint")
		self.assertTrue(inv["ok"])
		lim = api.limpiar_agregados_materializados(conservar_vigentes=1)
		self.assertTrue(lim["ok"])
		frappe.set_user(USUARIO_GNP)
		frappe.local.roles = None
		self.addCleanup(frappe.set_user, "Administrator")
		for llamada in (
			lambda: api.cache_agregados_estado(),
			lambda: api.invalidar_cache_agregados(),
			lambda: api.limpiar_agregados_materializados(),
		):
			with self.assertRaises(frappe.PermissionError):
				llamada()

	def test_hooks_de_invalidacion_y_mantenimiento(self):
		hooks = frappe.get_hooks() or {}
		eventos = hooks.get("doc_events") or {}
		for doctype in ("Pieza", "Recoleccion", "Taller"):
			self.assertIn("on_update", eventos.get(doctype, {}))
		self.assertTrue(
			any(
				"agregados.tarea_mantenimiento" in item
				for item in (hooks.get("scheduler_events") or {}).get("daily") or []
			)
		)
		antes = agregados.epoch()
		agregados.invalidar_por_documento(
			frappe._dict(doctype="Pieza", name="P-TEST"), "on_update"
		)
		self.assertNotEqual(agregados.epoch(), antes)
