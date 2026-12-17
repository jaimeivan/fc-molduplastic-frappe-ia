"""Tests del vocabulario de negocio (`vocabulario.normalizar`).

Son pruebas puras: no consultan la base ni llaman al modelo. Comprueban que la
reescritura de sinónimos llegue a las detecciones que ya existen y que no toque
los valores del catálogo.
"""

from frappe.tests.utils import FrappeTestCase

from fc_molduplastic_frappe_ia.molduplastic_ia import api, vocabulario


class TestNormalizarVocabulario(FrappeTestCase):
	def setUp(self):
		# Las pruebas de este módulo usan REGLAS (sin BD), pero `_pregunta_det`
		# lee las reglas activas: se limpia la caché para no arrastrar filas de
		# otra prueba.
		vocabulario.limpiar_cache()

	def test_recuperadas_es_recolectadas(self):
		pregunta = "¿Cuántas piezas se recuperaron en septiembre?"
		self.assertEqual(
			vocabulario.normalizar(pregunta),
			"¿Cuántas piezas se recolectaron en septiembre?",
		)
		self.assertTrue(api._pide_recolectadas(api._pregunta_det(pregunta)))

	def test_erratas_de_recoleccion(self):
		self.assertEqual(
			vocabulario.normalizar("recoleciones de TRISTAN AUTOMOTRIZ"),
			"recolecciones de TRISTAN AUTOMOTRIZ",
		)
		self.assertEqual(
			vocabulario.normalizar("cuántas recoleciones hay"),
			"cuántas recolecciones hay",
		)
		self.assertEqual(
			vocabulario.normalizar("piezas recoletadas"), "piezas recolectadas"
		)

	def test_erratas_abreviaturas_y_eficiencia(self):
		self.assertEqual(
			vocabulario.normalizar("kntas pizas ingresaron en sep?"),
			"cuántas piezas ingresaron en septiembre?",
		)
		self.assertEqual(
			vocabulario.normalizar("muestrame el desgloce por estado"),
			"muestrame el desglose por estado",
		)
		self.assertTrue(
			api._pide_efectividad(
				api._pregunta_det("mejor eficiencia de recolección en CDMX")
			)
		)

	def test_recaudadas_y_entregadas(self):
		self.assertTrue(
			api._pide_recolectadas(api._pregunta_det("piezas recaudadas en septiembre"))
		)
		self.assertTrue(
			api._pide_recolectadas(api._pregunta_det("piezas entregadas en septiembre"))
		)
		# "no entregadas" sigue siendo el total de no recolectadas.
		self.assertTrue(
			api._pide_no_recuperadas(api._pregunta_det("¿cuántas piezas no entregadas hay?"))
		)

	def test_efectividad_por_entrega(self):
		self.assertTrue(
			api._pide_efectividad(api._pregunta_det("¿cuál es la tasa de entrega de septiembre?"))
		)
		self.assertTrue(
			api._pide_efectividad(api._pregunta_det("¿cuál es el nivel de recuperación?"))
		)

	def test_resumen_por_informe_o_panorama(self):
		self.assertTrue(
			api._pide_resumen(api._pregunta_det("¿cuál es el panorama de la recolección?"))
		)
		self.assertTrue(
			api._pide_resumen(api._pregunta_det("dame el informe de piezas"))
		)

	def test_accidentes_son_siniestros(self):
		self.assertTrue(
			api._pide_crecimiento_siniestros(
				api._pregunta_det("¿cómo han crecido los accidentes este año?")
			)
		)
		self.assertTrue(
			api._pide_marcas_accidentadas(
				api._pregunta_det("¿qué fabricantes tienen más accidentes?")
			)
		)

	def test_centro_de_reparacion_es_taller(self):
		self.assertEqual(
			api._dimension_por_frase(api._pregunta_det("piezas por centro de reparación")),
			"taller_asignado",
		)
		self.assertEqual(
			api._dimension_por_frase(api._pregunta_det("piezas por sucursal")),
			"id_plaza",
		)
		self.assertEqual(
			api._dimension_por_frase(api._pregunta_det("piezas por fabricante")),
			"marca",
		)

	def test_desglosado_por_agrupa(self):
		self.assertEqual(
			api._dimension_por_frase(api._pregunta_det("dame las piezas desglosadas por marca")),
			"marca",
		)
		self.assertEqual(
			api._dimension_por_frase(api._pregunta_det("volumen segmentado por región")),
			"region_pais",
		)

	def test_versus_es_contra(self):
		lados = api._lados_contra(
			api._pregunta_det("piezas de la marca Nissan versus Chevrolet en septiembre")
		)
		self.assertEqual(lados, ("piezas de la marca Nissan", "Chevrolet en septiembre"))
		# Las siglas en mayúsculas sí se reescriben.
		lados = api._lados_contra(api._pregunta_det("piezas de Nissan VS Chevrolet"))
		self.assertEqual(lados, ("piezas de Nissan", "Chevrolet"))

	def test_presente_mes_es_este_mes(self):
		self.assertTrue(api._trae_periodo(api._pregunta_det("¿cómo va la recolección el presente mes?")))
		self.assertTrue(api._trae_periodo(api._pregunta_det("piezas del mes en curso")))

	def test_no_toca_las_mayusculas_del_catalogo(self):
		pregunta = "piezas del taller ACCIDENTES SA"
		self.assertEqual(vocabulario.normalizar(pregunta), pregunta)

	def test_no_toca_lo_que_sigue_a_una_dimension(self):
		pregunta = "piezas de la marca Accidente"
		self.assertEqual(vocabulario.normalizar(pregunta), pregunta)

	def test_no_toca_lo_que_va_entre_comillas(self):
		pregunta = 'piezas del taller "Accidentes"'
		self.assertEqual(vocabulario.normalizar(pregunta), pregunta)

	def test_conserva_acentos_y_mayusculas(self):
		self.assertEqual(
			vocabulario.normalizar("Recuperadas en septiembre"),
			"Recolectadas en septiembre",
		)
		self.assertEqual(
			vocabulario.normalizar("¿Cuántas piezas se recuperaron en septiembre?"),
			"¿Cuántas piezas se recolectaron en septiembre?",
		)

	def test_es_idempotente(self):
		pregunta = "¿cuántas piezas recuperadas por centro de reparación versus el año pasado?"
		una = vocabulario.normalizar(pregunta)
		self.assertEqual(vocabulario.normalizar(una), una)

	def test_pregunta_det_aplica_los_tres_pasos(self):
		self.assertEqual(
			api._pregunta_det("¿de qué marcas hay más accidentes por cada taller?"),
			"qué marcas hay más siniestros por taller?",
		)

	def test_el_prompt_lleva_el_vocabulario(self):
		bloque = vocabulario.bloque_para_prompt()
		self.assertIn("recuperadas", bloque)
		self.assertIn("accidentes", bloque)
		self.assertIn("taller_asignado", bloque)

	def test_difuso_corrige_erratas_largas(self):
		self.assertEqual(
			vocabulario.normalizar("¿cuál es la efectivida por taller?"),
			"¿cuál es la efectividad por taller?",
		)
		self.assertEqual(
			vocabulario.normalizar("piezas recolectdas en septiembre"),
			"piezas recolectadas en septiembre",
		)

	def test_difuso_no_cambia_genero_ni_plural(self):
		for pregunta in ("piezas recolectados", "piezas recolectadas", "los talleres"):
			self.assertEqual(vocabulario.normalizar(pregunta), pregunta)

	def test_difuso_respeta_catalogos_y_comillas(self):
		for pregunta in (
			"piezas del taller EFECTIVIDA",
			"la marca Recoletadas",
			'piezas del taller "Efectivida"',
		):
			self.assertEqual(vocabulario.normalizar(pregunta), pregunta)

	def test_diagnostico_marca_parecidos_y_no_palabras_comunes(self):
		diag = vocabulario.diagnostico("¿cuál es la siniestralidad por taller?", vocabulario.REGLAS)
		self.assertEqual(diag["desconocidos"][0]["termino"], "siniestralidad")
		self.assertEqual(diag["desconocidos"][0]["sugerencia"], "siniestro")
		self.assertEqual(
			vocabulario.diagnostico(
				"¿cuántas piezas hay por taller en septiembre?", vocabulario.REGLAS
			)["desconocidos"],
			[],
		)

	def test_diagnostico_reporta_la_correccion(self):
		diag = vocabulario.diagnostico("piezas recolectdas", vocabulario.REGLAS)
		self.assertEqual(diag["texto"], "piezas recolectadas")
		self.assertEqual(
			diag["corregidos"], [{"original": "recolectdas", "canonico": "recolectadas"}]
		)
