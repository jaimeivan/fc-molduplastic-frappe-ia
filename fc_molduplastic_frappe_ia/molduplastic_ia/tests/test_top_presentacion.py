"""Top solicitado vs tope de presentación (2026-12-17).

Un `limit: 50` de una tabla por región no es un “Top 50”: solo se anuncia Top N
cuando la pregunta pide un top o la familia es un ranking/top real.
"""

import copy
from unittest.mock import patch

import frappe
from frappe.tests.utils import FrappeTestCase

from fc_molduplastic_frappe_ia.molduplastic_ia import api, interpretacion

INFO = {
	"proveedor": "DeepSeek",
	"modelo": "deepseek-chat",
	"tokens_entrada": 10,
	"tokens_salida": 20,
	"latencia_ms": 100,
	"costo_estimado_usd": 0.0,
	"es_fallback": False,
	"motivo_fallback": "",
}


def _spec_recoleccion():
	return {
		"doctype": "Recoleccion",
		"fields": [],
		"filters": {
			"id_estatus": ["=", "301"],
			"fecha_inicio": ["between", "2026-12-01 00:00:00", "2026-12-16 23:59:59"],
			"fecha_completado": ["is", "empty"],
		},
		"aggregations": [{"func": "count", "field": "*", "alias": "pendientes"}],
		"group_by": ["region"],
		"order_by": [{"field": "pendientes", "dir": "desc"}],
		"limit": 50,
		"render_chart": None,
		"out_of_scope": False,
	}


def _interp_recoleccion():
	return interpretacion.normalizar(
		{
			"alcance": "consulta",
			"pregunta_interpretada": "¿Cuántas recolecciones pendientes hay por región?",
			"intencion": "conteo_agrupado",
			"medida": "pendientes",
			"dimensiones": ["region"],
			"filtros": [],
			"periodo": {"tipo": "seleccion", "texto": ""},
			"agrupacion": ["region"],
			"orden": "desc",
			"limite": None,
			"min_ingresadas": None,
			"comparacion": None,
		}
	)


class TestTopReal(FrappeTestCase):
	def test_tabla_agrupada_con_limit_50_no_es_top_50(self):
		pregunta = "¿Cuántas recolecciones pendientes hay por región?"
		spec = _spec_recoleccion()
		self.assertIsNone(api._top_real(pregunta, spec))
		self.assertEqual(api._titulo_respuesta(spec, pregunta), "Piezas pendientes por Región")
		self.assertNotIn("Top", api._titulo_respuesta(spec, pregunta))

	def test_top_explicito_en_la_pregunta(self):
		pregunta = "top 5 marcas con más siniestros"
		spec = {
			"group_by": ["marca"],
			"aggregations": [{"func": "count_distinct", "field": "siniestro", "alias": "siniestros"}],
			"order_by": [{"field": "siniestros", "dir": "desc"}],
			"limit": 5,
		}
		self.assertEqual(api._top_real(pregunta, spec), 5)
		self.assertTrue(api._titulo_respuesta(spec, pregunta).endswith("(Top 5)"))

	def test_ranking_sin_n_explicito_conserva_su_top(self):
		pregunta = "¿Cuáles son las marcas con más siniestros?"
		spec = {
			"group_by": ["marca"],
			"aggregations": [{"func": "count_distinct", "field": "siniestro", "alias": "siniestros"}],
			"order_by": [{"field": "siniestros", "dir": "desc"}],
			"limit": 10,
		}
		self.assertEqual(api._top_real(pregunta, spec), 10)
		self.assertTrue(api._titulo_respuesta(spec, pregunta).endswith("(Top 10)"))

	def test_resumen_agrupado_mantiene_su_top_10(self):
		pregunta = "resumen por marca"
		spec = {
			"group_by": ["marca"],
			"aggregations": [
				{"func": "count", "field": "*", "alias": "total"},
				{"func": "count", "field": "*", "alias": "recolectadas"},
				{"func": "count", "field": "*", "alias": "no_recolectadas"},
				{"func": "count", "field": "*", "alias": "pendientes"},
			],
			"limit": 10,
		}
		self.assertEqual(api._top_real(pregunta, spec), 10)
		self.assertTrue(api._titulo_respuesta(spec, pregunta).endswith("(Top 10)"))

	def test_otra_tabla_agrupada_con_limit_50_no_es_top(self):
		pregunta = "piezas por marca en septiembre"
		spec = {
			"group_by": ["marca"],
			"aggregations": [{"func": "count", "field": "*", "alias": "piezas"}],
			"limit": 50,
		}
		self.assertIsNone(api._top_real(pregunta, spec))
		self.assertNotIn("Top", api._titulo_respuesta(spec, pregunta))

	def test_listado_de_ingreso_conserva_su_top_50(self):
		pregunta = "lista las piezas que ingresaron este mes"
		spec = {
			"fields": ["siniestro", "preciovale"],
			"aggregations": [],
			"order_by": [{"field": "preciovale", "dir": "desc"}],
			"limit": 50,
		}
		self.assertEqual(api._top_real(pregunta, spec), 50)


