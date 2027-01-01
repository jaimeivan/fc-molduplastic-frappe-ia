"""Correcciones de los errores de la corrida comparativa del 31Dic26.

Primer grupo: preguntas conceptuales sobre un valor del catálogo. Las filas
99 («que es MG»), 105 («pero no me has respondido que es MG») y 107 («que es
fascia») respondían «Sí, la marca/parte existe» o pedían reformular, sin
explicar qué era el término. La solución es de código: el catálogo conoce la
dimensión del valor y puede describirla sin llamar al modelo.
"""

from unittest.mock import patch

import frappe
from frappe.tests.utils import FrappeTestCase

from fc_molduplastic_frappe_ia.molduplastic_ia import api
from fc_molduplastic_frappe_ia.molduplastic_ia.validate_spec import validar_spec

USUARIO_GNP = "pruebas.gnp@molduplastic.test"

# El período por defecto cambia con la fecha; las respuestas con datos se
# verifican contra diciembre 2026, el período de la corrida comparativa.
DICIEMBRE_2026 = {
	"periodo": "personalizado",
	"desde": "2026-12-01 00:00:00",
	"hasta": "2026-12-31 23:59:59",
}


class TestDefinicionDeValorDeCatalogo(FrappeTestCase):
	def test_que_es_una_marca_la_describe(self):
		self.assertEqual(api._pide_catalogo("que es MG"), ("define", "marca", "mg"))
		texto = api._texto_catalogo("DEFINE_CATALOGO: marca|mg")
		self.assertIn("MG", texto)
		self.assertIn("marca de vehículos", texto)
		self.assertNotIn("Sí, la marca", texto)

	def test_que_es_una_parte_la_describe(self):
		self.assertEqual(api._pide_catalogo("que es fascia"), ("define", "parte", "fascia"))
		texto = api._texto_catalogo("DEFINE_CATALOGO: parte|fascia")
		self.assertIn("FASCIA", texto.upper())
		self.assertIn("tipo de pieza", texto)

	def test_reclamo_de_seguimiento_tambien_define(self):
		self.assertEqual(
			api._pide_catalogo("pero no me has respondido que es MG"),
			("define", "marca", "mg"),
		)
		self.assertEqual(
			api._pide_catalogo("que significa MG"), ("define", "marca", "mg")
		)

	def test_existencia_literal_no_cambia(self):
		self.assertEqual(
			api._pide_catalogo("existe la marca MG"), ("existe", "marca", "mg")
		)
		self.assertIn(
			"Sí, la marca MG existe",
			api._texto_catalogo("EXISTE_CATALOGO: marca|MG"),
		)

	def test_terminos_de_glosario_siguen_fuera_del_catalogo(self):
		self.assertIsNone(api._pide_catalogo("que es la efectividad"))
		self.assertIsNone(api._pide_catalogo("que es rezago"))

	def test_token_de_definicion_es_valido_y_acotado(self):
		spec = validar_spec({"respuesta_directa": "DEFINE_CATALOGO: marca|mg"})
		self.assertEqual(spec["respuesta_directa"], "DEFINE_CATALOGO: marca|mg")
		self.assertEqual(
			api._spec_catalogo("que es MG"),
			{"respuesta_directa": "DEFINE_CATALOGO: marca|mg"},
		)

	def test_ask_explica_la_marca_sin_modelo(self):
		frappe.set_user(USUARIO_GNP)
		self.addCleanup(frappe.set_user, "Administrator")
		with patch.object(api, "generate_spec") as generar, \
			patch.object(api, "ejecutar") as ejecutar, \
			patch.object(api, "explain") as explicar, \
			patch.object(api, "_llamada_normalizacion_lexica", return_value=""):
			res = api.ask("que es MG", universo="TODAS")
		self.assertTrue(res["ok"], res)
		self.assertIn("marca de vehículos", res["respuesta"])
		self.assertIn("MG", res["respuesta"])
		self.assertEqual(res.get("modo_respuesta"), "Código")
		generar.assert_not_called()
		ejecutar.assert_not_called()
		explicar.assert_not_called()


class TestUbicacionNoEsNombreDeTaller(FrappeTestCase):
	"""Fila 32: «centro de reparación de Guadalajara con mejor efectividad»."""

	def test_ciudad_no_se_reporta_como_taller_inexistente(self):
		pregunta = api._pregunta_det(
			"Cual es el centro de reparación de Guadalajara con mejor efectividad"
		)
		self.assertIsNone(api._pide_valor_inexistente(pregunta))
		filtros = api._filtros_para_descomposicion(pregunta)
		self.assertIn(
			{"concepto": "plaza", "valor": "GDL", "operador": "incluir"}, filtros
		)

	def test_taller_inexistente_real_se_sigue_marcando(self):
		self.assertEqual(
			api._pide_valor_inexistente("piezas del taller NOEXISTE"),
			("taller", "NOEXISTE"),
		)


