"""Regresión semántica rápida (fase 5).

Preguntas que ya rompieron el asistente, cubiertas con pruebas puras/mock para
ejecutarse en segundos antes de la suite completa:

- efectividad por región + total de piezas + siniestros (sin grupos repetidos);
- orden por una medida pedida, no por `recolectadas` auxiliar;
- orden explícito;
- «de todas las plazas» sin filtro falso `tipo = TODAS%`;
- «resumen de la plaza CDMX» sin desviarse a ayuda de arquitectura;
- período vacío sin ampliación automática al año y con chip explícito;
- categorías múltiples + «agrega siniestros» sin columnas falsas;
- modo agente pasando por el mismo contrato y la misma guarda de filtros.
"""

import inspect

from frappe.tests.utils import FrappeTestCase
from unittest.mock import patch

from fc_molduplastic_frappe_ia.molduplastic_ia import (
	api,
	ayuda,
	descomposicion,
	reglas,
)


def _base_mezcla():
	return {
		"doctype": "Pieza",
		"fields": [],
		"filters": {
			"fecha_hora_carga": [
				"between", "2026-09-01 00:00:00", "2026-09-30 23:59:59",
			],
		},
		"aggregations": [{"func": "count", "field": "*", "alias": "piezas"}],
		"group_by": [],
		"order_by": [],
		"limit": 50,
	}


PREGUNTA_MEZCLA = (
	"Muestrame la efectividad por región y agrega el total de piezas y de siniestros"
)
COLS_REGION = [
	"region_pais", "total", "recolectadas", "recolectadas_inconsistentes",
	"recolectadas_periodo", "no_recolectadas", "inconsistentes_no_recolectadas",
	"rezagadas_no_recolectadas", "siniestros",
]