class TestFraseOrdenMetodologia(FrappeTestCase):
	def _met(self, **cambios):
		base = {
			"top_texto": "",
			"orden": {"texto": "Pendientes de mayor a menor"},
			"limite": 50,
			"mostradas": 2,
			"total_filas": 2,
		}
		base.update(cambios)
		return base

	def test_top_y_orden(self):
		met = self._met(
			top_texto="Top 10",
			orden={"texto": "Ingresadas de mayor a menor"},
			limite=10,
			mostradas=2,
			total_filas=2,
		)
		self.assertEqual(
			api._frase_orden_metodologia(met),
			"Mostrando el Top 10, ordenado por Ingresadas de mayor a menor.",
		)

	def test_sin_top_con_orden_no_dice_top(self):
		frase = api._frase_orden_metodologia(self._met())
		self.assertEqual(frase, "Ordenado por Pendientes de mayor a menor.")
		self.assertNotIn("Top", frase)

	def test_sin_top_truncado_por_presentacion(self):
		met = self._met(mostradas=50, total_filas=120)
		self.assertEqual(
			api._frase_orden_metodologia(met),
			"Mostrando 50 de 120 grupos, ordenado por Pendientes de mayor a menor.",
		)

	def test_sin_top_sin_truncar_sin_orden_no_dice_nada(self):
		met = self._met(orden={"texto": ""})
		self.assertEqual(api._frase_orden_metodologia(met), "")

	def test_orden_solo_se_anuncia_si_la_columna_esta_en_la_tabla(self):
		items = [
			{"campo": "total", "etiqueta": "Total", "texto": "Total de mayor a menor"},
			{
				"campo": "recolectadas",
				"etiqueta": "Recolectadas",
				"texto": "Recolectadas de mayor a menor",
			},
		]
		self.assertEqual(
			api._orden_visible(items, ["Plaza", "Recolectadas", "No recolectadas"]),
			[items[1]],
		)
		# Sin tabla (o sin columnas conocidas) no se recorta la metodología.
		self.assertEqual(api._orden_visible(items, []), items)


class TestAskSinTop50EnRecoleccion(FrappeTestCase):
	def setUp(self):
		frappe.set_user("Administrator")
		self.addCleanup(frappe.set_user, "Administrator")

	def test_ask_recoleccion_no_inserta_top_50(self):
		info = dict(INFO)
		info["interpretacion"] = _interp_recoleccion()
		resultado = {
			"columnas": ["region", "pendientes"],
			"filas": [["CDMX y Área Metropolitana", 3], ["Sin dato", 1]],
			"cobertura": {},
		}
		with patch.object(api, "_spec_sin_modelo", return_value=None), \
			patch.object(api, "_aclaracion_necesaria", return_value=None), \
			patch.object(
				api,
				"generate_spec",
				return_value=(_spec_recoleccion(), info),
			), \
			patch.object(api, "ejecutar", return_value=resultado), \
			patch.object(
				api,
				"explain",
				return_value=(
					"Pendientes por Región\n\nDel 1 de diciembre de 2026 al 16 de diciembre de 2026\n\nListo.",
					dict(info),
				),
			), \
			patch.object(api, "_analisis_completo", return_value=None), \
			patch.object(api, "_frescura_metodologia", return_value={}):
			res = api.ask(
				"¿Cuántas recolecciones pendientes hay por región?",
				universo="TODAS",
			)
		self.assertTrue(res.get("ok"), res)
		texto = res.get("respuesta", "")
		self.assertNotIn("Top 50", texto)
		self.assertNotIn("Top", texto)
		self.assertIn("Ordenado por Pendientes de mayor a menor.", texto)
		met = res.get("metodologia") or {}
		self.assertEqual(met.get("top_texto"), "")
		self.assertNotIn("(Top 50)", met.get("titulo") or "")
