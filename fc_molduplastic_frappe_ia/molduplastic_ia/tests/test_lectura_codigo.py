"""Bloque 3B: lectura analítica para las respuestas que arma el código."""

from unittest.mock import patch

import frappe
from frappe.tests.utils import FrappeTestCase

from fc_molduplastic_frappe_ia.molduplastic_ia import api

SETTINGS = "Molduplastic IA Settings"
USUARIO_GNP = "pruebas.gnp@molduplastic.test"


def _pack_conteo():
	return {
		"analisis": {
			"tipo": "conteo",
			"medida": "piezas",
			"func": "count",
			"total": {"valor": 150},
			"comparativos": {
				"periodo_anterior": {
					"sin_datos": False,
					"valor": 120,
					"variacion": 30,
					"variacion_pct": 25.0,
				},
				"mismo_periodo_ano_anterior": {
					"sin_datos": False,
					"valor": 100,
					"variacion": 50,
					"variacion_pct": 50.0,
				},
			},
			"concentracion": {
				"participacion_pct": 66.7,
				"principales": ["A", "B", "C"],
			},
			"extremos": {
				"mejor": {"grupo": "A", "valor": 100, "base": 1},
				"peor": {"grupo": "B", "valor": 50, "base": 1},
				"atipicos": [],
			},
			"variaciones": [
				{
					"grupo": "A",
					"valor": 100,
					"anterior": 80,
					"variacion": 20,
					"variacion_pct": 25.0,
				}
			],
			"tendencia": [],
		},
		"hallazgos": [],
		"sugerencias": [],
	}


def _pack_efectividad():
	return {
		"analisis": {
			"tipo": "efectividad",
			"total": {"ingresadas": 4064, "recolectadas": 1206, "pct": 29.7},
			"comparativos": {
				"periodo_anterior": {
					"sin_datos": False,
					"pct": 3.5,
					"variacion_pp": 26.2,
				},
				"mismo_periodo_ano_anterior": {
					"sin_datos": True,
					"pct": None,
					"variacion_pp": None,
				},
			},
			"objetivo": {"valor": 75, "brecha_pp": -45.3},
			"extremos": {
				"mejor": {"grupo": "A", "pct": 80.0},
				"peor": {"grupo": "B", "pct": 10.0},
			},
			"concentracion": {
				"participacion_pct": 70.0,
				"principales": ["X", "Y", "Z"],
			},
		},
		"hallazgos": [],
		"sugerencias": [],
	}


