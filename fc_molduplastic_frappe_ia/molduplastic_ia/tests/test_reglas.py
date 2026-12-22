"""Reglas semánticas compartidas y enrutamiento de ayuda."""

from frappe.tests.utils import FrappeTestCase

from fc_molduplastic_frappe_ia.molduplastic_ia import (
	api,
	ayuda,
	contrato,
	descomposicion,
	reglas,
)


class TestFuenteUnicaReglas(FrappeTestCase):
	def test_los_modulos_consumen_las_mismas_tablas(self):
		self.assertEqual(api.DIMENSIONES_POR_FRASE, reglas.DIMENSIONES_POR_FRASE)
		self.assertEqual(api.PALABRAS_GENERICAS, reglas.PALABRAS_GENERICAS)
		self.assertEqual(api.CANDIDATOS_GENERICOS, reglas.CANDIDATOS_GENERICOS)
		self.assertEqual(api.PALABRAS_NO_VALOR, reglas.PALABRAS_NO_VALOR)
		self.assertEqual(descomposicion.DIMENSIONES_TEXTO, reglas.DIMENSIONES_TEXTO)
		self.assertEqual(contrato.CONCEPTO_A_CAMPO, reglas.CONCEPTO_A_CAMPO)
		self.assertEqual(
			contrato.CONCEPTO_A_CAMPO_POR_DOCTYPE,
			reglas.CONCEPTO_A_CAMPO_POR_DOCTYPE,
		)

	def test_dimensiones_derivadas_sin_huecos(self):
		# Todas las frases de la API nacen de un concepto con campo Pieza.
		for frase, campo in reglas.DIMENSIONES_POR_FRASE.items():
			self.assertIn(campo, api.get_whitelist()["Pieza"]["fields"], frase)
		for frase, concepto in reglas.DIMENSIONES_TEXTO:
			if concepto in reglas.CONCEPTO_A_CAMPO and concepto not in {"mes", "anio"}:
				self.assertIn(frase, reglas.DIMENSIONES_POR_FRASE, frase)

	def test_direccion_unica(self):
		self.assertEqual(reglas.direccion_orden("de menor a mayor"), "asc")
		self.assertEqual(reglas.direccion_orden("de mayor a menor"), "desc")
		self.assertEqual(descomposicion._orden("ordena por total de menor a mayor"), "asc")
		self.assertEqual(reglas.orden_mezcla(
			"efectividad por región y siniestros ordena por siniestros de menor a mayor"
		), {"campo": "siniestros", "dir": "asc", "explicito": True})

	def test_palabras_genericas_incluyen_cuantificadores_y_verbos(self):
		genericas = reglas.palabras_genericas_valor()
		for palabra in ("TODAS", "TODOS", "TODO", "TODA", "VER", "CUALQUIER", "VAN"):
			self.assertIn(palabra, genericas)


class TestEnrutamientoAyuda(FrappeTestCase):
	def test_pregunta_de_resumen_no_es_arquitectura(self):
		pregunta = "resumen de la plaza CDMX en el último mes con datos"
		self.assertIsNone(ayuda.detectar_tipo(pregunta))
		self.assertTrue(reglas.parece_consulta_datos(pregunta))

	def test_explicacion_de_arquitectura_si_es_ayuda(self):
		for pregunta in (
			"¿Qué es la nueva arquitectura?",
			"¿Cómo funciona el motor semántico?",
		):
			self.assertEqual(ayuda.detectar_tipo(pregunta), "arquitectura", pregunta)
			self.assertFalse(reglas.parece_consulta_datos(pregunta), pregunta)

	def test_metodologia_por_dimension_no_se_desvia_a_arquitectura(self):
		pregunta = "¿Cómo se calcula la efectividad por región?"
		self.assertFalse(ayuda.detectar_tipo(pregunta) == "arquitectura")
		self.assertEqual(api.intencion_de_pregunta(api._pregunta_det(pregunta)), "metodologia")
