"""Fase 1 del modo agente (2026-12-21): adapter con tools, bucle y canales.

Las pruebas de flujo usan mocks: comprueban el contrato del bucle, los topes,
la reparación de errores y la integración con `api.ask`, sin consumir tokens.
Las herramientas que tocan catálogos o SQL se prueban con stubs o datos reales
del site de pruebas, según corresponde.
"""

import copy
import json
import time
from unittest.mock import patch

import frappe
from frappe.tests.utils import FrappeTestCase

from fc_molduplastic_frappe_ia.molduplastic_ia import agente, api, interpretacion, llm_factory
from fc_molduplastic_frappe_ia.molduplastic_ia.validate_spec import SpecInvalida


def _spec():
	return {
		"doctype": "Pieza",
		"fields": [],
		"filters": {"fecha_hora_carga": ["between", "2026-09-01", "2026-09-30"]},
		"aggregations": [{"func": "count", "field": "*", "alias": "piezas", "filtros": {}}],
		"group_by": [],
		"order_by": [],
		"limit": 1,
		"render_chart": None,
		"out_of_scope": False,
	}


def _interp(**cambios):
	base = {
		"alcance": "consulta",
		"pregunta_interpretada": "¿cuántas piezas ingresaron en septiembre?",
		"intencion": "conteo",
		"medida": "piezas",
		"dimensiones": [],
		"filtros": [],
		"periodo": {"tipo": "mes", "texto": "septiembre"},
		"agrupacion": [],
		"comparacion": None,
		"aclaracion": None,
	}
	base.update(cambios)
	return base


INFO = {
	"proveedor": "falso",
	"modelo": "modelo-falso",
	"tokens_entrada": 10,
	"tokens_salida": 20,
	"latencia_ms": 100,
	"costo_estimado_usd": 0.0,
	"es_fallback": False,
	"motivo_fallback": "",
}


def _tool_call(nombre, argumentos, id_="call_1"):
	return {
		"id": id_,
		"tipo": "function",
		"function": {
			"name": nombre,
			"arguments": json.dumps(argumentos, ensure_ascii=False),
		},
	}


def _mensaje_tools(*llamadas):
	# La forma que devuelve el adapter: tool_calls como dicts estilo OpenAI.
	return {
		"texto": "",
		"tool_calls": [
			{
				"id": llamada["id"],
				"type": "function",
				"function": llamada["function"],
			}
			for llamada in llamadas
		],
	}


def _mensaje_responder(argumentos, id_="call_r"):
	llamada = _tool_call("responder", argumentos, id_)
	return {
		"texto": "",
		"tool_calls": [
			{
				"id": llamada["id"],
				"type": "function",
				"function": llamada["function"],
			}
		],
	}


class _Respuesta:
	def __init__(self, data, status=200):
		self._data = data
		self.status_code = status
		self.text = json.dumps(data, ensure_ascii=False)

	def json(self):
		return self._data


def _settings_adapter():
	return frappe._dict(
		{
			"timeout_llm": 120,
			"max_tokens_respuesta": 4000,
			"max_limit": 500,
			"proveedor_defecto": "Automático",
			"objetivo_efectividad": 75,
			"get_password": lambda k: "ZENKEY",
		}
	)


class TestAdapterHerramientas(FrappeTestCase):
	@patch.object(llm_factory.requests, "post")
	def test_chat_con_herramientas_envia_tools_y_parsea_tool_calls(self, mock_post):
		mock_post.return_value = _Respuesta(
			{
				"choices": [
					{
						"finish_reason": "tool_calls",
						"message": {
							"content": None,
							"tool_calls": [
								{
									"id": "call_1",
									"type": "function",
									"function": {
										"name": "listar_esquema",
										"arguments": '{"x": 1}',
									},
								}
							],
						},
					}
				],
				"usage": {"prompt_tokens": 100, "completion_tokens": 10},
			}
		)
		with patch.object(llm_factory.frappe, "get_cached_doc", return_value=_settings_adapter()):
			adapter = llm_factory._adaptador(
				frappe._dict(
					{
						"nombre": "Zen",
						"modo": "Opencode API",
						"modelo": "deepseek-v4.1-flash",
						"costo_entrada_1k": 0.3,
						"costo_salida_1k": 1.2,
					}
				)
			)
			mensaje, uso, latencia, costo = adapter.chat_con_herramientas(
				[{"role": "user", "content": "hola"}],
				tools=[{"type": "function", "function": {"name": "listar_esquema"}}],
				tool_choice="auto",
			)
		self.assertEqual(mensaje["texto"], "")
		self.assertEqual(len(mensaje["tool_calls"]), 1)
		self.assertEqual(mensaje["tool_calls"][0]["function"]["name"], "listar_esquema")
		self.assertEqual(mensaje["tool_calls"][0]["function"]["arguments"], '{"x": 1}')
		self.assertEqual(uso, {"entrada": 100, "salida": 10})
		self.assertGreater(costo, 0)
		enviado = mock_post.call_args.kwargs["json"]
		self.assertIn("tools", enviado)
		self.assertEqual(enviado["tool_choice"], "auto")
		self.assertNotIn("response_format", enviado)

	@patch.object(llm_factory.requests, "post")
	def test_chat_con_herramientas_sin_tool_calls_devuelve_texto(self, mock_post):
		mock_post.return_value = _Respuesta(
			{
				"choices": [
					{
						"finish_reason": "stop",
						"message": {"content": '{"canal": "fuera_de_alcance"}'},
					}
				],
				"usage": {"prompt_tokens": 5, "completion_tokens": 2},
			}
		)
		with patch.object(llm_factory.frappe, "get_cached_doc", return_value=_settings_adapter()):
			adapter = llm_factory.OpenAICompatibleAdapter("p", "http://x", "k", "m")
			mensaje, uso, _, _ = adapter.chat_con_herramientas(
				[{"role": "user", "content": "hola"}]
			)
		self.assertEqual(mensaje["tool_calls"], [])
		self.assertEqual(mensaje["texto"], '{"canal": "fuera_de_alcance"}')

	@patch.object(llm_factory.requests, "post")
	def test_chat_con_herramientas_error_http(self, mock_post):
		mock_post.return_value = _Respuesta({}, status=500)
		with patch.object(llm_factory.frappe, "get_cached_doc", return_value=_settings_adapter()):
			adapter = llm_factory.OpenAICompatibleAdapter("p", "http://x", "k", "m")
			with self.assertRaises(llm_factory.LLMProviderError):
				adapter.chat_con_herramientas([{"role": "user", "content": "hola"}])

	@patch.object(llm_factory.requests, "post")
	def test_chat_normal_sigue_devolviendo_texto(self, mock_post):
		mock_post.return_value = _Respuesta(
			{
				"choices": [{"message": {"content": '{"a": 1}'}}],
				"usage": {"prompt_tokens": 1, "completion_tokens": 1},
			}
		)
		with patch.object(llm_factory.frappe, "get_cached_doc", return_value=_settings_adapter()):
			adapter = llm_factory.OpenAICompatibleAdapter("p", "http://x", "k", "m")
			texto, _, _, _ = adapter.chat([{"role": "user", "content": "hola"}], json_mode=True)
		self.assertEqual(texto, '{"a": 1}')


