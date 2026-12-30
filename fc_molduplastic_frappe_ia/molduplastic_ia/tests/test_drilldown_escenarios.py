"""Punto 6 (alcance pedido): drill-down multinivel con breadcrumbs y escenarios."""

import copy
from types import SimpleNamespace
from unittest.mock import patch

import frappe
from frappe.tests.utils import FrappeTestCase

from fc_molduplastic_frappe_ia.molduplastic_ia import api, escenarios

INFO = {
	"proveedor": "DeepSeek", "modelo": "x", "tokens_entrada": 1,
	"tokens_salida": 1, "latencia_ms": 1, "costo_estimado_usd": 0,
	"es_fallback": False, "motivo_fallback": "",
}


def _spec_base():
	return {
		"doctype": "Pieza",
		"fields": [],
		"filters": {
			"fecha_hora_carga": ["between", "2026-09-01 00:00:00", "2026-09-30 23:59:59"],
		},
		"aggregations": [
			{"func": "count", "field": "*", "alias": "piezas", "filtros": {"recolectable": ["=", 1]}}
		],
		"group_by": ["region_pais"],
		"order_by": [{"field": "piezas", "dir": "desc"}],
		"limit": 50,
	}


class TestEscenariosPuros(FrappeTestCase):
	def test_detecta_medida_direccion_unidad_y_no_confunde_preguntas(self):
		casos = (
			("¿Qué pasa si la efectividad sube 10 puntos en el Norte?", "efectividad", "pp", 10),
			("¿Qué pasaría si las recolecciones de CELLINI bajan 20%?", "recolectadas", "pct", -20),
			("Simula que el precio promedio por marca aumenta 5%", "precio_promedio", "pct", 5),
			("si el volumen aumenta 100 piezas", "ingresadas", "abs", 100),
			("¿qué pasa si los pendientes disminuyen 10%?", "pendientes", "pct", -10),
			("¿qué pasa si el monto total crece $500?", "precio_total", "abs", 500),
			("Si la recolección baja 5 puntos porcentuales", "efectividad", "pp", -5),
		)
		for pregunta, medida, unidad, delta in casos:
			plan = escenarios.detectar(pregunta)
			self.assertIsNotNone(plan, pregunta)
			self.assertEqual(plan["medida"], medida, pregunta)
			self.assertEqual(plan["unidad"], unidad, pregunta)
			self.assertEqual(plan["delta"], delta, pregunta)
		for normal in (
			"¿cuántas piezas ingresaron en septiembre?",
			"piezas por marca en septiembre",
			"efectividad por taller en septiembre",
		):
			self.assertIsNone(escenarios.detectar(normal), normal)

	def test_calcular_efectividad_puntos_porcentuales_y_relativo(self):
		plan = escenarios.detectar("¿Qué pasa si la efectividad sube 10 puntos?")
		res = escenarios.calcular(plan, {"ingresadas": 5434, "recolectadas": 1606})
		self.assertTrue(res["ok"])
		self.assertEqual(res["base"]["efectividad"], 29.6)
		self.assertEqual(res["simulado"]["efectividad"], 39.6)
		self.assertEqual(res["simulado"]["recolectadas"], 2152)
		self.assertEqual(res["diferencia"]["recolectadas"], 546)
		self.assertEqual(res["diferencia"]["efectividad_pp"], 10.0)
		self.assertEqual(res["columnas"], ["Concepto", "Base", "Escenario", "Diferencia"])
		self.assertEqual(res["filas"][2][0], "Efectividad")
		self.assertIn("+10.0 pp", res["filas"][2][3])
		self.assertIn("no modifica la base", " ".join(res["supuestos"]))
		self.assertIn("5,434", " ".join(res["supuestos"]))

		rel = escenarios.detectar("¿Qué pasa si la recolección aumenta 15%?")
		res_rel = escenarios.calcular(rel, {"ingresadas": 5434, "recolectadas": 1606})
		self.assertEqual(res_rel["base"]["efectividad"], 29.6)
		self.assertEqual(res_rel["simulado"]["efectividad"], 34.0)

		tope = escenarios.calcular(plan, {"ingresadas": 100, "recolectadas": 95})
		self.assertEqual(tope["simulado"]["efectividad"], 100.0)
		self.assertTrue(tope["ajustado"])
		self.assertTrue(any("acotó" in s for s in tope["supuestos"]))
		self.assertFalse(escenarios.calcular(plan, {"ingresadas": 0, "recolectadas": 0})["ok"])

	def test_calcular_conteos_precios_y_absolutos(self):
		plan = escenarios.detectar("¿Qué pasa si las recolecciones bajan 20%?")
		res = escenarios.calcular(plan, {"valor": 1606})
		self.assertEqual(res["simulado"]["valor"], 1285)
		self.assertEqual(res["diferencia"]["valor"], -321)
		self.assertEqual(res["filas"][0][2], "1,285")
		self.assertIn("20.0%", res["filas"][0][3])
		self.assertTrue(res["filas"][0][3].startswith("−"))

		plan_precio = escenarios.detectar("Simula que el precio promedio aumenta 5%")
		res_precio = escenarios.calcular(plan_precio, {"valor": 1000.0})
		self.assertEqual(res_precio["simulado"]["valor"], 1050.0)
		self.assertIn("$1,050.00", res_precio["filas"][0][2])
		self.assertIn("+$50.00", res_precio["filas"][0][3])

		plan_abs = escenarios.detectar("si el volumen aumenta 100 piezas")
		res_abs = escenarios.calcular(plan_abs, {"valor": 1000})
		self.assertEqual(res_abs["simulado"]["valor"], 1100)

		negativo = escenarios.calcular(
			escenarios.detectar("¿qué pasa si los pendientes disminuyen 150%?"),
			{"valor": 10},
		)
		self.assertEqual(negativo["simulado"]["valor"], 0)
		self.assertTrue(negativo["ajustado"])


