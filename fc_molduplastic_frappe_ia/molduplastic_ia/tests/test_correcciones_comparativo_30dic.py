"""Correcciones de los errores de la corrida comparativa del 30Dic26.

Cubre referencias («en una tabla» es solicitud, no referencia), seguimiento sin
contexto para peticiones completas, reparación de valores de catálogo inventados
por el modelo, referencias deícticas en catálogo («esta marca») y «qué es X» con
un valor del catálogo.
"""

from frappe.tests.utils import FrappeTestCase

from fc_molduplastic_frappe_ia.molduplastic_ia import api, filtros_semanticos, referencias


def _analisis(pregunta):
	des = api._descomposicion.descomponer(pregunta)
	return des, referencias.analizar(pregunta, descomposicion=des)


class TestSolicitudDeTablaNoEsReferencia(FrappeTestCase):
	def test_tabla_indefinida_con_preposicion_es_solicitud(self):
		_des, an = _analisis("Muestrame en una tabla las piezas no recolectadas de la plaza GDL")
		self.assertFalse(an["referencia_anafórica"])
		self.assertTrue(an["es_solicitud_salida"])

	def test_muestra_en_tabla_sin_determinante_es_solicitud(self):
		_des, an = _analisis("Por centro de reparación muestra en tabla la cantidad de siniestros")
		self.assertFalse(an["referencia_anafórica"])
		self.assertEqual(an["presentacion_solicitada"], "tabla")

	def test_en_la_tabla_sigue_siendo_referencia(self):
		_des, an = _analisis("muestra en la tabla por marca")
		self.assertTrue(an["referencia_anafórica"])

	def test_deictico_sigue_siendo_referencia(self):
		_des, an = _analisis("esos mismos en pesos")
		self.assertTrue(an["referencia_anafórica"])


class TestSeguimientoSinContexto(FrappeTestCase):
	def test_peticion_completa_con_sujeto_no_es_seguimiento(self):
		for pregunta in (
			"Muestrame los 30 primeros talleres",
			"Muéstrame todos los centros de reparación de la plaza de Toluca",
			"Muestrame en una tabla las piezas no recolectadas de la plaza GDL",
		):
			with self.subTest(pregunta=pregunta):
				clasificacion = api._clasificar_seguimiento(pregunta, {})
				self.assertNotEqual(clasificacion["relacion"], "sin_contexto")

	def test_fragmentos_dependientes_siguen_sin_contexto(self):
		for pregunta in ("¿Y por taller?", "en septiembre", "de la marca Nissan"):
			with self.subTest(pregunta=pregunta):
				clasificacion = api._clasificar_seguimiento(pregunta, {})
				self.assertEqual(clasificacion["relacion"], "sin_contexto")


class TestReferenciaSolicitudConSujeto(FrappeTestCase):
	def test_solicitud_con_sujeto_requiere_verbo_y_dimension(self):
		des, an = _analisis("Muestrame los 30 primeros talleres")
		self.assertTrue(referencias.es_solicitud_con_sujeto("Muestrame los 30 primeros talleres", des, an))
		des2, an2 = _analisis("¿Y por taller?")
		self.assertFalse(referencias.es_solicitud_con_sujeto("¿Y por taller?", des2, an2))


class TestReparacionDeValorInventado(FrappeTestCase):
	def test_valor_de_marca_inventado_se_repara_con_el_de_la_pregunta(self):
		pregunta = "cuantos faros de vehiculos de la marca BYD se sustituyeron"
		interpretacion = {"filtros": [{"concepto": "marca", "valor": "BYD se recolectadas", "operador": "incluir"}]}
		reparada = api._reparar_filtros_con_pregunta(interpretacion, pregunta)
		self.assertEqual(reparada["filtros"][0]["valor"], "BYD")
		self.assertEqual(api._valor_inexistente_interpretacion(reparada), "")

	def test_marca_con_palabra_de_mas_se_repara(self):
		pregunta = "cuantas agencias de la marca Geely tenemos en todo el pais."
		interpretacion = {"filtros": [{"concepto": "marca", "valor": "Geely tenemos", "operador": "incluir"}]}
		reparada = api._reparar_filtros_con_pregunta(interpretacion, pregunta)
		self.assertEqual(reparada["filtros"][0]["valor"].upper(), "GEELY")

	def test_sin_alternativa_valida_no_cambia_el_filtro(self):
		pregunta = "piezas del taller NOEXISTE de la marca BYD"
		interpretacion = {"filtros": [{"concepto": "taller", "valor": "NOEXISTE", "operador": "incluir"}]}
		reparada = api._reparar_filtros_con_pregunta(interpretacion, pregunta)
		self.assertEqual(reparada["filtros"][0]["valor"], "NOEXISTE")

	def test_ciudad_tomada_como_taller_se_descarta(self):
		# 31Dic26, fila 32: Guadalajara es la ubicación, no un taller.
		pregunta = "Cual es el centro de reparación de Guadalajara con mejor efectividad"
		interpretacion = {"filtros": [{"concepto": "taller", "valor": "Guadalajara", "operador": "incluir"}]}
		reparada = api._reparar_filtros_con_pregunta(interpretacion, pregunta)
		self.assertEqual(reparada["filtros"], [])

	def test_valor_generico_de_entidad_no_es_alternativa(self):
		self.assertTrue(filtros_semanticos.es_valor_generico_entidad("CENTRO DE REPARACIÓN"))
		self.assertTrue(filtros_semanticos.es_valor_generico_entidad("CDR"))
		self.assertFalse(filtros_semanticos.es_valor_generico_entidad("CELLINI"))