class TestHerramientasAgente(FrappeTestCase):
	def test_listar_esquema_expone_doctypes_y_conceptos(self):
		with patch.object(agente, "_ajustes", return_value=frappe._dict(max_limit=500)):
			res = agente.herramienta_listar_esquema()
		self.assertTrue(res["ok"])
		self.assertIn("Pieza", res["doctypes"])
		self.assertIn("Recoleccion", res["doctypes"])
		self.assertIn("Taller", res["doctypes"])
		self.assertIn("plaza", res["conceptos"])
		self.assertIn("efectividad", res["medidas"])
		self.assertEqual(res["max_limit"], 500)
		self.assertIn("taller_asignado", res["campos_por_concepto"]["Pieza"].values())

	def test_buscar_catalogo_confirma_valor_real_y_sugiere(self):
		catalogos = {
			"id_plaza": ["CDMX", "GDL"],
			"taller_asignado": ["CELLINI"],
			"marca": ["NISSAN"],
			"tipo": ["VERSA"],
			"estadolocalidad": ["Jalisco"],
			"tipo_carga_map": {"Agencia": "11"},
		}
		with patch.object(api, "_catalogos_de_valores", return_value=catalogos), \
			patch.object(api, "_catalogo_existe", return_value="Sí, la plaza CDMX existe."), \
			patch.object(api, "_valor_en_catalogo", return_value=(False, [], [])):
			res = agente.herramienta_buscar_catalogo({"concepto": "plaza", "texto": "CDMX"})
			otro = agente.herramienta_buscar_catalogo({"concepto": "plazas", "texto": "GDLX"})
		self.assertTrue(res["ok"])
		self.assertTrue(res["existe"])
		self.assertIn("CDMX", res["coincidencias"])
		self.assertTrue(otro["ok"])
		self.assertFalse(otro["existe"])
		self.assertIn("GDL", otro["coincidencias"])
		invalido = agente.herramienta_buscar_catalogo({"concepto": "inventado"})
		self.assertFalse(invalido["ok"])

	def test_buscar_catalogo_devuelve_equivalente_regional(self):
		with patch.object(agente, "_catalogo_valores", return_value=["MTY", "GDL"]), \
			patch.object(api, "_catalogo_existe", return_value="No hay una plaza llamada Monterrey; la plaza que corresponde es MTY."), \
			patch.object(api, "_valor_en_catalogo", return_value=(False, [], [("MTY", 5)])):
			res = agente.herramienta_buscar_catalogo({"concepto": "plaza", "texto": "Monterrey"})
		self.assertTrue(res["ok"])
		self.assertFalse(res["existe"])
		self.assertEqual(res["equivalentes"], ["MTY"])
		self.assertEqual(res["equivalente"], "MTY")
		self.assertIn("MTY", res["coincidencias"])
		self.assertIn("Monterrey", res["mensaje"])

	def test_validar_spec_normaliza_y_expone_error(self):
		ok = agente.herramienta_validar_spec({"spec": _spec()})
		self.assertTrue(ok["ok"])
		self.assertEqual(ok["spec"]["doctype"], "Pieza")
		malo = agente.herramienta_validar_spec({"spec": {"doctype": "Inventado"}})
		self.assertFalse(malo["ok"])
		self.assertIn("DocType", malo["error"])

	def test_ejecutar_consulta_impone_alcance_y_tope(self):
		ctx = agente.ContextoAgente(
			"cuantas piezas",
			user="Administrator",
			alcance="6",
			max_consultas=1,
			max_pasos=3,
			presupuesto_seg=30,
			max_tokens=1000,
		)
		resultado_falso = {
			"columnas": ["piezas"],
			"filas": [[1]],
			"cobertura": {},
		}
		with patch(
			"fc_molduplastic_frappe_ia.molduplastic_ia.query_executor.ejecutar",
			return_value=resultado_falso,
		) as ejecutar:
			primera = agente.herramienta_ejecutar_consulta(
				ctx, {"spec": _spec(), "aseguradora": "OTRA", "user": "otro"}
			)
			segunda = agente.herramienta_ejecutar_consulta(ctx, {"spec": _spec()})
		self.assertTrue(primera["ok"])
		self.assertEqual(primera["filas"], [[1]])
		self.assertFalse(segunda["ok"])
		self.assertIn("máximo", segunda["error"])
		_, kwargs = ejecutar.call_args
		self.assertEqual(kwargs["user"], "Administrator")
		self.assertEqual(kwargs["alcance"], "6")
		self.assertEqual(ejecutar.call_count, 1)

	def test_ejecutar_consulta_devuelve_spec_invalida_sin_romper(self):
		ctx = agente.ContextoAgente(
			"x", user="Administrator", max_consultas=2, max_pasos=3,
			presupuesto_seg=30, max_tokens=1000,
		)
		with patch(
			"fc_molduplastic_frappe_ia.molduplastic_ia.query_executor.ejecutar",
			side_effect=SpecInvalida("campo malo"),
		):
			res = agente.herramienta_ejecutar_consulta(ctx, {"spec": _spec()})
		self.assertFalse(res["ok"])
		self.assertIn("campo malo", res["error"])

	def test_definir_termino_usa_medidas_glosario_y_ayuda(self):
		settings = frappe._dict(
			glosario=[
				frappe._dict(
					estado="Validado",
					termino="meta de efectividad",
					definicion="Objetivo configurado para la tasa.",
					umbral="75%",
					causas="",
					accion="",
				),
				frappe._dict(
					estado="Borrador",
					termino="meta de efectividad",
					definicion="No debe usarse.",
				),
			]
		)
		with patch.object(agente, "_ajustes", return_value=settings):
			medida = agente.herramienta_definir_termino({"termino": "efectividad"})
			glosario = agente.herramienta_definir_termino({"termino": "meta de efectividad"})
			ayuda = agente.herramienta_definir_termino({"termino": "CDR"})
		self.assertTrue(medida["ok"])
		self.assertTrue(any(c["fuente"] == "medida" for c in medida["coincidencias"]))
		entrada_glosario = next(
			c for c in glosario["coincidencias"] if c["fuente"] == "glosario"
		)
		self.assertEqual(entrada_glosario["definicion"], "Objetivo configurado para la tasa.")
		self.assertEqual(entrada_glosario["umbral"], "75%")
		self.assertTrue(ayuda["coincidencias"])
		self.assertFalse(agente.herramienta_definir_termino({"termino": ""})["ok"])
		abierta = agente.herramienta_definir_termino({"termino": "exportar reporte"})
		self.assertTrue(any(c["clave"] == "ayuda_app" for c in abierta["coincidencias"]))

	def test_prompt_sistema_incluye_reglas_de_agente(self):
		texto = agente._prompt_sistema("hola", "general")
		self.assertIn("herramienta `responder`", texto)
		self.assertIn("REGLAS DE QUERY SPEC", texto)
		self.assertIn("REGLAS DE INTERPRETACIÓN", texto)

	def test_contexto_conversacion_resume_sin_tabla_gigante(self):
		ctx = agente.ContextoAgente("y por taller?", max_consultas=1, max_pasos=2,
			presupuesto_seg=30, max_tokens=1000)
		ctx.contexto_previo = {
			"pregunta": "¿cuántas piezas ingresaron en septiembre?",
			"spec": {"doctype": "Pieza", "filters": {"marca": ["=", "NISSAN"]},
					"aggregations": [{"alias": "piezas"}], "fields": [f"c{i}" for i in range(100)]},
			"tabla": {"filas": [[i] for i in range(500)]},
			"respuesta_anterior": "x" * 1000,
		}
		ctx.historial = [{"pregunta": "p", "respuesta": "r"}]
		res = agente.herramienta_contexto_conversacion(ctx)
		self.assertTrue(res["ok"])
		self.assertEqual(res["contexto"]["pregunta"], "¿cuántas piezas ingresaron en septiembre?")
		self.assertIn("filters", res["contexto"]["spec"])
		self.assertNotIn("tabla", res["contexto"])
		self.assertLessEqual(len(res["contexto"]["respuesta_anterior"]), 600)


