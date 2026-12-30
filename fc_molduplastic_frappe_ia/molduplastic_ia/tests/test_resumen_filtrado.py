"""Resumen filtrado por una dimensión: "resumen de la plaza CDMX"."""

import copy
import json
from unittest.mock import patch

import frappe
from frappe.tests.utils import FrappeTestCase

from fc_molduplastic_frappe_ia.molduplastic_ia import api, playbooks

USUARIO_GNP = "pruebas.gnp@molduplastic.test"
INFO = {
	"proveedor": "DeepSeek",
	"modelo": "deepseek-chat",
	"prompt": "p",
	"respuesta": "r",
	"tokens_entrada": 10,
	"tokens_salida": 20,
	"latencia_ms": 100,
	"costo_estimado_usd": 0.0,
	"es_fallback": False,
	"motivo_fallback": "",
}
COLUMNAS_RESUMEN = [
	"total",
	"recolectadas",
	"recolectadas_inconsistentes",
	"no_recolectadas",
	"inconsistentes_no_recolectadas",
	"rezagadas_no_recolectadas",
	"pendientes",
]


class TestResumenFiltrado(FrappeTestCase):
	def test_reconoce_el_resumen_por_dimension(self):
		for pregunta in (
			"resumen de la plaza CDMX",
			"resumen del taller CELLINI",
			"resumen de la marca Nissan",
			"resumen de la región Norte",
			"resumen del estado Jalisco",
			"resumen de la ciudad de León",
			"resumen de la submarca Versa",
			"resumen del tipo de pieza FACIA",
			"Plaza CDMX: resumen de CDMX",
			"Estado Ciudad de México (CDMX): resumen de CDMX",
		):
			self.assertTrue(api._pide_resumen(pregunta), pregunta)

	def test_cada_resumen_filtra_su_dimension(self):
		base = {
			"doctype": "Pieza",
			"fields": [],
			"filters": {},
			"aggregations": [{"func": "count", "field": "*", "alias": "piezas"}],
			"group_by": [],
			"order_by": [],
			"limit": 1,
		}
		casos = (
			("resumen de la plaza CDMX", "id_plaza", ["=", "CDMX"]),
			("resumen del taller CELLINI", "taller_asignado", ["=", "CELLINI"]),
			("resumen de la marca Nissan", "marca", ["=", "NISSAN"]),
			("resumen de la región Norte", "region_pais", ["=", "Norte"]),
			("resumen del estado Jalisco", "estadolocalidad", ["=", "Jalisco"]),
			("resumen de la ciudad de León", "estadolocalidad", ["=", "Guanajuato"]),
			("resumen de la submarca Versa", "tipo", ["like", "VERSA%"]),
		)
		for pregunta, campo, condicion in casos:
			det = api._pregunta_det(pregunta)
			spec = api._preparar_spec(
				copy.deepcopy(base), det, "personalizado", pregunta,
				"2026-09-01", "2026-09-30",
			)
			self.assertEqual(spec["filters"].get(campo), condicion, pregunta)
		# La parte se filtra por su categoría de catálogo (`parte_pieza`), que
		# incluye todas las descripciones del tipo (ALMA FACIA, REF.FACIA…).
		det = api._pregunta_det("resumen del tipo de pieza FACIA")
		spec = api._preparar_spec(
			copy.deepcopy(base), det, "personalizado",
			"resumen del tipo de pieza FACIA", "2026-09-01", "2026-09-30",
		)
		self.assertEqual(spec["filters"].get("parte_pieza"), ["=", "FACIA"])
		self.assertNotIn("piezades", spec["filters"])

	def test_resumen_de_ciudad_pregunta_plaza_o_estado(self):
		aclaracion = api._aclaracion_necesaria("resumen de CDMX")
		self.assertIsNotNone(aclaracion)
		texto = " ".join(aclaracion["opciones"])
		self.assertIn("plaza CDMX", texto)
		self.assertIn("Ciudad de México", texto)
		self.assertTrue(
			all(
				opcion.startswith("¿") and opcion.endswith("?")
				for opcion in aclaracion["opciones"]
			)
		)

	def test_no_confunde_el_estado_con_un_resumen(self):
		self.assertFalse(api._pide_resumen("estado de Jalisco"))
		self.assertFalse(api._pide_resumen("estatus de la pieza"))

	def test_el_analisis_del_resumen_usa_solo_las_agregaciones_de_recolectadas(self):
		spec = {
			"doctype": "Pieza",
			"fields": [],
			"filters": {},
			"aggregations": api._aggs_resumen("2026-09-01 00:00:00", "2026-09-30 23:59:59"),
			"group_by": [],
			"order_by": [],
			"limit": 10,
		}
		reducido = api._spec_de_analisis_resumen(spec)
		self.assertEqual(
			[a["alias"] for a in reducido["aggregations"]],
			["recolectadas", "recolectadas_inconsistentes"],
		)
		self.assertEqual(len(spec["aggregations"]), 10)

	def test_la_plaza_manda_sobre_el_alias_de_estado(self):
		pregunta = "resumen de la plaza CDMX"
		pregunta_det = api._pregunta_det(pregunta)
		base = api._spec_sin_modelo(pregunta_det)
		self.assertIsNotNone(base)
		spec = api._preparar_spec(
			base, pregunta_det, "personalizado", pregunta,
			"2026-09-01", "2026-09-30",
		)
		self.assertEqual(spec["filters"].get("id_plaza"), ["=", "CDMX"])
		self.assertNotIn("estadolocalidad", spec["filters"])


