"""Ficha metodológica, trazabilidad, recálculo y exportación de método."""

import json
from unittest.mock import patch

import frappe
from frappe.tests.utils import FrappeTestCase

from fc_molduplastic_frappe_ia.molduplastic_ia import api, medidas, query_executor

INFO = {
	"proveedor": "DeepSeek",
	"modelo": "deepseek-chat",
	"tokens_entrada": 10,
	"tokens_salida": 20,
	"latencia_ms": 100,
	"costo_estimado_usd": 0.0,
	"es_fallback": False,
	"motivo_fallback": "",
}


def _resultado_resumen():
	return {
		"columnas": [
			"marca",
			"total",
			"recolectadas",
			"recolectadas_inconsistentes",
			"recolectadas_periodo",
			"no_recolectadas",
			"pendientes",
			"inconsistentes_recolectadas",
			"inconsistentes_no_recolectadas",
			"rezagadas_recolectadas",
			"rezagadas_no_recolectadas",
		],
		"filas": [
			["NISSAN", 10, 5, 1, 2, 1, 4, 1, 0, 2, 0],
			["TOYOTA", 8, 0, 0, 0, 1, 7, 0, 0, 0, 0],
		],
		"cobertura": {
			"universo": 18,
			"campos": {"marca": {"con_datos": 18, "pct": 100}},
		},
	}


