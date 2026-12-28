"""Vocabulario morfológico compartido para todas las métricas."""

from frappe.tests.utils import FrappeTestCase

from fc_molduplastic_frappe_ia.molduplastic_ia import descomposicion, morfologia


class TestVocabularioMorfologico(FrappeTestCase):
	def test_detecta_todas_las_metricas_en_variantes(self):
		casos = {
			"no_recolectadas": (
				"no recolectadas",
				"no han sido recolectados",
				"no fueron recuperadas",
				"aun no se han entregado",
				"no se han recaudado",
			),
			"recolectadas": (
				"recolectadas",
				"se recolectaron",
				"hemos recuperado",
				"recaudaron",
				"entregaron",
			),
			"pendientes": (
				"pendientes",
				"por recolectar",
				"sin entregar",
				"faltan por recuperar",
			),
			"no_localizadas": (
				"no localizadas",
				"no han sido localizadas",
				"no fueron ubicadas",
			),
			"efectividad": (
				"efectividad",
				"eficiencia",
				"rendimiento",
				"tasa de recoleccion",
				"cumplimiento de la meta",
			),
			"ingresadas": ("ingresadas", "ingresaron", "entraron", "ingresos"),
			"siniestros": ("siniestros", "accidentes", "reclamaciones", "siniestralidad"),
			"piezas": ("piezas", "volumen", "refacciones", "motores", "faros"),
			"precio_total": ("precio", "costo", "cuanto valen", "monto", "en pesos"),
			"precio_promedio": ("precio promedio", "costo medio"),
			"total": ("total", "totales"),
		}
		for medida, frases in casos.items():
			for frase in frases:
				self.assertTrue(
					morfologia.contiene(frase, medida),
					f"{medida!r} no reconoció {frase!r}",
				)

	def test_la_negacion_no_cuenta_como_recolectadas_positivas(self):
		for frase in (
			"no recolectadas",
			"no han sido recolectados",
			"no fueron recuperadas",
			"aun no se han entregado",
		):
			self.assertTrue(morfologia.es_no_recolectada(frase), frase)
			self.assertTrue(morfologia.contiene(frase, "no_recolectadas"), frase)
			self.assertFalse(morfologia.contiene(frase, "recolectadas"), frase)

	def test_medidas_presentes_no_mezcla_negativas(self):
		self.assertEqual(
			morfologia.medidas_presentes("cuántas piezas no han sido recolectadas"),
			["no_recolectadas", "piezas"],
		)
		self.assertEqual(
			morfologia.medidas_presentes("no fueron recuperadas y quedan pendientes"),
			["no_recolectadas", "pendientes"],
		)

	def test_descomposicion_usa_el_vocabulario_para_todas_las_metricas(self):
		casos = {
			"cuántas piezas no fueron recuperadas": "no_recolectadas",
			"cuántas piezas aún no se han entregado": "no_recolectadas",
			"cuántas piezas no fueron localizadas": "no_localizadas",
			"cuántas piezas faltan por recolectar": "pendientes",
			"cuál es la eficiencia de recolección": "efectividad",
			"cuántas piezas se recaudaron": "recolectadas",
			"cuántas piezas entregaron": "recolectadas",
			"cuántas piezas ingresaron": "ingresadas",
			"cuántos accidentes hubo": "siniestros",
			"cuántas piezas hay": "piezas",
			"cuánto cuesta el promedio de las piezas": "precio_promedio",
			"cuánto valen las piezas": "precio_total",
		}
		for pregunta, esperada in casos.items():
			self.assertEqual(
				descomposicion.descomponer(pregunta)["medida"],
				esperada,
				pregunta,
			)