class TestReferenciaDeicticaEnCatalogo(FrappeTestCase):
	def test_esta_marca_no_es_nombre_de_catalogo(self):
		self.assertEqual(api._catalogo_valor_limpio("esta marca"), "")
		self.assertIsNone(api._pide_catalogo("cuantas agencias hay en todo el pais de esta marca."))


class TestConteoDeCdrPorTipo(FrappeTestCase):
	def test_tipo_cdr_contado_sale_del_catalogo(self):
		self.assertEqual(api._tipo_cdr_contado("cuantas agencias de la marca CHANGAN hay"), "agencia")
		self.assertIsNone(api._tipo_cdr_contado("cuantos siniestros hay en la marca CHANGAN"))
		self.assertIsNone(api._tipo_cdr_contado("cuantos talleres existen por plaza"))

	def test_spec_cuenta_talleres_distintos_del_tipo_con_filtros(self):
		spec = api._spec_conteo_cdr("cuantas agencias tenemos de la marca CHRYSLER en la plaza CDMX")
		self.assertEqual(spec["aggregations"][0]["func"], "count_distinct")
		self.assertEqual(spec["aggregations"][0]["field"], "taller_asignado")
		self.assertEqual(spec["filters"]["tipo_carga"], ["=", "11"])
		self.assertEqual(spec["filters"]["id_plaza"], ["=", "CDMX"])
		self.assertEqual(spec["group_by"], [])

	def test_plaza_por_alias_se_resuelve_a_codigo(self):
		spec = api._spec_conteo_cdr("cuantas agencias de la marca HYUNDAI tienes registradas en la plaza de Monterrey")
		self.assertEqual(spec["filters"]["id_plaza"], ["=", "MTY"])

	def test_con_medida_o_agrupacion_no_aplica(self):
		self.assertIsNone(api._spec_conteo_cdr("cuantas piezas tiene la marca CHANGAN de agencias"))
		self.assertIsNone(api._spec_conteo_cdr("cuantas agencias por plaza"))

	def test_alcance_nacional_no_es_dimension_pais(self):
		q = "cuantas agencias de la marca Geely tenemos en todo el pais."
		self.assertNotIn("pais_origen", api._dimensiones_de_la_pregunta(q))
		self.assertEqual(api._dimension_por_frase(q), None)

	def test_referencia_a_marca_previa_no_cuenta_nacional(self):
		self.assertIsNone(api._spec_conteo_cdr("cuantas agencias hay en todo el pais de esta marca."))

	def test_valor_valido_con_palabras_de_mas_no_es_inexistente(self):
		self.assertIsNone(api._pide_valor_inexistente("cuantos faros de vehiculos de la marca BYD se sustituyeron"))
		self.assertIsNone(api._pide_valor_inexistente("cuantos cofres de la marca BYD se recolectaron en puebla"))

	def test_valor_inexistente_real_sigue_marcandose(self):
		info = api._pide_valor_inexistente("cuantas piezas de la marca XYZ hay en el periodo")
		self.assertIsNotNone(info)

	def test_nombre_legible_del_tipo_cdr(self):
		self.assertEqual(api._nombre_tipo_carga("11"), "Agencia")


class TestQueEsValorDeCatalogo(FrappeTestCase):
	def test_que_es_un_valor_de_marca_se_define(self):
		# 31Dic26: «qué es MG» pedía una definición, no una confirmación.
		self.assertEqual(api._pide_catalogo("que es MG"), ("define", "marca", "mg"))
		self.assertEqual(api._pide_catalogo("¿Qué es CHANGAN?"), ("define", "marca", "changan"))

	def test_que_es_un_termino_de_glosario_no_se_intercepta(self):
		self.assertIsNone(api._pide_catalogo("que es la efectividad"))
		self.assertIsNone(api._pide_catalogo("que es rezago"))
