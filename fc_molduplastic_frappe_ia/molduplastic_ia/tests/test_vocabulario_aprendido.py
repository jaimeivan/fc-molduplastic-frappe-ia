"""Vocabulario aprendido: tabla IA Vocabulario y cola de preguntas no entendidas."""

from unittest.mock import patch

import frappe
from frappe.tests.utils import FrappeTestCase

from fc_molduplastic_frappe_ia.molduplastic_ia import api, vocabulario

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


TEXTOS_DE_PRUEBA = (
	"¿cuál es la siniestralidad por taller?",
	"¿Cuál es la siniestralidad por taller?",
	"¿cuántas piezas hay por taller en septiembre?",
)


class TestVocabularioAprendido(FrappeTestCase):
	def setUp(self):
		vocabulario.limpiar_cache()
		self._limpiar()
		# Estas pruebas sí quieren ver la cola; el resto de la suite no la ensucia.
		frappe.flags.ia_registrar_no_entendidas = True

	def tearDown(self):
		frappe.flags.ia_registrar_no_entendidas = False
		self._limpiar()
		vocabulario.limpiar_cache()

	def _limpiar(self):
		"""Las pruebas comparten la BD: deja limpio lo que crean."""
		for name in frappe.get_all(
			"IA Vocabulario", filters={"termino": "despacho"}, pluck="name"
		):
			frappe.delete_doc("IA Vocabulario", name, force=True, ignore_permissions=True)
		for name in frappe.get_all(
			"IA Pregunta No Entendida",
			filters={"motivo": "Resultado vacío"},
			pluck="name",
		):
			frappe.delete_doc(
				"IA Pregunta No Entendida", name, force=True, ignore_permissions=True
			)
		for texto in TEXTOS_DE_PRUEBA:
			clave = api._clave_pregunta(texto)
			for name in frappe.get_all(
				"IA Pregunta No Entendida", filters={"clave": clave}, pluck="name"
			):
				frappe.delete_doc(
					"IA Pregunta No Entendida", name, force=True, ignore_permissions=True
				)

	def _sinonimo(self, termino, canonico):
		return frappe.get_doc(
			{
				"doctype": "IA Vocabulario",
				"termino": termino,
				"canonico": canonico,
				"activo": 1,
				"origen": "Administrador",
			}
		).insert(ignore_permissions=True)

	def _pregunta(self, texto="¿cuál es la siniestralidad por taller?"):
		return frappe.get_doc(
			{
				"doctype": "IA Pregunta No Entendida",
				"clave": api._clave_pregunta(texto),
				"pregunta": texto,
				"terminos": "siniestralidad",
				"estado": "Pendiente",
				"primera_vez": frappe.utils.now(),
				"ultima_vez": frappe.utils.now(),
				"veces": 1,
			}
		).insert(ignore_permissions=True)

	def test_un_sinonimo_nuevo_se_usa_en_las_detecciones(self):
		self._sinonimo("despacho", "taller")
		vocabulario.limpiar_cache()
		self.assertEqual(api._pregunta_det("piezas por despacho"), "piezas por taller")

	def test_desactivar_una_regla_de_codigo(self):
		nombre = frappe.db.get_value("IA Vocabulario", {"termino": "recuperadas"}, "name")
		self.assertTrue(nombre)
		doc = frappe.get_doc("IA Vocabulario", nombre)
		doc.activo = 0
		doc.save(ignore_permissions=True)

		def restaurar():
			doc.activo = 1
			doc.save(ignore_permissions=True)
			vocabulario.limpiar_cache()

		self.addCleanup(restaurar)
		vocabulario.limpiar_cache()
		# `normalizar` sin reglas usa solo el código; la app pasa las reglas activas.
		self.assertEqual(api._pregunta_det("piezas recuperadas"), "piezas recuperadas")

	def test_el_administrador_agrega_el_sinonimo_desde_la_pregunta(self):
		pregunta = self._pregunta()
		res = api.agregar_sinonimo(pregunta.name, "Despacho", "taller")
		self.assertTrue(res["ok"])
		self.assertEqual(
			frappe.db.get_value("IA Vocabulario", {"termino": "despacho"}, "canonico"),
			"taller",
		)
		self.assertEqual(
			frappe.db.get_value("IA Pregunta No Entendida", pregunta.name, "estado"), "Revisada"
		)
		vocabulario.limpiar_cache()
		self.assertEqual(api._pregunta_det("piezas por despacho"), "piezas por taller")

	def test_un_canonico_inventado_se_rechaza(self):
		pregunta = self._pregunta()
		with self.assertRaises(frappe.ValidationError):
			api.agregar_sinonimo(pregunta.name, "despacho", "inventado")
		self.assertFalse(frappe.db.exists("IA Vocabulario", {"termino": "despacho"}))

	def test_solo_el_administrador_puede_aprender(self):
		frappe.set_user("Guest")
		self.addCleanup(frappe.set_user, "Administrator")
		with self.assertRaises(frappe.PermissionError):
			api.canonicos_vocabulario()
		with self.assertRaises(frappe.PermissionError):
			api.agregar_sinonimo("x", "despacho", "taller")

	def test_descartar_la_pregunta(self):
		pregunta = self._pregunta()
		res = api.descartar_pregunta(pregunta.name, "No es un término de negocio")
		self.assertTrue(res["ok"])
		self.assertEqual(
			frappe.db.get_value("IA Pregunta No Entendida", pregunta.name, "estado"), "Descartada"
		)

	def test_el_registro_deduplica_y_cuenta_las_veces(self):
		api._registrar_pregunta_no_entendida(
			"¿cuál es la siniestralidad por taller?", "Administrator", "general"
		)
		api._registrar_pregunta_no_entendida(
			"¿Cuál es la siniestralidad por taller?", "Administrator", "general"
		)
		filas = frappe.get_all(
			"IA Pregunta No Entendida",
			filters={"clave": api._clave_pregunta("¿cuál es la siniestralidad por taller?")},
			fields=["veces", "terminos", "estado"],
		)
		self.assertEqual(len(filas), 1)
		self.assertEqual(filas[0].veces, 2)
		self.assertIn("siniestralidad", filas[0].terminos)
		self.assertEqual(filas[0].estado, "Pendiente")

	def test_el_registro_ignora_palabras_comunes(self):
		api._registrar_pregunta_no_entendida(
			"¿cuántas piezas hay por taller en septiembre?", "Administrator", "general"
		)
		self.assertEqual(
			frappe.get_all(
				"IA Pregunta No Entendida",
				filters={"clave": api._clave_pregunta("¿cuántas piezas hay por taller en septiembre?")},
			),
			[],
		)

	def test_el_prompt_incluye_lo_aprendido(self):
		self._sinonimo("despacho", "taller")
		self.assertIn("despacho = taller", vocabulario.bloque_para_prompt())

	def test_ask_registra_una_pregunta_general_no_entendida(self):
		frappe.set_user(USUARIO_GNP)
		self.addCleanup(frappe.set_user, "Administrator")
		with patch.object(api, "generate_spec", return_value=(SPEC_OK, INFO)), \
			patch.object(api, "explain", return_value=("Listo.", INFO)), \
			patch.object(api, "_analisis_completo", return_value=None), \
			patch.object(
				api,
				"ejecutar",
				return_value={"columnas": [], "filas": [], "cobertura": {}, "total_filas": 0},
			):
			api.ask("¿cuál es la siniestralidad por taller?")
		filas = frappe.get_all(
			"IA Pregunta No Entendida",
			filters={
				"motivo": "Términos",
				"clave": api._clave_pregunta("¿cuál es la siniestralidad por taller?"),
			},
			fields=["pregunta", "terminos"],
		)
		self.assertEqual(len(filas), 1)
		self.assertIn("siniestralidad", filas[0].terminos)
		# La misma respuesta vacía también deja su fila, con motivo propio.
		vacias = frappe.get_all(
			"IA Pregunta No Entendida",
			filters={"motivo": "Resultado vacío"},
			fields=["pregunta", "contexto"],
		)
		self.assertEqual(len(vacias), 1)
		self.assertIn("siniestralidad", vacias[0].pregunta)
		self.assertIn("filters", vacias[0].contexto)

	def _spec_vacio(self):
		return {
			"doctype": "Pieza",
			"fields": [],
			"filters": {
				"fecha_hora_carga": [
					"between", "2026-12-01 00:00:00", "2026-12-03 23:59:59",
				],
			},
			"aggregations": [{"func": "count", "field": "*", "alias": "piezas"}],
			"group_by": [],
			"order_by": [],
			"limit": 1,
		}

	def test_un_resultado_vacio_entra_a_la_cola(self):
		texto = "¿cuántas piezas no localizadas hay en diciembre?"
		spec = self._spec_vacio()
		resultado = {"columnas": ["piezas"], "filas": [[0]], "cobertura": {}}
		api._registrar_resultado_vacio(texto, "Administrator", "no_localizadas", spec, resultado)
		filas = frappe.get_all(
			"IA Pregunta No Entendida",
			filters={"pregunta": texto},
			fields=["name", "motivo", "contexto", "veces", "intencion"],
		)
		self.assertEqual(len(filas), 1)
		self.assertEqual(filas[0].motivo, "Resultado vacío")
		self.assertEqual(filas[0].intencion, "no_localizadas")
		self.assertIn("2026-12-01", filas[0].contexto)
		self.assertIn("piezas", filas[0].contexto)

		# La misma pregunta y el mismo rango se acumulan, no se duplican.
		api._registrar_resultado_vacio(texto, "Administrator", "no_localizadas", spec, resultado)
		self.assertEqual(
			frappe.db.get_value("IA Pregunta No Entendida", filas[0].name, "veces"), 2
		)

	def test_un_resultado_con_datos_no_entra_a_la_cola(self):
		texto = "¿cuántas piezas no localizadas hay en septiembre?"
		resultado = {"columnas": ["piezas"], "filas": [[4]], "cobertura": {}}
		api._registrar_resultado_vacio(
			texto, "Administrator", "no_localizadas", self._spec_vacio(), resultado
		)
		self.assertFalse(
			frappe.db.exists("IA Pregunta No Entendida", {"pregunta": texto})
		)

	def test_agregar_sinonimo_rechaza_un_resultado_vacio(self):
		texto = "¿cuántas piezas no localizadas hay en diciembre?"
		spec = self._spec_vacio()
		resultado = {"columnas": ["piezas"], "filas": [[0]], "cobertura": {}}
		api._registrar_resultado_vacio(texto, "Administrator", "no_localizadas", spec, resultado)
		nombre = frappe.db.get_value(
			"IA Pregunta No Entendida", {"pregunta": texto}, "name"
		)
		with self.assertRaises(frappe.ValidationError):
			api.agregar_sinonimo(nombre, "diciembre", "este mes")
		self.assertFalse(frappe.db.exists("IA Vocabulario", {"termino": "diciembre"}))
