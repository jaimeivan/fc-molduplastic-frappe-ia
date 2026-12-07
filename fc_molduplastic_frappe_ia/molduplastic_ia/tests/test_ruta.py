"""Bloque 2: ruta por dificultad y reintento con el modelo Profundo."""

import copy
from unittest.mock import patch

import frappe
from frappe.tests.utils import FrappeTestCase

from fc_molduplastic_frappe_ia.molduplastic_ia import api, llm_factory
from fc_molduplastic_frappe_ia.molduplastic_ia.validate_spec import SpecInvalida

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
	"costo_estimado_usd": 0.00001,
	"es_fallback": False,
	"motivo_fallback": "",
}

RESULTADO = {"columnas": ["piezas"], "filas": [[5]], "cobertura": {}, "total_filas": 1}


class FilaProveedor:
	def __init__(self, rol, orden=1):
		self.nombre = rol
		self.rol = rol
		self.orden = orden
		self.activo = 1
		self.modelo = "modelo"
		self.costo_entrada_1k = 0
		self.costo_salida_1k = 0


class AdaptadorFalso:
	nombre = "falso"

	def chat(self, mensajes, **kwargs):
		return "{}", {"entrada": 1, "salida": 1}, 1, 0.0


class TestDificultadDeLaPregunta(FrappeTestCase):
	def test_las_preguntas_simples_no_van_al_profundo(self):
		for pregunta in ("cuantas piezas hay", "piezas por taller", "y del mes"):
			self.assertFalse(api._pregunta_para_profundo(pregunta), pregunta)

	def test_las_analiticas_o_con_terminos_raros_si_van(self):
		for pregunta in (
			"que cambio respecto al mes pasado",
			"analiza las piezas del taller CELLINI",
			"siniestralidad por taller",
		):
			self.assertTrue(api._pregunta_para_profundo(pregunta), pregunta)

	def test_la_ruta_solo_aplica_a_preguntas_generales(self):
		class Settings:
			proveedor_defecto = "Automático"

		with patch.object(api.frappe, "get_cached_doc", return_value=Settings()):
			self.assertIsNone(api._ruta_del_modelo("analiza la efectividad", "efectividad"))
			self.assertEqual(
				api._ruta_del_modelo("que cambio respecto al mes pasado", "general"),
				"Profundo",
			)
			self.assertIsNone(api._ruta_del_modelo("cuantas piezas hay", "general"))

	def test_una_ruta_fijada_por_el_administrador_manda(self):
		class Settings:
			proveedor_defecto = "Económico"

		with patch.object(api.frappe, "get_cached_doc", return_value=Settings()):
			self.assertIsNone(
				api._ruta_del_modelo("que cambio respecto al mes pasado", "general")
			)


class TestCadenaConRuta(FrappeTestCase):
	@patch.object(llm_factory, "_proveedores_activos")
	@patch.object(llm_factory.frappe, "get_cached_doc")
	def test_la_ruta_pedida_va_primero(self, get_cached_doc, proveedores):
		get_cached_doc.return_value.proveedor_defecto = "Automático"
		proveedores.return_value = [FilaProveedor("Económico"), FilaProveedor("Profundo")]

		def roles(ruta):
			return [fila.rol for fila in llm_factory._cadena("x", ruta=ruta)]

		self.assertEqual(roles("Profundo"), ["Profundo", "Económico"])
		self.assertEqual(roles("Económico"), ["Económico", "Profundo"])

	@patch.object(llm_factory, "_con_fallback")
	@patch.object(llm_factory, "_cadena", return_value=[])
	def test_generate_spec_forwardea_la_ruta(self, cadena, con_fallback):
		def fallback(cadena_arg, fn):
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

		con_fallback.side_effect = fallback
		spec, _ = llm_factory.generate_spec("x", ruta="Profundo")
		self.assertEqual(spec, {})
		self.assertEqual(cadena.call_args.kwargs.get("ruta"), "Profundo")


class TestReintentoConProfundo(FrappeTestCase):
	def setUp(self):
		frappe.set_user(USUARIO_GNP)
		self.addCleanup(frappe.set_user, "Administrator")

	def _ask(self, pregunta="cuantas piezas hay"):
		with patch.object(api, "generate_spec") as generar, \
			patch.object(api, "ejecutar") as ejecutar, \
			patch.object(api, "explain", return_value=("Listo.", INFO)), \
			patch.object(api, "_analisis_completo", return_value=None):
			generar.side_effect = lambda *a, **k: (copy.deepcopy(SPEC_OK), INFO)
			estado = {"n": 0}

			def ejecutar_falso(spec, user=None, alcance=None):
				estado["n"] += 1
				if estado["n"] == 1:
					raise SpecInvalida("el spec del modelo no valida")
				return copy.deepcopy(RESULTADO)

			ejecutar.side_effect = ejecutar_falso
			res = api.ask(pregunta)
		return res, generar

	def test_si_el_spec_del_modelo_no_valida_se_reintenta_con_profundo(self):
		res, generar = self._ask()
		self.assertTrue(res.get("ok"), res)
		rutas = [llamada.kwargs.get("ruta") for llamada in generar.call_args_list]
		self.assertEqual(rutas, [None, "Profundo"])

	def test_si_la_pregunta_ya_iba_al_profundo_no_se_repite(self):
		with patch.object(api, "_ruta_del_modelo", return_value="Profundo"), \
			patch.object(api, "generate_spec", return_value=(copy.deepcopy(SPEC_OK), INFO)) as generar, \
			patch.object(api, "ejecutar", side_effect=SpecInvalida("no valida")), \
			patch.object(api, "explain", return_value=("Listo.", INFO)), \
			patch.object(api, "_analisis_completo", return_value=None):
			res = api.ask("cuantas piezas hay")
		self.assertFalse(res.get("ok"))
		self.assertEqual(generar.call_count, 1)

	def test_un_spec_armado_en_codigo_no_se_reintenta(self):
		with patch.object(api, "_spec_sin_modelo", return_value=copy.deepcopy(SPEC_OK)), \
			patch.object(api, "generate_spec") as generar, \
			patch.object(api, "ejecutar", side_effect=SpecInvalida("no valida")), \
			patch.object(api, "explain", return_value=("Listo.", INFO)), \
			patch.object(api, "_analisis_completo", return_value=None):
			res = api.ask("cuantas piezas hay")
		self.assertFalse(res.get("ok"))
		self.assertIn("No pude construir una consulta válida", res.get("mensaje", ""))
		generar.assert_not_called()
