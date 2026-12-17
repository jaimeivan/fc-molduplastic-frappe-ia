"""Preguntas de Recoleccion/Taller en la capa híbrida y contrato (2026-12-17).

El modelo puede devolver specs válidos de Recoleccion o Taller; la supervisión,
el contrato y la reparación no deben inyectarles campos de Pieza
(`fecha_hora_carga`, `region_pais`, `recolectable`, `fecha_hora_recoleccion`…).
"""

import copy
from unittest.mock import patch

import frappe
from frappe.tests.utils import FrappeTestCase

from fc_molduplastic_frappe_ia.molduplastic_ia import api, contrato, descomposicion, interpretacion
from fc_molduplastic_frappe_ia.molduplastic_ia.validate_spec import SpecInvalida, validar_spec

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

PREGUNTA = "Cuántas recolecciones pendientes hay por región"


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
		"render_chart": {
			"type": "bar",
			"x": "region",
			"y": "pendientes",
			"title": "Recolecciones pendientes por región",
		},
		"out_of_scope": False,
	}


def _interp_recoleccion(**cambios):
	base = {
		"alcance": "consulta",
		"pregunta_interpretada": "¿Cuántas recolecciones pendientes hay por región?",
		"intencion": "conteo_agrupado",
		"medida": "pendientes",
		"dimensiones": ["region"],
		"filtros": [],
		"periodo": {"tipo": "seleccion", "texto": ""},
		"agrupacion": ["region"],
		"orden": "desc",
		"limite": 50,
		"min_ingresadas": None,
		"comparacion": None,
		"supuestos": [],
		"alternativas": [],
	}
	base.update(cambios)
	return interpretacion.normalizar(base)


