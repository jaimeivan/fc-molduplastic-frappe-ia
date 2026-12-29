"""Filtros de valor tipados: núcleo, spec universal y título visible."""

from unittest.mock import patch

import frappe
from frappe.tests.utils import FrappeTestCase

from fc_molduplastic_frappe_ia.molduplastic_ia import (
	api,
	descomposicion,
	filtros_semanticos,
	marco_semantico,
	nucleo_semantico,
)

USUARIO_GNP = "pruebas.gnp@molduplastic.test"


class TestFiltrosSemanticosPuros(FrappeTestCase):
	def test_normaliza_deduplica_y_agrupa(self):
		filtros = filtros_semanticos.normalizar([
			{"concepto": "Plaza", "valor": "CDMX"},
			{"concepto": "plaza", "valor": " cdmx "},
			{"concepto": "plaza", "valor": "MTY", "operador": "incluir"},
			{"concepto": "", "valor": "X"},
		])
		self.assertEqual(len(filtros), 2)
		self.assertEqual(filtros[0], {
			"concepto": "plaza", "valor": "CDMX", "operador": "incluir",
		})
		grupos = filtros_semanticos.agrupar_por_campo(
			filtros, lambda f: "id_plaza" if f["concepto"] == "plaza" else None
		)
		self.assertEqual(len(grupos), 1)
		self.assertEqual(grupos[0]["campo"], "id_plaza")
		self.assertEqual(grupos[0]["valores"], ["CDMX", "MTY"])

	def test_sufijo_titulo_desde_el_spec(self):
		spec = {
			"doctype": "Pieza",
			"filters": {
				"id_plaza": ["=", "CDMX"],
				"fecha_hora_carga": ["between", "2026-11-01", "2026-11-30"],
				"recolectable": ["=", 1],
			},
		}
		self.assertEqual(
			filtros_semanticos.sufijo_titulo(spec), " de la plaza CDMX"
		)
		dos = {
			"doctype": "Pieza",
			"filters": {
				"id_plaza": ["=", "CDMX"],
				"taller_asignado": ["=", "CELLINI"],
			},
		}
		self.assertEqual(
			filtros_semanticos.sufijo_titulo(dos),
			" de la plaza CDMX y del taller CELLINI",
		)


class TestFiltrosEnNucleoSemantico(FrappeTestCase):
	def test_resolver_de_catalogo_distingue_plaza_y_estado(self):
		plaza_cdmx = api._filtros_para_descomposicion(
			"Piezas recolectadas, no entregadas y pendientes en la plaza CDMX"
		)
		self.assertIn(
			{"concepto": "plaza", "valor": "CDMX", "operador": "incluir"},
			plaza_cdmx,
		)
		plaza_mty = api._filtros_para_descomposicion(
			"Piezas recolectadas, no entregadas y pendientes en la plaza MTY"
		)
		self.assertIn(
			{"concepto": "plaza", "valor": "MTY", "operador": "incluir"},
			plaza_mty,
		)
		estado = api._filtros_para_descomposicion("piezas en CDMX")
		self.assertNotIn("plaza", [f["concepto"] for f in estado])
		self.assertIn("estado", [f["concepto"] for f in estado])

	def test_marco_descomposicion_y_lectura_conservan_filtros(self):
		pregunta = "Piezas recolectadas, no entregadas y pendientes en la plaza CDMX"
		filtros = api._filtros_para_descomposicion(pregunta)
		datos = descomposicion.descomponer(pregunta, filtros=filtros)
		self.assertEqual(datos["filtros"], filtros)
		marco = marco_semantico.construir(pregunta, filtros=filtros)
		self.assertEqual(marco["filtros"], filtros)
		self.assertEqual(marco["dimensiones"], [])
		lectura = nucleo_semantico.construir_lectura(pregunta, filtros=filtros)
		self.assertEqual(lectura["filtros"], filtros)
		self.assertEqual(
			[f["concepto"] for f in lectura["filtros"]], ["plaza"]
		)

	def test_el_spec_aplica_el_filtro_en_todas_las_rutas(self):
		pregunta = "Piezas recolectadas, no entregadas y pendientes en la plaza CDMX"
		base = {
			"doctype": "Pieza", "fields": [], "filters": {},
			"aggregations": [], "group_by": [], "order_by": [], "limit": 1,
		}
		spec = api._preparar_spec(
			base, pregunta, "personalizado", pregunta,
			"2026-11-01", "2026-11-30",
		)
		self.assertEqual(spec["filters"].get("id_plaza"), ["=", "CDMX"])
		# Misma pregunta con otra plaza: el filtro y el spec cambian.
		otra = pregunta.replace("CDMX", "MTY")
		spec_mty = api._preparar_spec(
			dict(base), otra, "personalizado", otra,
			"2026-11-01", "2026-11-30",
		)
		self.assertEqual(spec_mty["filters"].get("id_plaza"), ["=", "MTY"])

	def test_spec_canonico_acepta_filtro_junto_a_agrupacion(self):
		pregunta = "piezas en la plaza CDMX por taller"
		det = api._pregunta_det(pregunta)
		marco = marco_semantico.construir(
			det, filtros=api._filtros_para_descomposicion(det)
		)
		spec = api._spec_canonico_desde_marco(marco, det)
		self.assertIsNotNone(spec)
		self.assertEqual(spec["filters"].get("id_plaza"), ["=", "CDMX"])
		self.assertEqual(spec["group_by"], ["taller_asignado"])


class TestTituloConFiltros(FrappeTestCase):
	def test_titulo_de_categorias_incluye_plaza(self):
		titulo = api._titulo_categorias_multiples(
			["recolectadas", "no_recolectadas", "pendientes"],
			{"filters": {"id_plaza": ["=", "CDMX"]}},
		)
		self.assertEqual(
			titulo,
			"Piezas recolectadas, no recolectadas y pendientes de la plaza CDMX",
		)

	def test_titulo_generico_incluye_filtro(self):
		spec = {
			"doctype": "Pieza", "fields": [], "filters": {"id_plaza": ["=", "CDMX"]},
			"aggregations": [{"func": "count", "field": "*", "alias": "piezas"}],
			"group_by": [], "order_by": [], "limit": 1,
		}
		self.assertEqual(
			api._titulo_respuesta(spec, "piezas en la plaza CDMX"),
			"Piezas de la plaza CDMX",
		)

	def test_ask_muestra_plaza_en_titulo_y_spec(self):
		frappe.set_user(USUARIO_GNP)
		self.addCleanup(frappe.set_user, "Administrator")
		pregunta = (
			"Piezas recolectadas, no entregadas y pendientes en la plaza CDMX"
		)
		columnas = [
			"recolectadas", "recolectadas_inconsistentes",
			"recolectadas_periodo", "no_recolectadas", "pendientes",
		]
		resultado = {
			"columnas": columnas,
			"filas": [[2819, 0, 0, 317, 9366]],
			"cobertura": {},
		}
		with patch.object(api, "generate_spec") as generar, \
			patch.object(api, "explain") as explicar, \
			patch.object(api, "ejecutar", return_value=resultado) as ejecutar, \
			patch.object(api, "_analisis_completo", return_value=None), \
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
		self.assertTrue(res.get("ok"), res)
		generar.assert_not_called()
		explicar.assert_not_called()
		spec = ejecutar.call_args.args[0]
		self.assertEqual(spec["filters"].get("id_plaza"), ["=", "CDMX"])
		self.assertIn(
			"Piezas recolectadas, no recolectadas y pendientes de la plaza CDMX",
			res["respuesta"],
		)