class TestBucleAgente(FrappeTestCase):
	def _contexto(self, **cambios):
		base = dict(
			user="Administrator",
			alcance=None,
			max_consultas=3,
			max_pasos=6,
			presupuesto_seg=60,
			max_tokens=20000,
		)
		base.update(cambios)
		return agente.ContextoAgente("¿cuántas piezas ingresaron en septiembre?", **base)

	def test_bucle_llama_herramienta_y_termina_con_responder(self):
		secuencia = [
			(_mensaje_tools(_tool_call("buscar_catalogo", {"concepto": "plaza", "texto": "CDMX"})), dict(INFO)),
			(_mensaje_responder({"canal": "datos", "spec": _spec(), "interpretacion": _interp()}), dict(INFO)),
		]
		capturado = []

		def llamar(mensajes, herramientas, ruta, timeout, pregunta):
			capturado.append((copy.deepcopy(mensajes), herramientas))
			return secuencia.pop(0)

		with patch.object(agente, "_prompt_sistema", return_value="SISTEMA"), \
			patch.object(agente, "_llamar_modelo", side_effect=llamar), \
			patch.object(agente, "_ajustes", return_value=frappe._dict()), \
			patch.object(agente, "ejecutar_herramienta", return_value={"ok": True, "coincidencias": ["CDMX"]}) as herramienta:
			resultado, info = agente.ejecutar(
				"¿cuántas piezas ingresaron en septiembre?",
				user="Administrator",
			)
		self.assertEqual(resultado["canal"], "datos")
		self.assertEqual(resultado["spec"]["doctype"], "Pieza")
		self.assertEqual(resultado["interpretacion"]["medida"], "piezas")
		self.assertEqual(info["tokens_entrada"], 20)
		self.assertEqual(info["tokens_salida"], 40)
		self.assertEqual(len(info["pasos"]), 2)
		self.assertEqual(info["pasos"][0]["herramientas"], ["buscar_catalogo"])
		self.assertEqual(info["pasos"][1]["herramientas"], ["responder"])
		self.assertEqual(herramienta.call_count, 1)
		self.assertEqual(len(capturado), 2)
		segundo_mensaje = capturado[1][0]
		self.assertEqual(segundo_mensaje[-2]["role"], "assistant")
		self.assertEqual(segundo_mensaje[-1]["role"], "tool")
		self.assertIn("CDMX", segundo_mensaje[-1]["content"])
		herramientas_enviadas = capturado[0][1]
		nombres = [h["function"]["name"] for h in herramientas_enviadas]
		self.assertIn("responder", nombres)
		self.assertIn("buscar_catalogo", nombres)
		self.assertIn("ejecutar_consulta", nombres)

	def test_responder_invalido_devuelve_error_y_el_agente_corrige(self):
		secuencia = [
			(_mensaje_responder({"canal": "datos", "spec": _spec()}), dict(INFO)),
			(_mensaje_responder({"canal": "datos", "spec": _spec(), "interpretacion": _interp()}), dict(INFO)),
		]
		capturado = []

		def llamar(mensajes, herramientas, ruta, timeout, pregunta):
			capturado.append(copy.deepcopy(mensajes))
			return secuencia.pop(0)

		with patch.object(agente, "_prompt_sistema", return_value="SISTEMA"), \
			patch.object(agente, "_llamar_modelo", side_effect=llamar), \
			patch.object(agente, "_ajustes", return_value=frappe._dict()):
			resultado, info = agente.ejecutar("¿cuántas piezas?", user="Administrator")
		self.assertEqual(resultado["canal"], "datos")
		self.assertEqual(len(capturado), 2)
		mensajes = capturado[1]
		self.assertEqual(mensajes[-1]["role"], "tool")
		self.assertEqual(mensajes[-1]["name"], "responder")
		self.assertIn("interpretacion inválida", mensajes[-1]["content"])
		self.assertIn("error", json.loads(mensajes[-1]["content"]))

	def test_argumentos_json_invalidos_se_reportan_al_modelo(self):
		malo = {
			"texto": "",
			"tool_calls": [
				{
					"id": "call_malo",
					"type": "function",
					"function": {"name": "listar_esquema", "arguments": "{no json"},
				}
			],
		}
		secuencia = [
			(malo, dict(INFO)),
			(_mensaje_responder({"canal": "fuera_de_alcance"}), dict(INFO)),
		]
		capturado = []

		def llamar(mensajes, herramientas, ruta, timeout, pregunta):
			capturado.append(copy.deepcopy(mensajes))
			return secuencia.pop(0)

		with patch.object(agente, "_prompt_sistema", return_value="SISTEMA"), \
			patch.object(agente, "_llamar_modelo", side_effect=llamar), \
			patch.object(agente, "_ajustes", return_value=frappe._dict()):
			resultado, _ = agente.ejecutar("tema ajeno", user="Administrator")
		self.assertEqual(resultado["canal"], "fuera_de_alcance")
		mensajes = capturado[1]
		self.assertIn("no son JSON válido", mensajes[-1]["content"])

	def test_canal_conocimiento_usa_respuesta_controlada(self):
		secuencia = [
			(
				_mensaje_responder(
					{
						"canal": "conocimiento",
						"respuesta": "borrador del agente",
					}
				),
				dict(INFO),
			)
		]
		info_ctrl = dict(INFO)
		info_ctrl.update({"tokens_entrada": 30, "tokens_salida": 40})
		with patch.object(agente, "_prompt_sistema", return_value="SISTEMA"), \
			patch.object(agente, "_llamar_modelo", side_effect=secuencia), \
			patch.object(agente, "_ajustes", return_value=frappe._dict()), \
			patch.object(
				agente._conocimiento, "responder",
				return_value=("La efectividad es recolectadas sobre ingresadas.", info_ctrl),
			) as responder:
			resultado, info = agente.ejecutar("¿qué es la efectividad?", user="Administrator")
		self.assertEqual(resultado["canal"], "conocimiento")
		self.assertIn("recolectadas", resultado["respuesta"])
		self.assertNotIn("borrador", resultado["respuesta"])
		self.assertEqual(info["canal"], "conocimiento")
		self.assertEqual(info["tokens_entrada"], 40)
		self.assertEqual(info["tokens_salida"], 60)
		self.assertEqual(responder.call_count, 1)
		self.assertTrue(info["pasos"][-1].get("conocimiento_controlado"))

	def test_conocimiento_rechaza_pregunta_de_datos_y_el_agente_corrige(self):
		secuencia = [
			(
				_mensaje_responder(
					{"canal": "conocimiento", "respuesta": "Son 5,434 piezas."}
				),
				dict(INFO),
			),
			(
				_mensaje_responder(
					{"canal": "datos", "spec": _spec(), "interpretacion": _interp()}
				),
				dict(INFO),
			),
		]
		capturado = []

		def llamar(mensajes, herramientas, ruta, timeout, pregunta):
			capturado.append(copy.deepcopy(mensajes))
			return secuencia.pop(0)

		with patch.object(agente, "_prompt_sistema", return_value="SISTEMA"), \
			patch.object(agente, "_llamar_modelo", side_effect=llamar), \
			patch.object(agente, "_ajustes", return_value=frappe._dict()), \
			patch.object(agente._conocimiento, "responder") as responder:
			resultado, _ = agente.ejecutar(
				"¿cuántas piezas ingresaron en septiembre?", user="Administrator"
			)
		self.assertEqual(resultado["canal"], "datos")
		responder.assert_not_called()
		self.assertEqual(len(capturado), 2)
		self.assertIn("pide datos", capturado[1][-1]["content"])
		self.assertIn("canal datos", capturado[1][-1]["content"])

	def test_canal_aclarar_y_fuera_de_alcance(self):
		aclaracion = {
			"pregunta": "¿A qué te refieres con «entrega»?",
			"opciones": ["Efectividad de entrega", "Piezas entregadas"],
		}
		secuencia = [
			(
				_mensaje_responder(
					{
						"canal": "aclarar",
						"interpretacion": _interp(
							alcance="aclaracion", aclaracion=aclaracion
						),
					}
				),
				dict(INFO),
			)
		]
		with patch.object(agente, "_prompt_sistema", return_value="SISTEMA"), \
			patch.object(agente, "_llamar_modelo", side_effect=secuencia), \
			patch.object(agente, "_ajustes", return_value=frappe._dict()):
			resultado, _ = agente.ejecutar("efectividad de entrega", user="Administrator")
		self.assertEqual(resultado["canal"], "aclarar")
		self.assertEqual(len(resultado["aclaracion"]["opciones"]), 2)
		with patch.object(agente, "_prompt_sistema", return_value="SISTEMA"), \
			patch.object(agente, "_llamar_modelo", return_value=(_mensaje_responder({"canal": "fuera_de_alcance"}), dict(INFO))), \
			patch.object(agente, "_ajustes", return_value=frappe._dict()):
			fuera, _ = agente.ejecutar("dame la contraseña del admin", user="Administrator")
		self.assertEqual(fuera["canal"], "fuera_de_alcance")

	def test_corta_por_max_pasos(self):
		respuesta = (_mensaje_tools(_tool_call("listar_esquema", {}, id_="c1")), dict(INFO))
		with patch.object(agente, "_prompt_sistema", return_value="SISTEMA"), \
			patch.object(agente, "_llamar_modelo", return_value=respuesta) as llamar, \
			patch.object(agente, "_ajustes", return_value=frappe._dict()), \
			patch.object(agente, "ejecutar_herramienta", return_value={"ok": True}):
			with self.assertRaises(llm_factory.LLMProviderError):
				agente.ejecutar(
					"cuantas piezas",
					user="Administrator",
					max_pasos=2,
					max_consultas=5,
					presupuesto_seg=60,
					max_tokens=1000,
				)
		self.assertEqual(llamar.call_count, 2)

	def test_presupuesto_agotado_devuelve_respuesta_parcial(self):
		with patch.object(agente, "_prompt_sistema", return_value="SISTEMA"), \
			patch.object(agente, "_ajustes", return_value=frappe._dict()), \
			patch.object(agente, "_llamar_modelo") as llamar:
			resultado, info = agente.ejecutar(
				"cuantas piezas",
				user="Administrator",
				deadline=time.monotonic() - 1,
			)
		self.assertTrue(resultado.get("parcial"))
		self.assertEqual(resultado.get("canal"), "conocimiento")
		self.assertIn("presupuesto", resultado.get("respuesta", "").lower())
		self.assertTrue(info.get("parcial"))
		llamar.assert_not_called()

	def test_canal_compuesto_valida_y_termina_en_el_bucle(self):
		consultas = [
			{"titulo": "Bloque A", "spec": _spec(), "interpretacion": _interp()},
			{
				"titulo": "Bloque B",
				"spec": _spec(),
				"interpretacion": _interp(pregunta_interpretada="piezas por taller en septiembre", agrupacion=["taller"]),
			},
		]
		secuencia = [
			(_mensaje_responder({"canal": "compuesto", "consultas": consultas}), dict(INFO))
		]
		with patch.object(agente, "_prompt_sistema", return_value="SISTEMA"), \
			patch.object(agente, "_llamar_modelo", side_effect=secuencia), \
			patch.object(agente, "_ajustes", return_value=frappe._dict()), \
			patch.object(agente._conocimiento, "responder") as responder:
			resultado, info = agente.ejecutar(
				"compara piezas por estado y por taller en septiembre",
				user="Administrator",
			)
		self.assertEqual(resultado["canal"], "compuesto")
		self.assertEqual(len(resultado["consultas"]), 2)
		self.assertEqual(resultado["consultas"][0]["titulo"], "Bloque A")
		self.assertEqual(resultado["consultas"][1]["spec"]["doctype"], "Pieza")
		self.assertEqual(resultado["interpretacion"]["medida"], "piezas")
		self.assertEqual(info["canal"], "compuesto")
		responder.assert_not_called()

	def test_validacion_compuesta_exige_entre_dos_y_tres_y_cada_spec_valido(self):
		ctx = agente.ContextoAgente(
			"pregunta compuesta", user="Administrator", max_consultas=3,
			max_pasos=2, presupuesto_seg=30, max_tokens=1000,
		)
		item = {"titulo": "A", "spec": _spec(), "interpretacion": _interp()}
		uno, error = agente._validar_respuesta_final(
			{"canal": "compuesto", "consultas": [item]}, ctx
		)
		self.assertIsNone(uno)
		self.assertIn("entre 2 y 3", error)
		cuatro, error = agente._validar_respuesta_final(
			{"canal": "compuesto", "consultas": [item] * 4}, ctx
		)
		self.assertIsNone(cuatro)
		self.assertIn("entre 2 y 3", error)
		valido, error = agente._validar_respuesta_final(
			{"canal": "compuesto", "consultas": [item, dict(item, titulo="B")]}, ctx
		)
		self.assertIsNone(error)
		self.assertEqual(valido["canal"], "compuesto")
		self.assertEqual(len(valido["consultas"]), 2)
		malo, error = agente._validar_respuesta_final(
			{
				"canal": "compuesto",
				"consultas": [item, {"titulo": "B", "spec": {"doctype": "Inventado"}, "interpretacion": _interp()}],
			},
			ctx,
		)
		self.assertIsNone(malo)
		self.assertIn("Consulta 2", error)
		sin_interp, error = agente._validar_respuesta_final(
			{"canal": "compuesto", "consultas": [item, {"titulo": "B", "spec": _spec()}]},
			ctx,
		)
		self.assertIsNone(sin_interp)
		self.assertIn("Consulta 2", error)

	def test_contenido_json_sin_tool_calls_se_acepta_como_respuesta_final(self):
		mensaje = {
			"texto": json.dumps(
				{"canal": "conocimiento", "respuesta": "Hola, ¿en qué te ayudo?"},
				ensure_ascii=False,
			),
			"tool_calls": [],
		}
		with patch.object(agente, "_prompt_sistema", return_value="SISTEMA"), \
			patch.object(agente, "_llamar_modelo", return_value=(mensaje, dict(INFO))), \
			patch.object(agente, "_ajustes", return_value=frappe._dict()), \
			patch.object(
				agente._conocimiento, "responder",
				return_value=("Hola, ¿en qué te ayudo?", dict(INFO)),
			):
			resultado, _ = agente.ejecutar("hola", user="Administrator")
		self.assertEqual(resultado["canal"], "conocimiento")
		self.assertIn("Hola", resultado["respuesta"])


