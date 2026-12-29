"""Arquitectura semántica: spans, marco único, matriz y presentación."""

from unittest.mock import patch

import frappe
from frappe.tests.utils import FrappeTestCase

from fc_molduplastic_frappe_ia.molduplastic_ia import (
	api,
	coherencia_semantica,
	marco_semantico,
	modelo_semantico,
	vocabulario,
)

USUARIO_GNP = "pruebas.gnp@molduplastic.test"


class TestVocabularioSpans(FrappeTestCase):
	def test_resuelve_frase_mas_larga_sin_solapes(self):
		pregunta = "siniestros por tipo de centro de reparación"
		menciones = vocabulario.resolver_menciones(pregunta)
		self.assertEqual(len(menciones), 1)
		self.assertEqual(menciones[0]["texto"], "tipo de centro de reparación")
		self.assertEqual(menciones[0]["canonico"], "tipo de cdr")
		self.assertEqual(menciones[0]["inicio"], 15)
		self.assertEqual(menciones[0]["fin"], len(pregunta))
		texto, mismas, correcciones = vocabulario.normalizar_con_menciones(pregunta)
		self.assertEqual(mismas, menciones)
		self.assertEqual(correcciones, [])
		self.assertEqual(texto, "siniestros por tipo de cdr")

	def test_valores_de_catalogo_no_se_reescriben(self):
		menciones = vocabulario.resolver_menciones(
			'piezas del taller "Centro de reparación"'
		)
		self.assertFalse(
			any(m["texto"].lower() == "centro de reparación" for m in menciones)
		)


class TestFuenteUnicaDimensiones(FrappeTestCase):
	def test_metadata_y_alias_salen_del_modelo(self):
		self.assertEqual(modelo_semantico.validar_modelo(), [])
		self.assertEqual(modelo_semantico.etiqueta_dimension("tipo_carga"), "Tipo CDR")
		self.assertIn(
			"tipo de centro de reparacion",
			modelo_semantico.frases_dimension("tipo_carga"),
		)
		self.assertEqual(api.ETIQUETAS_DIMENSION["tipo_carga"], "Tipo CDR")
		self.assertEqual(api.NOMBRES_DIMENSION["tipo de centro de reparacion"], "tipo_carga")
		self.assertEqual(api.NOMBRES_DIMENSION["taller"], "taller_asignado")
		self.assertEqual(api.ETIQUETAS_COLUMNA["tipo_carga"], "Tipo CDR")