class TestBaseDeDatosNoEsParte(FrappeTestCase):
	"""Fila 74: «cuantas agencias JETOUR tienen en la base de GNP»."""

	def test_la_base_de_un_universo_no_es_la_parte_base(self):
		pregunta = "cuantas agencias JETOUR tienen en la base de GNP"
		self.assertEqual(api._partes_mencionadas(pregunta), [])
		spec = api._spec_conteo_cdr(pregunta)
		self.assertEqual(spec["filters"]["marca"], ["=", "JETOUR"])
		self.assertEqual(spec["filters"]["tipo_carga"], ["=", "11"])
		self.assertNotIn("parte_pieza", spec["filters"])
		self.assertEqual(spec["aggregations"][0]["field"], "taller_asignado")

	def test_la_parte_base_explicita_se_conserva(self):
		self.assertEqual(
			api._partes_mencionadas("piezas de tipo BASE de la marca MG"), ["BASE"]
		)

	def test_ask_cuenta_agencias_sin_filtro_de_parte(self):
		frappe.set_user(USUARIO_GNP)
		self.addCleanup(frappe.set_user, "Administrator")
		with patch.object(api, "generate_spec") as generar, \
			patch.object(api, "_llamada_normalizacion_lexica", return_value=""):
			res = api.ask("cuantas agencias JETOUR tienen en la base de GNP", universo="TODAS", **DICIEMBRE_2026)
		self.assertTrue(res["ok"], res)
		self.assertIn("agencias", res["respuesta"])
		self.assertNotIn("de tipo BASE", res["respuesta"])
		generar.assert_not_called()


class TestAfirmacionDeDimensionDeLugar(FrappeTestCase):
	"""Fila 101: «CDMX es una plaza de recoleccion}» no debe repetir la duda."""

	def test_la_afirmacion_se_detecta_como_confirmacion(self):
		self.assertEqual(
			api._pide_catalogo("CDMX es una plaza de recoleccion}"),
			("confirma", "plaza", "cdmx"),
		)
		texto = api._texto_catalogo("CONFIRMA_CATALOGO: plaza|cdmx")
		self.assertIn("Entendido", texto)
		self.assertIn("CDMX", texto)

	def test_ask_acepta_la_plaza_y_no_repregunta(self):
		frappe.set_user(USUARIO_GNP)
		self.addCleanup(frappe.set_user, "Administrator")
		with patch.object(api, "generate_spec") as generar, \
			patch.object(api, "_llamada_normalizacion_lexica", return_value=""):
			res = api.ask("CDMX es una plaza de recoleccion}", universo="TODAS")
		self.assertTrue(res["ok"], res)
		self.assertIn("Entendido", res["respuesta"])
		self.assertNotIn("plaza o estado", res["respuesta"])
		generar.assert_not_called()


class TestReferenciaDeicticaConContexto(FrappeTestCase):
	"""Fila 76: «cuantas agencias hay en todo el pais de esta marca»."""

	PREGUNTA = "cuantas agencias hay en todo el pais de esta marca."

	def test_la_marca_se_hereda_del_turno_anterior(self):
		contexto = {"spec": {"filters": {"marca": ["=", "CHANGAN"]}}}
		heredados = api._filtros_referenciados_de_contexto(self.PREGUNTA, contexto)
		self.assertEqual(
			heredados,
			[{"concepto": "marca", "valor": "CHANGAN", "operador": "incluir"}],
		)
		spec = api._spec_conteo_cdr(self.PREGUNTA, filtros_heredados=heredados)
		self.assertEqual(spec["filters"]["marca"], ["=", "CHANGAN"])
		self.assertEqual(spec["filters"]["tipo_carga"], ["=", "11"])

	def test_sin_contexto_o_con_varias_marcas_no_se_inventa(self):
		self.assertIsNone(api._spec_conteo_cdr(self.PREGUNTA))
		contexto = {"spec": {"filters": {"marca": ["in", ["KIA", "MG"]]}}}
		self.assertEqual(
			api._filtros_referenciados_de_contexto(self.PREGUNTA, contexto), []
		)

	def test_ask_cuenta_las_agencias_de_la_marca_previa(self):
		frappe.set_user(USUARIO_GNP)
		self.addCleanup(frappe.set_user, "Administrator")
		with patch.object(api, "_llamada_normalizacion_lexica", return_value=""):
			primera = api.ask("cuantas agencias de la marca CHANGAN hay", universo="TODAS", **DICIEMBRE_2026)
			segunda = api.ask(
				self.PREGUNTA,
				universo="TODAS",
				conversacion=primera["conversacion"],
			)
		self.assertTrue(segunda["ok"], segunda)
		self.assertIn("agencias", segunda["respuesta"])
		self.assertIn("Changan", segunda["respuesta"])
		self.assertNotIn("sin distinguir marca", segunda["respuesta"])