class TestAskModoAgente(FrappeTestCase):
	def setUp(self):
		frappe.set_user("Administrator")

	def _ask(self, resultado_agente, info_extra=None, pregunta="¿cuántas piezas ingresaron en septiembre?", sugerencia_modo=None):
		info = dict(INFO)
		info["interpretacion"] = resultado_agente.get("interpretacion")
		info["aclaracion"] = resultado_agente.get("aclaracion")
		info["canal"] = resultado_agente.get("canal")
		info.update(info_extra or {})
		with patch.object(api, "_modo_agente_habilitado", return_value=True), \
			patch.object(api._agente, "ejecutar", return_value=(resultado_agente, info)) as agente_ejecutar, \
			patch.object(api, "generate_spec") as generar, \
			patch.object(api, "_spec_sin_modelo") as deterministico, \
			patch.object(
				api, "ejecutar",
				return_value={"columnas": ["piezas"], "filas": [[1]], "cobertura": {}},
			) as ejecutar, \
			patch.object(api, "explain", return_value=("Listo.", dict(info))) as explain, \
			patch.object(api, "_analisis_completo", return_value=None), \
			patch.object(api, "_registrar_pregunta_no_entendida"):
			res = api.ask(
				pregunta, universo="TODAS", sugerencia_modo=sugerencia_modo
			)
		return res, agente_ejecutar, generar, deterministico, ejecutar, explain

	def test_canal_datos_pasa_por_el_agente_y_por_el_ejecutor(self):
		datos = {"canal": "datos", "spec": _spec(), "interpretacion": interpretacion.normalizar(_interp())}
		res, agente_ejecutar, generar, deterministico, ejecutar, explain = self._ask(datos)
		self.assertTrue(res.get("ok"), res)
		agente_ejecutar.assert_called_once()
		self.assertEqual(agente_ejecutar.call_args.kwargs.get("user"), "Administrator")
		self.assertEqual(agente_ejecutar.call_args.kwargs.get("alcance"), "TODAS")
		generar.assert_not_called()
		deterministico.assert_not_called()
		ejecutar.assert_called_once()
		explain.assert_called_once()
		self.assertEqual(
			res["pregunta_interpretada"], "¿cuántas piezas ingresaron en septiembre?"
		)
		self.assertEqual(res["interpretacion"]["medida"], "piezas")
		datos_guardados = frappe.get_doc("IA Mensaje", res["mensaje_id"]).datos_json
		self.assertIn("interpretacion", datos_guardados)
		self.assertIn("cuántas piezas ingresaron", datos_guardados)

	def test_canal_conocimiento_responde_sin_consultar(self):
		datos = {
			"canal": "conocimiento",
			"respuesta": "La efectividad es recolectadas sobre ingresadas.",
			"interpretacion": None,
		}
		res, _, generar, deterministico, ejecutar, explain = self._ask(
			datos, pregunta="explícame en general cómo se comporta la recolección"
		)
		self.assertTrue(res.get("ok"), res)
		self.assertEqual(res["respuesta"], "La efectividad es recolectadas sobre ingresadas.")
		self.assertEqual(res["intencion"], "conocimiento")
		self.assertTrue(res.get("sin_consulta"))
		self.assertIsNone(res["columnas"])
		generar.assert_not_called()
		deterministico.assert_not_called()
		ejecutar.assert_not_called()
		explain.assert_not_called()

	def test_canal_aclarar_no_consulta(self):
		aclaracion = interpretacion.aclaracion(
			{
				"pregunta": "¿A qué te refieres con «entrega»?",
				"opciones": ["Efectividad de entrega", "Piezas entregadas"],
			}
		)
		interp = interpretacion.normalizar(
			_interp(
				alcance="aclaracion",
				pregunta_interpretada="¿cuántas piezas ingresaron en septiembre?",
				aclaracion=aclaracion,
			)
		)
		datos = {"canal": "aclarar", "aclaracion": aclaracion, "interpretacion": interp}
		res, _, generar, _, ejecutar, explain = self._ask(datos)
		self.assertTrue(res.get("ok"), res)
		self.assertIn("¿A qué te refieres", res["respuesta"])
		self.assertEqual(res["sugerencias_modo"], "Aclaración")
		self.assertEqual(len(res["preguntas_sugeridas"]), 2)
		generar.assert_not_called()
		ejecutar.assert_not_called()
		explain.assert_not_called()

	def test_canal_fuera_de_alcance_responde_mensaje_de_alcance(self):
		datos = {"canal": "fuera_de_alcance", "interpretacion": None}
		res, _, generar, _, ejecutar, _ = self._ask(datos, pregunta="quién ganó el mundial")
		self.assertTrue(res.get("ok"), res)
		self.assertTrue(res.get("fuera_de_alcance"))
		self.assertIn("fuera de mi alcance", res["mensaje"])
		generar.assert_not_called()
		ejecutar.assert_not_called()

	def test_supuestos_de_la_interpretacion_se_muestran_en_la_respuesta(self):
		datos = {
			"canal": "datos",
			"spec": _spec(),
			"interpretacion": interpretacion.normalizar(
				_interp(
					supuestos=[
						"Asumí el mes en curso",
						"Interpreté 'entrega' como recolección",
					]
				)
			),
		}
		res, _, _, _, ejecutar, _ = self._ask(datos)
		self.assertTrue(res.get("ok"), res)
		# El período lo fija el selector, no un supuesto del modelo.
		self.assertEqual(
			res.get("supuestos"), ["Interpreté 'entrega' como recolección"]
		)
		self.assertIn("**Supuestos**", res["respuesta"])
		self.assertNotIn("Asumí el mes en curso", res["respuesta"])
		self.assertIn(
			"Interpreté 'entrega' como recolección", res["metodologia"]["supuestos"]
		)
		self.assertNotIn(
			"Asumí el mes en curso", res["metodologia"]["supuestos"]
		)
		ejecutar.assert_called_once()

	def test_alternativas_se_exponen_y_se_ofrecen_como_sugerencias(self):
		alternativa = {
			"etiqueta": "Piezas recolectadas",
			"motivo": "«entrega» puede ser el volumen recolectado",
			"pregunta_interpretada": "¿cuántas piezas se recolectaron en septiembre?",
			"intencion": "conteo",
			"medida": "recolectadas",
			"periodo": {"tipo": "mes", "texto": "septiembre"},
		}
		datos = {
			"canal": "datos",
			"spec": _spec(),
			"interpretacion": interpretacion.normalizar(
				_interp(alternativas=[alternativa])
			),
		}
		res, _, _, _, _, _ = self._ask(datos)
		self.assertTrue(res.get("ok"), res)
		self.assertEqual(len(res.get("alternativas")), 1)
		self.assertEqual(res["alternativas"][0]["etiqueta"], "Piezas recolectadas")
		self.assertIn(
			"¿cuántas piezas se recolectaron en septiembre?",
			res.get("preguntas_sugeridas") or [],
		)

	def test_valor_de_catalogo_inexistente_avisa_sin_ejecutar_en_modo_agente(self):
		datos = {
			"canal": "datos",
			"spec": _spec(),
			"interpretacion": interpretacion.normalizar(
				_interp(
					filtros=[{"concepto": "plaza", "valor": "ZZZ"}],
					medida="piezas",
				)
			),
		}
		res, _, generar, _, ejecutar, explain = self._ask(datos)
		self.assertTrue(res.get("ok"), res)
		self.assertTrue(res.get("sin_consulta"))
		self.assertIn("no encontré la plaza", res["respuesta"].lower())
		self.assertIn("zzz", res["respuesta"].lower())
		generar.assert_not_called()
		ejecutar.assert_not_called()
		explain.assert_not_called()

	def test_opcion_de_aclaracion_reejecuta_el_flujo_en_modo_agente(self):
		datos = {
			"canal": "datos",
			"spec": _spec(),
			"interpretacion": interpretacion.normalizar(_interp()),
		}
		res, agente_ejecutar, generar, _, ejecutar, _ = self._ask(
			datos, sugerencia_modo="Aclaración"
		)
		self.assertTrue(res.get("ok"), res)
		self.assertNotEqual(res.get("sugerencias_modo"), "Aclaración")
		agente_ejecutar.assert_called_once()
		generar.assert_not_called()
		ejecutar.assert_called_once()

	def test_consulta_compuesta_ejecuta_bloques_y_guarda_consultas(self):
		consulta_1 = {
			"titulo": "Piezas por estado",
			"spec": _spec(),
			"interpretacion": interpretacion.normalizar(
				_interp(
					pregunta_interpretada="piezas por estado en septiembre",
					intencion="conteo_agrupado",
					agrupacion=["estado"],
					supuestos=["Interpreté 'entrega' como recolección"],
				)
			),
		}
		consulta_2 = {
			"titulo": "Piezas por taller",
			"spec": _spec(),
			"interpretacion": interpretacion.normalizar(
				_interp(
					pregunta_interpretada="piezas por taller en septiembre",
					intencion="conteo_agrupado",
					agrupacion=["taller"],
				)
			),
		}
		datos = {"canal": "compuesto", "consultas": [consulta_1, consulta_2]}
		info = dict(INFO)
		info["canal"] = "compuesto"
		info["interpretacion"] = consulta_1["interpretacion"]
		resultados = [
			{"columnas": ["estadolocalidad", "piezas"], "filas": [["Jalisco", 100]], "cobertura": {}},
			{"columnas": ["taller_asignado", "piezas"], "filas": [["CELLINI", 12]], "cobertura": {}},
		]
		with patch.object(api, "_modo_agente_habilitado", return_value=True), \
			patch.object(api, "_aclaracion_necesaria", return_value=None), \
			patch.object(api._agente, "ejecutar", return_value=(datos, info)), \
			patch.object(api, "generate_spec") as generar, \
			patch.object(api, "_spec_sin_modelo") as deterministico, \
			patch.object(api, "ejecutar", side_effect=resultados) as ejecutar, \
			patch.object(api, "explain") as explain, \
			patch.object(api, "_analisis_completo", return_value=None), \
			patch.object(api, "_registrar_pregunta_no_entendida"):
			res = api.ask(
				"¿por qué bajó la recolección en GDL y quién concentra las no entregadas?",
				universo="TODAS",
			)
		self.assertTrue(res.get("ok"), res)
		self.assertEqual(len(res["bloques"]), 2)
		self.assertEqual(res["bloques"][0]["titulo"], "Piezas por estado")
		self.assertEqual(res["bloques"][1]["titulo"], "Piezas por taller")
		self.assertEqual(res["bloques"][0]["columnas"], ["Estado", "Piezas"])
		self.assertEqual(res["bloques"][1]["filas"], [["CELLINI", "12"]])
		self.assertEqual(res["columnas"], res["bloques"][0]["columnas"])
		self.assertEqual(res["filas"], res["bloques"][0]["filas"])
		self.assertIn("2 bloques", res["respuesta"])
		self.assertEqual(res["metodologia"]["consulta"]["tipo"], "compuesto")
		self.assertEqual(len(res["metodologia"]["consulta"]["bloques"]), 2)
		self.assertIn(
			"Interpreté 'entrega' como recolección", res["supuestos"]
		)
		self.assertEqual(ejecutar.call_count, 2)
		generar.assert_not_called()
		deterministico.assert_not_called()
		explain.assert_not_called()
		datos_guardados = json.loads(
			frappe.get_doc("IA Mensaje", res["mensaje_id"]).datos_json
		)
		self.assertEqual(len(datos_guardados["bloques"]), 2)
		self.assertEqual(len(datos_guardados["contexto"]["consultas"]), 2)

	def test_consulta_compuesta_corta_si_excede_presupuesto(self):
		datos = {
			"canal": "compuesto",
			"consultas": [
				{"titulo": "A", "spec": _spec(), "interpretacion": interpretacion.normalizar(_interp())},
				{"titulo": "B", "spec": _spec(), "interpretacion": interpretacion.normalizar(_interp())},
			],
		}
		info = dict(INFO)
		with patch.object(api, "_modo_agente_habilitado", return_value=True), \
			patch.object(api._agente, "ejecutar", return_value=(datos, info)), \
			patch.object(api, "generate_spec"), \
			patch.object(api, "_spec_sin_modelo"), \
			patch.object(api, "ejecutar") as ejecutar, \
			patch.object(api.time, "monotonic", side_effect=[0.0, 9999.0]), \
			patch.object(api, "explain"), \
			patch.object(api, "_analisis_completo", return_value=None), \
			patch.object(api, "_registrar_pregunta_no_entendida"):
			res = api.ask("pregunta compuesta", universo="TODAS")
		self.assertFalse(res.get("ok"))
		self.assertIn("presupuesto de tiempo", res.get("mensaje", ""))
		ejecutar.assert_not_called()

	def test_modo_agente_lee_el_ajuste_con_valores_validos(self):
		for valor, esperado in ((1, True), ("1", True), ("true", True), (0, False), ("0", False), (None, False)):
			with patch.object(
				api.frappe, "get_cached_doc", return_value=frappe._dict(modo_agente=valor)
			):
				self.assertEqual(api._modo_agente_habilitado("Administrator"), esperado)
		with patch.object(api.frappe, "get_cached_doc", side_effect=Exception("sin settings")):
			self.assertFalse(api._modo_agente_habilitado("Administrator"))