class TestDrilldownMultinivel(FrappeTestCase):
	def test_accion_navegar_se_normaliza(self):
		self.assertEqual(
			api._normalizar_accion_contextual({"tipo": "navegar", "nivel": 2}),
			{"tipo": "navegar", "nivel": 2},
		)
		self.assertEqual(
			api._normalizar_accion_contextual("{\"tipo\":\"navegar\",\"nivel\":0}"),
			{"tipo": "navegar", "nivel": 0},
		)
		self.assertIsNone(api._normalizar_accion_contextual({"tipo": "navegar", "nivel": -1}))
		self.assertIsNone(api._normalizar_accion_contextual({"tipo": "navegar", "nivel": "x"}))

	def test_pila_de_pasos_y_navegacion_restaura_cada_nivel(self):
		base = _spec_base()
		# Paso 1: clic en Región Norte.
		s1, pasos = api._preparar_drilldown_accion(
			copy.deepcopy(base),
			{"tipo": "filtrar", "campo": "region_pais", "valor": "Norte"},
			[],
		)
		s1 = api._aplicar_accion_contextual(
			s1, {"tipo": "filtrar", "campo": "region_pais", "valor": "Norte"}
		)
		self.assertEqual(len(pasos), 1)
		self.assertEqual(pasos[0]["campo"], "region_pais")
		self.assertEqual(pasos[0]["group_by_anterior"], ["region_pais"])
		self.assertIn("region_pais", s1["filters"])
		self.assertEqual(s1["group_by"], [])
		# Siguiente nivel: agrupar por Estado y seleccionar Nuevo León.
		s1 = api._aplicar_accion_contextual(
			s1, {"tipo": "dimension", "campo": "estadolocalidad"}
		)
		self.assertEqual(s1["group_by"], ["estadolocalidad"])
		s2, pasos = api._preparar_drilldown_accion(
			s1,
			{"tipo": "filtrar", "campo": "estadolocalidad", "valor": "Nuevo León"},
			pasos,
		)
		s2 = api._aplicar_accion_contextual(
			s2,
			{"tipo": "filtrar", "campo": "estadolocalidad", "valor": "Nuevo León"},
		)
		self.assertEqual(len(pasos), 2)
		self.assertIn("estadolocalidad", s2["filters"])
		self.assertEqual(pasos[1]["group_by_anterior"], ["estadolocalidad"])

		# Volver al nivel 1: conserva el filtro de Región y restaura la
		# agrupación por Estado.
		s_back, pasos_back = api._navegar_drilldown(copy.deepcopy(s2), pasos, 1)
		self.assertEqual(len(pasos_back), 1)
		self.assertIn("region_pais", s_back["filters"])
		self.assertNotIn("estadolocalidad", s_back["filters"])
		self.assertEqual(s_back["group_by"], ["estadolocalidad"])
		self.assertEqual(s_back["order_by"], [{"field": "piezas", "dir": "desc"}])

		# Volver a Inicio: quita todos los filtros del drill y restaura la
		# agrupación original por Región.
		s_root, pasos_root = api._navegar_drilldown(copy.deepcopy(s2), pasos, 0)
		self.assertEqual(pasos_root, [])
		self.assertNotIn("region_pais", s_root["filters"])
		self.assertNotIn("estadolocalidad", s_root["filters"])
		self.assertEqual(s_root["group_by"], ["region_pais"])
		self.assertEqual(s_root["limit"], 50)
		self.assertEqual(api._reconciliar_drilldown(pasos, s_root), [])

	def test_filtrar_valor_especifico_es_individual_para_cualquier_medida(self):
		casos = (
			(
				[{"func": "count", "field": "*", "alias": "pendientes"}],
				"Piezas pendientes del taller Ultra Fast Body Shop",
			),
			(
				api._aggs_efectividad("2026-09-01 00:00:00", "2026-09-30 23:59:59"),
				"Efectividad de recolección del taller Ultra Fast Body Shop",
			),
			(
				[{"func": "sum", "field": "preciovale", "alias": "precios"}],
				"Valor total de las piezas del taller Ultra Fast Body Shop",
			),
		)
		for aggs, titulo in casos:
			spec = {
				"doctype": "Pieza",
				"fields": [],
				"filters": {
					"fecha_hora_carga": [
						"between", "2026-09-01 00:00:00", "2026-09-30 23:59:59",
					]
				},
				"aggregations": aggs,
				"group_by": ["taller_asignado", "id_plaza", "tipo_carga"],
				"order_by": [{"field": "pendientes", "dir": "desc"}],
				"limit": 50,
				"min_ingresadas": 50,
			}
			out = api._aplicar_accion_contextual(
				copy.deepcopy(spec),
				{
					"tipo": "filtrar", "campo": "taller_asignado",
					"valor": "ULTRA FAST BODY SHOP",
				},
			)
			self.assertEqual(out["group_by"], [])
			self.assertEqual(out["order_by"], [])
			self.assertEqual(out["limit"], 1)
			self.assertNotIn("min_ingresadas", out)
			self.assertEqual(
				out["filters"]["taller_asignado"], ["=", "ULTRA FAST BODY SHOP"]
			)
			self.assertTrue(api._es_consulta_individual(out))
			self.assertFalse(api._es_consulta_individual(spec))
			self.assertEqual(api._titulo_respuesta_base(out), titulo)

	def test_filtrar_en_pregunta_sin_dimension_no_orienta_a_listado(self):
		base = _spec_base()
		base["aggregations"] = [
			{
				"func": "count", "field": "*", "alias": "pendientes",
				"filtros": {"recolectable": ["=", 1]},
			}
		]
		base["group_by"] = ["taller_asignado", "id_plaza", "tipo_carga"]
		base["order_by"] = [{"field": "pendientes", "dir": "desc"}]
		accion = {
			"tipo": "filtrar", "campo": "taller_asignado",
			"valor": "ULTRA FAST BODY SHOP",
		}
		spec, pasos = api._preparar_drilldown_accion(copy.deepcopy(base), accion, [])
		spec = api._aplicar_accion_contextual(spec, accion)
		self.assertEqual(spec["group_by"], [])
		self.assertEqual(spec["order_by"], [])
		self.assertEqual(spec["limit"], 1)
		self.assertEqual(len(pasos), 1)
		# El paso guarda la agrupación previa para poder volver al listado.
		self.assertEqual(pasos[0]["group_by_anterior"], base["group_by"])

	def test_volver_a_filtrar_misma_dimension_reemplaza_rama(self):
		base = _spec_base()
		s1, pasos = api._preparar_drilldown_accion(
			copy.deepcopy(base),
			{"tipo": "filtrar", "campo": "region_pais", "valor": "Norte"},
			[],
		)
		s1 = api._aplicar_accion_contextual(
			s1, {"tipo": "filtrar", "campo": "region_pais", "valor": "Norte"}
		)
		s1 = api._aplicar_accion_contextual(
			s1, {"tipo": "dimension", "campo": "estadolocalidad"}
		)
		s2, pasos = api._preparar_drilldown_accion(
			s1,
			{"tipo": "filtrar", "campo": "estadolocalidad", "valor": "Nuevo León"},
			pasos,
		)
		s2 = api._aplicar_accion_contextual(
			s2,
			{"tipo": "filtrar", "campo": "estadolocalidad", "valor": "Nuevo León"},
		)
		s3, pasos3 = api._preparar_drilldown_accion(
			copy.deepcopy(s2),
			{"tipo": "filtrar", "campo": "region_pais", "valor": "Occidente"},
			pasos,
		)
		s3 = api._aplicar_accion_contextual(
			s3, {"tipo": "filtrar", "campo": "region_pais", "valor": "Occidente"}
		)
		self.assertEqual(len(pasos3), 1)
		self.assertEqual(pasos3[0]["valor"], "Occidente")
		self.assertEqual(s3["filters"]["region_pais"], ["=", "Occidente"])
		self.assertNotIn("estadolocalidad", s3["filters"])