class TestSpecsDeterministas(FrappeTestCase):
	"""Filas 113, 43, 39 y 42: el spec en código perdía dimensión o medida."""

	def _ask(self, pregunta, usuario=USUARIO_GNP):
		frappe.set_user(usuario)
		self.addCleanup(frappe.set_user, "Administrator")
		with patch.object(api, "generate_spec") as generar, \
			patch.object(api, "_llamada_normalizacion_lexica", return_value=""):
			res = api.ask(pregunta, universo="TODAS", **DICIEMBRE_2026)
		generar.assert_not_called()
		self.assertTrue(res["ok"], res)
		return res

	def test_plazas_con_mas_no_entregadas_y_pendientes(self):
		# Fila 113: «qué plazas concentran más…» agrupa por plaza.
		pregunta = "¿Que plazas concentran mas piezas no entregadas y pendientes?"
		self.assertEqual(
			api._dimensiones_para_medidas(pregunta, {"filters": {}, "group_by": []}),
			["id_plaza"],
		)
		res = self._ask(pregunta)
		self.assertEqual(res["columnas"], ["Plaza", "No recolectadas", "Pendientes"])
		self.assertTrue(res["filas"])

	def test_siniestros_y_piezas_de_todas_las_plazas(self):
		# Fila 43: «de todas las plazas» es una tabla por plaza, no un KPI.
		res = self._ask("Cantidad de siniestros y total de piezas de todas las plazas")
		self.assertEqual(res["columnas"][0], "Plaza")
		self.assertIn("Siniestros", res["columnas"])
		self.assertGreater(len(res["filas"] or []), 1)

	def test_comparativa_de_dos_marcas(self):
		# Fila 39: MG existe como marca aunque tenga dos letras.
		pregunta = "genera una comparativa de piezas recolectadas de las marcas KIA y MG"
		self.assertEqual(api._marcas_mencionadas(pregunta), ["KIA", "MG"])
		self.assertEqual(
			api._pide_comparativa_valores(pregunta), ("marca", ["KIA", "MG"])
		)
		res = self._ask(pregunta, usuario="Administrator")
		self.assertEqual(res["columnas"], ["Marca", "Recolectadas"])
		self.assertEqual(len(res["filas"] or []), 2)

	def test_vehiculos_con_mayor_siniestralidad(self):
		# Fila 42: ranking por submarca CON la columna de siniestros.
		pregunta = "cuales son los 10 vehiculos con mayor siniestralidad"
		self.assertEqual(api._dimension_vehiculos_rankeados(pregunta), "tipo")
		res = self._ask(pregunta)
		self.assertEqual(res["columnas"], ["Submarca", "Siniestros"])
		self.assertEqual(len(res["filas"] or []), 10)

	def test_listado_de_nombres_sin_ranking_no_cambia(self):
		# Un listado de nombres sigue sin medida: la guarda no lo altera.
		self.assertIsNone(api._dimension_vehiculos_rankeados("dame las submarcas"))
		self.assertFalse(
			api._es_ranking_agrupado({"group_by": [], "aggregations": []}, "dame las marcas")
		)


