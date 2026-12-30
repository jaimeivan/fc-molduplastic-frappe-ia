"""Seguimiento «agrega el número de piezas»: medida sobre el ámbito anterior."""

from unittest.mock import patch

import frappe
from frappe.tests.utils import FrappeTestCase

from fc_molduplastic_frappe_ia.molduplastic_ia import (
	api,
	estado_conversacional,
	proyecciones,
)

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


def _contexto_listado():
	return {
		"pregunta": "Dame el nombre de las piezas no recolectadas de la plaza CDMX",
		"spec": {
			"doctype": "Pieza",
			"fields": ["piezades"],
			"filters": {
				"id_plaza": ["=", "CDMX"],
				"fecha_hora_carga": [
					"between", "2026-12-01 00:00:00", "2026-12-29 23:59:59"
				],
				"recolectable": ["=", 1],
				"id_estatus": ["in", ["200", "201", "202", "203", "204", "205", "206"]],
			},
			"aggregations": [],
			"group_by": [],
			"order_by": [{"field": "preciovale", "dir": "desc"}],
			"limit": 50,
		},
		"periodo": {
			"tipo": "seleccion",
			"texto": "",
			"desde": "2026-12-01 00:00:00",
			"hasta": "2026-12-29 23:59:59",
		},
		"metodologia_base": {
			"intencion": "listado_no_recolectadas",
			"presentacion": "listado",
		},
		"mensaje_id": "m1",
		"consulta_id": "c1",
		"universo": "Todas las aseguradoras",
	}


class TestOperacionAgregarMedida(FrappeTestCase):
	def test_operacion_tipadas_y_proyeccion_no_se_confunden(self):
		for pregunta in (
			"agrega el numero de piezas",
			"suma el numero de piezas",
			"añade el conteo de piezas",
		):
			with self.subTest(pregunta=pregunta):
				ops = estado_conversacional.operaciones_seguimiento(pregunta)
				self.assertIn(
					{"tipo": "agregar_medida", "medidas": ["piezas"]}, ops
				)
		self.assertEqual(
			estado_conversacional.operaciones_seguimiento(
				"agrega el total de piezas y de siniestros"
			),
			[{"tipo": "agregar_medida", "medidas": ["piezas", "siniestros"]}],
		)
		proy = proyecciones.detectar_proyeccion("agrega el numero de piezas")
		self.assertEqual(proy["campos"], [])
		self.assertEqual(proy["origen"], "medida_aditiva")
		# La petición de columna sigue siendo proyección de salida.
		proy_col = proyecciones.detectar_proyeccion("agrega la columna de nombre")
		self.assertEqual(proy_col["campos"], ["piezades"])

	def test_clasifica_como_seguimiento_de_datos(self):
		ctx = _contexto_listado()
		for pregunta in (
			"agrega el numero de piezas",
			"suma el numero de piezas",
		):
			seg = api._clasificar_seguimiento(api._pregunta_det(pregunta), ctx)
			self.assertEqual(seg["tipo"], "datos", pregunta)
			self.assertEqual(seg["relacion"], "seguimiento", pregunta)
			self.assertFalse(seg["cambio_tema"], pregunta)
			self.assertEqual(seg["base_mensaje_id"], "m1", pregunta)
		# Una consulta completa nueva sigue siendo nueva.
		seg_nueva = api._clasificar_seguimiento(
			api._pregunta_det("¿Cuántas piezas hay?"), ctx
		)
		self.assertEqual(seg_nueva["tipo"], "nueva")

	def test_spec_agrega_conteo_y_conserva_filtros_del_listado(self):
		spec = api._spec_seguimiento_datos(
			_contexto_listado(), "agrega el numero de piezas"
		)
		self.assertIsNotNone(spec)
		self.assertEqual(spec["fields"], [])
		self.assertEqual(spec["group_by"], [])
		self.assertEqual(spec["limit"], 1)
		self.assertEqual(spec["order_by"], [])
		self.assertEqual(spec["filters"]["id_plaza"], ["=", "CDMX"])
		self.assertEqual(spec["filters"]["recolectable"], ["=", 1])
		self.assertIn("200", spec["filters"]["id_estatus"][1])
		self.assertEqual(
			spec["filters"]["fecha_hora_carga"],
			["between", "2026-12-01 00:00:00", "2026-12-29 23:59:59"],
		)
		self.assertEqual(
			[a["alias"] for a in spec["aggregations"]], ["piezas"]
		)
		self.assertEqual(spec["aggregations"][0]["func"], "count")

	def test_spec_es_idempotente_si_la_medida_ya_existe(self):
		primero = api._spec_seguimiento_datos(
			_contexto_listado(), "agrega el numero de piezas"
		)
		ctx = _contexto_listado()
		ctx["spec"] = primero
		segundo = api._spec_seguimiento_datos(ctx, "agrega el numero de piezas")
		self.assertEqual(
			[a["alias"] for a in segundo["aggregations"]], ["piezas"]
		)

	def test_spec_con_agrupacion_agrega_columna_de_medida(self):
		ctx = _contexto_listado()
		ctx["spec"] = {
			"doctype": "Pieza",
			"fields": [],
			"filters": {"id_plaza": ["=", "CDMX"], "recolectable": ["=", 1]},
			"aggregations": [{"func": "count", "field": "*", "alias": "total"}],
			"group_by": ["id_plaza"],
			"order_by": [],
			"limit": 50,
		}
		spec = api._spec_seguimiento_datos(ctx, "agrega el numero de piezas")
		self.assertEqual(spec["group_by"], ["id_plaza"])
		self.assertEqual(
			[a["alias"] for a in spec["aggregations"]], ["total", "piezas"]
		)
		self.assertEqual(spec["limit"], 50)