class TestDrilldownYEscenariosAsk(FrappeTestCase):
	def setUp(self):
		frappe.set_user("Administrator")
		self.addCleanup(frappe.set_user, "Administrator")

	def _contexto_drill(self):
		return {
			"pregunta": "piezas por región en septiembre",
			"spec": _spec_base(),
			"periodo": {
				"texto": "septiembre",
				"desde": "2026-09-01 00:00:00",
				"hasta": "2026-09-30 23:59:59",
			},
			"universo": "TODAS",
			"alcance_id": "",
			"mensaje_id": "m1",
			"consulta_id": "c1",
			"drilldown": [],
			"metodologia_base": {"titulo": "Piezas por Región", "periodo": {"texto": "septiembre"}},
		}

	def test_ask_drilldown_agrega_paso_y_navega_con_breadcrumbs(self):
		contexto = self._contexto_drill()
		contexto["spec"] = _spec_base()
		contexto["spec"]["group_by"] = []
		contexto["spec"]["filters"].update({
			"region_pais": ["=", "Norte"],
			"estadolocalidad": ["=", "Nuevo León"],
		})
		contexto["drilldown"] = [
			{
				"campo": "region_pais", "etiqueta": "Región", "valor": "Norte",
				"filtro_anterior": None, "group_by_anterior": ["region_pais"],
				"order_by_anterior": [{"field": "piezas", "dir": "desc"}], "limit_anterior": 50,
			},
			{
				"campo": "estadolocalidad", "etiqueta": "Estado", "valor": "Nuevo León",
				"filtro_anterior": None, "group_by_anterior": ["estadolocalidad"],
				"order_by_anterior": [{"field": "piezas", "dir": "desc"}], "limit_anterior": 50,
			},
		]
		capturado = {}

		def fake_ejecutar(spec, user=None, alcance=None):
			capturado["spec"] = spec
			return {"columnas": ["estadolocalidad", "piezas"], "filas": [["Nuevo León", 5]], "cobertura": {}}

		doc = SimpleNamespace(name="convfake")
		with patch.object(api, "_contexto_ultimo_turno", return_value=contexto), \
			patch.object(api, "_guardar_mensajes", return_value="msg1"), \
			patch.object(api, "_get_conversacion", return_value=(doc, False)), \
			patch.object(api, "_log_llamada", return_value=None), \
			patch.object(api, "ejecutar", side_effect=fake_ejecutar), \
			patch.object(api, "explain", return_value=("Listo.", dict(INFO))), \
			patch.object(api, "_analisis_completo", return_value=None), \
			patch.object(api, "_frescura_metodologia", return_value={}), \
			patch.object(api, "_aclaracion_necesaria", return_value=None):
			res = api.ask(
				"Volver a Región: Norte",
				conversacion="convfake",
				universo="TODAS",
				periodo="personalizado",
				desde="2026-09-01",
				hasta="2026-09-30",
				accion_contextual={"tipo": "navegar", "nivel": 1},
			)
		self.assertTrue(res.get("ok"), res)
		self.assertEqual(len(res.get("drilldown") or []), 1)
		self.assertEqual(res["drilldown"][0]["campo"], "region_pais")
		self.assertEqual(res["metodologia"]["drilldown"], res["drilldown"])
		spec = capturado["spec"]
		self.assertIn("region_pais", spec["filters"])
		self.assertNotIn("estadolocalidad", spec["filters"])
		self.assertEqual(spec["group_by"], ["estadolocalidad"])

		# Nuevo clic en una dimensión agrega un paso a la pila.
		contexto = self._contexto_drill()
		contexto["spec"]["group_by"] = ["estadolocalidad"]
		contexto["spec"]["filters"]["region_pais"] = ["=", "Norte"]
		contexto["drilldown"] = [{
			"campo": "region_pais", "etiqueta": "Región", "valor": "Norte",
			"filtro_anterior": None, "group_by_anterior": ["region_pais"],
			"order_by_anterior": [{"field": "piezas", "dir": "desc"}], "limit_anterior": 50,
		}]
		with patch.object(api, "_contexto_ultimo_turno", return_value=contexto), \
			patch.object(api, "_guardar_mensajes", return_value="msg2"), \
			patch.object(api, "_get_conversacion", return_value=(doc, False)), \
			patch.object(api, "_log_llamada", return_value=None), \
			patch.object(api, "ejecutar", side_effect=fake_ejecutar), \
			patch.object(api, "explain", return_value=("Listo.", dict(INFO))), \
			patch.object(api, "_analisis_completo", return_value=None), \
			patch.object(api, "_frescura_metodologia", return_value={}), \
			patch.object(api, "_aclaracion_necesaria", return_value=None):
			res2 = api.ask(
				"Filtrar Estado: Nuevo León",
				conversacion="convfake",
				universo="TODAS",
				periodo="personalizado",
				desde="2026-09-01",
				hasta="2026-09-30",
				accion_contextual={"tipo": "filtrar", "campo": "estadolocalidad", "valor": "Nuevo León"},
			)
		self.assertEqual(len(res2.get("drilldown") or []), 2)
		self.assertEqual(res2["drilldown"][1]["valor"], "Nuevo León")
		self.assertEqual(res2["drilldown"][1]["group_by_anterior"], ["estadolocalidad"])

	def test_ask_escenario_efectividad_sin_modelo_y_con_supuestos(self):
		base_res = {
			"columnas": [
				"total", "recolectadas", "recolectadas_inconsistentes", "recolectadas_periodo",
			],
			"filas": [[5434, 1606, 0, 2633]],
			"cobertura": {},
		}
		capturado = {}

		def fake_ejecutar(spec, user=None, alcance=None):
			capturado["spec"] = spec
			return copy.deepcopy(base_res)

		with patch.object(api, "ejecutar", side_effect=fake_ejecutar), \
			patch.object(api, "explain", side_effect=AssertionError("no debe llamar modelo")), \
			patch.object(api, "_analisis_completo", return_value=None), \
			patch.object(api, "_frescura_metodologia", return_value={}), \
			patch.object(api, "_aclaracion_necesaria", return_value=None):
			res = api.ask(
				"¿Qué pasa si la efectividad sube 10 puntos en la región Norte en septiembre?",
				universo="TODAS",
			)
		self.assertTrue(res.get("ok"), res)
		self.assertEqual(res.get("intencion"), "escenario")
		self.assertEqual(res.get("drilldown"), [])
		esc = res.get("escenario") or {}
		self.assertTrue(esc.get("ok"), esc)
		self.assertEqual(esc.get("simulacion"), True)
		self.assertEqual(esc["base"]["efectividad"], 29.6)
		self.assertEqual(esc["simulado"]["efectividad"], 39.6)
		self.assertEqual(esc["simulado"]["recolectadas"], 2152)
		self.assertIn("**Supuestos**", res["respuesta"])
		self.assertIn("**Simulación**", res["respuesta"])
		self.assertIn("no modifica la base", res["respuesta"])
		self.assertIn("39.6%", res["respuesta"])
		self.assertEqual(res["columnas"], ["Concepto", "Base", "Escenario", "Diferencia"])
		self.assertEqual(len(res["filas"]), 3)
		self.assertEqual(res["metodologia"]["escenario"]["simulacion"], True)
		spec = capturado["spec"]
		self.assertEqual(spec["filters"].get("region_pais"), ["=", "Norte"])
		self.assertTrue(spec["aggregations"])
		self.assertEqual(spec["doctype"], "Pieza")

	def test_ask_escenario_recolectadas_en_taller_y_sin_datos(self):
		capturado = {}

		def fake_ejecutar(spec, user=None, alcance=None):
			capturado["spec"] = spec
			return {
				"columnas": ["recolectadas", "recolectadas_inconsistentes", "recolectadas_periodo"],
				"filas": [[1000, 0, 50]],
				"cobertura": {},
			}

		with patch.object(api, "ejecutar", side_effect=fake_ejecutar), \
			patch.object(api, "explain", side_effect=AssertionError("no debe llamar modelo")), \
			patch.object(api, "_analisis_completo", return_value=None), \
			patch.object(api, "_frescura_metodologia", return_value={}), \
			patch.object(api, "_aclaracion_necesaria", return_value=None):
			res = api.ask(
				"¿Qué pasaría si las recolecciones de CELLINI bajan 20% en septiembre?",
				universo="TODAS",
			)
		self.assertTrue(res.get("ok"), res)
		self.assertEqual(res["escenario"]["medida"], "recolectadas")
		self.assertEqual(res["escenario"]["simulado"]["valor"], 800)
		self.assertEqual(capturado["spec"]["filters"].get("taller_asignado"), ["=", "CELLINI"])
		self.assertIn("Piezas recolectadas", res["filas"][0][0])
		self.assertEqual(res["filas"][0][2], "800")

		with patch.object(
			api, "ejecutar",
			return_value={"columnas": ["total", "recolectadas", "recolectadas_inconsistentes",
				"recolectadas_periodo"], "filas": [], "cobertura": {}},
		), patch.object(api, "explain", side_effect=AssertionError("no debe llamar modelo")), \
			patch.object(api, "_analisis_completo", return_value=None), \
			patch.object(api, "_frescura_metodologia", return_value={}), \
			patch.object(api, "_aclaracion_necesaria", return_value=None):
			vacio = api.ask(
				"¿Qué pasa si la efectividad sube 10 puntos en septiembre?",
				universo="TODAS",
			)
		self.assertTrue(vacio.get("ok"), vacio)
		self.assertIn("No hay datos en el período para simular", vacio["respuesta"])
		self.assertIsNone(vacio["columnas"])


