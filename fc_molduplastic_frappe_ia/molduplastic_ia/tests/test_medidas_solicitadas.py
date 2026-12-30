"""Lista tipada de medidas solicitadas: extracción, spec, contrato y tabla."""

from unittest.mock import patch

import frappe
from frappe.tests.utils import FrappeTestCase

from fc_molduplastic_frappe_ia.molduplastic_ia import (
	api,
	contrato,
	descomposicion,
	marco_semantico,
)

USUARIO_GNP = "pruebas.gnp@molduplastic.test"
INFO = {
	"proveedor": "mock",
	"modelo": "mock",
	"prompt": "p",
	"respuesta": "r",
	"tokens_entrada": 0,
	"tokens_salida": 0,
	"latencia_ms": 0,
	"costo_estimado_usd": 0.0,
	"es_fallback": False,
	"motivo_fallback": "",
}


def _base(filtros=None):
	return {
		"doctype": "Pieza",
		"fields": [],
		"filters": dict(filtros or {}),
		"aggregations": [{"func": "count", "field": "*", "alias": "piezas"}],
		"group_by": [],
		"order_by": [],
		"limit": 1,
		"render_chart": None,
		"out_of_scope": False,
	}


class TestMedidasSolicitadas(FrappeTestCase):
	def test_descomposicion_expone_lista_canonica_ordenada(self):
		casos = {
			"dame ingresadas,recolectadas y pendientes": [
				"ingresadas", "recolectadas", "pendientes",
			],
			"dame ingresadas, recolectadas, siniestros y pendientes": [
				"ingresadas", "recolectadas", "siniestros", "pendientes",
			],
			"total, siniestros y pendientes": [
				"ingresadas", "siniestros", "pendientes",
			],
			"pendientes, ingresadas y pendientes": [
				"pendientes", "ingresadas",
			],
			"piezas recolectadas y pendientes en septiembre": [
				"recolectadas", "pendientes",
			],
		}
		for pregunta, esperado in casos.items():
			det = api._pregunta_det(pregunta)
			datos = descomposicion.descomponer(det)
			self.assertEqual(datos["medidas_solicitadas"], esperado, pregunta)
			self.assertEqual(
				marco_semantico.construir(det)["medidas_solicitadas"],
				esperado,
				pregunta,
			)

	def test_no_confunde_medida_con_clasificador(self):
		det = api._pregunta_det(
			"¿Qué siniestros tienen piezas pendientes todavía?"
		)
		self.assertEqual(descomposicion.descomponer(det)["medidas_solicitadas"], ["pendientes"])
		self.assertFalse(api._pide_medidas_solicitadas_multiples(det))

	def test_spec_solo_genera_las_medidas_pedidas(self):
		pregunta = "dame ingresadas,recolectadas y pendientes"
		spec = api._preparar_spec(
			_base({"marca": ["=", "NISSAN"]}),
			api._pregunta_det(pregunta), "personalizado", pregunta,
			"2026-11-01", "2026-11-30",
		)
		aliases = [a["alias"] for a in spec["aggregations"]]
		self.assertEqual(
			aliases,
			[
				"total", "recolectadas", "recolectadas_inconsistentes",
				"recolectadas_periodo", "pendientes",
			],
		)
		self.assertEqual(spec["filters"], {"marca": ["=", "NISSAN"]})
		self.assertEqual(spec["group_by"], [])
		self.assertEqual(spec["order_by"], [])
		self.assertEqual(spec["limit"], 1)
		self.assertNotIn("no_recolectadas", aliases)
		self.assertNotIn("inconsistentes_recolectadas", aliases)
		self.assertNotIn("rezagadas_recolectadas", aliases)

	def test_spec_con_dimension_y_cuatro_medidas(self):
		pregunta = (
			"dame ingresadas,recolectadas,siniestros y pendientes por plaza"
		)
		spec = api._preparar_spec(
			_base({"marca": ["=", "NISSAN"]}),
			api._pregunta_det(pregunta), "personalizado", pregunta,
			"2026-11-01", "2026-11-30",
		)
		self.assertEqual(spec["group_by"], ["id_plaza"])
		self.assertEqual(spec["filters"], {"marca": ["=", "NISSAN"]})
		self.assertEqual(spec["order_by"], [{"field": "total", "dir": "desc"}])
		self.assertEqual(spec["limit"], 50)
		aliases = {a["alias"] for a in spec["aggregations"]}
		for alias in ("total", "recolectadas", "siniestros", "pendientes"):
			self.assertIn(alias, aliases)
		self.assertNotIn("no_recolectadas", aliases)

	def test_tabla_ancha_sin_dimension_y_en_orden_pedido(self):
		resultado = {
			"columnas": [
				"total", "recolectadas", "recolectadas_inconsistentes",
				"pendientes",
			],
			"filas": [[100, 30, 2, 50]],
		}
		tabla = api._tabla_medidas_solicitadas(
			{"group_by": []}, resultado,
			["ingresadas", "recolectadas", "pendientes"],
		)
		self.assertEqual(
			tabla[0], ["Ingresadas", "Recolectadas", "Pendientes"]
		)
		self.assertEqual(tabla[1], [[100, 32, 50]])

	def test_tabla_ancha_con_dimension(self):
		resultado = {
			"columnas": [
				"id_plaza", "total", "recolectadas",
				"recolectadas_inconsistentes", "pendientes",
			],
			"filas": [
				["CDMX", 100, 30, 2, 50],
				["MTY", 200, 80, 0, 60],
			],
		}
		tabla = api._tabla_medidas_solicitadas(
			{"group_by": ["id_plaza"]}, resultado,
			["ingresadas", "recolectadas", "pendientes"],
		)
		self.assertEqual(
			tabla[0],
			["Plaza", "Ingresadas", "Recolectadas", "Pendientes"],
		)
		self.assertEqual(
			tabla[1],
			[["CDMX", 100, 32, 50], ["MTY", 200, 80, 60]],
		)

	def test_contrato_valida_la_lista_completa(self):
		pregunta = "dame ingresadas,recolectadas y pendientes"
		det = api._pregunta_det(pregunta)
		spec = api._preparar_spec(
			_base(), det, "personalizado", pregunta,
			"2026-11-01", "2026-11-30",
		)
		des = descomposicion.descomponer(det)
		marco, obligaciones = api._marco_contrato(
			pregunta, des, None, doctype="Pieza"
		)
		self.assertEqual(marco["presentacion"], "tabla")
		self.assertEqual(
			sorted(marco["medidas_solicitadas"]),
			["ingresadas", "pendientes", "recolectadas"],
		)
		resultado = contrato.validar_spec(spec, obligaciones)
		self.assertTrue(resultado["cumple"], resultado)
		ids = {o.get("id") for o in obligaciones}
		for medida in ("ingresadas", "recolectadas", "pendientes"):
			self.assertIn(f"medida:{medida}", ids)

	def test_ask_devuelve_tabla_ancha_sin_llamar_al_modelo(self):
		frappe.set_user(USUARIO_GNP)
		self.addCleanup(frappe.set_user, "Administrator")
		pregunta = "dame ingresadas,recolectadas y pendientes"
		resultado = {
			"columnas": [
				"total", "recolectadas", "recolectadas_inconsistentes",
				"recolectadas_periodo", "pendientes",
			],
			"filas": [[100, 30, 2, 0, 50]],
			"cobertura": {},
		}
		with patch.object(api, "generate_spec") as generar, \
			patch.object(api, "explain") as explicar, \
			patch.object(api, "ejecutar", return_value=resultado) as ejecutar, \
			patch.object(api, "_analisis_completo", return_value=None), \
			patch.object(api, "_modo_de_respuesta", return_value="Analítico"), \
			patch.object(
				api, "_llamada_normalizacion_lexica",
				side_effect=RuntimeError("sin modelo"),
			):
			res = api.ask(
				pregunta,
				periodo="personalizado",
				desde="2026-11-01",
				hasta="2026-11-30",
			)
		self.assertTrue(res["ok"], res)
		generar.assert_not_called()
		explicar.assert_not_called()
		ejecutar.assert_called()
		self.assertEqual(
			res["columnas"], ["Ingresadas", "Recolectadas", "Pendientes"]
		)
		self.assertEqual(res["filas"], [["100", "32", "50"]])
		self.assertIn("Ingresadas, Recolectadas y Pendientes", res["respuesta"])
		self.assertIn("Del 1 de noviembre de 2026 al 30 de noviembre de 2026", res["respuesta"])
		spec = ejecutar.call_args.args[0]
		self.assertEqual(
			[a["alias"] for a in spec["aggregations"]],
			[
				"total", "recolectadas", "recolectadas_inconsistentes",
				"recolectadas_periodo", "pendientes",
			],
		)

	def test_ask_con_dimension_conserva_orden_y_dimension(self):
		frappe.set_user(USUARIO_GNP)
		self.addCleanup(frappe.set_user, "Administrator")
		pregunta = "dame recolectadas y pendientes por plaza en noviembre"
		resultado = {
			"columnas": [
				"id_plaza", "recolectadas", "recolectadas_inconsistentes",
				"pendientes",
			],
			"filas": [["CDMX", 30, 2, 50], ["MTY", 80, 0, 60]],
			"cobertura": {},
		}
		with patch.object(api, "generate_spec") as generar, \
			patch.object(api, "explain") as explicar, \
			patch.object(api, "ejecutar", return_value=resultado) as ejecutar, \
			patch.object(api, "_analisis_completo", return_value=None), \
			patch.object(api, "_modo_de_respuesta", return_value="Analítico"), \
			patch.object(
				api, "_llamada_normalizacion_lexica",
				side_effect=RuntimeError("sin modelo"),
			):
			res = api.ask(
				pregunta,
				periodo="personalizado",
				desde="2026-11-01",
				hasta="2026-11-30",
			)
		self.assertTrue(res["ok"], res)
		generar.assert_not_called()
		explicar.assert_not_called()
		self.assertEqual(
			res["columnas"], ["Plaza", "Recolectadas", "Pendientes"]
		)
		self.assertEqual(res["filas"][0], ["CDMX", "32", "50"])
		self.assertEqual(res["filas"][1], ["MTY", "80", "60"])
		self.assertEqual(len(res["filas"]), 38)
		self.assertTrue(all(f[1] == "0" and f[2] == "0" for f in res["filas"][2:]))
		spec = ejecutar.call_args.args[0]
		self.assertEqual(spec["group_by"], ["id_plaza"])
		self.assertEqual(spec["limit"], 50)
		self.assertEqual(spec["order_by"], [{"field": "recolectadas", "dir": "desc"}])
