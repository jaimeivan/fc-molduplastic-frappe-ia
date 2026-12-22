"""Aviso para pasar de una tabla a una respuesta analítica."""

from unittest.mock import patch

from frappe.tests.utils import FrappeTestCase

from fc_molduplastic_frappe_ia.molduplastic_ia import api

MOSTRAR = {"columnas": ["Categoría", "Piezas"], "filas": [["Ingresadas", 10]]}
SPEC_VACIO = {
	"doctype": "Pieza",
	"fields": [],
	"filters": {},
	"aggregations": [],
	"group_by": [],
}


class TestSugerenciaAnalisis(FrappeTestCase):
	def test_modo_breve_avisa_que_lo_habilita_el_administrador(self):
		aviso = api._sugerencia_analisis(
			"lista los talleres", SPEC_VACIO, MOSTRAR, "Listado.", "Breve"
		)
		self.assertEqual(aviso["tipo"], "modo_breve")
		self.assertIn("Modo Breve activo", aviso["mensaje"])
		self.assertIn("administrador", aviso["mensaje"])
		self.assertEqual(aviso["pregunta"], "")

	def test_sin_tabla_no_hay_aviso(self):
		self.assertIsNone(
			api._sugerencia_analisis(
				"lista los talleres", SPEC_VACIO, {"columnas": ["A"], "filas": []}, "", "Breve"
			)
		)
		self.assertIsNone(
			api._sugerencia_analisis("lista los talleres", SPEC_VACIO, None, "", "Analítico")
		)

	def test_si_ya_hay_lectura_no_se_repite_el_aviso(self):
		self.assertIsNone(
			api._sugerencia_analisis(
				"lista los talleres", SPEC_VACIO, MOSTRAR,
				"Título.\n\n**Lo que veo**\n- Algo.", "Analítico",
			)
		)

	def test_listado_en_analitico_sugiere_una_pregunta_analitica(self):
		aviso = api._sugerencia_analisis(
			"lista los talleres", SPEC_VACIO, MOSTRAR, "Listado.", "Analítico"
		)
		self.assertEqual(aviso["tipo"], "familia")
		self.assertEqual(aviso["motivo"], "listado")
		self.assertIn("listado", aviso["mensaje"])
		self.assertIn("efectividad", aviso["pregunta"])

	def test_el_ejemplo_tematico_adapta_precio_y_siniestros(self):
		precio = api._pregunta_analitica_sugerida("listado", "lista de precios")
		self.assertIn("precio promedio", precio)
		siniestro = api._pregunta_analitica_sugerida(
			"crecimiento", "crecimiento de siniestros"
		)
		self.assertIn("siniestros", siniestro)

	def test_ficha_de_taller_incluye_el_taller_en_el_ejemplo(self):
		with patch.object(api, "_taller_mencionado", return_value=("CELLINI", "CELLINI")):
			aviso = api._sugerencia_analisis(
				"ficha del taller CELLINI", SPEC_VACIO, MOSTRAR,
				"Ficha del taller.", "Analítico",
			)
		self.assertEqual(aviso["motivo"], "ficha_taller")
		self.assertIn("CELLINI", aviso["pregunta"])

	def test_porcentaje_sugiere_el_resumen_de_recoleccion(self):
		aviso = api._sugerencia_analisis(
			"porcentaje de pendientes con respecto a ingresadas",
			SPEC_VACIO, MOSTRAR, "Porcentaje.", "Analítico",
		)
		self.assertEqual(aviso["motivo"], "porcentaje")
		self.assertEqual(aviso["pregunta"], "¿Cómo va la recolección en este período?")

	def test_familia_con_lectura_no_lleva_aviso(self):
		aviso = api._sugerencia_analisis(
			"¿qué marcas tienen más siniestros?", SPEC_VACIO, MOSTRAR, "Tabla.", "Analítico"
		)
		self.assertIsNone(aviso)

	def test_consulta_sin_lectura_por_spec_no_analizable_si_avisa(self):
		spec_dos_medidas = {
			"doctype": "Pieza",
			"fields": [],
			"filters": {},
			"aggregations": [
				{"func": "count", "field": "*", "alias": "pendientes"},
				{"func": "sum", "field": "preciovale", "alias": "valor"},
			],
			"group_by": [],
		}
		aviso = api._sugerencia_analisis(
			"¿Cuántas piezas tengo pendientes y cuánto valen?",
			spec_dos_medidas,
			{"columnas": ["Pendientes", "Valor"], "filas": [["3,990", "$12,345.67"]]},
			"Listo.",
			"Analítico",
		)
		self.assertIsNotNone(aviso)
		self.assertEqual(aviso["tipo"], "familia")
		self.assertEqual(aviso["motivo"], "medida_valor")
		self.assertIn("conteo y valor", aviso["mensaje"])
		self.assertIn("recolección", aviso["pregunta"])

	def test_consulta_no_analizable_de_otra_familia_tambien_avisa_en_ask(self):
		aviso = api._sugerencia_analisis(
			"¿Cuántas piezas hay por región?",
			{"doctype": "Pieza", "fields": [], "filters": {}, "aggregations": [], "group_by": []},
			MOSTRAR, "Tabla.", "Analítico", lectura_producida=False,
		)
		self.assertIsNotNone(aviso)
		self.assertEqual(aviso["tipo"], "familia")

	def test_escenario_formula_y_metrica_conservan_su_conclusion(self):
		for pregunta in (
			"¿Qué pasa si la efectividad sube 10 puntos?",
			"porcentaje de pendientes sobre ingresadas",
		):
			with self.subTest(pregunta=pregunta):
				with patch.object(api, "_pide_escenario", return_value=pregunta.startswith("¿Qué pasa")), \
					patch.object(api, "_pide_formula", return_value="porcentaje" in pregunta), \
					patch.object(api, "_pide_metrica", return_value=False):
					aviso = api._sugerencia_analisis(
						pregunta, SPEC_VACIO, MOSTRAR, "Conclusión.", "Analítico"
					)
				self.assertIsNone(aviso)

	def test_analisis_omitido_no_sugiere_otra_pregunta(self):
		aviso = api._sugerencia_analisis(
			"lista los talleres", SPEC_VACIO, MOSTRAR, "Listado.", "Analítico",
			analisis_omitido=True,
		)
		self.assertIsNone(aviso)
