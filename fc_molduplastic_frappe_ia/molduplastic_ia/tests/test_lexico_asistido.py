"""Fase 12: normalización léxica asistida por el modelo.

Pruebas puras (detección, validación, aplicación y aprendizaje) e integración
con `api._normalizar_pregunta_asistida` usando el modelo simulado. Ninguna
prueba llama a un proveedor real.
"""

import json
from unittest.mock import patch

import frappe
from frappe.tests.utils import FrappeTestCase

from fc_molduplastic_frappe_ia.molduplastic_ia import api, lexico_asistido, vocabulario

TERMINOS_DE_PRUEBA = (
	"despacharon", "despachadas", "zarparon", "festinaron", "relampaguearon",
)


class TestLexicoAsistidoPuro(FrappeTestCase):
	def setUp(self):
		vocabulario.limpiar_cache()

	def test_detecta_verbos_desconocidos_y_no_marca_lenguaje_conocido(self):
		desconocidos = lexico_asistido.detectar_desconocidos(
			"cuántas piezas se despacharon por taller en septiembre"
		)
		self.assertEqual([d["termino"] for d in desconocidos], ["despacharon"])
		self.assertEqual(
			lexico_asistido.detectar_desconocidos(
				"cuántas piezas no han sido recolectadas por taller en septiembre"
			),
			[],
		)
		# La morfología existente ya reconoce "siniestralidad".
		self.assertEqual(
			lexico_asistido.detectar_desconocidos(
				"cuál es la siniestralidad por taller"
			),
			[],
		)

	def test_no_toca_valores_de_catalogo(self):
		self.assertEqual(
			lexico_asistido.detectar_desconocidos(
				"piezas del taller ACCIDENTES SA en septiembre"
			),
			[],
		)
		# Siglas de tres letras en mayúsculas (GWM, KIA, BMW) son catálogo.
		self.assertEqual(
			lexico_asistido.detectar_desconocidos(
				"ficha de GWM SOLANA ACUEDUCTO"
			),
			[],
		)

	def test_valida_y_aplica_mapeo_al_vocabulario_cerrado(self):
		pregunta = "cuántas piezas se despacharon por taller en septiembre"
		respuesta = json.dumps(
			{
				"mapeos": [
					{
						"original": "despacharon",
						"canonico": "recolectadas",
						"tipo": "verbo",
						"confianza": 0.94,
					}
				]
			}
		)
		aceptados, rechazados = lexico_asistido.validar_respuesta(
			respuesta, pregunta
		)
		self.assertEqual(rechazados, [])
		self.assertEqual(len(aceptados), 1)
		self.assertEqual(aceptados[0]["canonico"], "recolectadas")
		texto, aplicados = lexico_asistido.aplicar_mapeos(pregunta, aceptados)
		self.assertIn("recolectadas", texto)
		self.assertNotIn("despacharon", texto)
		self.assertEqual(len(aplicados), 1)

	def test_rechaza_destinos_inventados_original_ausente_y_protegidos(self):
		pregunta = "cuántas piezas del taller ACCIDENTES SA se zarparon"
		respuesta = {
			"mapeos": [
				{
					"original": "zarparon",
					"canonico": "inventado",
					"confianza": 0.99,
				},
				{
					"original": "inexistente",
					"canonico": "recolectadas",
					"confianza": 0.99,
				},
				{
					"original": "ACCIDENTES",
					"canonico": "recolectadas",
					"confianza": 0.99,
				},
			]
		}
		aceptados, rechazados = lexico_asistido.validar_respuesta(
			respuesta, pregunta
		)
		self.assertEqual(aceptados, [])
		self.assertEqual(len(rechazados), 3)

	def test_confianza_baja_no_se_aplica_ni_aprende(self):
		pregunta = "cuántas piezas se zarparon por taller"
		respuesta = {
			"mapeos": [
				{
					"original": "zarparon",
					"canonico": "recolectadas",
					"confianza": 0.2,
				}
			]
		}
		aceptados, rechazados = lexico_asistido.validar_respuesta(
			respuesta, pregunta
		)
		self.assertEqual(aceptados, [])
		self.assertEqual(len(rechazados), 1)

	def test_aprender_solo_mapas_estables_y_no_comunes(self):
		aceptados = [
			{
				"original": "despacharon",
				"termino": "despacharon",
				"canonico": "recolectadas",
				"confianza": 0.93,
				"aprender": True,
			},
			{
				"original": "despachadas",
				"termino": "despachadas",
				"canonico": "recolectadas",
				"confianza": 0.70,
				"aprender": True,
			},
			{
				"original": "común",
				"termino": "comun",
				"canonico": "recolectadas",
				"confianza": 0.99,
				"aprender": True,
			},
			{
				"original": "zarparon",
				"termino": "zarparon",
				"canonico": "recolectadas",
				"confianza": 0.99,
				"aprender": False,
			},
		]
		aprendibles = lexico_asistido.mapeos_aprendibles(aceptados)
		self.assertEqual([m["termino"] for m in aprendibles], ["despacharon"])

	def test_el_prompt_es_schema_cerrado_y_no_pide_sql(self):
		mensajes = lexico_asistido.construir_mensajes(
			"cuántas piezas se despacharon por taller",
			lexico_asistido.detectar_desconocidos(
				"cuántas piezas se despacharon por taller"
			),
		)
		self.assertEqual(mensajes[0]["role"], "system")
		self.assertIn("No escribas SQL", mensajes[0]["content"])
		self.assertIn("mapeos", mensajes[0]["content"])
		self.assertIn("despacharon", mensajes[1]["content"])


