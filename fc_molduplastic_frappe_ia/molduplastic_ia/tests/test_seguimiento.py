"""Seguimiento estructurado de turnos (datos, explicativo y aclaración)."""

import json
from unittest.mock import patch

import frappe
from frappe.tests.utils import FrappeTestCase

from fc_molduplastic_frappe_ia.molduplastic_ia import api, llm_factory, medidas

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


def _resultado_marca():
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
		"cobertura": {"universo": 18, "campos": {}},
	}


def _resultado_taller():
	return {
		"columnas": [
			"taller_asignado",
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
			["CELLINI", 12, 6, 1, 2, 2, 4, 1, 0, 2, 0],
			["CRASH AUTOMOTRIZ", 9, 3, 0, 1, 1, 5, 0, 0, 0, 0],
		],
		"cobertura": {"universo": 21, "campos": {}},
	}


class TestClasificacionSeguimiento(FrappeTestCase):
	def _ctx(self):
		return {
			"spec": {"doctype": "Pieza", "aggregations": [], "group_by": ["marca"]},
			"metodologia_base": {"version": medidas.VERSION_METODOLOGIA},
			"mensaje_id": "m1",
			"consulta_id": "c1",
			"pregunta": "resumen por marca",
		}

	def test_clasifica_explicativo(self):
		ctx = self._ctx()
		for pregunta in (
			"¿Cómo se calculó?",
			"explícamelo más simple",
			"¿Por qué bajó?",
			"¿Qué significa pendiente?",
		):
			seg = api._clasificar_seguimiento(pregunta, ctx)
			self.assertEqual(seg["tipo"], "explicativo", pregunta)
			self.assertEqual(seg["base_mensaje_id"], "m1")
			self.assertEqual(seg["base_consulta_id"], "c1")

	def test_clasifica_datos(self):
		ctx = self._ctx()
		for pregunta in (
			"¿Y por taller?",
			"en septiembre",
			"esos mismos en pesos",
			"de la marca Nissan",
		):
			self.assertEqual(
				api._clasificar_seguimiento(pregunta, ctx)["tipo"], "datos", pregunta
			)

	def test_clasifica_aclaracion(self):
		ctx = self._ctx()
		for pregunta in ("no, en Afirme", "me refiero a octubre", "corrige la marca"):
			self.assertEqual(
				api._clasificar_seguimiento(pregunta, ctx)["tipo"],
				"aclaracion",
				pregunta,
			)

	def test_consulta_nueva_sin_contexto_o_con_tema_propio(self):
		self.assertEqual(api._clasificar_seguimiento("¿cuántas piezas hay?", None)["tipo"], "nueva")
		self.assertEqual(
			api._clasificar_seguimiento("¿cuántas piezas hay?", self._ctx())["tipo"],
			"nueva",
		)

	def test_detecta_cambio_de_tema_y_problemas_de_seguimiento(self):
		ctx = self._ctx()
		ctx["metodologia_base"] = {"intencion": "resumen", "presentacion": "otra"}
		ctx["spec"] = {
			"doctype": "Pieza",
			"fields": [],
			"filters": {},
			"aggregations": [
				{"func": "count", "field": "*", "alias": "total"},
				{"func": "count", "field": "*", "alias": "recolectadas"},
			],
			"group_by": ["marca"],
			"order_by": [],
			"limit": 10,
		}
		for pregunta in (
			"ficha de CELLINI",
			"en septiembre ficha de CELLINI",
			"ahora quiero la efectividad por marca en septiembre",
			"cuántas piezas hay en septiembre",
			"cambia de tema: cuántas piezas hay por marca",
		):
			res = api._clasificar_seguimiento(api._pregunta_det(pregunta), ctx)
			self.assertEqual(res["tipo"], "nueva", pregunta)
			self.assertTrue(res["cambio_tema"], pregunta)
			self.assertEqual(res["relacion"], "cambio_tema", pregunta)
		for pregunta in ("en septiembre", "¿Y por taller?", "de la marca Nissan"):
			res = api._clasificar_seguimiento(api._pregunta_det(pregunta), ctx)
			self.assertEqual(res["tipo"], "datos", pregunta)
			self.assertFalse(res["cambio_tema"], pregunta)
			self.assertEqual(res["relacion"], "seguimiento", pregunta)

		ctx_ficha = {
			**ctx,
			"intencion": "ficha_taller",
			"metodologia_base": {"intencion": "ficha_taller"},
			"spec": api._completar_ficha_taller(
				{
					"doctype": "Pieza",
					"fields": [],
					"filters": {},
					"aggregations": [{"func": "count", "field": "*", "alias": "piezas"}],
				},
				"ficha de GWM SOLANA ACUEDUCTO",
			),
		}
		res = api._clasificar_seguimiento(api._pregunta_det("¿Y por taller?"), ctx_ficha)
		self.assertEqual(res["tipo"], "datos")
		self.assertIn(
			"seguimiento_incompatible",
			[p.get("tipo") for p in res["problemas"]],
		)

	def test_fragmento_sin_contexto_se_marca_como_problema(self):
		for pregunta in (
			"en septiembre",
			"¿Y por taller?",
			"de la marca Nissan",
			"esos mismos en pesos",
			"entre septiembre y octubre",
		):
			res = api._clasificar_seguimiento(api._pregunta_det(pregunta), None)
			self.assertEqual(res["relacion"], "sin_contexto", pregunta)
			self.assertIn(
				"seguimiento_sin_contexto",
				[p.get("tipo") for p in res["problemas"]],
				pregunta,
			)
		res = api._clasificar_seguimiento(api._pregunta_det("cuántas piezas hay"), None)
		self.assertEqual(res["relacion"], "nueva")
		self.assertEqual(res["problemas"], [])

	def test_bloque_contexto_estructurado_para_modelo(self):
		bloque = llm_factory._bloque_contexto_estructurado({
			"pregunta": "resumen por marca",
			"columnas": ["Marca", "Ingresadas"],
			"meter": "no debe viajar",
		})
		self.assertIn("Contexto estructurado del turno anterior", bloque)
		self.assertIn("resumen por marca", bloque)
		self.assertIn("Marca", bloque)
		self.assertNotIn("no debe viajar", bloque)