class TestSeguimientoMedidaEnAsk(FrappeTestCase):
	def setUp(self):
		frappe.set_user("Administrator")
		self.addCleanup(frappe.set_user, "Administrator")

	def test_dos_turnos_agregan_conteo_sobre_el_mismo_ambito(self):
		primero = "Dame el nombre de las piezas no recolectadas de la plaza CDMX"
		seguimiento = "agrega el numero de piezas"
		with patch.object(api, "ejecutar", return_value={
			"columnas": ["piezades"],
			"filas": [["FARO I."], ["FACIA DEL."]],
			"cobertura": {},
		}) as ejecutar1, \
			patch.object(api, "generate_spec", side_effect=AssertionError("sin modelo")), \
			patch.object(api, "explain", side_effect=AssertionError("sin modelo")), \
			patch.object(api, "_analisis_completo", return_value=None):
			res1 = api.ask(primero, universo="TODAS")
		self.assertTrue(res1.get("ok"), res1)
		spec1 = ejecutar1.call_args.args[0]
		self.assertEqual(spec1["fields"], ["piezades"])

		with patch.object(api, "ejecutar", return_value={
			"columnas": ["piezas"],
			"filas": [[42]],
			"cobertura": {},
		}) as ejecutar2, \
			patch.object(api, "generate_spec", side_effect=AssertionError("sin modelo")), \
			patch.object(api, "explain", side_effect=AssertionError("sin modelo")), \
			patch.object(api, "_analisis_completo", return_value=None):
			res2 = api.ask(
				seguimiento,
				conversacion=res1["conversacion"],
				universo="TODAS",
			)
		self.assertTrue(res2.get("ok"), res2)
		spec2 = ejecutar2.call_args.args[0]
		self.assertEqual(spec2["fields"], [])
		self.assertEqual(spec2["group_by"], [])
		self.assertEqual(spec2["limit"], 1)
		self.assertEqual(spec2["filters"]["id_plaza"], ["=", "CDMX"])
		self.assertEqual(spec2["filters"]["recolectable"], ["=", 1])
		self.assertIn("200", spec2["filters"]["id_estatus"][1])
		self.assertEqual(
			spec2["filters"]["fecha_hora_carga"],
			["between", "2026-12-01 00:00:00", "2026-12-29 23:59:59"],
		)
		self.assertEqual(
			[a["alias"] for a in spec2["aggregations"]], ["piezas"]
		)
		self.assertIn("**42** piezas", res2["respuesta"])
		self.assertEqual(res2["seguimiento"]["tipo"], "datos")
		self.assertEqual(res2["seguimiento"]["relacion"], "seguimiento")
		self.assertEqual(
			res2["seguimiento"]["base_mensaje_id"], res1["mensaje_id"]
		)
		self.assertTrue(
			any(
				"filtros" in item
				for item in res2["seguimiento"].get("heredado") or []
			)
		)