class TestResumenEnAsk(FrappeTestCase):
	def setUp(self):
		frappe.set_user(USUARIO_GNP)
		self.addCleanup(frappe.set_user, "Administrator")
		# El camino por defecto de esta clase es el breve: no calcula análisis
		# extra. Las pruebas de lectura fijan su propio modo con patch.
		modo = patch.object(api, "_modo_de_respuesta", return_value="Breve")
		modo.start()
		self.addCleanup(modo.stop)

	def _fila(self, total=100, recolectadas=40, inconsistentes=5, no_rec=10, inc_no=2, rez_no=3, pend=45):
		return {
			"columnas": COLUMNAS_RESUMEN,
			"filas": [[total, recolectadas, inconsistentes, no_rec, inc_no, rez_no, pend]],
			"cobertura": {},
		}

	def test_pinta_las_cuatro_filas_y_filtra_por_plaza(self):
		with patch.object(api, "ejecutar") as ejecutar:
			ejecutar.return_value = self._fila()
			res = api.ask(
				"resumen de la plaza CDMX", periodo="personalizado",
				desde="2026-09-01", hasta="2026-09-30",
			)
		self.assertTrue(res["ok"], res)
		self.assertEqual(res["columnas"], ["Categoría", "Piezas"])
		self.assertEqual(
			[fila[0] for fila in res["filas"]],
			["Ingresadas", "Recolectadas", "No recolectadas", "Pendientes"],
		)
		spec_ejecutado = ejecutar.call_args.args[0]
		self.assertEqual(spec_ejecutado["filters"].get("id_plaza"), ["=", "CDMX"])

	def test_el_resumen_corto_en_analitico_trae_lectura_completa_y_chips(self):
		pack = {
			"analisis": {
				"tipo": "recolectadas",
				"medida": "recolectadas",
				"func": "count",
				"total": {"valor": 45},
				"comparativos": {},
				"concentracion": None,
				"extremos": {},
			},
			"hallazgos": [
				{"severidad": "alta", "texto_base": "La plaza CDMX concentra las recolectadas."}
			],
			"sugerencias": [{"accion": "Revisa las piezas pendientes de la plaza."}],
			"consultas": 0,
			"latencia_ms": 0,
		}
		with patch.object(api, "_modo_de_respuesta", return_value="Analítico"), \
			patch.object(api, "_modo_sugerencias", return_value="Modelo libre"), \
			patch.object(api, "_sugerencias_habilitadas", return_value=True), \
			patch.object(api, "_analisis_completo", return_value=pack) as analizar, \
			patch.object(api, "explain") as explain, \
			patch.object(api, "ejecutar", return_value=self._fila()):
			res = api.ask(
				"resumen de la plaza CDMX", periodo="personalizado",
				desde="2026-09-01", hasta="2026-09-30",
			)
		self.assertTrue(res["ok"], res)
		analizar.assert_called_once()
		explain.assert_not_called()
		self.assertIn("**Lo que veo**", res["respuesta"])
		self.assertIn("**Ojo con esto**", res["respuesta"])
		self.assertIn("**Qué te sugiero**", res["respuesta"])
		self.assertIsNone(res["sugerencia_analisis"])
		self.assertEqual(res["preguntas_sugeridas"], playbooks.preguntas_para("recolectadas"))
		self.assertEqual(res["sugerencias_modo"], "Playbook")

	def test_el_resumen_corto_en_breve_no_calcula_lectura(self):
		with patch.object(api, "_modo_de_respuesta", return_value="Breve"), \
			patch.object(api, "_analisis_completo") as analizar, \
			patch.object(api, "ejecutar", return_value=self._fila()):
			res = api.ask(
				"resumen de la plaza CDMX", periodo="personalizado",
				desde="2026-09-01", hasta="2026-09-30",
			)
		self.assertTrue(res["ok"], res)
		analizar.assert_not_called()
		self.assertNotIn("**Lo que veo**", res["respuesta"])
		aviso = res["sugerencia_analisis"]
		self.assertEqual(aviso["tipo"], "modo_breve")
		self.assertIn("Modo Breve activo", aviso["mensaje"])
		# El aviso también queda en datos_json para reabrirlo en el historial.
		mensaje = frappe.get_doc("IA Mensaje", res["mensaje_id"])
		datos = json.loads(mensaje.datos_json)
		self.assertEqual(datos.get("sugerencia_analisis", {}).get("tipo"), "modo_breve")

	def test_sin_datos_avisa_y_no_pinta_ceros(self):
		with patch.object(api, "ejecutar", return_value=self._fila(0, 0, 0, 0, 0, 0, 0)), \
			patch.object(api, "_piezas_en_periodo", return_value=0):
			res = api.ask(
				"resumen de la plaza CDMX", periodo="personalizado",
				desde="2026-12-01", hasta="2026-12-03",
			)
		self.assertTrue(res["ok"], res)
		self.assertIn("No hay piezas cargadas en el período", res["respuesta"])
		self.assertIsNone(res["columnas"])

	def test_con_datos_pero_sin_piezas_del_filtro_lo_dice(self):
		with patch.object(api, "ejecutar", return_value=self._fila(0, 0, 0, 0, 0, 0, 0)), \
			patch.object(api, "_piezas_en_periodo", return_value=100):
			res = api.ask(
				"resumen de la plaza CDMX", periodo="personalizado",
				desde="2026-09-01", hasta="2026-09-30",
			)
		self.assertTrue(res["ok"], res)
		self.assertIn("No hay piezas para ese filtro en el período", res["respuesta"])
		self.assertIsNone(res["columnas"])

	def test_sin_datos_ofrece_el_ultimo_mes_con_datos(self):
		with patch.object(api, "ejecutar", return_value=self._fila(0, 0, 0, 0, 0, 0, 0)), \
			patch.object(api, "_piezas_en_periodo", return_value=0), \
			patch.object(
				api,
				"_rango_ultimo_mes_con_datos",
				return_value=("2026-11-01 00:00:00", "2026-11-23 23:59:59"),
			):
			res = api.ask(
				"resumen de la plaza CDMX", periodo="personalizado",
				desde="2026-12-01", hasta="2026-12-03",
			)
		self.assertTrue(res["ok"], res)
		self.assertEqual(res["sugerencias_modo"], "Datos")
		self.assertTrue(res["preguntas_sugeridas"])
		chip = res["preguntas_sugeridas"][0]
		self.assertIn("en el último mes con datos", chip)
		self.assertIn("resumen de la plaza CDMX", chip)

	def test_el_chip_del_ultimo_mes_consulta_ese_rango(self):
		with patch.object(api, "ejecutar", return_value=self._fila()) as ejecutar, \
			patch.object(api, "_piezas_en_periodo", return_value=100), \
			patch.object(
				api,
				"_rango_ultimo_mes_con_datos",
				return_value=("2026-11-01 00:00:00", "2026-11-23 23:59:59"),
			):
			res = api.ask("resumen de la plaza CDMX en el último mes con datos")
		self.assertTrue(res["ok"], res)
		ejecutar.assert_called()
		self.assertEqual(res["rango"]["desde"], "2026-11-01 00:00:00")
		self.assertEqual(res["rango"]["hasta"], "2026-11-23 23:59:59")
		self.assertTrue(res["periodo_del_texto"])
		# El filtro de la plaza se conserva.
		spec_ejecutado = ejecutar.call_args.args[0]
		self.assertEqual(spec_ejecutado["filters"].get("id_plaza"), ["=", "CDMX"])

	def test_el_chip_de_plaza_del_resumen_de_cdmx_filtra_la_plaza(self):
		with patch.object(api, "ejecutar", return_value=self._fila()) as ejecutar:
			res = api.ask(
				"Plaza CDMX: resumen de CDMX",
				periodo="personalizado", desde="2026-09-01", hasta="2026-09-30",
				sugerencia_modo="Aclaración",
			)
		self.assertTrue(res["ok"], res)
		spec_ejecutado = ejecutar.call_args.args[0]
		self.assertEqual(spec_ejecutado["filters"].get("id_plaza"), ["=", "CDMX"])
		self.assertNotIn("estadolocalidad", spec_ejecutado["filters"])

	def test_un_conteo_vacio_tambien_ofrece_el_ultimo_mes(self):
		# La oferta no es exclusiva del resumen: cualquier respuesta sin datos
		# en un período vacío deja el chip (dueño, 2026-12-04).
		spec = {
			"doctype": "Pieza",
			"fields": [],
			"filters": {},
			"aggregations": [{"func": "count", "field": "*", "alias": "piezas"}],
			"group_by": [],
			"order_by": [],
			"limit": 1,
			"render_chart": None,
			"out_of_scope": False,
		}
		info = dict(INFO)
		with patch.object(api, "generate_spec", return_value=(spec, info)), \
			patch.object(api, "explain", return_value=("0 piezas.", info)), \
			patch.object(api, "_analisis_completo", return_value=None), \
			patch.object(
				api,
				"ejecutar",
				return_value={"columnas": ["piezas"], "filas": [[0]], "cobertura": {}},
			), \
			patch.object(api, "_piezas_en_periodo", return_value=0), \
			patch.object(
				api,
				"_rango_ultimo_mes_con_datos",
				return_value=("2026-11-01 00:00:00", "2026-11-23 23:59:59"),
			):
			res = api.ask(
				"¿cuántas piezas hay?", periodo="personalizado",
				desde="2026-12-01", hasta="2026-12-03",
			)
		self.assertTrue(res["ok"], res)
		self.assertTrue(res["preguntas_sugeridas"])
		self.assertIn(
			"en el último mes con datos", res["preguntas_sugeridas"][0]
		)
		self.assertIn("¿cuántas piezas hay", res["preguntas_sugeridas"][0])
