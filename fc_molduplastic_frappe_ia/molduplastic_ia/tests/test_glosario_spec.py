"""3C: el glosario Validado también alimenta la generación del spec."""

import copy
from unittest.mock import patch

import frappe
from frappe.tests.utils import FrappeTestCase

from fc_molduplastic_frappe_ia.molduplastic_ia import api, llm_factory as F

USUARIO_GNP = "pruebas.gnp@molduplastic.test"

SPEC_OK = {
	"doctype": "Pieza",
	"fields": ["folio", "marca"],
	"filters": {},
	"aggregations": [],
	"group_by": [],
	"order_by": [],
	"limit": 5,
	"render_chart": None,
	"out_of_scope": False,
}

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


class Entrada:
	def __init__(self, termino, definicion="", umbral="", causas="", accion=""):
		self.termino = termino
		self.definicion = definicion
		self.umbral = umbral
		self.causas = causas
		self.accion = accion


class AdaptadorFalso:
	nombre = "falso"

	def chat(self, mensajes, **kwargs):
		return "{}", {"entrada": 1, "salida": 1}, 1, 0.0


class TestGlosarioParaSpec(FrappeTestCase):
	def test_solo_viajan_las_definiciones(self):
		entrada = Entrada(
			"Efectividad",
			"Recolectadas sobre ingresadas × 100.",
			umbral="75%",
			causas="Causa inventada",
			accion="Acción inventada",
		)
		with patch.object(
			F, "_glosario_validado", side_effect=lambda i: [entrada] if i in ("efectividad", "general") else []
		):
			bloque = F._bloque_glosario_spec("efectividad")
		self.assertIn("Recolectadas sobre ingresadas × 100.", bloque)
		self.assertNotIn("Umbral", bloque)
		self.assertNotIn("Causas", bloque)
		self.assertNotIn("Acción", bloque)

	def test_incluye_general_y_deduplica(self):
		efectividad = Entrada("Efectividad", "Definición de efectividad.")
		cdr = Entrada("CDR", "Taller.")
		with patch.object(
			F,
			"_glosario_validado",
			side_effect=lambda i: [efectividad, cdr] if i in ("efectividad", "general") else [],
		):
			bloque = F._bloque_glosario_spec("efectividad")
		self.assertIn("- Efectividad:", bloque)
		self.assertIn("- CDR:", bloque)
		self.assertEqual(bloque.count("- CDR:"), 1)

	def test_generate_spec_agrega_el_bloque_al_prompt(self):
		def fallback(cadena, fn):
			texto, uso, latencia, costo = fn(AdaptadorFalso())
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

		with patch.object(F, "_cadena", return_value=[]), patch.object(
			F, "_con_fallback", side_effect=fallback
		), patch.object(F, "_bloque_glosario_spec", return_value="GLOSARIO X"):
			spec, info = F.generate_spec("x", intencion="efectividad")
		self.assertEqual(spec, {})
		self.assertIn("GLOSARIO X", info["prompt"])

	def test_ask_pasa_la_intencion_a_generate_spec(self):
		frappe.set_user(USUARIO_GNP)
		self.addCleanup(frappe.set_user, "Administrator")
		with patch.object(
			api, "generate_spec", return_value=(copy.deepcopy(SPEC_OK), INFO)
		) as generar, patch.object(
			api,
			"ejecutar",
			return_value={"columnas": ["piezas"], "filas": [[1]], "cobertura": {}, "total_filas": 1},
		), patch.object(api, "explain", return_value=("Listo.", INFO)), patch.object(
			api, "_analisis_completo", return_value=None
		):
			api.ask("cuantas piezas hay")
		self.assertEqual(generar.call_args.kwargs.get("intencion"), "general")