class TestLecturaEnCodigo(FrappeTestCase):
	def test_conteo_arma_total_comparativos_concentracion_y_extremos(self):
		texto = api._lectura_en_codigo(_pack_conteo())
		self.assertIn("**Lo que veo**", texto)
		self.assertIn("El total de piezas del período fue 150.", texto)
		self.assertIn("Frente al período anterior (120), subió 25.0%.", texto)
		self.assertIn("A, B y C concentran el 66.7% del total.", texto)
		self.assertIn("El grupo con más piezas fue A (100)", texto)
		# Tres bloques: Lo que veo / Ojo con esto / Qué te sugiero.
		# La hipótesis vive dentro de Ojo con esto y la conclusión es una sola frase.
		self.assertIn("**Ojo con esto**", texto)
		self.assertNotIn("**Qué infiero**", texto)
		self.assertNotIn("**Qué conclusión saco**", texto)
		self.assertNotIn("**En palabras simples**", texto)
		self.assertNotIn("En resumen", texto)
		self.assertIn("sugiere que el cambio", texto)

	def test_efectividad_sin_comparativo_no_repite_el_veredicto(self):
		texto = api._lectura_en_codigo(_pack_efectividad(), con_comparativo=False)
		self.assertIn("La efectividad del período fue 29.7% (1,206 de 4,064 piezas).", texto)
		self.assertIn("45.3 pp por debajo del objetivo de 75%", texto)
		self.assertNotIn("Frente al período anterior", texto)
		self.assertIn("**Ojo con esto**", texto)
		self.assertNotIn("**Qué infiero**", texto)
		self.assertNotIn("**Qué conclusión saco**", texto)
		self.assertNotIn("**En palabras simples**", texto)
		self.assertNotIn("En resumen", texto)
		self.assertIn("La brecha con la meta sugiere", texto)

	def test_depura_secciones_repetidas_y_quita_en_palabras_simples(self):
		texto = (
			"Efectividad por Plaza\n\n"
			"Del 1 de noviembre de 2026 al 30 de noviembre de 2026\n\n"
			"**Lo que veo**\n"
			"- La efectividad del período fue 28.0% (1,611 de 5,753 piezas).\n"
			"- Frente al período anterior (2.6%), subió 25.4 pp.\n"
			"- Las no recolectadas se concentran: X y Y explican el 60.0%.\n\n"
			"**Seguimiento**\n"
			"- Meta: 75%; la efectividad de 28.0% quedó debajo de la meta.\n"
			"- Corte de datos al 18 de diciembre de 2026; confianza: Alta.\n\n"
			"**Ojo con esto**\n"
			"- La efectividad de 28.0% subió 25.4 pp contra el período anterior.\n"
			"- Podría tratarse de un rezago en el registro de las recolecciones.\n\n"
			"**En palabras simples**\n"
			"La efectividad mide qué proporción de las piezas se recolectó.\n\n"
			"**Qué te sugiero**\n"
			"- Revisa las plazas con menor recolección."
		)
		salida = api._depurar_lectura_analitica(texto)
		self.assertNotIn("**En palabras simples**", salida)
		self.assertNotIn("La efectividad mide qué proporción", salida)
		self.assertEqual(salida.count("28.0%"), 1)
		self.assertEqual(salida.count("25.4 pp"), 1)
		self.assertIn("Corte de datos al 18 de diciembre de 2026", salida)
		self.assertIn("Podría tratarse de un rezago", salida)
		self.assertIn("Revisa las plazas con menor recolección", salida)

	def test_fusiona_secciones_repetidas_en_una_sola(self):
		texto = (
			"No recolectadas del estado Yucatán\n\n"
			"Del 1 de diciembre de 2026 al 23 de diciembre de 2026\n\n"
			"**Seguimiento**\n"
			"- El corte real de datos es al 11 de diciembre de 2026.\n\n"
			"**Ojo con esto**\n"
			"- La lectura corresponde a un corte parcial o con rezago.\n\n"
			"**Lo que veo**\n"
			"- El total de no recolectadas del período fue 0.\n\n"
			"**Seguimiento**\n"
			"- Corte de datos al 11 de diciembre de 2026; confianza: Baja.\n"
			"- Presupuesto: presupuestado 11,029 (avance 25.0%).\n\n"
			"**Ojo con esto**\n"
			"- La lectura corresponde a un corte parcial o con rezago.\n\n"
			"**Qué te sugiero**\n"
			"- Validar el corte real de información."
		)
		salida = api._depurar_lectura_analitica(texto)
		self.assertEqual(salida.count("**Seguimiento**"), 1)
		self.assertEqual(salida.count("**Ojo con esto**"), 1)
		self.assertIn("Presupuesto: presupuestado 11,029", salida)
		self.assertIn("El total de no recolectadas del período fue 0.", salida)

	def test_sin_total_no_hay_lectura(self):
		self.assertEqual(api._lectura_en_codigo({"analisis": {"tipo": "efectividad"}}), "")

	def test_hallazgos_y_sugerencias_se_agregan(self):
		pack = _pack_conteo()
		pack["hallazgos"] = [
			{"severidad": "alta", "texto_base": "La marca A concentra el 70%."}
		]
		pack["sugerencias"] = [{"accion": "Revisa la marca A."}]
		texto = api._lectura_en_codigo(pack)
		self.assertIn("**Ojo con esto**", texto)
		self.assertIn("La marca A concentra el 70%.", texto)
		self.assertIn("**Qué te sugiero**", texto)
		self.assertIn("Revisa la marca A.", texto)

	def test_ojo_no_repite_cifras_ya_dichas(self):
		pack = _pack_conteo()
		pack["causas"] = [
			{
				"explicacion": "El total de 150 piezas ya se dijo en Lo que veo.",
				"confianza": "Hipotesis",
			}
		]
		texto = api._lectura_en_codigo(pack)
		self.assertEqual(texto.count("150"), 1)
		self.assertNotIn("ya se dijo en Lo que veo", texto)

	def test_causa_con_cifra_repetida_y_evidencia_nueva_se_muestra(self):
		pack = _pack_conteo()
		pack["causas"] = [
			{
				"clave": "efectividad_concentracion",
				"titulo": "No recolectadas concentradas en pocos grupos",
				"explicacion": (
					"Del total de 150 piezas, 70 no recolectadas se concentran "
					"en dos grupos."
				),
				"confianza": "Evidencia parcial",
			}
		]
		texto = api._lectura_en_codigo(pack)
		self.assertIn("No recolectadas concentradas en pocos grupos", texto)
		self.assertIn("70 no recolectadas", texto)
		self.assertIn("confianza: evidencia parcial", texto)

	def test_asegura_lectura_cuando_el_modelo_omite_las_secciones(self):
		pack = _pack_conteo()
		texto = api._asegurar_lectura_analitica("Hay 150 piezas.", pack)
		self.assertIn("Hay 150 piezas.", texto)
		self.assertIn("**Lo que veo**", texto)
		self.assertIn("El total de piezas del período fue 150.", texto)
		con_secciones = "**Lo que veo**\n- El total de piezas del período fue 150."
		self.assertEqual(
			api._asegurar_lectura_analitica(con_secciones, pack),
			con_secciones,
		)

	def test_asegura_lectura_para_medida_de_dinero_o_conteo_generico(self):
		pack = _pack_conteo()
		pack["analisis"]["tipo"] = "dinero"
		pack["analisis"]["func"] = "sum"
		pack["analisis"]["total"] = {"valor": 1500}
		texto = api._asegurar_lectura_analitica("", pack)
		self.assertIn("**Lo que veo**", texto)
		self.assertIn("El monto del período fue", texto)

	def test_depura_conserva_causas_y_agrega_las_que_el_modelo_omite(self):
		texto = (
			"Efectividad por Plaza\n\n"
			"Del 1 de noviembre de 2026 al 30 de noviembre de 2026\n\n"
			"**Lo que veo**\n"
			"- La efectividad del período fue 28.0%.\n\n"
			"**Ojo con esto**\n"
			"- La efectividad de 28.0% ya se dijo.\n\n"
			"**En palabras simples**\n"
			"La efectividad mide la proporción recolectada.\n\n"
			"**Qué te sugiero**\n"
			"- Revisar las plazas."
		)
		pack = {
			"causas": [
				{
					"clave": "efectividad_concentracion",
					"titulo": "No recolectadas concentradas en pocos grupos",
					"explicacion": (
						"La mayor parte de las piezas no recolectadas se concentra "
						"en pocos grupos; el resultado depende de ellos."
					),
					"confianza": "Evidencia parcial",
				}
			]
		}
		salida = api._depurar_lectura_analitica(texto)
		salida = api._agregar_causas_a_lectura(salida, pack)
		self.assertNotIn("**En palabras simples**", salida)
		self.assertNotIn("ya se dijo", salida)
		self.assertIn("**Ojo con esto**", salida)
		self.assertIn("No recolectadas concentradas en pocos grupos", salida)
		self.assertIn("confianza: evidencia parcial", salida)
		self.assertLess(salida.index("**Ojo con esto**"), salida.index("**Qué te sugiero**"))

	def test_seguimiento_no_repite_resultado_ni_meta_de_lo_que_veo(self):
		pack = _pack_efectividad()
		pack["analisis"]["seguimiento"] = {
			"en_curso": False, "unidad": "Porcentaje",
			"meta": {
				"valor_meta": 75, "cumplimiento": "No cumple",
				"brecha": -45.3, "etiqueta": "Meta",
			},
			"proyeccion": {}, "corte": {},
		}
		texto = api._lectura_en_codigo(pack)
		self.assertNotIn("Meta (", texto)
		self.assertNotIn("resultado:", texto)
		self.assertNotIn("**En palabras simples**", texto)

	def test_periodo_parcial_no_duplica_la_lectura(self):
		pack = _pack_conteo()
		pack["analisis"]["periodo_parcial"] = True
		texto = api._lectura_en_codigo(pack)
		self.assertNotIn("El período actual es parcial", texto)

	def test_una_seccion_de_sugerencias_vacia_se_quita(self):
		texto = api._sin_sugerencias_vacias(
			"**Lo que veo**\n- Algo.\n\n**Qué te sugiero** No hay sugerencias registradas para este corte."
		)
		self.assertNotIn("Qué te sugiero", texto)
		self.assertIn("**Lo que veo**", texto)

	def test_familias_que_no_deben_llevar_lectura(self):
		spec = {"doctype": "Pieza", "group_by": [], "aggregations": [], "fields": []}
		self.assertFalse(
			api._permite_lectura_en_codigo(spec, "ficha del taller CELLINI")
		)
		self.assertFalse(
			api._permite_lectura_en_codigo(
				spec, "porcentaje de no entregadas por taller"
			)
		)
		crecimiento = {
			"doctype": "Pieza",
			"group_by": ["marca", "mes"],
			"aggregations": [{"func": "count", "field": "*", "alias": "piezas"}],
			"fields": [],
			"filters": {},
		}
		self.assertFalse(
			api._permite_lectura_en_codigo(crecimiento, "crecimiento por marca")
		)
		self.assertFalse(api._permite_lectura_en_codigo(spec, "lista los talleres"))
		self.assertTrue(api._permite_lectura_en_codigo(spec, "marcas con más siniestros"))
		self.assertTrue(api._permite_lectura_en_codigo(spec, "dame el resumen de piezas"))


