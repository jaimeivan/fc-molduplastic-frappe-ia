"""Entrada abierta: destinos tipados, lectura semántica y proveedor de modelo."""

import json
from unittest.mock import patch

import frappe
from frappe.tests.utils import FrappeTestCase

from fc_molduplastic_frappe_ia.molduplastic_ia import (
	api,
	interpretacion_abierta,
	lexico_asistido,
	vocabulario,
)


class TestDestinosTipados(FrappeTestCase):
	def test_acciones_son_destinos_validos(self):
		self.assertEqual(vocabulario.tipo_destino("muestra"), "accion")
		self.assertEqual(vocabulario.tipo_destino("mostrar"), "accion")
		self.assertEqual(vocabulario.canonico_valido("muestra"), "muestra")
		self.assertIn("muestra", vocabulario.canonicos_validos("accion"))
		self.assertEqual(vocabulario.tipo_destino("taller"), "dimension")
		self.assertEqual(vocabulario.tipo_destino("pendientes"), "medida")
		self.assertIsNone(vocabulario.canonico_valido("inventado"))

	def test_el_normalizador_acepta_mapear_verbo_a_accion(self):
		respuesta = json.dumps({					"mapeos": [{
					"original": "visualiza",
					"canonico": "muestra",
					"tipo": "accion",
					"confianza": 0.95,
					"aprender": True,
				}]
		})
		pregunta = "visualiza las piezas pendientes por plaza"
		aceptados, rechazados = lexico_asistido.validar_respuesta(
			respuesta, pregunta
		)
		self.assertTrue(aceptados, rechazados)
		self.assertEqual(aceptados[0]["canonico"], "muestra")
		self.assertTrue(lexico_asistido.destino_valido("muestra"))
		texto, _ = lexico_asistido.aplicar_mapeos(pregunta, aceptados)
		self.assertIn("muestra", texto)