class TestComandoFiltroIndividual(FrappeTestCase):
	"""“Filtrar <Dimensión>: <valor>” sin contexto = ficha individual."""

	def test_parsea_el_comando_de_filtro(self):
		cmd = api._parse_comando_filtro("Filtrar Taller: ULTRA FAST BODY SHOP")
		self.assertEqual(cmd["campo"], "taller_asignado")
		self.assertEqual(cmd["valor"], "ULTRA FAST BODY SHOP")
		self.assertEqual(cmd["cond"], ["=", "ULTRA FAST BODY SHOP"])
		self.assertEqual(cmd["preposicion"], "del taller")
		self.assertIsNone(api._parse_comando_filtro("talleres con más pendientes"))

	def test_ask_filtro_taller_sin_contexto_es_ficha_individual_con_secciones(self):
		frappe.set_user("Administrator")
		self.addCleanup(frappe.set_user, "Administrator")
		ficha = {
			"columnas": [
				"ingresadas", "recolectadas", "recolectadas_inconsistentes",
				"recolectadas_periodo", "no_recolectadas", "pendientes", "marcas",
			],
			"filas": [[392, 154, 0, 0, 0, 238, 19]],
			"cobertura": {},
		}
		previo = {
			"columnas": [
				"total", "recolectadas", "recolectadas_inconsistentes",
				"recolectadas_periodo",
			],
			"filas": [[207, 50, 0, 0]],
			"cobertura": {},
		}
		doc = SimpleNamespace(name="convfake")
		with patch.object(api, "ejecutar", side_effect=[ficha, previo]) as ejecutar, \
			patch.object(api, "_guardar_mensajes", return_value="msg1"), \
			patch.object(api, "_get_conversacion", return_value=(doc, False)), \
			patch.object(api, "_log_llamada", return_value=None), \
			patch.object(
				api, "_frescura_metodologia",
				return_value={
					"hasta_texto": "11 de diciembre de 2026",
					"ultima_sincronizacion": "2026-12-14 22:28:37",
				},
			), \
			patch.object(api, "explain", side_effect=AssertionError("sin modelo")):
			res = api.ask(
				"Filtrar Taller: ULTRA FAST BODY SHOP",
				universo="TODAS",
				periodo="personalizado", desde="2026-11-01", hasta="2026-11-30",
			)
		self.assertTrue(res.get("ok"), res)
		texto = res.get("respuesta", "")
		self.assertIn("Ficha del taller ULTRA FAST BODY SHOP", texto)
		self.assertNotIn("Piezas por Estatus", texto)
		self.assertEqual(res["columnas"], ["Concepto", "Valor"])
		self.assertEqual(
			[f[0] for f in res["filas"]],
			[
				"Ingresadas", "Recolectadas", "Rezagadas recolectadas",
				"No recolectadas", "Pendientes", "Efectividad", "Marcas",
				"Tipo CDR", "Variación de efectividad vs período anterior",
			],
		)
		for seccion in (
			"**Lo que veo**", "**Seguimiento**", "**Ojo con esto**",
			"**Qué te sugiero**",
		):
			self.assertIn(seccion, texto)
		self.assertIn("392", texto)
		self.assertIn("60.7%", texto)
		self.assertIn("35.7 pp por debajo del objetivo", texto)
		# Seguimiento útil y conciso, sin el timestamp técnico de sincronización.
		self.assertIn("Quedan 238 piezas pendientes por recolectar", texto)
		self.assertIn("La efectividad frente al período anterior cambió", texto)
		self.assertNotIn("última sincronización", texto)
		self.assertNotIn("La información disponible llega", texto)
		self.assertEqual(ejecutar.call_count, 2)
		self.assertEqual(
			ejecutar.call_args_list[0].args[0]["filters"]["taller_asignado"],
			["=", "ULTRA FAST BODY SHOP"],
		)

	def test_titulo_de_categorias_sin_estatus_no_dice_por_estatus(self):
		spec = {
			"doctype": "Pieza",
			"fields": [],
			"filters": {},
			"aggregations": [
				{"func": "count", "field": "*", "alias": "ingresadas"},
				{"func": "count", "field": "*", "alias": "recolectadas"},
				{"func": "count", "field": "*", "alias": "no_recolectadas"},
				{"func": "count", "field": "*", "alias": "pendientes"},
			],
			"group_by": [],
		}
		self.assertNotIn(
			"Estatus",
			api._titulo_respuesta_base(spec, pregunta="Filtrar Taller: ULTRA FAST BODY SHOP"),
		)
		self.assertEqual(
			api._titulo_respuesta_base(spec, pregunta="piezas por estatus"),
			"Piezas por Estatus",
		)

	def test_seguimiento_no_muestra_timestamp_tecnico_en_un_conteo(self):
		spec = {
			"doctype": "Pieza", "fields": [],
			"filters": {
				"parte_pieza": ["=", "MOTOR"],
				"fecha_hora_carga": ["between", "2026-11-01", "2026-11-30"],
			},
			"aggregations": [
				{"func": "count", "field": "*", "alias": "recolectadas"}
			],
			"group_by": [], "limit": 1,
		}
		resultado = {
			"columnas": [
				"recolectadas", "recolectadas_inconsistentes", "recolectadas_periodo",
			],
			"filas": [[10, 0, 0]],
		}
		pack = {
			"analisis": {
				"tipo": "recolectadas", "medida": "recolectadas",
				"total": {"valor": 10},
				"comparativos": {
					"periodo_anterior": {
						"sin_datos": False, "valor": 2, "variacion": 8,
						"variacion_pct": 400.0,
					},
				},
				"objetivo": None, "concentracion": None, "extremos": {},
				"pronostico": {}, "tendencia": [], "sin_base": [],
				"variaciones": [], "drivers": None,
			},
			"hallazgos": [], "sugerencias": [], "causas": [],
		}
		texto = (
			"Recolectadas del tipo de pieza MOTOR\n\n"
			"Del 1 de noviembre de 2026 al 30 de noviembre de 2026\n\n"
			"Se recolectaron 10 motores.\n\n"
			"**Lo que veo**\n- El total de recolectadas fue 10."
		)
		out = api._enriquecer_analisis_individual(
			texto, spec, resultado, pack, "Afirme"
		)
		self.assertIn("**Seguimiento**", out)
		self.assertIn("confirmarlo en el próximo período", out)
		self.assertNotIn("última sincronización", out)
		self.assertNotIn("La información disponible llega", out)

	def test_enriquece_individual_con_secciones_aunque_el_modelo_omita(self):
		spec = {
			"doctype": "Pieza",
			"fields": [],
			"filters": {
				"taller_asignado": ["=", "ULTRA FAST BODY SHOP"],
				"fecha_hora_carga": ["between", "2026-11-01", "2026-11-30"],
			},
			"aggregations": [{"func": "count", "field": "*", "alias": "pendientes"}],
			"group_by": [],
			"limit": 1,
		}
		resultado = {"columnas": ["pendientes"], "filas": [[238]]}
		pack = {
			"analisis": {
				"tipo": "conteo", "medida": "pendientes", "total": {"valor": 238},
				"comparativos": {}, "objetivo": None, "concentracion": None,
				"extremos": {}, "pronostico": {}, "tendencia": [], "sin_base": [],
				"variaciones": [], "drivers": None,
			},
			"hallazgos": [],
			"sugerencias": [],
			"causas": [],
		}
		texto = (
			"Pendientes del taller ULTRA FAST BODY SHOP\n\n"
			"Del 1 de noviembre de 2026 al 30 de noviembre de 2026\n\n"
			"**Lo que veo**\n- El total de pendientes del período fue 238."
		)
		out = api._enriquecer_analisis_individual(
			texto, spec, resultado, pack, "Afirme"
		)
		self.assertIn("**Ojo con esto**", out)
		self.assertIn("**Seguimiento**", out)
		self.assertIn("**Qué te sugiero**", out)
		self.assertIn("238", out)
		self.assertIn("ULTRA FAST BODY SHOP", out)