class TestMarcoSemanticoUnico(FrappeTestCase):
	def test_marco_canonico_y_conflicto_de_grano(self):
		marco = marco_semantico.construir(
			"cual es la cantidad de siniestros por tipo de centro de reparación"
		)
		self.assertEqual(marco["medida"], "siniestros")
		self.assertEqual(marco["dimensiones"], ["tipo_carga"])
		self.assertEqual(marco["grano"]["medida"], "Siniestro")
		self.assertEqual(marco["grano"]["dimensiones"]["tipo_carga"], "Siniestro")
		self.assertTrue(marco_semantico.es_coherente(marco))
		self.assertEqual(marco["menciones"][0]["canonico"], "tipo de cdr")

		marco_malo = marco_semantico.construir(
			"siniestros por pieza y estatus de recolección"
		)
		self.assertFalse(marco_semantico.es_coherente(marco_malo))
		conflictos = [
			c for c in marco_malo["conflictos"]
			if c.get("tipo") == "medida_dimension_incompatible"
		]
		self.assertEqual(len(conflictos), 1)
		self.assertEqual(conflictos[0]["dimension"], "id_estatus")
		self.assertEqual(conflictos[0]["grano_medida"], "Siniestro")
		self.assertEqual(conflictos[0]["grano_dimension"], "Pieza")

	def test_matriz_medida_dimension(self):
		casos = (
			("siniestros", ["tipo_carga"], True),
			("siniestros", ["parte_pieza"], True),
			("siniestros", ["id_estatus"], False),
			("siniestros", ["id_recoleccion"], False),
			("piezas", ["parte_pieza", "id_estatus"], True),
			("efectividad", ["id_estatus"], True),
			("precio_promedio", ["parte_pieza"], True),
		)
		for medida, dimensiones, coherente in casos:
			self.assertEqual(
				coherencia_semantica.es_coherente(medida, dimensiones),
				coherente,
				(medida, dimensiones),
			)

	def test_spec_canonico_determinista(self):
		pregunta = (
			"cual es la cantidad de siniestros por tipo de centro de reparacion"
		)
		det = api._pregunta_det(pregunta)
		marco = marco_semantico.construir(det)
		spec = api._spec_canonico_desde_marco(marco, det)
		self.assertIsNotNone(spec)
		self.assertEqual(spec["group_by"], ["tipo_carga"])
		self.assertEqual(spec["aggregations"][0]["func"], "count_distinct")
		self.assertEqual(spec["aggregations"][0]["field"], "siniestro")
		self.assertEqual(spec["aggregations"][0]["alias"], "siniestros")
		self.assertEqual(spec["order_by"], [{"field": "siniestros", "dir": "desc"}])
		self.assertGreaterEqual(spec["limit"], 50)
		# Con filtros de valor el atajo canónico los consume con la misma vía
		# universal, sin perderlos; con conflicto de grano no aplica.
		con_filtro = api._pregunta_det(
			"piezas de la marca Nissan por taller en septiembre"
		)
		spec_filtrado = api._spec_canonico_desde_marco(
			marco_semantico.construir(con_filtro), con_filtro
		)
		self.assertIsNotNone(spec_filtrado)
		self.assertEqual(spec_filtrado["filters"].get("marca"), ["=", "NISSAN"])
		self.assertEqual(spec_filtrado["group_by"], ["taller_asignado"])
		conflicto = api._pregunta_det("siniestros por estatus de recolección")
		self.assertIsNone(
			api._spec_canonico_desde_marco(
				marco_semantico.construir(conflicto), conflicto
			)
		)

	def test_ask_usa_spec_canonico_sin_llamar_al_modelo_de_spec(self):
		frappe.set_user(USUARIO_GNP)
		self.addCleanup(frappe.set_user, "Administrator")
		info = {
			"proveedor": "ninguno", "modelo": "m", "prompt": "p", "respuesta": "r",
			"tokens_entrada": 0, "tokens_salida": 0, "latencia_ms": 0,
			"costo_estimado_usd": 0.0, "es_fallback": False, "motivo_fallback": "",
		}
		resultado = {
			"columnas": ["tipo_carga", "siniestros"],
			"filas": [["10", 2]],
			"cobertura": {},
		}
		with patch.object(api, "generate_spec") as generar, patch.object(
			api, "ejecutar", return_value=resultado
		) as ejecutar, patch.object(
			api, "explain", return_value=("Listo.", dict(info))
		), patch.object(
			api, "_analisis_completo", return_value=None
		), patch.object(
			api,
			"_llamada_normalizacion_lexica",
			side_effect=RuntimeError("sin modelo"),
		):
			res = api.ask(
				"cual es la cantidad de siniestros por tipo de centro de reparacion",
				periodo="personalizado",
				desde="2026-09-01",
				hasta="2026-09-05",
			)
		self.assertTrue(res.get("ok"), res)
		generar.assert_not_called()
		spec = ejecutar.call_args.args[0]
		self.assertEqual(spec["group_by"], ["tipo_carga"])
		self.assertEqual(spec["aggregations"][0]["alias"], "siniestros")
		# Presentación centralizada: el id del catálogo no sale a la tabla.
		self.assertEqual(res["columnas"], ["Tipo CDR", "Siniestros"])
		self.assertEqual(res["filas"], [["Taller", "2"]])

	def test_presentacion_tipo_carga_en_tabla_generica(self):
		spec = {
			"doctype": "Pieza", "fields": [], "filters": {},
			"aggregations": [{"func": "count", "field": "*", "alias": "piezas"}],
			"group_by": ["tipo_carga"], "order_by": [], "limit": 50,
		}
		resultado = {
			"columnas": ["tipo_carga", "piezas"],
			"filas": [["10", 5186], ["11", 2]],
			"cobertura": {},
		}
		tabla = api._tabla_para_chat(spec, resultado, [])
		self.assertEqual(tabla["columnas"], ["Tipo CDR", "Piezas"])
		self.assertEqual(tabla["filas"], [["Taller", 5186], ["Agencia", 2]])
