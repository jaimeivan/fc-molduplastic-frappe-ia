"""Categoría + valor: conteo y monto sobre la misma población."""

from unittest.mock import patch

import frappe
from frappe.tests.utils import FrappeTestCase

from fc_molduplastic_frappe_ia.molduplastic_ia import api, medidas
from fc_molduplastic_frappe_ia.molduplastic_ia.validate_spec import validar_spec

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


class TestMedidaConValor(FrappeTestCase):
	def _perfil(self, pregunta):
		return api._perfil_medida_valor(pregunta)

	def test_detecta_pendientes_y_valor(self):
		for pregunta in (
			"pendientes y cuanto valen",
			"¿Cuántas piezas tengo pendientes y cuánto valen?",
			"piezas pendientes: cantidad y monto",
		):
			perfil = self._perfil(pregunta)
			self.assertTrue(perfil, pregunta)
			self.assertEqual(perfil["categoria"], "pendientes", pregunta)
			self.assertTrue(perfil["incluir_conteo"], pregunta)
			self.assertTrue(perfil["incluir_valor"], pregunta)

	def test_valor_solo_de_pendientes(self):
		perfil = self._perfil("cuánto valen las piezas pendientes")
		self.assertTrue(perfil)
		self.assertEqual(perfil["categoria"], "pendientes")
		self.assertFalse(perfil["incluir_conteo"])
		self.assertTrue(perfil["incluir_valor"])

	def test_no_se_mete_con_precio_promedio_ni_con_resumen(self):
		for pregunta in (
			"precio promedio de las piezas pendientes",
			"resumen de piezas pendientes y cuanto valen",
			"dame los precios por marca en septiembre",
			"¿cuánto valen las piezas en septiembre?",
		):
			self.assertFalse(api._pide_medida_con_valor(pregunta), pregunta)

	def test_spec_pendientes_count_y_valor_misma_poblacion(self):
		spec = {
			"doctype": "Pieza",
			"fields": [],
			"filters": {},
			"aggregations": [{"func": "count", "field": "*", "alias": "pendientes"}],
			"group_by": [],
			"order_by": [],
			"limit": 1,
		}
		out = api._completar_medida_con_valor(
			spec, "pendientes y cuanto valen en septiembre"
		)
		validar_spec(out)
		aggs = {a["alias"]: a for a in out["aggregations"]}
		self.assertEqual(set(aggs), {"pendientes", "valor"})
		self.assertEqual(aggs["pendientes"]["func"], "count")
		self.assertEqual(aggs["valor"]["func"], "sum")
		self.assertEqual(aggs["valor"]["field"], "preciovale")
		self.assertEqual(aggs["pendientes"]["filtros"], aggs["valor"]["filtros"])
		self.assertEqual(
			aggs["pendientes"]["filtros"],
			{
				"fecha_hora_carga": [
					"between", "2026-09-01 00:00:00", "2026-09-30 23:59:59"
				],
				"recolectable": ["=", 1],
				"id_estatus": ["is", "empty"],
				"fecha_hora_recoleccion": ["is", "empty"],
			},
		)
		self.assertEqual(out["filters"], {})
		self.assertEqual(out["group_by"], [])
		self.assertEqual(out["limit"], 1)

	def test_spec_valor_solo_de_pendientes(self):
		spec = {
			"doctype": "Pieza",
			"fields": [],
			"filters": {},
			"aggregations": [{"func": "sum", "field": "preciovale", "alias": "valor"}],
			"group_by": [],
			"order_by": [],
			"limit": 1,
		}
		out = api._completar_medida_con_valor(
			spec, "cuánto valen las piezas pendientes en septiembre"
		)
		validar_spec(out)
		self.assertEqual([a["alias"] for a in out["aggregations"]], ["valor"])

	def test_spec_no_recolectadas_con_valor(self):
		spec = {
			"doctype": "Pieza", "fields": [], "filters": {},
			"aggregations": [], "group_by": [], "order_by": [], "limit": 1,
		}
		out = api._completar_medida_con_valor(
			spec, "no recolectadas y cuanto valen en septiembre"
		)
		validar_spec(out)
		aggs = {a["alias"]: a for a in out["aggregations"]}
		self.assertEqual(set(aggs), {"no_recolectadas", "valor"})
		self.assertEqual(aggs["no_recolectadas"]["filtros"], aggs["valor"]["filtros"])
		filtros = aggs["valor"]["filtros"]
		self.assertEqual(filtros["id_estatus"][0], "in")
		self.assertIn(206, filtros["id_estatus"][1])
		self.assertEqual(
			filtros["fecha_hora_recoleccion"],
			[">=", {"campo": "fecha_hora_carga"}],
		)

	def test_spec_recolectadas_con_valor(self):
		spec = {
			"doctype": "Pieza", "fields": [], "filters": {},
			"aggregations": [], "group_by": [], "order_by": [], "limit": 1,
		}
		out = api._completar_medida_con_valor(
			spec, "recolectadas y cuanto valen en septiembre"
		)
		validar_spec(out)
		aggs = {a["alias"]: a for a in out["aggregations"]}
		self.assertEqual(set(aggs), {"recolectadas", "valor"})
		filtros = aggs["recolectadas"]["filtros"]
		self.assertEqual(filtros["id_estatus"], ["=", 100])
		self.assertEqual(
			filtros["fecha_hora_recoleccion"],
			["<=", "2026-09-30 23:59:59"],
		)

	def test_filtros_de_valor_se_conservan_en_las_dos_medidas(self):
		with patch.object(
			api, "_taller_mencionado", return_value=("CELLINI", "CELLINI")
		), patch.object(api, "_aclaracion_necesaria", return_value=None):
			base = {
				"doctype": "Pieza", "fields": [], "filters": {},
				"aggregations": [], "group_by": [], "order_by": [], "limit": 1,
			}
			pregunta = "pendientes del taller CELLINI y cuanto valen en septiembre"
			spec = api._completar_valor_especifico(base, pregunta)
			out = api._completar_medida_con_valor(spec, pregunta)
		validar_spec(out)
		self.assertEqual(out["filters"].get("taller_asignado"), ["=", "CELLINI"])
		aggs = {a["alias"]: a for a in out["aggregations"]}
		self.assertEqual(aggs["valor"]["filtros"]["id_estatus"], ["is", "empty"])

	def test_ask_pendientes_y_cuanto_valen(self):
		frappe.set_user("Administrator")
		self.addCleanup(frappe.set_user, "Administrator")
		resultado = {
			"columnas": ["pendientes", "valor"],
			"filas": [[3990, 12345.67]],
			"cobertura": {},
		}
		base_spec = {
			"doctype": "Pieza",
			"fields": [],
			"filters": {},
			"aggregations": [{"func": "count", "field": "*", "alias": "pendientes"}],
			"group_by": [],
			"order_by": [],
			"limit": 1,
			"out_of_scope": False,
		}
		with patch.object(api, "_modo_de_respuesta", return_value="Analítico"), \
			patch.object(api, "_aclaracion_necesaria", return_value=None), \
			patch.object(
				api, "generate_spec", return_value=(base_spec, dict(INFO))
			), \
			patch.object(api, "ejecutar", return_value=resultado) as ejecutar, \
			patch.object(api, "explain", return_value=("Listo.", dict(INFO))), \
			patch.object(api, "_analisis_completo", return_value=None), \
			patch.object(api, "_frescura_metodologia", return_value={}):
			res = api.ask(
				"pendientes y cuanto valen en septiembre", universo="TODAS"
			)
		self.assertTrue(res.get("ok"), res)
		spec = ejecutar.call_args.args[0]
		alias = {a["alias"] for a in spec["aggregations"]}
		self.assertEqual(alias, {"pendientes", "valor"})
		self.assertEqual(res.get("columnas"), ["Pendientes", "Valor"])
		self.assertEqual(res.get("filas"), [["3,990", "$12,345.67"]])
		aviso = res.get("sugerencia_analisis")
		self.assertTrue(aviso, res)
		self.assertEqual(aviso["tipo"], "familia")
		self.assertEqual(aviso["motivo"], "medida_valor")

	def test_catalogo_reconoce_valen_como_precio_total(self):
		self.assertEqual(medidas.resolver_expresion("cuanto valen"), "precio_total")
		self.assertEqual(medidas.resolver_expresion("valen"), "precio_total")