class TestRecoleccionHibrida(FrappeTestCase):
	def test_supervision_no_reemplaza_pendientes_por_los_de_pieza(self):
		spec = _spec_recoleccion()
		interp = _interp_recoleccion()
		out = api._aplicar_supervision_interpretacion(spec, interp, PREGUNTA)
		self.assertEqual(out["doctype"], "Recoleccion")
		self.assertEqual(
			out["filters"],
			{
				"id_estatus": ["=", "301"],
				"fecha_inicio": ["between", "2026-12-01 00:00:00", "2026-12-16 23:59:59"],
				"fecha_completado": ["is", "empty"],
			},
		)
		self.assertEqual(
			out["aggregations"],
			[{"func": "count", "field": "*", "alias": "pendientes"}],
		)
		self.assertEqual(out["group_by"], ["region"])
		self.assertNotIn("recolectable", str(out))
		self.assertNotIn("fecha_hora_recoleccion", str(out))
		validar_spec(copy.deepcopy(out))

	def test_preparar_spec_y_contrato_conservan_recoleccion_valida(self):
		pregunta_det = api._pregunta_det(PREGUNTA)
		des = api._descomposicion_semantica(pregunta_det)
		interp = _interp_recoleccion()
		prep = api._preparar_spec(
			_spec_recoleccion(),
			pregunta_det,
			None,
			PREGUNTA,
			None,
			None,
			supervision=interp,
		)
		self.assertEqual(prep["doctype"], "Recoleccion")
		validar_spec(copy.deepcopy(prep))
		out, marco, res, reparado = api._verificar_contrato_spec(
			prep,
			PREGUNTA,
			descomposicion=des,
			interpretacion=interp,
			pregunta_det=pregunta_det,
		)
		self.assertFalse(reparado)
		self.assertTrue(res["cumple"], res)
		self.assertEqual(marco["doctype"], "Recoleccion")
		self.assertEqual(out["group_by"], ["region"])
		self.assertNotIn("region_pais", out["group_by"])
		self.assertNotIn("fecha_hora_carga", out["filters"])
		validar_spec(copy.deepcopy(out))

	def test_interpretacion_experimental_recoleccion_usa_fecha_inicio(self):
		pregunta = "recolecciones pendientes por región en septiembre"
		interp = _interp_recoleccion(
			pregunta_interpretada=pregunta,
			periodo={"tipo": "mes", "texto": "septiembre"},
		)
		spec = _spec_recoleccion()
		spec["filters"] = {
			"id_estatus": ["=", "301"],
			"fecha_completado": ["is", "empty"],
		}
		out = api._preparar_spec_interpretado(
			spec, None, pregunta, None, None, interp
		)
		self.assertEqual(out["doctype"], "Recoleccion")
		self.assertIn("fecha_inicio", out["filters"])
		self.assertNotIn("fecha_hora_carga", out["filters"])
		self.assertNotIn("recolectable", str(out))
		validar_spec(copy.deepcopy(out))

	def test_contrato_mapea_region_a_region_en_recoleccion(self):
		self.assertEqual(contrato.campo_de_concepto("region", "Recoleccion"), "region")
		self.assertEqual(contrato.campo_de_concepto("region", "Pieza"), "region_pais")
		des = descomposicion.descomponer("recolecciones pendientes por región")
		marco = contrato.construir_marco(
			des, _interp_recoleccion(), doctype="Recoleccion"
		)
		self.assertEqual(marco["doctype"], "Recoleccion")
		ids = {o["id"] for o in contrato.obligaciones(marco)}
		self.assertIn("agrupacion:region", ids)
		# Las dimensiones exclusivas de Pieza no generan obligación en Recoleccion.
		marco_marca = contrato.construir_marco(
			descomposicion.descomponer("recolecciones por marca"),
			_interp_recoleccion(agrupacion=["marca"], dimensiones=["marca"]),
			doctype="Recoleccion",
		)
		ids_marca = {o["id"] for o in contrato.obligaciones(marco_marca)}
		self.assertNotIn("agrupacion:marca", ids_marca)

	def test_filtros_de_interpretacion_en_recoleccion_solo_usan_campos_validos(self):
		spec = _spec_recoleccion()
		interp = _interp_recoleccion(
			filtros=[
				{"concepto": "region", "valor": "Norte"},
				{"concepto": "marca", "valor": "Nissan"},
			]
		)
		out = api._aplicar_filtros_interpretacion(spec, interp)
		self.assertEqual(out["filters"].get("region"), ["=", "Norte"])
		self.assertNotIn("marca", out["filters"])
		self.assertNotIn("region_pais", out["filters"])
		validar_spec(copy.deepcopy(out))

	def test_reparacion_de_periodo_usa_fecha_inicio_y_no_fecha_hora_carga(self):
		spec = _spec_recoleccion()
		spec["filters"] = {
			"id_estatus": ["=", "301"],
			"fecha_completado": ["is", "empty"],
		}
		marco = contrato.construir_marco(
			descomposicion.descomponer("recolecciones pendientes por región en septiembre"),
			_interp_recoleccion(periodo={"tipo": "mes", "texto": "septiembre"}),
			doctype="Recoleccion",
		)
		out = api._reparar_spec_para_contrato(
			spec,
			marco,
			{"faltantes": [{"tipo": "periodo"}]},
			desde="2026-09-01 00:00:00",
			hasta="2026-09-30 23:59:59",
		)
		self.assertEqual(
			out["filters"].get("fecha_inicio"),
			["between", "2026-09-01 00:00:00", "2026-09-30 23:59:59"],
		)
		self.assertNotIn("fecha_hora_carga", out["filters"])
		validar_spec(copy.deepcopy(out))
		# Pieza conserva su campo de fecha.
		spec_pieza = {
			"doctype": "Pieza",
			"fields": [],
			"filters": {},
			"aggregations": [{"func": "count", "field": "*", "alias": "piezas"}],
			"group_by": [],
			"order_by": [],
			"limit": 10,
			"out_of_scope": False,
		}
		out_pieza = api._reparar_spec_para_contrato(
			spec_pieza,
			{"doctype": "Pieza"},
			{"faltantes": [{"tipo": "periodo"}]},
			desde="2026-09-01 00:00:00",
			hasta="2026-09-30 23:59:59",
		)
		self.assertIn("fecha_hora_carga", out_pieza["filters"])
		# Taller no tiene campo de fecha: no se inventa.
		spec_taller = {
			"doctype": "Taller",
			"fields": ["nombre"],
			"filters": {},
			"aggregations": [],
			"group_by": [],
			"order_by": [],
			"limit": 10,
			"out_of_scope": False,
		}
		out_taller = api._reparar_spec_para_contrato(
			spec_taller,
			{"doctype": "Taller"},
			{"faltantes": [{"tipo": "periodo"}]},
			desde="2026-09-01 00:00:00",
			hasta="2026-09-30 23:59:59",
		)
		self.assertEqual(out_taller["filters"], {})

	def test_reparacion_no_agrega_campos_de_pieza_a_otros_doctypes(self):
		spec = _spec_recoleccion()
		out = api._reparar_spec_para_contrato(
			spec,
			{"doctype": "Recoleccion"},
			{
				"faltantes": [
					{"tipo": "filtro", "concepto": "marca", "valor": "Nissan"},
					{"tipo": "agrupacion", "valor": "marca"},
					{"tipo": "columna", "valor": "marca"},
				]
			},
		)
		self.assertEqual(out["filters"], spec["filters"])
		self.assertEqual(out["group_by"], ["region"])
		validar_spec(copy.deepcopy(out))

	def test_whitelist_rechaza_campos_de_pieza_en_recoleccion(self):
		malo = _spec_recoleccion()
		malo["filters"]["fecha_hora_carga"] = [
			"between", "2026-12-01 00:00:00", "2026-12-16 23:59:59",
		]
		self.assertFalse(api._spec_pasa_whitelist(malo))
		with self.assertRaises(SpecInvalida):
			validar_spec(copy.deepcopy(malo))
		self.assertTrue(api._spec_pasa_whitelist(_spec_recoleccion()))

	def test_constructor_generico_no_propone_pieza_para_recoleccion(self):
		marco = {
			"doctype": "Recoleccion",
			"presentacion": "tabla",
			"medidas": ["pendientes"],
			"medidas_explicitas": ["pendientes"],
			"medidas_resumen": [],
			"agrupacion": ["region"],
			"filtros": [],
			"periodo": {"tipo": "seleccion", "texto": ""},
			"columnas": [],
		}
		self.assertIsNone(
			api._construir_spec_generico(
				marco, "2026-12-01 00:00:00", "2026-12-16 23:59:59"
			)
		)

	def test_taller_hibrido_no_recibe_filtros_de_pieza(self):
		pregunta = "¿Cuántos talleres hay por estado en Jalisco?"
		spec = {
			"doctype": "Taller",
			"fields": [],
			"filters": {"estado": ["=", "Jalisco"]},
			"aggregations": [{"func": "count", "field": "*", "alias": "talleres"}],
			"group_by": ["estado"],
			"order_by": [],
			"limit": 50,
			"render_chart": None,
			"out_of_scope": False,
		}
		interp = interpretacion.normalizar(
			{
				"alcance": "consulta",
				"pregunta_interpretada": pregunta,
				"intencion": "conteo_agrupado",
				"medida": "piezas",
				"dimensiones": ["estado"],
				"filtros": [
					{"concepto": "marca", "valor": "Nissan"},
					{"concepto": "estado", "valor": "Jalisco"},
				],
				"periodo": {"tipo": "seleccion", "texto": ""},
				"agrupacion": ["estado"],
				"orden": "desc",
				"limite": 50,
				"min_ingresadas": None,
				"comparacion": None,
			}
		)
		out = api._aplicar_supervision_interpretacion(spec, interp, pregunta)
		self.assertEqual(out["doctype"], "Taller")
		self.assertEqual(
			out["aggregations"],
			[{"func": "count", "field": "*", "alias": "talleres"}],
		)
		self.assertNotIn("recolectable", str(out))
		self.assertNotIn("marca", out["filters"])
		validar_spec(copy.deepcopy(out))

	def test_ask_recoleccion_pendientes_no_falla_por_supervision(self):
		frappe.set_user("Administrator")
		self.addCleanup(frappe.set_user, "Administrator")
		info = dict(INFO)
		info["interpretacion"] = _interp_recoleccion()
		resultado = {
			"columnas": ["region", "pendientes"],
			"filas": [["Norte", 4]],
			"cobertura": {},
		}
		with patch.object(api, "_spec_sin_modelo", return_value=None), \
			patch.object(
				api,
				"generate_spec",
				return_value=(_spec_recoleccion(), info),
			), \
			patch.object(api, "ejecutar", return_value=resultado) as ejecutar, \
			patch.object(api, "explain", return_value=("Listo.", dict(info))), \
			patch.object(api, "_analisis_completo", return_value=None), \
			patch.object(api, "_frescura_metodologia", return_value={}):
			res = api.ask(PREGUNTA, universo="TODAS")
		self.assertTrue(res.get("ok"), res)
		spec = ejecutar.call_args.args[0]
		self.assertEqual(spec["doctype"], "Recoleccion")
		self.assertEqual(spec["group_by"], ["region"])
		self.assertNotIn("recolectable", str(spec))
		self.assertNotIn("fecha_hora_carga", spec["filters"])
		validar_spec(copy.deepcopy(spec))