class ConfigAnalisis(FrappeTestCase):
	def setUp(self):
		s = frappe.get_doc(SETTINGS)
		self.previo = {
			"modo_respuesta": s.modo_respuesta,
			"tendencia_periodos": s.tendencia_periodos,
			"comparar_ano_anterior": s.comparar_ano_anterior,
		}
		self.addCleanup(self._restaurar)
		self.configurar(modo_respuesta="Analítico", tendencia_periodos=0, comparar_ano_anterior=1)
		parche = patch.object(api, "_presupuesto_analisis_seg", return_value=600)
		parche.start()
		self.addCleanup(parche.stop)

	def _restaurar(self):
		s = frappe.get_doc(SETTINGS)
		for campo, valor in self.previo.items():
			s.set(campo, valor)
		s.save(ignore_permissions=True)
		frappe.clear_document_cache(SETTINGS, SETTINGS)

	def configurar(self, **campos):
		s = frappe.get_doc(SETTINGS)
		for campo, valor in campos.items():
			s.set(campo, valor)
		s.save(ignore_permissions=True)
		frappe.clear_document_cache(SETTINGS, SETTINGS)


class TestLecturaEnRespuestasDeCodigo(ConfigAnalisis):
	def setUp(self):
		super().setUp()
		frappe.set_user(USUARIO_GNP)
		self.addCleanup(frappe.set_user, "Administrator")

	def test_el_mapa_de_efectividad_trae_lectura_sin_llamar_al_modelo(self):
		with patch.object(api, "explain") as explain:
			res = api.ask("muestra el mapa de efectividad por región en septiembre")
		self.assertTrue(res["ok"], res)
		self.assertIn("**Lo que veo**", res["respuesta"])
		self.assertIn("La efectividad del período fue", res["respuesta"])
		explain.assert_not_called()

	def test_un_conteo_de_codigo_trae_lectura(self):
		with patch.object(api, "explain") as explain:
			res = api.ask("¿qué marcas tienen más siniestros en septiembre?")
		self.assertTrue(res["ok"], res)
		self.assertIn("**Lo que veo**", res["respuesta"])
		self.assertIn("El total de siniestros del período fue", res["respuesta"])
		explain.assert_not_called()

	def test_la_ficha_del_taller_no_duplica_la_lectura(self):
		with patch.object(api, "explain") as explain:
			res = api.ask("ficha del taller CELLINI en septiembre")
		self.assertTrue(res["ok"], res)
		self.assertNotIn("**Lo que veo**", res["respuesta"])
		aviso = res["sugerencia_analisis"]
		self.assertEqual(aviso["motivo"], "ficha_taller")
		self.assertIn("CELLINI", aviso["pregunta"])
		explain.assert_not_called()

	def test_el_resumen_corto_trae_lectura_sin_llamar_al_modelo(self):
		with patch.object(api, "explain") as explain:
			res = api.ask("muestra el resumen de piezas en septiembre")
		self.assertTrue(res["ok"], res)
		self.assertIn("**Lo que veo**", res["respuesta"])
		self.assertIn("El total de recolectadas del período fue", res["respuesta"])
		self.assertIsNone(res["sugerencia_analisis"])
		explain.assert_not_called()


class TestPaqueteLigeroDeSugerencias(FrappeTestCase):
	"""El paquete ligero solo habilita chips: nunca escribe lectura (2026-12-08)."""

	def test_el_paquete_ligero_no_escribe_lectura(self):
		pack = api._pack_de_sugerencias("conteo", {"filters": {}})
		self.assertTrue(pack["solo_sugerencias"])
		self.assertEqual(pack["consultas"], 0)
		self.assertEqual(api._lectura_en_codigo(pack), "")

	def test_la_mezcla_no_permite_lectura(self):
		spec = {"doctype": "Pieza", "fields": [], "aggregations": [], "filters": {}}
		self.assertFalse(
			api._permite_lectura_en_codigo(
				spec,
				"muestrame informacion por estado,efectividad,recolectadas,"
				"no recolectadas,siniestros,total",
			)
		)