class TestSeguimientosConMedida(FrappeTestCase):
	"""Filas 36, 88 y 112: el seguimiento no debe perder la medida heredada."""

	def _dos_turnos(self, primera, segunda):
		frappe.set_user(USUARIO_GNP)
		self.addCleanup(frappe.set_user, "Administrator")
		with patch.object(api, "_llamada_normalizacion_lexica", return_value=""):
			res1 = api.ask(primera, universo="TODAS", **DICIEMBRE_2026)
			res2 = api.ask(segunda, universo="TODAS", conversacion=res1["conversacion"], **DICIEMBRE_2026)
		self.assertTrue(res2["ok"], res2)
		return res2

	def test_reagrupar_conserva_las_medidas_del_turno_anterior(self):
		# Fila 88: «muéstrala por centro de reparación» conserva las medidas.
		res = self._dos_turnos(
			"Muestra los siniestros y segmenta por piezas recolectadas, piezas no "
			"recolectadas y piezas pendientes por centro de reparación",
			"Ahora está información muéstrala por centro de reparación",
		)
		self.assertEqual(res["columnas"][0], "Taller")
		self.assertIn("Siniestros", res["columnas"])

	def test_desglose_por_estado_es_reagrupacion(self):
		# Fila 36: la guarda detecta la medida heredada aunque no haya ranking.
		spec = {"group_by": ["estadolocalidad"], "aggregations": [{"alias": "no_recolectadas"}]}
		contexto = {"spec": {"aggregations": [{"alias": "no_recolectadas"}]}}
		self.assertTrue(api._seguimiento_reagrupa_medida(spec, contexto))
		self.assertFalse(api._seguimiento_reagrupa_medida(spec, None))
		self.assertFalse(api._seguimiento_reagrupa_medida(spec, {"spec": {}}))

	def test_agregar_cantidad_de_siniestros_por_taller(self):
		# Fila 112: conteo de siniestros por taller, no promedio taller×siniestro.
		pregunta = "Agrega la cantidad de siniestros por cada centro de reparación"
		self.assertTrue(api._pide_conteo_siniestros_taller(pregunta))
		self.assertFalse(
			api._pide_conteo_siniestros_taller("promedio de siniestros por taller")
		)
		self.assertFalse(
			api._pide_conteo_siniestros_taller(
				"cual es la cantidad de siniestros por tipo de centro de reparacion"
			)
		)
		res = self._dos_turnos(
			"Enlista todos los centros de reparación de la plaza CHIAPAS", pregunta
		)
		self.assertEqual(res["columnas"], ["Taller", "Siniestros"])
		self.assertTrue(res["filas"])


class TestFilasRestantes(FrappeTestCase):
	"""Filas 57, 85, 73 y 104 de la corrida 31Dic26."""

	def _ask(self, pregunta, conversacion=None, **kwargs):
		frappe.set_user(USUARIO_GNP)
		self.addCleanup(frappe.set_user, "Administrator")
		with patch.object(api, "generate_spec") as generar, \
			patch.object(api, "_llamada_normalizacion_lexica", return_value=""):
			res = api.ask(
				pregunta,
				universo="TODAS",
				conversacion=conversacion,
				**{**DICIEMBRE_2026, **kwargs},
			)
		generar.assert_not_called()
		self.assertTrue(res["ok"], res)
		return res

	def test_piezas_con_mayor_costo_promedio(self):
		# Fila 57: promedio por tipo de pieza, sin llamar al modelo.
		pregunta = "cuales son las piezas con mayor costo promedio de la marca mg"
		self.assertTrue(api._pide_precio_promedio_agrupado(pregunta))
		res = self._ask(pregunta)
		self.assertEqual(res["columnas"], ["Tipo de pieza", "Precio promedio"])

	def test_no_recolectadas_por_recolectable(self):
		# Fila 85: la dimensión es recolectable, no el tipo de pieza.
		pregunta = (
			"Muestrame en una tabla las piezas no recolectadas por piezas "
			"recolectables y no recolectables de la plaza CDMX"
		)
		det = api._pregunta_det(pregunta)
		self.assertTrue(api._pide_desglose_por_recolectable(det))
		self.assertEqual(
			api._descomposicion.descomponer(det)["agrupacion"], ["recolectable"]
		)
		res = self._ask(pregunta)
		self.assertEqual(res["columnas"], ["Recolectable", "No recolectadas"])

	def test_por_que_no_hay_estadistica_de_una_marca(self):
		# Fila 73: explica el alcance que produjo el 0, sin volcar comparativos.
		primera = self._ask("cuantas agencias tenemos de la marca CHRYSLER en la plaza CDMX")
		res = self._ask(
			"por que no tienes estadistica de CHRYSLER?",
			conversacion=primera["conversacion"],
		)
		self.assertIn("no hay registros", res["respuesta"])
		self.assertIn("Chrysler", res["respuesta"])
		self.assertNotIn("Comparativos guardados", res["respuesta"])

	def test_queja_de_total_no_pedido(self):
		# Fila 104: la queja reabre la pregunta conceptual, no los hallazgos.
		primera = self._ask("que es MG")
		res = self._ask(
			"pero por que me das un total si no he preguntado eso",
			conversacion=primera["conversacion"],
		)
		self.assertIn("Tienes razón", res["respuesta"])
		self.assertIn("marca de vehículos", res["respuesta"])