class TestRegresionSemantica(FrappeTestCase):
	def test_mezcla_region_total_siniestros_sin_grupos_repetidos(self):
		spec = api._completar_mezcla_medidas(_base_mezcla(), PREGUNTA_MEZCLA)
		self.assertEqual(spec["group_by"], ["region_pais"])
		self.assertEqual(
			spec["order_by"], [{"field": "total", "dir": "desc"}]
		)
		self.assertEqual(
			api._columnas_para_contrato(PREGUNTA_MEZCLA), []
		)
		des = descomposicion.descomponer(PREGUNTA_MEZCLA)
		spec_final, _marco, resultado, reparado = api._verificar_contrato_spec(
			spec, PREGUNTA_MEZCLA, descomposicion=des, pregunta_det=PREGUNTA_MEZCLA
		)
		self.assertTrue(resultado["cumple"], resultado)
		self.assertFalse(reparado)
		self.assertEqual(spec_final["group_by"], ["region_pais"])

	def test_orden_no_usa_recolectadas_y_explicito_manda(self):
		self.assertEqual(
			api._orden_mezcla(PREGUNTA_MEZCLA),
			{"campo": "total", "dir": "desc", "explicito": False},
		)
		explicita = PREGUNTA_MEZCLA + ", ordena por siniestros de menor a mayor"
		self.assertEqual(
			api._orden_mezcla(explicita),
			{"campo": "siniestros", "dir": "asc", "explicito": True},
		)
		spec = api._completar_mezcla_medidas(_base_mezcla(), explicita)
		self.assertEqual(
			spec["order_by"], [{"field": "siniestros", "dir": "asc"}]
		)
		spec_ef = api._completar_mezcla_medidas(
			_base_mezcla(),
			PREGUNTA_MEZCLA + ", ordena por efectividad de menor a mayor",
		)
		self.assertEqual(
			spec_ef["order_by"], [{"field": "efectividad", "dir": "asc"}]
		)

	def test_tabla_mezcla_ordena_por_la_medida_pedida(self):
		spec = api._completar_mezcla_medidas(_base_mezcla(), PREGUNTA_MEZCLA)
		resultado = {
			"columnas": COLS_REGION,
			"filas": [
				["Norte", 100, 10, 0, 0, 0, 0, 0, 50],
				["Sur", 300, 10, 0, 0, 0, 0, 0, 10],
			],
		}
		_, filas = api._tabla_mezcla_medidas(
			spec, resultado, api._medidas_mezcla_para_mostrar(PREGUNTA_MEZCLA),
			pregunta=PREGUNTA_MEZCLA,
		)
		self.assertEqual([f[0] for f in filas], ["Sur", "Norte"])

	def test_todas_las_plazas_sin_filtro_tipo_y_agrupada(self):
		pregunta = (
			"Muéstrame información de efectividad de recolección de todas las plazas"
		)
		catalogos = {
			"tipo": ["TODAS", "Versa"],
			"marca": ["NISSAN"],
			"taller_asignado": [],
			"id_plaza": ["MTY", "VER"],
			"estadolocalidad": [],
			"tipo_carga_map": {},
		}
		spec = _base_mezcla()
		spec["filters"] = {}
		with patch.object(api, "_catalogos_de_valores", return_value=catalogos):
			out = api._completar_valor_especifico(spec, pregunta)
		self.assertEqual(out["filters"], {})
		self.assertEqual(api._dimension_por_frase(pregunta), "id_plaza")
		self.assertEqual(descomposicion.descomponer(pregunta)["agrupacion"], ["plaza"])

	def test_resumen_de_plaza_no_es_arquitectura(self):
		pregunta = "resumen de la plaza CDMX en el último mes con datos"
		self.assertIsNone(ayuda.detectar_tipo(pregunta))
		self.assertTrue(reglas.parece_consulta_datos(pregunta))

	def test_periodo_vacio_no_se_amplia_al_anio_y_trae_chip(self):
		spec = {
			"doctype": "Pieza",
			"fields": [],
			"filters": {
				"fecha_hora_carga": [
					"between", "2026-12-01 00:00:00", "2026-12-05 23:59:59",
				],
			},
			"aggregations": [
				{"func": "avg", "field": "preciovale", "alias": "precio_promedio"},
			],
			"group_by": ["marca"],
			"order_by": [],
			"limit": 10,
		}
		with patch.object(api, "_resultado_vacio", return_value=True), \
			patch.object(api, "_piezas_en_periodo", return_value=0), \
			patch.object(api, "_pide_ultimo_mes_con_datos", return_value=False), \
			patch.object(
				api, "_rango_ultimo_mes_con_datos",
				return_value=("2026-11-01 00:00:00", "2026-11-23 23:59:59"),
			), \
			patch.object(
				api, "_mensaje_sin_datos",
				return_value=(
					"No hay piezas cargadas en el período. La información de "
					"Afirme llega hasta el 23 de noviembre de 2026."
				),
			):
			situacion = api._situacion_sin_datos(
				"costo promedio por marca", spec,
				{"columnas": ["marca", "precio_promedio"], "filas": []},
				"Administrator", None, "Afirme",
			)
		self.assertTrue(situacion["vacio"])
		self.assertTrue(situacion["sin_piezas"])
		self.assertIn("diciembre de 2026", situacion["rango_texto"])
		self.assertIn("La información de Afirme llega hasta", situacion["mensaje"])
		self.assertIn("en el último mes con datos", situacion["sugerencia"])
		# El flujo de ask() no contiene la re-ejecución automática al año.
		fuente = inspect.getsource(api.ask)
		self.assertNotIn("ajuste_promedio", fuente)
		self.assertNotIn("_periodo_anio_actual()", fuente)

	def test_categorias_multiples_con_siniestros_sin_columnas_falsas(self):
		pregunta = "recolectadas y no recolectadas por estado y agrega siniestros"
		self.assertTrue(api._familia_con_columnas_propias(pregunta))
		self.assertEqual(api._columnas_para_contrato(pregunta), [])
		self.assertFalse(api._pide_mezcla_medidas(pregunta))

	def test_agente_respeta_contrato_y_no_mete_columnas_ni_filtros_falsos(self):
		# 1) Mezcla: el agente devuelve el spec; el contrato compartido no debe
		#    agregar piezades/siniestro al group_by.
		spec_agente = {
			"doctype": "Pieza",
			"fields": [],
			"filters": {},
			"aggregations": [
				{"func": "count", "field": "*", "alias": "total"},
				{"func": "count", "field": "*", "alias": "recolectadas"},
				{"func": "count", "field": "*", "alias": "recolectadas_inconsistentes"},
				{"func": "count_distinct", "field": "siniestro", "alias": "siniestros"},
			],
			"group_by": ["region_pais"],
			"order_by": [{"field": "total", "dir": "desc"}],
			"limit": 50,
		}
		interpretacion = {
			"pregunta_interpretada": PREGUNTA_MEZCLA,
			"intencion": "efectividad",
			"medida": "efectividad",
			"agrupacion": ["region"],
			"dimensiones": ["region"],
			"filtros": [],
			"periodo": {"tipo": "mes", "texto": "septiembre"},
		}
		spec = api._preparar_spec_interpretado(
			spec_agente, "personalizado", PREGUNTA_MEZCLA,
			"2026-09-01", "2026-09-30", interpretacion,
		)
		des = descomposicion.descomponer(PREGUNTA_MEZCLA)
		spec, _marco, resultado, _rep = api._verificar_contrato_spec(
			spec, PREGUNTA_MEZCLA, descomposicion=des,
			interpretacion=interpretacion, pregunta_det=PREGUNTA_MEZCLA,
		)
		self.assertTrue(resultado["cumple"], resultado)
		self.assertEqual(spec["group_by"], ["region_pais"])
		self.assertNotIn("piezades", spec["group_by"])
		self.assertNotIn("siniestro", spec["group_by"])
		self.assertEqual(spec["order_by"], [{"field": "total", "dir": "desc"}])

		# 2) “Todas las plazas”: el agente no usa el detector de completers;
		#    su spec no debe recibir `tipo = TODAS%`.
		pregunta_plazas = (
			"Muéstrame información de efectividad de recolección de todas las plazas"
		)
		spec_plazas = {
			"doctype": "Pieza",
			"fields": [],
			"filters": {},
			"aggregations": [
				{"func": "count", "field": "*", "alias": "total"},
				{"func": "count", "field": "*", "alias": "recolectadas"},
				{"func": "count", "field": "*", "alias": "recolectadas_inconsistentes"},
				{"func": "count", "field": "*", "alias": "recolectadas_periodo"},
			],
			"group_by": ["id_plaza"],
			"order_by": [],
			"limit": 50,
		}
		interp_plazas = {
			"pregunta_interpretada": pregunta_plazas,
			"intencion": "efectividad",
			"medida": "efectividad",
			"agrupacion": ["plaza"],
			"dimensiones": ["plaza"],
			"filtros": [],
			"periodo": {"tipo": "mes", "texto": "septiembre"},
		}
		spec2 = api._preparar_spec_interpretado(
			spec_plazas, "personalizado", pregunta_plazas,
			"2026-09-01", "2026-09-30", interp_plazas,
		)
		self.assertNotIn("tipo", spec2.get("filters") or {})
		self.assertEqual(spec2["group_by"], ["id_plaza"])
