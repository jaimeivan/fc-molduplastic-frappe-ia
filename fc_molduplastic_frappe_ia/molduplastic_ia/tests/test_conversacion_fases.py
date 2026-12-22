"""Fases de conversación: ayuda textual, tono formal, contexto y fluidez (2026-12-17)."""

import copy
from types import SimpleNamespace
from unittest.mock import patch

import frappe
from frappe.tests.utils import FrappeTestCase

from fc_molduplastic_frappe_ia.molduplastic_ia import api, ayuda

USUARIO_GNP = "pruebas.gnp@molduplastic.test"


class TestAyudaTextual(FrappeTestCase):
	def test_detecta_tipos_no_cuantitativos(self):
		for pregunta, tipo in (
			("hola", "saludo"),
			("muchas gracias", "agradecimiento"),
			("hasta luego", "despedida"),
			("¿Qué puedes hacer?", "capacidades"),
			("¿Qué es efectividad?", "definicion"),
			("diferencia entre recolectada y rezagada", "definicion"),
			("¿Cómo se calcula la efectividad?", "metodologia"),
			("¿Cómo cambio el período?", "ayuda_app"),
			("¿Puedo ver otra aseguradora?", "alcance"),
		):
			self.assertEqual(ayuda.detectar_tipo(pregunta), tipo, pregunta)

	def test_no_confunde_preguntas_de_datos_con_ayuda(self):
		for pregunta in (
			"¿Cuántas piezas tengo pendientes y cuánto valen?",
			"¿Cuál es la efectividad por taller en septiembre?",
			"¿Qué es la efectividad por taller en septiembre?",
			"piezas por marca en septiembre",
			"¿Cuántas recolecciones pendientes hay por región?",
		):
			self.assertIsNone(ayuda.detectar_tipo(pregunta), pregunta)

	def test_respuestas_textuales_formales_y_con_capacidades(self):
		res = ayuda.responder("¿Qué puedes hacer?", user="Administrator")
		self.assertEqual(res["tipo"], "capacidades")
		self.assertIn("Puedo ayudarle", res["texto"])
		self.assertIn("administrador", res["texto"].lower())
		self.assertEqual(res["sugerencias"], [])

		definicion = ayuda.responder("¿Qué es efectividad?", user="Administrator")
		self.assertIn("**Efectividad**", definicion["texto"])
		self.assertIn("recolectadas", definicion["texto"].lower())

		metodologia = ayuda.responder("¿Cómo se calcula la efectividad?", user="Administrator")
		self.assertEqual(metodologia["clave"], "metodologia_efectividad")
		self.assertIn("Efectividad =", metodologia["texto"])
		self.assertIn("Objetivo configurado", metodologia["texto"])

	def test_todas_las_ayudas_salen_de_codigo_sin_leer_ia_ayuda(self):
		# La tabla IA Ayuda sigue existiendo como configuración histórica, pero
		# ninguna respuesta de ayuda la consulta: todo sale de AYUDA_DEFECTO.
		meta = frappe.get_meta("Molduplastic IA Settings")
		campo = meta.get_field("ayuda")
		self.assertIsNotNone(campo)
		self.assertEqual(campo.options, "IA Ayuda")
		self.assertTrue(frappe.get_meta("IA Ayuda").istable)
		fake = SimpleNamespace(
			get=lambda campo: [
				frappe._dict(
					clave="saludo", activo=1, contenido="Saludo editado por el administrador.",
					titulo="Saludo", sugerencias="Chip editado",
				)
			]
		)
		with patch.object(ayuda.frappe, "get_cached_doc", return_value=fake), \
			patch.object(ayuda, "_texto_de_catalogo", side_effect=AssertionError("no debe leer IA Ayuda")):
			for pregunta, tipo in (
				("hola", "saludo"),
				("muchas gracias", "agradecimiento"),
				("hasta luego", "despedida"),
				("¿Qué puedes hacer?", "capacidades"),
				("¿Cómo cambio el período?", "ayuda_app"),
				("¿Puedo ver otra aseguradora?", "alcance"),
				("¿Cómo se calcula la efectividad?", "metodologia"),
				("¿Qué es efectividad?", "definicion"),
				("¿Qué es una meta?", "arquitectura"),
			):
				with self.subTest(pregunta=pregunta):
					res = ayuda.responder(pregunta, user="Administrator")
					self.assertEqual(res["tipo"], tipo)
					self.assertEqual(res["origen"], "codigo")
					self.assertTrue(res["texto"])
					self.assertNotIn("Saludo editado por el administrador.", res["texto"])
			self.assertEqual(ayuda.sugerencias_de("saludo"), ayuda.AVISO["saludo"])

	def test_capacidades_son_dinamicas_y_no_lean_ia_ayuda(self):
		self.assertIsNotNone(frappe.get_meta("IA Ayuda").get_field("sugerencias"))
		fake = SimpleNamespace(
			get=lambda campo: [
				frappe._dict(
					clave="capacidades", activo=1, contenido="Capacidades editadas.",
					titulo="Qué puedo hacer",
					sugerencias="Chip A | Chip B",
				)
			]
		)
		with patch.object(ayuda.frappe, "get_cached_doc", return_value=fake), \
			patch.object(ayuda, "_texto_de_catalogo", side_effect=AssertionError("no debe leer IA Ayuda")):
			res = ayuda.responder("¿Qué puedes hacer?", user="Administrator")
			ejemplos = ayuda.sugerencias_de("capacidades")
		self.assertNotIn("Capacidades editadas.", res["texto"])
		self.assertIn("Medir y resumir", res["texto"])
		self.assertIn("Seguimiento de cierre", res["texto"])
		self.assertEqual(res["sugerencias"], ayuda.sugerencias_capacidades())
		self.assertEqual(ejemplos, ayuda.sugerencias_capacidades())

	def test_ask_responde_ayuda_sin_modelo_ni_bd(self):
		frappe.set_user("Administrator")
		self.addCleanup(frappe.set_user, "Administrator")
		with patch.object(api, "generate_spec") as generar, \
			patch.object(api, "ejecutar") as ejecutar, \
			patch.object(ayuda, "_texto_de_catalogo", side_effect=AssertionError("no debe leer IA Ayuda")):
			res = api.ask("¿Qué puedes hacer?", universo="TODAS")
		self.assertTrue(res.get("ok"), res)
		self.assertTrue(res.get("sin_consulta"))
		self.assertEqual(res.get("intencion"), "capacidades")
		self.assertIn("Medir y resumir", res["respuesta"])
		self.assertEqual(res.get("preguntas_sugeridas"), [])
		generar.assert_not_called()
		ejecutar.assert_not_called()

	def test_metodologia_igual_para_admin_y_usuario_de_aseguradora(self):
		frappe.set_user("Administrator")
		self.addCleanup(frappe.set_user, "Administrator")
		admin = api.ask("¿Cómo se calcula la efectividad?", universo="TODAS")
		if frappe.db.exists("User", USUARIO_GNP):
			frappe.set_user(USUARIO_GNP)
			usuario = api.ask("¿Cómo se calcula la efectividad?")
			self.assertEqual(admin["respuesta"], usuario["respuesta"])
		self.assertIn("Efectividad =", admin["respuesta"])

	def test_ayuda_inicio_devuelve_ejemplos(self):
		frappe.set_user("Administrator")
		self.addCleanup(frappe.set_user, "Administrator")
		d = api.ayuda_inicio()
		self.assertIn("titulo", d)
		self.assertTrue(d.get("texto"))
		self.assertTrue(d.get("ejemplos"))
		self.assertEqual(d["ejemplos"], ayuda.sugerencias_inicio())
		# El endpoint usa los chips de código aunque IA Ayuda exista como legado.
		filas = frappe.get_all(
			"IA Ayuda", filters={"parent": "Molduplastic IA Settings"},
			fields=["sugerencias"],
		)
		self.assertTrue(filas)


