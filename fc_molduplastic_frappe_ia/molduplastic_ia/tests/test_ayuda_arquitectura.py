"""Variantes de peticiones de explicación de la nueva arquitectura."""

from unittest.mock import patch

import frappe
from frappe.tests.utils import FrappeTestCase

from fc_molduplastic_frappe_ia.molduplastic_ia import api, ayuda


class TestAyudaArquitectura(FrappeTestCase):
	def test_variantes_generales_de_la_nueva_arquitectura(self):
		for pregunta in (
			"¿Qué es la nueva arquitectura?",
			"explícame la arquitectura del asistente",
			"¿Qué cambió con la nueva arquitectura?",
			"¿Qué hay de nuevo en el asistente?",
			"dame una visión general de la nueva arquitectura",
			"¿En qué consiste la arquitectura semántica?",
			"háblame de los nuevos módulos",
			"¿Qué incluye la capa semántica?",
			"quiero entender el contrato único",
			"¿Puedes explicarme la arquitectura?",
			"¿Me explicas qué hay de nuevo?",
		):
			with self.subTest(pregunta=pregunta):
				self.assertEqual(ayuda.detectar_tipo(pregunta), "arquitectura", pregunta)
				res = ayuda.responder(pregunta, user="Administrator")
				self.assertEqual(res["clave"], "arquitectura_general", pregunta)
				self.assertIn("**Nueva arquitectura del asistente**", res["texto"])
				self.assertEqual(res["sugerencias"], [])

	def test_variantes_por_componente_y_clave(self):
		casos = {
			"arquitectura_seguimiento": (
				"¿Qué es el seguimiento de cierre?",
				"explícame el bloque Seguimiento",
				"¿Cómo funciona el seguimiento?",
				"¿Qué significa proyección de cierre?",
				"¿Cómo se calcula la proyección de cierre?",
				"¿Qué es el ritmo necesario?",
				"¿Qué quiere decir proyección no confiable?",
				"explícame cómo va el cierre del mes",
			),
			"arquitectura_metas": (
				"¿Qué es una meta?",
				"explícame las metas",
				"¿Cómo funciona una meta en el asistente?",
				"¿Qué significa meta?",
				"¿Qué es el cumplimiento?",
				"¿Qué es la brecha?",
				"diferencia entre meta y objetivo",
				"¿Cómo se calcula la brecha?",
			),
			"arquitectura_presupuestos": (
				"¿Qué es un presupuesto?",
				"explícame los presupuestos",
				"¿Cómo funciona el presupuesto mensual?",
				"¿Cómo se calcula el esperado a la fecha?",
				"¿Qué es la desviación de presupuesto?",
				"¿Qué significa IA Presupuesto?",
				"¿Qué es la tolerancia porcentual?",
				"quiero entender el forecast del presupuesto",
			),
			"arquitectura_alertas": (
				"¿Qué son las alertas proactivas?",
				"explícame las alertas",
				"¿Cómo funciona una regla de alerta?",
				"¿Qué es el motor de alertas?",
				"¿Qué es el digest?",
				"¿Cómo se evalúan las alertas?",
				"¿Qué es una notificación proactiva?",
			),
			"arquitectura_calidad": (
				"¿Qué es la calidad de datos?",
				"explícame el linaje",
				"¿Qué significa confianza en la respuesta?",
				"¿Qué es un restatement?",
				"¿Qué quiere decir dato parcial?",
				"¿Cómo se calcula la cobertura?",
				"¿Qué es la frescura de datos?",
				"¿Qué es el corte de datos?",
				"¿Qué es la base insuficiente?",
			),
			"arquitectura_pronostico": (
				"¿Qué es el pronóstico?",
				"explícame la tendencia",
				"¿Cómo funciona el promedio móvil?",
				"¿Qué es la estacionalidad?",
				"¿Cómo se calcula la regresión lineal?",
				"¿Qué es el run rate?",
				"¿Qué es la estimación de cierre?",
				"¿Qué es un método de pronóstico?",
			),
			"arquitectura_metricas": (
				"¿Qué es una métrica gobernada?",
				"explícame el catálogo de métricas",
				"¿Cómo funciona el motor semántico?",
				"¿Qué es el glosario validado?",
				"¿Qué es el vocabulario aprendido?",
				"¿Qué es una medida base?",
				"¿Qué es el contrato semántico?",
				"¿Qué es una expresión de métrica?",
			),
			"arquitectura_evaluacion": (
				"¿Qué es la evaluación continua?",
				"explícame el set dorado",
				"¿Qué es el gate de regresiones?",
				"¿Cómo funciona la caché semántica?",
				"¿Qué son los agregados materializados?",
				"¿Qué es la época de datos?",
			),
			"arquitectura_escenarios": (
				"¿Qué es el drill-down?",
				"explícame los breadcrumbs",
				"¿Qué es un escenario hipotético?",
				"¿Cómo funciona la simulación?",
				"¿Qué es la navegación multinivel?",
			),
			"arquitectura_alias": (
				"¿Qué es un alias de datos?",
				"explícame la normalización de valores",
				"¿Qué son los valores equivalentes?",
				"¿Qué es IA Alias Dato?",
			),
		}
		for clave_esperada, preguntas in casos.items():
			for pregunta in preguntas:
				with self.subTest(pregunta=pregunta):
					self.assertEqual(ayuda.detectar_tipo(pregunta), "arquitectura", pregunta)
					res = ayuda.responder(pregunta, user="Administrator")
					self.assertEqual(res["tipo"], "arquitectura", pregunta)
					self.assertEqual(res["clave"], clave_esperada, pregunta)
					self.assertTrue(res["texto"], pregunta)
					self.assertEqual(res["sugerencias"], [], pregunta)

	def test_diferencia_entre_meta_y_presupuesto_combina_conceptos(self):
		res = ayuda.responder("¿Cuál es la diferencia entre meta y presupuesto?", user="Administrator")
		self.assertEqual(res["tipo"], "arquitectura")
		self.assertEqual(res["clave"], "arquitectura_metas")
		self.assertIn("Metas y objetivos", res["texto"])
		self.assertIn("Presupuestos", res["texto"])

	def test_no_confunde_consultas_de_datos_con_explicaciones(self):
		for pregunta, esperado in (
			("¿Cuál es la meta de efectividad de septiembre?", None),
			("¿Cuánto presupuesto se consumió en septiembre?", None),
			("muéstrame el seguimiento de piezas del mes", None),
			("¿Cómo va el presupuesto en septiembre?", None),
			("¿Cuál es la efectividad por taller en septiembre?", None),
			("¿Qué es la efectividad por taller en septiembre?", None),
			("¿Qué es efectividad?", "definicion"),
			("¿Cómo se calcula la efectividad?", "metodologia"),
			("¿Cómo funciona el asistente?", "capacidades"),
			("¿Cómo funciona?", "capacidades"),
			("explícame la efectividad de septiembre", None),
			("explícame cómo funciona el sistema de recolección en septiembre", None),
		):
			with self.subTest(pregunta=pregunta):
				self.assertEqual(ayuda.detectar_tipo(pregunta), esperado, pregunta)

	def test_ask_responde_arquitectura_sin_modelo_ni_bd(self):
		frappe.set_user("Administrator")
		self.addCleanup(frappe.set_user, "Administrator")
		with patch.object(api, "generate_spec") as generar, \
			patch.object(api, "ejecutar") as ejecutar, \
			patch.object(ayuda, "_texto_de_catalogo", side_effect=AssertionError("no debe leer IA Ayuda")):
			res = api.ask("explícame la nueva arquitectura", universo="TODAS")
		self.assertTrue(res.get("ok"), res)
		self.assertTrue(res.get("sin_consulta"))
		self.assertEqual(res.get("intencion"), "arquitectura")
		self.assertEqual(res.get("ayuda_tipo"), "arquitectura")
		self.assertEqual(res.get("ayuda_origen"), "codigo")
		self.assertIn("**Nueva arquitectura del asistente**", res["respuesta"])
		self.assertEqual(res.get("preguntas_sugeridas"), [])
		generar.assert_not_called()
		ejecutar.assert_not_called()

	def test_respuesta_conocida_de_arquitectura_no_lee_ia_ayuda(self):
		with patch.object(ayuda, "_texto_de_catalogo", side_effect=AssertionError("no debe leer IA Ayuda")):
			res = ayuda.responder("¿Qué es una meta?", user="Administrator")
		self.assertEqual(res["tipo"], "arquitectura")
		self.assertEqual(res["clave"], "arquitectura_metas")
		self.assertEqual(res["origen"], "codigo")
		self.assertIn("IA Meta", res["texto"])

	def test_pregunta_abierta_de_arquitectura_ya_no_se_responde_como_ayuda(self):
		frappe.set_user("Administrator")
		self.addCleanup(frappe.set_user, "Administrator")
		pregunta = "explícame cómo se conecta la capa de pruebas automáticas con los datos"
		self.assertIsNone(ayuda.detectar_tipo(pregunta))
		self.assertIsNone(ayuda.responder_arquitectura(pregunta))
		self.assertIsNone(ayuda.responder(pregunta, user="Administrator"))
		self.assertFalse(hasattr(ayuda, "es_explicacion_abierta"))
		info = {
			"proveedor": "F", "modelo": "m", "prompt": "p", "respuesta": "r",
			"tokens_entrada": 10, "tokens_salida": 20, "latencia_ms": 5,
			"costo_estimado_usd": 0.0, "es_fallback": False, "motivo_fallback": "",
		}
		with patch.object(
			api, "generate_spec", return_value=({"out_of_scope": True}, info)
		) as generar, patch.object(api, "ejecutar") as ejecutar, \
			patch.object(ayuda, "_texto_de_catalogo", side_effect=AssertionError("no debe leer IA Ayuda")):
			res = api.ask(pregunta, universo="TODAS")
		self.assertTrue(res.get("ok"), res)
		self.assertTrue(res.get("fuera_de_alcance"), res)
		self.assertNotIn("ayuda_tipo", res)
		self.assertNotIn("ayuda_origen", res)
		generar.assert_called_once()
		ejecutar.assert_not_called()

	def test_capacidades_dinamicas_sin_ia_ayuda_y_variantes(self):
		variantes = (
			"¿Qué puedes hacer?",
			"¿En qué me puedes ayudar?",
			"¿Con qué puedes ayudarme?",
			"¿Cómo me puedes ayudar?",
			"¿Qué herramientas tienes?",
			"¿Cuáles son tus funciones?",
			"¿Para qué sirves?",
			"¿Qué puedo preguntar?",
			"¿Qué puedes consultar?",
			"muéstrame lo que puedes hacer",
			"ayuda",
		)
		for pregunta in variantes:
			with self.subTest(pregunta=pregunta):
				self.assertEqual(ayuda.detectar_tipo(pregunta), "capacidades", pregunta)
				with patch.object(ayuda, "_texto_de_catalogo", side_effect=AssertionError("no debe leer IA Ayuda")):
					res = ayuda.responder(pregunta, user="Administrator")
				self.assertEqual(res["tipo"], "capacidades", pregunta)
				self.assertEqual(res["origen"], "codigo", pregunta)
				self.assertIn("Medir y resumir", res["texto"], pregunta)
				self.assertIn("Analizar el cierre y la confianza", res["texto"], pregunta)
				self.assertEqual(res["sugerencias"], [], pregunta)

	def test_ask_capacidades_es_sin_modelo_bd_y_sin_ia_ayuda(self):
		frappe.set_user("Administrator")
		self.addCleanup(frappe.set_user, "Administrator")
		with patch.object(api, "generate_spec") as generar, \
			patch.object(api, "ejecutar") as ejecutar, \
			patch.object(ayuda, "_texto_de_catalogo", side_effect=AssertionError("no debe leer IA Ayuda")):
			res = api.ask("¿Qué puedes hacer?", universo="TODAS")
		self.assertTrue(res.get("ok"), res)
		self.assertEqual(res.get("intencion"), "capacidades")
		self.assertEqual(res.get("ayuda_origen"), "codigo")
		self.assertIn("Medir y resumir", res["respuesta"])
		self.assertIn("Seguimiento de cierre", res["respuesta"])
		self.assertEqual(res.get("preguntas_sugeridas"), [])
		generar.assert_not_called()
		ejecutar.assert_not_called()

	def test_respuestas_de_ayuda_sin_chips_y_bienvenida_con_un_ejemplo(self):
		for pregunta in (
			"hola",
			"muchas gracias",
			"hasta luego",
			"¿Qué puedes hacer?",
			"¿Cómo cambio el período?",
			"¿Puedo ver otra aseguradora?",
			"¿Cómo se calcula la efectividad?",
			"¿Qué es efectividad?",
			"¿Qué es una meta?",
			"explícame la nueva arquitectura",
		):
			with self.subTest(pregunta=pregunta):
				res = ayuda.responder(pregunta, user="Administrator")
				self.assertEqual(res["sugerencias"], [], pregunta)
		self.assertEqual(ayuda.sugerencias_capacidades(), [])
		self.assertEqual(ayuda.sugerencias_arquitectura(), [])
		self.assertEqual(ayuda.sugerencias_de("saludo"), [])
		self.assertEqual(ayuda.sugerencias_de("metodologia"), [])
		self.assertEqual(ayuda.sugerencias_de("definicion"), [])
		self.assertEqual(ayuda.sugerencias_de("arquitectura_general"), [])
		self.assertEqual(api.ayuda_inicio()["ejemplos"], ["¿Qué puedes hacer?"])

	def test_entradas_de_arquitectura_en_ayuda_y_sugerencias(self):
		claves = [fila["clave"] for fila in ayuda.AYUDA_DEFECTO]
		self.assertEqual(len(claves), len(set(claves)))
		for clave in (
			"arquitectura_general",
			"arquitectura_seguimiento",
			"arquitectura_metas",
			"arquitectura_presupuestos",
			"arquitectura_alertas",
			"arquitectura_calidad",
			"arquitectura_pronostico",
			"arquitectura_metricas",
			"arquitectura_evaluacion",
			"arquitectura_escenarios",
			"arquitectura_alias",
		):
			self.assertIn(clave, claves)
		self.assertEqual(ayuda.sugerencias_de("arquitectura_general"), [])