class TestInterpretacionAbierta(FrappeTestCase):
	def test_valida_lectura_tipadas_y_descarta_invalidos(self):
		respuesta = json.dumps({
			"entidad": "Pieza",
			"operacion": "conteo_agrupado",
			"accion": "despliega",
			"medida": "pendientes",
			"dimensiones": ["plaza", "inventada"],
			"agrupacion": ["plaza"],
			"filtros": [
				{"concepto": "marca", "valor": "Nissan", "operador": "incluir"},
				{"concepto": "inventado", "valor": "x"},
			],
			"periodo": {"tipo": "mes_actual", "texto": ""},
			"orden": "desc",
			"limite": 50,
			"confianza": 0.9,
			"terminos_no_resueltos": [],
		})
		lectura, errores = interpretacion_abierta.validar_respuesta(respuesta)
		self.assertIsNotNone(lectura)
		self.assertEqual(lectura["medida"], "pendientes")
		self.assertEqual(lectura["agrupacion"], ["plaza"])
		self.assertEqual(lectura["dimensiones"], ["plaza"])
		self.assertEqual(lectura["filtros"][0]["concepto"], "marca")
		self.assertEqual(lectura["confianza"], 0.9)
		self.assertTrue(errores)
		# La acción no canónica se conserva como declarada pero no se usa.
		self.assertEqual(lectura["accion"], "")

	def test_valida_medida_invalida_como_no_resuelta(self):
		lectura, errores = interpretacion_abierta.validar_respuesta(
			json.dumps({
				"entidad": "Pieza",
				"operacion": "conteo",
				"medida": "inventada",
				"confianza": 0.8,
			})
		)
		self.assertIsNotNone(lectura)
		self.assertEqual(lectura["medida"], "")
		self.assertTrue(any("medida inválida" in e for e in errores))

	def test_proveedor_modelo_solo_cuando_la_ruta_determinista_es_debil(self):
		respuesta = json.dumps({
			"entidad": "Pieza",
			"operacion": "conteo_agrupado",
			"accion": "mostrar",
			"medida": "piezas",
			"agrupacion": ["plaza"],
			"filtros": [],
			"periodo": {"tipo": "mes_actual", "texto": ""},
			"confianza": 0.9,
		})
		info = {"proveedor": "Falso", "modelo": "simulado"}
		with patch.object(
			api,
			"_llamada_lectura_abierta",
			return_value=(respuesta, info),
		) as llamar, patch.object(
			api, "_permitir_lectura_abierta", return_value=True
		):
			# Con lectura determinista fuerte no se llama al modelo.
			self.assertIsNone(
				api._proveedor_llm_abierto(
					"cuántas piezas hay por plaza en septiembre"
				)
			)
			llamar.assert_not_called()
			# Con una frase abierta sin lectura determinista, sí.
			candidato = api._proveedor_llm_abierto(
				"despliega los chunches por plaza"
			)
		self.assertIsNotNone(candidato)
		self.assertEqual(candidato["fuente"], "modelo_abierto")
		self.assertEqual(candidato["lectura"]["agrupacion"], ["plaza"])
		self.assertGreater(candidato["puntaje"], 40)

	def test_spec_desde_lectura_abierta_usa_medida_y_dimension_canonicas(self):
		lectura = {
			"entidad": "Pieza",
			"operacion": "conteo_agrupado",
			"medida": "pendientes",
			"dimensiones": ["plaza"],
			"agrupacion": ["plaza"],
			"filtros": [],
			"periodo": {"tipo": "mes_actual", "texto": ""},
			"orden": "desc",
			"limite": 50,
		}
		spec = api._spec_desde_lectura_abierta(
			lectura, "despliega los pendientes por plaza"
		)
		self.assertEqual(spec["doctype"], "Pieza")
		self.assertEqual(spec["group_by"], ["id_plaza"])
		self.assertEqual(spec["aggregations"][0]["alias"], "pendientes")
		self.assertEqual(spec["order_by"], [{"field": "pendientes", "dir": "desc"}])
		self.assertEqual(
			spec["filters"]["id_estatus"], ["is", "empty"]
		) if "id_estatus" in spec["filters"] else None
		self.assertTrue(
			any(
				a.get("filtros", {}).get("id_estatus") == ["is", "empty"]
				for a in spec["aggregations"]
			)
		)

	def test_el_planificador_elige_el_proveedor_abierto_si_la_ruta_determinista_es_debil(self):
		respuesta = json.dumps({
			"entidad": "Pieza",
			"operacion": "conteo_agrupado",
			"accion": "mostrar",
			"medida": "pendientes",
			"agrupacion": ["plaza"],
			"filtros": [],
			"periodo": {"tipo": "mes_actual", "texto": ""},
			"orden": "desc",
			"limite": 50,
			"confianza": 0.9,
		})
		with patch.object(
			api,
			"_llamada_lectura_abierta",
			return_value=(respuesta, {"proveedor": "Falso", "modelo": "simulado"}),
		), patch.object(api, "_permitir_lectura_abierta", return_value=True):
			plan = api._planificar_turno("despliega los chunches por plaza")
		self.assertEqual(plan["accion"], "continuar_flujo")
		self.assertEqual(plan["fuente"], "modelo_abierto")
		self.assertEqual(plan["lectura"]["medida"], "pendientes")
		self.assertEqual(plan["lectura"]["agrupacion"], ["plaza"])

	def test_la_clave_abierta_no_depende_del_diccionario_de_palabras(self):
		# Cualquier verbo desconocido no debe producir error de vocabulario:
		# se ignora/clasifica como acción y la lectura sigue siendo válida.
		mensajes = interpretacion_abierta.construir_mensajes(
			"zarandea las piezas pendientes por plaza"
		)
		self.assertIn("lenguaje natural abierto", mensajes[0]["content"].lower())
		self.assertIn("accion", mensajes[0]["content"])
		self.assertIn("zarandea", mensajes[1]["content"])
		# `muestra` es acción canónica, no término de negocio.
		self.assertIn("muestra", mensajes[0]["content"])