class TestCorreccionYAacciones(FrappeTestCase):
	def _spec_pieza(self):
		return {
			"doctype": "Pieza",
			"fields": [],
			"filters": {
				"fecha_hora_carga": ["between", "2026-09-01 00:00:00", "2026-09-30 23:59:59"],
				"marca": ["=", "NISSAN"],
				"taller_asignado": ["=", "CELLINI"],
			},
			"aggregations": [
				{"func": "count", "field": "*", "alias": "piezas", "filtros": {"recolectable": ["=", 1]}}
			],
			"group_by": ["taller_asignado"],
			"order_by": [{"field": "piezas", "dir": "desc"}],
			"limit": 50,
			"out_of_scope": False,
		}

	def test_quitar_filtro_por_dimension_o_por_valor(self):
		out = api._aplicar_correccion_filtros(
			self._spec_pieza(), "Quita el filtro de marca"
		)
		self.assertNotIn("marca", out["filters"])
		self.assertIn("taller_asignado", out["filters"])
		self.assertIn("fecha_hora_carga", out["filters"])
		out2 = api._aplicar_correccion_filtros(
			self._spec_pieza(), "Quita el filtro de Nissan"
		)
		self.assertNotIn("marca", out2["filters"])
		self.assertIn("taller_asignado", out2["filters"])

	def test_acciones_contextuales_pieza_recoleccion_y_sin_top_de_periodo(self):
		acciones = api._acciones_contextuales(self._spec_pieza())
		ids = {a["id"] for a in acciones}
		self.assertIn("dim_region", ids)
		self.assertIn("medida_valor", ids)
		self.assertNotIn("explicar_como", ids)
		self.assertNotIn("explicar_simple", ids)
		for accion in acciones:
			self.assertFalse(
				str(accion.get("pregunta") or "").lower().startswith("ver "),
				accion,
			)
		dim_region = next(a for a in acciones if a["id"] == "dim_region")
		self.assertEqual(dim_region["pregunta"], "Por Región")
		self.assertEqual(dim_region["etiqueta"], "Ver por Región")
		spec_rec = {
			"doctype": "Recoleccion",
			"fields": [],
			"filters": {},
			"aggregations": [{"func": "count", "field": "*", "alias": "pendientes"}],
			"group_by": ["region"],
			"order_by": [],
			"limit": 50,
		}
		acciones_rec = api._acciones_contextuales(spec_rec)
		ids_rec = {a["id"] for a in acciones_rec}
		self.assertIn("dim_taller", ids_rec)
		self.assertIn("dim_plaza", ids_rec)
		self.assertLessEqual(len(acciones_rec), 3)
		self.assertNotIn("medida_valor", ids_rec)

	def test_aplicar_accion_dimension_filtrar_y_medida(self):
		dim = api._aplicar_accion_contextual(
			self._spec_pieza(), {"tipo": "dimension", "campo": "region_pais"}
		)
		self.assertEqual(dim["group_by"], ["region_pais"])
		self.assertEqual(dim["limit"], 50)
		filt = api._aplicar_accion_contextual(
			self._spec_pieza(),
			{"tipo": "filtrar", "campo": "taller_asignado", "valor": "CELLINI"},
		)
		self.assertEqual(filt["filters"]["taller_asignado"], ["=", "CELLINI"])
		self.assertEqual(filt["group_by"], [])
		valor = api._aplicar_accion_contextual(
			self._spec_pieza(), {"tipo": "medida", "medida": "precio_total"}
		)
		agg = valor["aggregations"][0]
		self.assertEqual((agg["func"], agg["field"], agg["alias"]), ("sum", "preciovale", "precios"))
		self.assertEqual(agg["filtros"], {"recolectable": ["=", 1]})

	def test_preparar_spec_de_accion_usa_el_periodo_actual(self):
		# La acción no cambia el período por texto: usa el período/selector actual.
		out = api._preparar_spec(
			self._spec_pieza(),
			api._pregunta_det("Ver por Región"),
			"este_mes",
			"Ver por Región",
			None,
			None,
			accion_contextual={"tipo": "dimension", "campo": "region_pais"},
		)
		self.assertEqual(out["group_by"], ["region_pais"])
		rango = api._rango_del_spec(out)
		self.assertTrue(rango)
		self.assertNotIn("2026-09-01", str(rango))
		self.assertEqual(api._periodo_del_spec(out), rango)

	def test_ver_como_verbo_no_es_ambiguedad_de_plaza_o_estado(self):
		self.assertIsNone(api._aclaracion_necesaria("quiero ver las piezas por taller"))
		self.assertIsNone(api._aclaracion_necesaria("Ver por Taller"))
		self.assertIsNone(api._aclaracion_necesaria("ver en pesos"))
		self.assertIsNone(
			api._aclaracion_necesaria("piezas de la plaza VER en septiembre")
		)
		ambigua = api._aclaracion_necesaria("piezas de VER en septiembre")
		self.assertTrue(ambigua)
		self.assertEqual(ambigua.get("mencion"), "VER")

	def test_ask_drilldown_no_cambia_periodo_ni_universo(self):
		frappe.set_user("Administrator")
		self.addCleanup(frappe.set_user, "Administrator")
		base = self._spec_pieza()
		contexto = {
			"pregunta": "piezas por taller en septiembre",
			"spec": base,
			"periodo": {
				"texto": "septiembre",
				"desde": "2026-09-01 00:00:00",
				"hasta": "2026-09-30 23:59:59",
			},
			"universo": "GNP",
			"alcance_id": "",
			"mensaje_id": "m1",
			"consulta_id": "c1",
			"metodologia_base": {"titulo": "Piezas por Taller", "periodo": {"texto": "septiembre"}},
		}
		info = {
			"proveedor": "DeepSeek", "modelo": "x", "tokens_entrada": 1,
			"tokens_salida": 1, "latencia_ms": 1, "costo_estimado_usd": 0,
			"es_fallback": False, "motivo_fallback": "",
		}
		doc = SimpleNamespace(name="convfake")
		capturado = {}

		def fake_ejecutar(spec, user=None, alcance=None):
			capturado["spec"] = spec
			return {
				"columnas": ["region_pais", "piezas"],
				"filas": [["Norte", 3]],
				"cobertura": {},
			}

		with patch.object(api, "_contexto_ultimo_turno", return_value=contexto), \
			patch.object(api, "_guardar_mensajes", return_value="msg1"), \
			patch.object(api, "_get_conversacion", return_value=(doc, False)), \
			patch.object(api, "_log_llamada", return_value=None), \
			patch.object(api, "ejecutar", side_effect=fake_ejecutar), \
			patch.object(api, "explain", return_value=("Listo.", dict(info))), \
			patch.object(api, "_analisis_completo", return_value=None), \
			patch.object(api, "_frescura_metodologia", return_value={}), \
			patch.object(
				api, "_aclaracion_necesaria",
				return_value={"mencion": "VER", "opciones": ["Plaza VER", "Estado Veracruz"]},
			):
			res = api.ask(
				"Ver por Región",
				conversacion="convfake",
				universo="TODAS",
				periodo="personalizado",
				desde="2026-10-01",
				hasta="2026-10-31",
				accion_contextual={"tipo": "dimension", "campo": "region_pais"},
			)
		self.assertTrue(res.get("ok"), res)
		self.assertIn("spec", capturado)
		self.assertNotEqual(res.get("sugerencias_modo"), "Aclaración")
		self.assertNotIn("¿A qué te refieres", res.get("respuesta", ""))
		spec = capturado["spec"]
		self.assertEqual(spec["group_by"], ["region_pais"])
		rango = api._rango_del_spec(spec)
		self.assertEqual(rango[0][:10], "2026-10-01")
		self.assertEqual(rango[1][:10], "2026-10-31")
		self.assertEqual(res["universo"], "TODAS")
		self.assertFalse(res["periodo_del_texto"])
		self.assertEqual(res["periodo"], "personalizado")


class TestMetricasFluidez(FrappeTestCase):
	def test_endpoint_devuelve_resumen_y_ayuda(self):
		frappe.set_user("Administrator")
		self.addCleanup(frappe.set_user, "Administrator")
		api.ask("¿Qué puedes hacer?", universo="TODAS")
		out = api.metricas_fluidez(periodo="este_mes")
		self.assertTrue(out.get("ok"), out)
		resumen = out["resumen"]
		self.assertIn("turnos", resumen)
		self.assertIn("ayuda", resumen)
		self.assertIn("seguimientos", resumen)
		self.assertIn("acciones_contextuales", resumen)
		self.assertIn("calificaciones_bien", resumen)
		self.assertIn("capacidades", out["ayuda_por_tipo"])

	def test_solo_administrador(self):
		if not frappe.db.exists("User", USUARIO_GNP):
			return
		frappe.set_user(USUARIO_GNP)
		self.addCleanup(frappe.set_user, "Administrator")
		with self.assertRaises(frappe.PermissionError):
			api.metricas_fluidez(periodo="este_mes")