class TestLexicoAsistidoIntegracion(FrappeTestCase):
	def setUp(self):
		frappe.set_user("Administrator")
		self.addCleanup(frappe.set_user, "Administrator")
		vocabulario.limpiar_cache()
		self._limpiar()

	def tearDown(self):
		self._limpiar()
		vocabulario.limpiar_cache()

	def _limpiar(self):
		for termino in TERMINOS_DE_PRUEBA:
			for name in frappe.get_all(
				"IA Vocabulario",
				filters={"termino": termino},
				pluck="name",
			):
				frappe.delete_doc(
					"IA Vocabulario", name, force=True, ignore_permissions=True
				)

	def test_normaliza_con_modelo_simulado_y_aprende_el_termino(self):
		respuesta = json.dumps(
			{
				"mapeos": [
					{
						"original": "despacharon",
						"canonico": "recolectadas",
						"tipo": "verbo",
						"confianza": 0.94,
						"aprender": True,
					}
				]
			}
		)
		info_log = {
			"proveedor": "Falso",
			"modelo": "simulado",
			"tokens_entrada": 10,
			"tokens_salida": 10,
			"latencia_ms": 1,
			"costo_estimado_usd": 0.0,
			"es_fallback": False,
			"motivo_fallback": "",
		}
		with patch.object(
			api,
			"_llamada_normalizacion_lexica",
			return_value=(respuesta, info_log),
		) as llamar:
			normalizada, info = api._normalizar_pregunta_asistida(
				"cuántas piezas se despacharon por taller en septiembre"
			)
		llamar.assert_called_once()
		self.assertTrue(info["aplicado"])
		self.assertIn("recolectadas", normalizada)
		self.assertTrue(
			api._pide_recolectadas(api._pregunta_det(normalizada))
		)
		self.assertTrue(
			frappe.db.get_value("IA Vocabulario", {"termino": "despacharon"}, "name")
		)
		self.assertEqual(
			frappe.db.get_value("IA Vocabulario", {"termino": "despacharon"}, "canonico"),
			"recolectadas",
		)

		# Segunda vez: ya está aprendido; no se vuelve a llamar al modelo.
		with patch.object(
			api, "_llamada_normalizacion_lexica", side_effect=AssertionError("no llamar")
		):
			otra, info2 = api._normalizar_pregunta_asistida(
				"piezas que despacharon por taller en septiembre"
			)
		self.assertFalse(info2["desconocidos"])
		self.assertIn("recolectadas", api._pregunta_det(otra))

	def test_ask_usa_la_pregunta_normalizada_en_las_detecciones(self):
		respuesta = json.dumps(
			{
				"mapeos": [
					{
						"original": "despacharon",
						"canonico": "recolectadas",
						"tipo": "verbo",
						"confianza": 0.94,
						"aprender": True,
					}
				]
			}
		)
		info = {
			"proveedor": "Falso", "modelo": "simulado", "tokens_entrada": 1,
			"tokens_salida": 1, "latencia_ms": 1, "costo_estimado_usd": 0.0,
			"es_fallback": False, "motivo_fallback": "",
		}
		spec = {
			"doctype": "Pieza",
			"fields": [],
			"filters": {
				"fecha_hora_carga": [
					"between", "2026-09-01 00:00:00", "2026-09-30 23:59:59",
				],
			},
			"aggregations": [{"func": "count", "field": "*", "alias": "piezas"}],
			"group_by": ["taller_asignado"],
			"order_by": [],
			"limit": 50,
		}
		original = api._pregunta_det
		vistos = []

		def spy(texto):
			vistos.append(texto)
			return original(texto)

		with patch.object(
			api,
			"_llamada_normalizacion_lexica",
			return_value=(respuesta, info),
		), patch.object(api, "_pregunta_det", side_effect=spy), \
			patch.object(api, "generate_spec", return_value=(spec, info)), \
			patch.object(api, "explain", return_value=("Listo.", dict(info))), \
			patch.object(api, "_analisis_completo", return_value=None), \
			patch.object(
				api,
				"ejecutar",
				return_value={
					"columnas": ["Taller", "Piezas"], "filas": [["A", 5]],
					"cobertura": {}, "total_filas": 1,
				},
			), \
			patch.object(api, "_aclaracion_necesaria", return_value=None):
			resultado = api.ask(
				"cuántas piezas se despacharon por taller en septiembre",
				universo="TODAS",
			)
		self.assertTrue(resultado.get("ok"), resultado)
		self.assertTrue(vistos)
		self.assertIn("recolectadas", vistos[0])
		self.assertNotIn("despacharon", vistos[0])
		self.assertTrue(
			frappe.db.get_value("IA Vocabulario", {"termino": "despacharon"}, "name")
		)

	def test_si_el_modelo_falla_la_pregunta_sigue_normal(self):
		with patch.object(
			api, "_llamada_normalizacion_lexica", side_effect=RuntimeError("caído")
		):
			pregunta = "cuántas piezas se zarparon por taller en septiembre"
			normalizada, info = api._normalizar_pregunta_asistida(pregunta)
		self.assertEqual(normalizada, pregunta)
		self.assertFalse(info["aplicado"])
		self.assertIn("caído", info["error"])

	def test_respuesta_del_modelo_invalida_no_cambia_la_pregunta(self):
		with patch.object(
			api,
			"_llamada_normalizacion_lexica",
			return_value=(
				json.dumps(
					{
						"mapeos": [
							{
								"original": "festinaron",
								"canonico": "inventado",
								"confianza": 0.99,
							}
						]
					}
				),
				{},
			),
		):
			pregunta = "piezas que festinaron por taller"
			normalizada, info = api._normalizar_pregunta_asistida(pregunta)
		self.assertEqual(normalizada, pregunta)
		self.assertFalse(info["aplicado"])
		self.assertTrue(info["rechazados"])
		self.assertFalse(
			frappe.db.get_value("IA Vocabulario", {"termino": "festinaron"}, "name")
		)
