"""Fases 3, 4 y 5: recuperación, ambigüedad formal y orquestación por etapas."""

import json
from unittest.mock import patch

import frappe
from frappe.tests.utils import FrappeTestCase

from fc_molduplastic_frappe_ia.molduplastic_ia import (
	ambiguedad,
	api,
	descomposicion,
	interpretacion,
	llm_factory,
	orquestacion,
	prompt_builder,
	recuperador_semantico,
)


def _settings_stub():
	return frappe._dict(
		{
			"timeout_llm": 120,
			"max_tokens_respuesta": 2000,
			"max_limit": 500,
			"proveedor_defecto": "Automático",
			"objetivo_efectividad": 75,
			"get_password": lambda k: "ZENKEY",
		}
	)


def _interp(**cambios):
	base = {
		"alcance": "consulta",
		"pregunta_interpretada": "¿cuántas piezas hay?",
		"intencion": "conteo",
		"medida": "piezas",
		"dimensiones": [],
		"filtros": [],
		"periodo": {"tipo": "seleccion", "texto": ""},
		"agrupacion": [],
		"comparacion": None,
		"aclaracion": None,
	}
	base.update(cambios)
	return interpretacion.normalizar(base)


class TestRecuperadorSemantico(FrappeTestCase):
	def test_recupera_metricas_dimensiones_valores_y_ejemplos(self):
		rec = recuperador_semantico.recuperar(
			"¿cuántas piezas no han sido recolectadas por taller en Yucatán?",
			valores_catalogo={
				"taller_asignado": ["CELLINI", "SAN PABLO"],
				"estadolocalidad": ["Yucatán", "Jalisco"],
			},
		)
		metricas = [m["nombre"] for m in rec["metricas"]]
		self.assertIn("no_recolectadas", metricas)
		dimensiones = [d["campo"] for d in rec["dimensiones"]]
		self.assertIn("taller_asignado", dimensiones)
		valores = {(v["campo"], v["valor"]) for v in rec["valores"]}
		self.assertIn(("estadolocalidad", "Yucatán"), valores)
		self.assertTrue(rec["ejemplos"])
		self.assertTrue(all(e["pregunta"] for e in rec["ejemplos"]))
		self.assertLessEqual(len(rec["ejemplos"]), recuperador_semantico.MAX_EJEMPLOS)

	def test_bloque_prompt_es_compacto_y_trae_definicion(self):
		rec = recuperador_semantico.recuperar(
			"cuántas piezas recuperadas por taller"
		)
		bloque = recuperador_semantico.bloque_prompt(rec)
		self.assertIn("<catalogo_relevante", bloque)
		self.assertIn("</catalogo_relevante>", bloque)
		self.assertIn("recolectadas", bloque)
		self.assertIn("taller_asignado", bloque)
		self.assertIn("Sinónimos/morfología", bloque)
		# No es un volcado del esquema completo ni de todos los catálogos.
		self.assertNotIn("CREATE TABLE", bloque)
		self.assertLess(len(bloque), 5000)
		self.assertEqual(
			recuperador_semantico.resumen(rec)["version"],
			recuperador_semantico.VERSION_RECUPERADOR,
		)

	def test_respetar_catalogo_completo_aunque_el_retriever_no_lo_traiga(self):
		rec = recuperador_semantico.recuperar("piezas de la marca Nissan")
		valores = {(v["campo"], v["valor"]) for v in rec["valores"]}
		self.assertNotIn(("marca", "Nissan"), valores)
		# La validación real no depende del subconjunto recuperado.
		spec = {
			"doctype": "Pieza",
			"fields": [],
			"filters": {"marca": ["=", "NISSAN"]},
			"aggregations": [{"func": "count", "field": "*", "alias": "piezas"}],
			"group_by": [],
			"order_by": [],
			"limit": 1,
		}
		from fc_molduplastic_frappe_ia.molduplastic_ia.validate_spec import validar_spec
		self.assertEqual(validar_spec(spec)["filters"]["marca"], ["=", "NISSAN"])

	def test_llm_factory_inyecta_contexto_y_registra_observabilidad(self):
		capturado = {}

		def fake_fallback(cadena, fn):
			class Adapter:
				nombre = "falso"

				def chat(self, mensajes, **kwargs):
					capturado["prompt"] = mensajes[0]["content"]
					return '{"out_of_scope": true}', {"entrada": 1, "salida": 1}, 1, 0.0

			texto, uso, latencia, costo = fn(Adapter())
			return texto, {
				"proveedor": "falso",
				"modelo": "m",
				"tokens_entrada": uso["entrada"],
				"tokens_salida": uso["salida"],
				"latencia_ms": latencia,
				"costo_estimado_usd": costo,
				"es_fallback": False,
				"motivo_fallback": "",
			}

		with patch.object(llm_factory.frappe, "get_cached_doc", return_value=_settings_stub()), \
			patch.object(llm_factory, "_cadena", return_value=[object()]), \
			patch.object(llm_factory, "_con_fallback", side_effect=fake_fallback), \
			patch.object(llm_factory._observabilidad, "registrar_evento") as evento:
			_spec, info = llm_factory.generate_spec(
				"cuántas piezas no han sido recolectadas por taller"
			)
		self.assertIn("<catalogo_relevante", capturado["prompt"])
		self.assertIn("No recolectadas", capturado["prompt"])
		self.assertIn("recuperacion", info)
		self.assertIn("no_recolectadas", info["recuperacion"]["metricas"])
		self.assertTrue(
			any(
				call.args and call.args[0] == "contexto_recuperado"
				for call in evento.call_args_list
			)
		)


