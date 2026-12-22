"""Fase 2: canal de conocimiento con contexto controlado (2026-12-21).

Pruebas del prompt corto, las fuentes oficiales (glosario validado, medidas,
contrato y ayuda), la guarda servidor de pregunta de datos y la llamada al
proveedor con la cadena de fallback existente.
"""

import time
from unittest.mock import patch

import frappe
from frappe.tests.utils import FrappeTestCase

from fc_molduplastic_frappe_ia.molduplastic_ia import conocimiento, llm_factory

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


class TestFuentesControladas(FrappeTestCase):
	def test_fuentes_incluyen_glosario_validado_medidas_contrato_y_ayuda(self):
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
					termino="meta borrador",
					definicion="NO debe viajar al prompt.",
					umbral="",
					causas="",
					accion="",
				),
			]
		)
		with patch.object(conocimiento.frappe, "get_cached_doc", return_value=settings):
			texto = conocimiento.construir_fuentes("¿qué es una meta de efectividad?")
		self.assertIn("Glosario de negocio validado", texto)
		self.assertIn("meta de efectividad", texto)
		self.assertIn("Objetivo configurado para la tasa.", texto)
		self.assertIn("Umbral: 75%.", texto)
		self.assertNotIn("NO debe viajar", texto)
		self.assertIn("Medidas y definiciones del catálogo", texto)
		self.assertIn("efectividad", texto)
		self.assertIn("Conceptos y dimensiones consultables", texto)
		self.assertIn("fecha_hora_carga", texto)
		self.assertIn("Ayuda, metodología y arquitectura de la aplicación", texto)
		self.assertLessEqual(len(texto), conocimiento.MAX_FUENTES_CHARS + 200)

	def test_fuentes_sin_coincidencias_incluyen_ayuda_general(self):
		texto = conocimiento.construir_fuentes("hola")
		self.assertIn("Medidas y definiciones del catálogo", texto)
		self.assertIn("capacidades", texto.lower())
		self.assertLessEqual(len(texto), conocimiento.MAX_FUENTES_CHARS + 200)

	def test_fuentes_incluyen_alcance_del_usuario(self):
		with patch.object(
			conocimiento._ayuda,
			"_alcance_texto",
			return_value="Su alcance está limitado a GNP.",
		):
			texto = conocimiento.construir_fuentes(
				"¿a qué aseguradoras puedo consultar?",
				user="pruebas.gnp@molduplastic.test",
				universo_nombre="GNP",
			)
		self.assertIn("Alcance del usuario", texto)
		self.assertIn("Su alcance está limitado a GNP.", texto)


class TestGuardPreguntaDeDatos(FrappeTestCase):
	def test_preguntas_de_datos_se_detectan(self):
		for pregunta in (
			"¿cuántas piezas ingresaron en septiembre?",
			"efectividad por taller en septiembre",
			"piezas de la marca Nissan en septiembre",
			"¿qué talleres existen?",
			"dame el top 10 de talleres",
			"muéstrame las piezas no entregadas de todas las plazas",
		):
			self.assertTrue(
				conocimiento.es_pregunta_de_datos(pregunta), pregunta
			)

	def test_preguntas_de_conocimiento_no_se_bloquean(self):
		for pregunta in (
			"¿qué es una pieza rezagada?",
			"¿cómo exporto un reporte?",
			"¿qué significa efectividad?",
			"¿cómo funciona la recolección?",
			"hola",
			"¿cuáles son tus capacidades?",
			"explícame en general cómo se comporta la recolección",
		):
			self.assertFalse(
				conocimiento.es_pregunta_de_datos(pregunta), pregunta
			)

	def test_descomposicion_con_medida_concreta_se_considera_datos(self):
		self.assertTrue(
			conocimiento.es_pregunta_de_datos(
				"dame el resumen",
				{"medida": "efectividad", "periodo": {"tipo": "mes", "texto": "septiembre"}},
			)
		)
		self.assertFalse(
			conocimiento.es_pregunta_de_datos(
				"¿qué es una pieza rezagada?",
				{"medida": "otra", "periodo": {"tipo": "seleccion", "texto": ""}},
			)
		)


class TestResponderConocimiento(FrappeTestCase):
	def _fake_fallback(self, capturado, texto="La efectividad compara recolectadas con ingresadas."):
		def fake(cadena, fn):
			class Adapter:
				nombre = "falso"

				def chat(self, messages, max_tokens=None, json_mode=False, timeout=None):
					capturado["messages"] = messages
					capturado["timeout"] = timeout
					return texto, {"entrada": 5, "salida": 7}, 12, 0.0

			resultado, uso, latencia, costo = fn(Adapter())
			info = dict(INFO)
			info.update(
				{
					"tokens_entrada": uso["entrada"],
					"tokens_salida": uso["salida"],
					"latencia_ms": latencia,
					"costo_estimado_usd": costo,
				}
			)
			return resultado, info

		return fake

	def test_responder_arma_prompt_corto_con_fuentes_y_reglas(self):
		capturado = {}
		with patch.object(
			conocimiento, "construir_fuentes", return_value="FUENTE OFICIAL X"
		) as fuentes, \
			patch.object(llm_factory, "_cadena", return_value=[object()]), \
			patch.object(
				llm_factory, "_con_fallback",
				side_effect=self._fake_fallback(capturado),
			):
			texto, info = conocimiento.responder(
				"¿qué es la efectividad?",
				historial=[{"pregunta": "p", "respuesta": "r"}],
				user="Administrator",
				universo_nombre="GNP",
			)
		self.assertIn("recolectadas", texto)
		fuentes.assert_called_once()
		mensajes = capturado["messages"]
		self.assertEqual(mensajes[0]["role"], "system")
		self.assertEqual(mensajes[0]["content"], conocimiento.SYSTEM_CONOCIMIENTO)
		self.assertIn("NO des cifras", mensajes[0]["content"])
		self.assertIn("Si la persona pide", mensajes[0]["content"])
		self.assertTrue(any("FUENTE OFICIAL X" in m["content"] for m in mensajes))
		self.assertEqual(mensajes[-1], {"role": "user", "content": "¿qué es la efectividad?"})
		self.assertEqual(len(mensajes), 4)  # system, fuentes, historial, pregunta
		self.assertIn("FUENTE OFICIAL X", info["prompt"])
		self.assertEqual(info["respuesta"], texto)
		self.assertIn("conocimiento", info["motivo_consulta"])

	def test_responder_con_presupuesto_agotado_no_llama_al_modelo(self):
		with patch.object(llm_factory, "_cadena") as cadena, \
			patch.object(llm_factory, "_con_fallback") as fallback:
			with self.assertRaises(llm_factory.LLMTiempoAgotado):
				conocimiento.responder(
					"¿qué es la efectividad?",
					deadline=time.monotonic() - 1,
				)
		cadena.assert_not_called()
		fallback.assert_not_called()

	def test_la_guarda_rechaza_respuesta_de_datos_en_el_canal_conocimiento(self):
		# La validación del canal conocimiento vive en agente._validar_respuesta_final
		# y se prueba en test_agente; aquí se fija la regla de es_pregunta_de_datos
		# para la pregunta típica de cifras.
		self.assertTrue(
			conocimiento.es_pregunta_de_datos("¿cuántas piezas ingresaron en septiembre?")
		)