class TestMetodologiaRespuesta(FrappeTestCase):
	def setUp(self):
		frappe.set_user("Administrator")
		self.addCleanup(frappe.set_user, "Administrator")

	def _ask_resumen(self):
		resultado = _resultado_resumen()
		with patch.object(api, "_aclaracion_necesaria", return_value=None), \
			patch.object(api, "ejecutar", return_value=resultado), \
			patch.object(api, "explain", return_value=("Listo.", dict(INFO))), \
			patch.object(api, "_analisis_completo", return_value=None), \
			patch.object(
				api,
				"_frescura_metodologia",
				return_value={
					"desde_texto": "1 de septiembre de 2026",
					"hasta_texto": "30 de septiembre de 2026",
					"ultima_sincronizacion": "2026-09-30 10:00:00",
				},
			):
			return api.ask("resumen por marca", universo="TODAS")

	def test_ask_incluye_y_guarda_metodologia(self):
		res = self._ask_resumen()
		self.assertTrue(res.get("ok"), res)
		met = res.get("metodologia") or {}
		self.assertEqual(met.get("version"), medidas.VERSION_METODOLOGIA)
		self.assertEqual(met.get("pregunta_original"), "resumen por marca")
		self.assertEqual(met.get("orden", {}).get("texto"), "Ingresadas de mayor a menor")
		self.assertEqual(met.get("top_texto"), "Top 10")
		self.assertTrue(met.get("proyeccion", {}).get("canonica"))
		self.assertEqual(
			met.get("proyeccion", {}).get("producida"),
			["Marca", "Ingresadas", "Recolectadas", "No recolectadas", "Pendientes"],
		)
		defs = met.get("definiciones") or {}
		self.assertIn("Ingresadas", defs)
		self.assertIn("Marca", defs)
		self.assertTrue(defs["Ingresadas"]["definicion"])
		self.assertTrue(any("período" in s.lower() for s in met.get("supuestos", [])))
		self.assertEqual(met.get("consulta", {}).get("group_by"), ["marca"])
		self.assertEqual(met.get("trazabilidad", {}).get("mensaje_id"), res["mensaje_id"])
		self.assertIn(
			"Mostrando el Top 10, ordenado por Ingresadas de mayor a menor.",
			res.get("respuesta", ""),
		)

		doc = frappe.get_doc("IA Conversacion", res["conversacion"])
		fila = next(
			m for m in doc.mensajes if m.name == res["mensaje_id"]
		)
		datos = json.loads(fila.datos_json)
		self.assertEqual(datos["metodologia"]["version"], medidas.VERSION_METODOLOGIA)
		self.assertEqual(
			datos["metodologia"]["proyeccion"]["producida"],
			met["proyeccion"]["producida"],
		)

	def test_trazabilidad_mensaje_incluye_logs_y_metodologia(self):
		res = self._ask_resumen()
		traz = api.trazabilidad_mensaje(res["conversacion"], res["mensaje_id"])
		self.assertTrue(traz.get("ok"), traz)
		self.assertTrue(traz.get("admin"))
		self.assertEqual(traz.get("pregunta"), "resumen por marca")
		self.assertEqual(traz.get("consulta_id"), res.get("consulta_id"))
		self.assertEqual(
			traz.get("metodologia", {}).get("version"), medidas.VERSION_METODOLOGIA
		)
		self.assertTrue(traz.get("logs"))
		self.assertIn("operacion", traz["logs"][0])
		self.assertTrue(traz.get("sql_preview"))
		self.assertIn("SELECT", traz["sql_preview"][0]["sql"].upper())

	def test_recalcular_mensaje_compara_snapshot(self):
		res = self._ask_resumen()
		with patch.object(api, "_aclaracion_necesaria", return_value=None), \
			patch.object(api, "ejecutar", return_value=_resultado_resumen()):
			recalc = api.recalcular_mensaje(res["conversacion"], res["mensaje_id"])
		self.assertTrue(recalc.get("ok"), recalc)
		self.assertTrue(recalc.get("coincide"), recalc)
		self.assertEqual(
			recalc.get("original", {}).get("columnas"),
			["Marca", "Ingresadas", "Recolectadas", "No recolectadas", "Pendientes"],
		)
		self.assertEqual(
			recalc.get("actual", {}).get("filas"), recalc.get("original", {}).get("filas")
		)

	def test_reporte_guarda_y_devuelve_metodologia(self):
		res = self._ask_resumen()
		met = res["metodologia"]
		guardado = api.guardar_reporte(
			titulo="Resumen por marca",
			spec=res["spec"],
			snapshot={
				"columnas": res["columnas"],
				"filas": res["filas"],
				"fila_total": res.get("fila_total"),
				"metodologia": met,
			},
			cobertura=res["cobertura"],
			universo=18,
			alcance="TODAS",
			conversacion=res["conversacion"],
		)
		self.assertTrue(guardado.get("ok"), guardado)
		reabierto = api.reabrir_reporte(guardado["reporte"])
		self.assertEqual(
			reabierto.get("metodologia", {}).get("version"),
			medidas.VERSION_METODOLOGIA,
		)
		self.assertEqual(
			reabierto.get("metodologia", {}).get("pregunta_original"),
			"resumen por marca",
		)

	def test_catalogo_metodologia_expone_version_y_medidas(self):
		catalogo = api.metodologia_catalogo()
		self.assertEqual(catalogo.get("version"), medidas.VERSION_METODOLOGIA)
		expresiones = {m["expresion"] for m in catalogo.get("medidas", [])}
		self.assertIn("ingresadas", expresiones)
		self.assertIn("inconsistentes", expresiones)

	def test_vista_previa_sql_no_ejecuta_y_devuelve_sql_y_parametros(self):
		res = self._ask_resumen()
		preview = query_executor.vista_previa_sql(
			res["spec"], user="Administrator", alcance="TODAS"
		)
		self.assertTrue(preview)
		self.assertIn("SELECT", preview[0]["sql"].upper())
		self.assertIn("LIMIT", preview[0]["sql"].upper())
		self.assertTrue(isinstance(preview[0]["parametros"], list))

	def test_orden_efectivo_de_la_tabla_manda_sobre_el_order_by_del_sql(self):
		# La pregunta pide mejor efectividad, pero el spec del modelo puede
		# traer order_by recolectadas: explain reordena por porcentaje y la
		# metodología debe anunciar Efectividad, no Recolectadas.
		spec = {
			"doctype": "Pieza",
			"fields": [],
			"filters": {},
			"aggregations": api._aggs_efectividad(
				"2026-11-01 00:00:00", "2026-11-30 23:59:59"
			),
			"group_by": ["taller_asignado"],
			"order_by": [{"field": "recolectadas", "dir": "desc"}],
			"limit": 10,
		}
		resultado = {
			"columnas": [
				"taller_asignado", "total", "recolectadas",
				"recolectadas_inconsistentes", "recolectadas_periodo",
			],
			"filas": [["TALLER A", 93, 49, 0, 0], ["TALLER B", 392, 154, 0, 0]],
			"cobertura": {},
		}
		mostrar = {
			"columnas": ["Taller", "Ingresadas", "Recolectadas", "Efectividad", "Objetivo"],
			"filas": [
				["TALLER A", "93", "49", "52.7%", "En alerta"],
				["TALLER B", "392", "154", "39.3%", "Por debajo"],
			],
		}
		met = api._metodologia_respuesta(
			"mejores talleres por efectividad de entrega",
			"mejores talleres por efectividad de entrega",
			spec, resultado, mostrar, {}, None, None, None, "efectividad",
			"Analítico", "TODAS", ("2026-11-01 00:00:00", "2026-11-30 23:59:59"),
			{"datos": {"orden": "efectividad de mayor a menor", "total_filas": 2}},
			False, "consulta-prueba", {}, "TODAS",
		)
		self.assertEqual(met["orden"]["texto"], "Efectividad de mayor a menor")
		self.assertNotIn("Recolectadas", met["orden"]["texto"])

	def test_orden_items_desde_criterio_de_medida_unica(self):
		items = api._orden_items_desde_criterio(
			"la medida de mayor a menor", ["Plaza", "Piezas"]
		)
		self.assertEqual(items[0]["etiqueta"], "Piezas")
		self.assertEqual(items[0]["texto"], "Piezas de mayor a menor")