class TestTaxonomiaAmbiguedad(FrappeTestCase):
	def test_taxonomia_completa(self):
		for tipo in (
			"medida_implicita",
			"medida_multiple",
			"dimension_doble_lectura",
			"negacion_dudosa",
			"periodo_relativo_sin_referencia",
			"valor_catalogo_inexistente",
			"valor_catalogo_con_equivalentes",
			"filtro_incompatible_con_medida",
			"referencia_conversacional_ambigua",
		):
			self.assertIn(tipo, ambiguedad.TAXONOMIA, tipo)

	def test_medida_multiple_y_dimension_doble_traen_chips(self):
		pregunta = "¿Cuáles son las 5 plazas con menor entrega de piezas en septiembre?"
		amb = ambiguedad.detectar(pregunta, solo_materiales=True)
		self.assertTrue(any(a["tipo"] == "medida_multiple" for a in amb))
		self.assertTrue(any(a["requiere_aclaracion"] for a in amb))
		aclar = ambiguedad.aclaracion(amb, pregunta=pregunta)
		self.assertIsNotNone(aclar)
		self.assertGreaterEqual(len(aclar["opciones"]), 2)

		pregunta = "¿Qué vehículos tienen más siniestros?"
		amb = ambiguedad.detectar(pregunta)
		dims = [a for a in amb if a["tipo"] == "dimension_doble_lectura"]
		self.assertTrue(dims)
		self.assertGreaterEqual(len(dims[0]["opciones"]), 3)
		self.assertIsNotNone(dims[0]["chip_sugerido"])

	def test_negacion_dudosa_periodo_vago_y_valor_catalogo(self):
		amb = ambiguedad.detectar(
			"no estoy seguro si son piezas no recolectadas o pendientes"
		)
		self.assertTrue(any(a["tipo"] == "negacion_dudosa" for a in amb))

		amb = ambiguedad.detectar("dame piezas recientemente")
		self.assertTrue(
			any(a["tipo"] == "periodo_relativo_sin_referencia" for a in amb)
		)

		amb = ambiguedad.detectar(
			"piezas de la plaza Monterrey",
			valor_inexistente="VALOR_INEXISTENTE: plaza|Monterrey",
			opciones_valor=["Plaza MTY: piezas de la plaza Monterrey"],
		)
		equiv = [
			a for a in amb if a["tipo"] == "valor_catalogo_con_equivalentes"
		]
		self.assertTrue(equiv)
		self.assertEqual(equiv[0]["opciones"][0]["chip"], "Plaza MTY: piezas de la plaza Monterrey")

		amb = ambiguedad.detectar(
			"piezas de la plaza XYZ",
			valor_inexistente="VALOR_INEXISTENTE: plaza|XYZ",
		)
		self.assertTrue(any(a["tipo"] == "valor_catalogo_inexistente" for a in amb))

	def test_filtro_incompatible_y_referencia_conversacional(self):
		interp = _interp(
			medida="no_localizadas",
			filtros=[{"concepto": "estatus", "valor": "100", "operador": "incluir"}],
		)
		amb = ambiguedad.detectar(
			"piezas no localizadas con estatus recolectadas",
			interpretacion=interp,
		)
		self.assertTrue(
			any(a["tipo"] == "filtro_incompatible_con_medida" for a in amb)
		)
		amb = ambiguedad.detectar("y por taller?")
		self.assertTrue(
			any(a["tipo"] == "referencia_conversacional_ambigua" for a in amb)
		)

	def test_requiere_aclaracion_y_estado_conversacional(self):
		material = ambiguedad.crear(
			"dimension_doble_lectura",
			mencion="León",
			opciones=[
				{"etiqueta": "Submarca LEON", "chip": "Submarca LEON: piezas de León"},
				{"etiqueta": "Plaza LEON", "chip": "Plaza LEON: piezas de León"},
			],
			pregunta="piezas de León",
		)
		self.assertTrue(ambiguedad.requiere_aclaracion([material]))
		no_material = ambiguedad.crear(
			"medida_implicita",
			mencion="medida",
			opciones=[
				{"etiqueta": "A", "chip": "A"},
				{"etiqueta": "B", "chip": "B"},
			],
			severidad="baja",
			confianza=0.9,
		)
		self.assertFalse(ambiguedad.requiere_aclaracion([no_material]))

		ctx = ambiguedad.registrar_eleccion({}, "piezas de León", "Submarca LEON: piezas de León", tipo="dimension_doble_lectura", indice=2)
		ctx = ambiguedad.registrar_eleccion(ctx, "otra", "Plaza LEON: otra", tipo="dimension_doble_lectura")
		eleccion = ambiguedad.leer_eleccion(ctx)
		self.assertEqual(eleccion["opcion"], "Plaza LEON: otra")
		self.assertEqual(len(ctx["decisiones_semanticas"]), 2)
		self.assertEqual(eleccion["pregunta_original"], "otra")

	def test_aclaracion_formal_de_api_no_ejecuta(self):
		aclar = api._aclaracion_formal(
			"dame piezas recientemente",
			descomposicion=descomposicion.descomponer("dame piezas recientemente"),
		)
		self.assertIsNotNone(aclar)
		self.assertGreaterEqual(len(aclar["opciones"]), 2)
		self.assertIn("periodo_relativo_sin_referencia", aclar["tipos"])

	def test_ask_periodo_vago_pide_aclaracion_sin_llamar_al_modelo(self):
		frappe.set_user("Administrator")
		self.addCleanup(frappe.set_user, "Administrator")
		with patch.object(api, "generate_spec") as generar, 			patch.object(api, "ejecutar") as ejecutar:
			res = api.ask("dame piezas recientemente", universo="TODAS")
		self.assertTrue(res.get("ok"), res)
		self.assertEqual(res.get("sugerencias_modo"), "Aclaración")
		self.assertGreaterEqual(len(res.get("preguntas_sugeridas") or []), 2)
		generar.assert_not_called()
		ejecutar.assert_not_called()