class TestSeguimientoEnAsk(FrappeTestCase):
	def setUp(self):
		frappe.set_user("Administrator")
		self.addCleanup(frappe.set_user, "Administrator")

	def _ask(self, pregunta, resultado, conversacion=None):
		with patch.object(api, "_aclaracion_necesaria", return_value=None), \
			patch.object(api, "ejecutar", return_value=resultado), \
			patch.object(api, "explain", return_value=("Listo.", dict(INFO))), \
			patch.object(api, "_analisis_completo", return_value=None), \
			patch.object(api, "_frescura_metodologia", return_value={}):
			return api.ask(pregunta, conversacion=conversacion, universo="TODAS")

	def test_seguimiento_sin_contexto_pide_aclaracion_sin_modelo(self):
		with patch.object(api, "generate_spec") as generar, \
			patch.object(api, "ejecutar") as ejecutar:
			res = api.ask("en septiembre", universo="TODAS")
		self.assertTrue(res.get("ok"), res)
		self.assertEqual(res.get("sugerencias_modo"), "Aclaración")
		self.assertIn("turno anterior", res.get("respuesta") or "")
		self.assertNotIn("No entendí", res.get("respuesta") or "")
		self.assertGreaterEqual(len(res.get("preguntas_sugeridas") or []), 2)
		generar.assert_not_called()
		ejecutar.assert_not_called()

	def test_guardar_contexto_estructurado_en_el_mensaje(self):
		res = self._ask("resumen por marca en septiembre", _resultado_marca())
		self.assertTrue(res.get("ok"), res)
		doc = frappe.get_doc("IA Conversacion", res["conversacion"])
		fila = next(m for m in doc.mensajes if m.name == res["mensaje_id"])
		datos = json.loads(fila.datos_json)
		ctx = datos.get("contexto") or {}
		self.assertEqual(ctx.get("pregunta"), "resumen por marca en septiembre")
		self.assertEqual(ctx.get("spec", {}).get("group_by"), ["marca"])
		self.assertEqual(ctx.get("columnas")[0], "Marca")
		self.assertEqual(ctx.get("universo"), "Todas las aseguradoras")
		self.assertTrue(ctx.get("metodologia_base", {}).get("definiciones"))
		self.assertEqual(ctx.get("seguimiento", {}).get("tipo"), "nueva")

	def test_seguimiento_explicativo_no_ejecuta_sql(self):
		res = self._ask("resumen por marca en septiembre", _resultado_marca())
		with patch.object(api, "_aclaracion_necesaria", return_value=None), \
			patch.object(api, "ejecutar", side_effect=AssertionError("no debe consultar")), \
			patch.object(api, "explain", side_effect=AssertionError("no debe llamar al modelo")), \
			patch.object(api, "generate_spec", side_effect=AssertionError("no debe llamar al modelo")), \
			patch.object(api, "_frescura_metodologia", return_value={}):
			seg = api.ask(
				"¿Cómo se calculó?",
				conversacion=res["conversacion"],
				universo="TODAS",
			)
		self.assertTrue(seg.get("ok"), seg)
		self.assertEqual(seg.get("seguimiento", {}).get("tipo"), "explicativo")
		self.assertEqual(
			seg.get("seguimiento", {}).get("base_mensaje_id"), res["mensaje_id"]
		)
		self.assertIn("Cómo se calculó", seg.get("respuesta", ""))
		self.assertIn("Piezas ingresadas en el período", seg.get("respuesta", ""))
		self.assertIsNone(seg.get("columnas"))
		self.assertEqual(
			seg.get("metodologia", {}).get("seguimiento", {}).get("tipo"),
			"explicativo",
		)

	def test_seguimiento_datos_hereda_periodo_y_cambia_dimension(self):
		primero = self._ask("resumen por marca en septiembre", _resultado_marca())
		with patch.object(api, "_aclaracion_necesaria", return_value=None), \
			patch.object(api, "ejecutar", return_value=_resultado_taller()) as ejecutar, \
			patch.object(api, "explain", return_value=("Listo.", dict(INFO))), \
			patch.object(api, "_analisis_completo", return_value=None), \
			patch.object(api, "_frescura_metodologia", return_value={}):
			seg = api.ask(
				"¿Y por taller?",
				conversacion=primero["conversacion"],
				universo="TODAS",
			)
		self.assertTrue(seg.get("ok"), seg)
		self.assertEqual(seg.get("seguimiento", {}).get("tipo"), "datos")
		self.assertEqual(
			seg.get("seguimiento", {}).get("base_mensaje_id"), primero["mensaje_id"]
		)
		self.assertTrue(
			any(h.startswith("período") for h in seg["seguimiento"].get("heredado", []))
		)
		self.assertTrue(
			any("agrupación" in c for c in seg["seguimiento"].get("cambiado", []))
		)
		spec_ejecutado = ejecutar.call_args.args[0]
		self.assertEqual(spec_ejecutado.get("group_by"), ["taller_asignado"])
		rangos = [
			a.get("filtros", {}).get("fecha_hora_carga")
			for a in spec_ejecutado.get("aggregations") or []
			if a.get("filtros", {}).get("fecha_hora_carga")
		]
		self.assertIn(
			["between", "2026-09-01 00:00:00", "2026-09-30 23:59:59"], rangos
		)
		self.assertEqual(
			seg.get("columnas"),
			["Taller", "Ingresadas", "Recolectadas", "No recolectadas", "Pendientes"],
		)
		self.assertEqual(seg.get("filas")[0][0], "CELLINI")
