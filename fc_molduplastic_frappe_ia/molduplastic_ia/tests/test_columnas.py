"""Columnas pedidas en la pregunta: “agrega la columna de …”."""

from unittest.mock import patch

import frappe
from frappe.tests.utils import FrappeTestCase

from fc_molduplastic_frappe_ia.molduplastic_ia import api

USUARIO_GNP = "pruebas.gnp@molduplastic.test"
INFO = {
	"proveedor": "DeepSeek",
	"modelo": "deepseek-chat",
	"prompt": "p",
	"respuesta": "r",
	"tokens_entrada": 10,
	"tokens_salida": 20,
	"latencia_ms": 100,
	"costo_estimado_usd": 0.0,
	"es_fallback": False,
	"motivo_fallback": "",
}


def _spec(fields=None, aggs=None, group=None):
	return {
		"doctype": "Pieza",
		"fields": list(fields or []),
		"filters": {},
		"aggregations": list(aggs if aggs is not None else []),
		"group_by": list(group or []),
		"order_by": [],
		"limit": 50,
		"render_chart": None,
		"out_of_scope": False,
	}


class TestColumnasPedidas(FrappeTestCase):
	def test_lista_con_columnas(self):
		campos, explicito = api._columnas_pedidas(
			"dame las piezas del taller CELLINI con marca, modelo y precio"
		)
		self.assertEqual(campos, ["marca", "modelo", "preciovale"])
		self.assertFalse(explicito)

	def test_columna_explicita_singular(self):
		campos, explicito = api._columnas_pedidas("agrega la columna de región")
		self.assertEqual(campos, ["region_pais"])
		self.assertTrue(explicito)

	def test_columnas_explicitas_en_plural(self):
		campos, explicito = api._columnas_pedidas(
			"lista las piezas con las columnas siniestro, marca, modelo, precio y taller"
		)
		self.assertEqual(
			campos, ["siniestro", "marca", "modelo", "preciovale", "taller_asignado"]
		)
		self.assertTrue(explicito)

	def test_un_filtro_con_valor_no_es_columna(self):
		self.assertEqual(api._columnas_pedidas("piezas con marca Nissan"), ([], False))
		self.assertEqual(
			api._columnas_pedidas("piezas de la marca Nissan con modelo 2024"),
			([], False),
		)

	def test_los_nombres_largos_ganan(self):
		campos, _ = api._columnas_pedidas(
			"agrega la columna de tipo de pieza y la de fecha de recolección"
		)
		self.assertEqual(campos, ["parte_pieza", "fecha_hora_recoleccion"])

	def test_columna_desconocida_no_hace_nada(self):
		campos, _ = api._columnas_pedidas(
			"piezas del taller CELLINI, incluye la columna de municipio"
		)
		self.assertEqual(campos, [])

	def test_el_listado_agrega_las_columnas(self):
		spec = _spec(fields=["siniestro", "piezades", "preciovale"])
		out = api._completar_columnas(
			spec, "dame las piezas con la columna de estatus y fecha de ingreso"
		)
		self.assertEqual(
			out["fields"],
			["siniestro", "piezades", "preciovale", "id_estatus", "fecha_hora_carga"],
		)

	def test_la_tabla_agrega_una_dimension(self):
		spec = _spec(
			aggs=[{"func": "count", "field": "*", "alias": "piezas"}],
			group=["taller_asignado"],
		)
		out = api._completar_columnas(spec, "piezas por taller, agrega la columna de marca")
		self.assertEqual(out["group_by"], ["taller_asignado", "marca"])

	def test_la_tabla_agrega_el_precio_como_suma(self):
		spec = _spec(
			aggs=[{"func": "count", "field": "*", "alias": "piezas"}],
			group=["taller_asignado"],
		)
		out = api._completar_columnas(spec, "piezas por taller, agrega la columna de precio")
		self.assertIn(
			{"func": "sum", "field": "preciovale", "alias": "precios"},
			out["aggregations"],
		)
		self.assertEqual(out["group_by"], ["taller_asignado"])

	def test_no_toca_el_resumen_ni_la_ficha(self):
		for pregunta in (
			"resumen de piezas con la columna de marca",
			"ficha del taller CELLINI con la columna de región",
		):
			spec = _spec(aggs=[{"func": "count", "field": "*", "alias": "piezas"}])
			out = api._completar_columnas(spec, pregunta)
			self.assertEqual(out["group_by"], [], pregunta)
			self.assertFalse(out.get("fields"), pregunta)

	def test_ask_lista_con_la_columna_pedida(self):
		frappe.set_user(USUARIO_GNP)
		self.addCleanup(frappe.set_user, "Administrator")
		columnas = [
			"siniestro",
			"piezades",
			"parte_pieza",
			"id_estatus",
			"fecha_hora_recoleccion",
			"taller_asignado",
			"region_pais",
		]
		fila = ["AFMX1", "FACIA DEL.", "FACIA", "206", "2026-11-20 10:00:00", "CELLINI", "Norte"]
		with patch.object(
			api,
			"ejecutar",
			return_value={"columnas": columnas, "filas": [fila], "cobertura": {}},
		) as ejecutar, patch.object(api, "explain") as explicar:
			res = api.ask(
				"lista las piezas del taller CELLINI con la columna de región",
				periodo="este_mes",
			)
		self.assertTrue(res["ok"], res)
		explicar.assert_not_called()
		ejecutar.assert_called()
		self.assertIn("Región", res["columnas"])
		self.assertEqual(res["filas"][0][-1], "Norte")
		self.assertNotIn("COLUMNA", res["respuesta"])
		self.assertNotIn("piezades", [str(f) for f in ejecutar.call_args.args[0].get("filters") or {}])