class TestOrquestacionPorEtapas(FrappeTestCase):
	def test_etapas_declaradas_y_traza(self):
		self.assertEqual(
			orquestacion.NOMBRES_ETAPAS,
			(
				"router_intencion",
				"lectura_semantica_determinista",
				"recuperacion_catalogo",
				"deteccion_ambiguedad",
				"construccion_ir",
				"validacion_contrato",
				"reparacion_acotada",
				"ejecucion",
				"presentacion",
			),
		)
		traza = orquestacion.TrazaOrquestacion("cid-1")
		traza.iniciar("router_intencion")
		traza.cerrar("router_intencion", detalle={"intencion": "general"})
		traza.marcar("construccion_ir", estado="ok")
		resumen = traza.resumen()
		self.assertEqual(resumen["consulta_id"], "cid-1")
		self.assertEqual(resumen["etapas"][0]["etapa"], "router_intencion")
		self.assertEqual(traza.como_dict()["completadas"], ["router_intencion", "construccion_ir"])

	def test_decidir_fuente_y_solo_general_va_al_llm(self):
		self.assertTrue(orquestacion.requiere_llm_semantico("general"))
		self.assertFalse(orquestacion.requiere_llm_semantico("efectividad"))
		self.assertEqual(
			orquestacion.decidir_fuente(intencion="general")["fuente"], "llm"
		)
		self.assertEqual(
			orquestacion.decidir_fuente(
				"efectividad por taller", intencion="general", spec_determinista=True
			)["fuente"],
			"codigo",
		)
		self.assertEqual(
			orquestacion.decidir_fuente(ambiguo=True)["fuente"], "aclaracion"
		)
		self.assertFalse(orquestacion.decidir_fuente(ambiguo=True)["usar_llm"])

	def test_candidatos_complejos_dos_a_tres(self):
		pregunta = (
			"necesito saber de accidentes y de piezas recolectadas por taller "
			"comparados con las plazas en el periodo"
		)
		des = {
			"texto": pregunta,
			"medida": "otra",
			"intencion": "conteo",
			"agrupacion": ["taller"],
			"dimensiones": ["taller", "plaza"],
			"filtros": [],
			"periodo": {"tipo": "seleccion", "texto": ""},
		}
		candidatos = orquestacion.candidatos_complejos(pregunta, des)
		self.assertGreaterEqual(len(candidatos), 2)
		self.assertLessEqual(len(candidatos), 3)
		medidas = {c["interpretacion"]["medida"] for c in candidatos}
		self.assertTrue({"ingresadas", "recolectadas", "siniestros"} & medidas)

	def test_bloques_pequenos_y_prompt_chaining(self):
		bloques = orquestacion.bloques_prompt(
			rol="Asistente BI",
			definiciones="efectividad = recolectadas / ingresadas",
			catalogo="taller_asignado -> Taller",
			pregunta="efectividad por taller",
			esquema_salida='{"doctype": "Pieza"}',
		)
		texto = orquestacion.render_prompt_etapas(bloques)
		self.assertIn("<rol>", texto)
		self.assertIn("<catalogo_relevante>", texto)
		self.assertIn("<esquema_salida>", texto)
		mensajes = orquestacion.mensajes_por_etapas(bloques)
		self.assertGreater(len(mensajes), 2)
		self.assertEqual(mensajes[-1]["role"], "user")
		self.assertEqual(mensajes[-1]["content"], "efectividad por taller")
		self.assertTrue(all(set(m) <= {"role", "content"} for m in mensajes))

	def test_prompt_builder_compone_bloques_sin_perder_base(self):
		rec = recuperador_semantico.recuperar(
			"cuántas piezas recuperadas por taller"
		)
		texto, bloques = prompt_builder.construir_prompt_spec(
			"BASE DEL PROMPT",
			recuperacion=rec,
			interpretacion_prompt="INTERPRETACIÓN ESTRUCTURADA",
			pregunta="cuántas piezas recuperadas por taller",
		)
		for nombre in prompt_builder.BLOQUES_OBLIGATORIOS:
			self.assertIn(nombre, bloques)
		self.assertIn("interpretacion_estructurada", bloques)
		self.assertIn("analisis", bloques)
		self.assertIn("BASE DEL PROMPT", texto)
		self.assertIn("<catalogo_relevante>", texto)
		self.assertIn("INTERPRETACIÓN ESTRUCTURADA", texto)
		self.assertEqual(prompt_builder.validar_prompt(texto), [])
