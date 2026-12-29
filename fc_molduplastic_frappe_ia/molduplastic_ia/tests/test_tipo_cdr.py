"""«Tipo de centro de reparación» es Tipo CDR (`tipo_carga`), no taller.

Regresión: `cual es la cantidad de siniestros por tipo de centro de reparacion`
se normalizaba a «tipo de taller» y terminaba agrupando por `taller_asignado`.
"""

from unittest.mock import patch

import frappe
from frappe.tests.utils import FrappeTestCase

from fc_molduplastic_frappe_ia.molduplastic_ia import (
	ambiguedad,
	api,
	descomposicion,
	modelo_semantico,
	query_executor,
)


class TestTipoCdrCentroReparacion(FrappeTestCase):
	def test_tipo_de_centro_de_reparacion_es_tipo_cdr(self):
		for pregunta in (
			"cual es la cantidad de siniestros por tipo de centro de reparacion",
			"cual es la cantidad de siniestros por tipo de centro de reparación",
			"siniestros por tipo de centros de reparación",
			"siniestros por tipo de taller",
			"siniestros por tipo de talleres",
			"siniestros por tipo CDR",
			"siniestros por tipo de CDR",
			"siniestros por tipo de carga",
		):
			det = api._pregunta_det(pregunta)
			des = descomposicion.descomponer(det)
			self.assertEqual(des["medida"], "siniestros", pregunta)
			self.assertEqual(des["agrupacion"], ["tipo_carga"], pregunta)
			self.assertEqual(des["dimensiones"], ["tipo_carga"], pregunta)
			self.assertEqual(api._dimension_por_frase(det), "tipo_carga", pregunta)
			self.assertEqual(api._dimensiones_tras_por(det), ["tipo_carga"], pregunta)
			self.assertNotIn("taller_asignado", api._dimensiones_de_la_pregunta(det), pregunta)

	def test_no_confunde_tipo_carga_con_taller_ni_con_submarca(self):
		self.assertEqual(modelo_semantico.validar_modelo(), [])
		des = descomposicion.descomponer("piezas por tipo de taller")
		self.assertEqual(des["medida"], "piezas")
		self.assertEqual(des["agrupacion"], ["tipo_carga"])
		self.assertEqual(
			api._dimensiones_de_la_pregunta("por tipo de taller"),
			["tipo_carga"],
		)
		# Las dimensiones de taller/parte siguen funcionando.
		self.assertEqual(api._dimension_por_frase("piezas por taller"), "taller_asignado")
		self.assertEqual(api._dimension_por_frase("piezas por tipo de pieza"), "parte_pieza")

	def test_preparar_spec_corrige_granularidad_y_limite(self):
		pregunta = (
			"cual es la cantidad de siniestros por tipo de centro de reparacion"
		)
		det = api._pregunta_det(pregunta)
		spec_modelo = {
			"doctype": "Pieza",
			"fields": [],
			"filters": {},
			"aggregations": [
				{
					"func": "count",
					"field": "*",
					"alias": "piezas",
					"filtros": {"recolectable": ["=", 1]},
				}
			],
			"group_by": ["taller_asignado"],
			"order_by": [{"field": "piezas", "dir": "desc"}],
			"limit": 1,
		}
		out = api._preparar_spec(
			spec_modelo,
			det,
			"personalizado",
			pregunta,
			"2026-09-01 00:00:00",
			"2026-09-30 23:59:59",
		)
		self.assertEqual(out["group_by"], ["tipo_carga"])
		aggs = out["aggregations"]
		self.assertEqual(len(aggs), 1)
		self.assertEqual(aggs[0]["func"], "count_distinct")
		self.assertEqual(aggs[0]["field"], "siniestro")
		self.assertEqual(aggs[0]["alias"], "siniestros")
		self.assertEqual(out["order_by"], [{"field": "siniestros", "dir": "desc"}])
		self.assertGreaterEqual(int(out.get("limit") or 0), 50)

	def test_ask_no_pide_aclaracion_por_tipo_cdr(self):
		pregunta = (
			"cual es la cantidad de siniestros por tipo de centro de reparacion"
		)
		det = api._pregunta_det(pregunta)
		self.assertIsNone(api._aclaracion_necesaria(det))
		self.assertIsNone(api._aclaracion_poco_especifica(det))
		self.assertIsNone(api._aclaracion_sin_sentido(det))
		self.assertIsNone(api._aclaracion_mezcla_metricas_incoherente(det))
		self.assertIsNone(api._aclaracion_medida_dimension_incompatible(det))

	def test_tipos_cdr_plural_resuelve_dimension_tipo_carga(self):
		self.assertEqual(
			modelo_semantico.DIMENSIONES_POR_TEXTO.get("tipos cdr"), "tipo_carga"
		)
		self.assertEqual(
			modelo_semantico.DIMENSIONES_POR_TEXTO.get("tipos carga"), "tipo_carga"
		)
		for pregunta in (
			"dame los tipos cdr",
			"tipos cdr",
			"dame los tipos de cdr",
			"muéstrame los tipos cdr",
			"lista los tipos de cdr",
		):
			det = api._pregunta_det(pregunta)
			des = descomposicion.descomponer(det)
			self.assertIn("tipo_carga", des["dimensiones"], pregunta)
			self.assertNotIn("taller_asignado", des["dimensiones"], pregunta)
			self.assertEqual(
				api._dimensiones_de_la_pregunta(det), ["tipo_carga"], pregunta
			)

	def test_dame_tipos_cdr_devuelve_valores_de_catalogo_sin_modelo_ni_periodo(self):
		frappe.set_user("pruebas.gnp@molduplastic.test")
		self.addCleanup(frappe.set_user, "Administrator")
		for pregunta in (
			"dame los tipos cdr",
			"dame los tipos de cdr",
			"dame las marcas",
			"dame los estatus",
			"dame los talleres",
		):
			det = api._pregunta_det(pregunta)
			des = api._descomposicion_semantica(det)
			tipos = [
				a.get("tipo")
				for a in ambiguedad.detectar(
					det, descomposicion=des, solo_materiales=True
				)
			]
			self.assertNotIn("medida_implicita", tipos, pregunta)
			self.assertIsNone(api._aclaracion_formal(det), pregunta)
		catalogos = {
			"tipo_carga_map": {
				"Taller": "10",
				"Agencia": "11",
				"Audavales": "12",
				"Equipo Pesado": "13",
			},
			"taller_asignado": [],
			"id_plaza": [],
			"marca": [],
			"tipo": [],
			"estadolocalidad": [],
		}
		with patch.object(api, "generate_spec") as generar, \
			patch.object(api, "explain") as explicar, \
			patch.object(api, "ejecutar") as ejecutar, \
			patch.object(api, "_catalogos_de_valores", return_value=catalogos), \
			patch.object(
				api, "_llamada_normalizacion_lexica",
				side_effect=RuntimeError("sin modelo"),
			):
			res = api.ask(
				"dame los tipos cdr", periodo="personalizado",
				desde="2026-01-01", hasta="2026-09-30",
			)
		self.assertTrue(res["ok"], res)
		self.assertTrue(res.get("sin_consulta"))
		self.assertIn("Tipos CDR (4):", res["respuesta"])
		for tipo in ("Agencia", "Audavales", "Equipo Pesado", "Taller"):
			self.assertIn(f"- {tipo}", res["respuesta"])
		self.assertNotIn("Del 1 de enero", res["respuesta"])
		generar.assert_not_called()
		explicar.assert_not_called()
		ejecutar.assert_not_called()

	def _spec_vacio(self):
		return {"doctype": "Pieza", "fields": [], "filters": {}, "aggregations": []}

	def test_filtra_tipo_carga_con_variantes_de_pista_y_varios_valores(self):
		for pregunta, esperado in (
			("piezas de tipo CDR Agencia en septiembre", ["=", "11"]),
			("piezas de tipo de carga Agencia en septiembre", ["=", "11"]),
			("piezas de tipos de cdr Agencia en septiembre", ["=", "11"]),
			("piezas de tipo carga Audavales en septiembre", ["=", "12"]),
			("piezas de tipo de taller Equipo Pesado en septiembre", ["=", "13"]),
			("piezas de tipo cdr Taller en septiembre", ["=", "10"]),
			("piezas de agencia en septiembre", ["=", "11"]),
			(
				"piezas de tipo carga Agencia y Audavales en septiembre",
				["in", ["11", "12"]],
			),
		):
			out = api._completar_valor_especifico(self._spec_vacio(), pregunta)
			self.assertEqual(out["filters"].get("tipo_carga"), esperado, pregunta)

	def test_no_filtra_tipo_carga_por_taller_o_agrupacion(self):
		for pregunta in (
			"piezas por agencia en septiembre",
			"piezas del taller CELLINI de tipo cdr",
			"piezas de tipo cdr del taller CELLINI",
			"efectividad de talleres contra agencias",
		):
			out = api._completar_valor_especifico(self._spec_vacio(), pregunta)
			self.assertNotIn("tipo_carga", out["filters"], pregunta)

	def _spec_base(self):
		return {
			"doctype": "Pieza",
			"fields": [],
			"filters": {},
			"aggregations": [{"func": "count", "field": "*", "alias": "piezas"}],
			"group_by": [],
			"order_by": [],
			"limit": 50,
			"render_chart": None,
			"out_of_scope": False,
		}

	def _preparar(self, pregunta):
		det = api._pregunta_det(pregunta)
		return api._preparar_spec(
			self._spec_base(), det, "personalizado", pregunta,
			"2026-09-01 00:00:00", "2026-09-30 23:59:59",
		)

	def test_ranking_agencias_en_guadalajara_filtra_tipo_carga_agrupa_talleres(self):
		pregunta = (
			"cuales son las 10 agencias con mejor efectividad de entrega en guadalajara"
		)
		with patch.object(
			api, "_plazas_de_lugar", return_value=[("GDL", 152)]
		) as plazas:
			spec = self._preparar(pregunta)
			plazas.assert_any_call("guadalajara")
		self.assertEqual(spec["filters"].get("tipo_carga"), ["=", "11"])
		self.assertEqual(spec["filters"].get("id_plaza"), ["=", "GDL"])
		self.assertNotIn("estadolocalidad", spec["filters"])
		self.assertEqual(spec["group_by"], ["taller_asignado"])
		self.assertEqual(
			spec["order_by"], [{"field": "efectividad", "dir": "desc"}]
		)
		self.assertEqual(spec["limit"], 10)
		# El orden por la tasa calculada pasa la validación y llega al SQL sin
		# el alias de la agregación (un `AS` ahí es sintaxis inválida).
		validado = api.validar_spec(spec)
		self.assertEqual(
			validado["order_by"], [{"field": "efectividad", "dir": "desc"}]
		)
		sql, _ = query_executor._sql_de_consulta(
			"tabPieza", validado, "1 = 1", []
		)
		self.assertIn("ORDER BY (CASE WHEN", sql)
		self.assertNotIn(" AS ", sql.split(" ORDER BY ", 1)[1])

	def test_ranking_entidades_por_valor_cubre_varios_tipos_y_direcciones(self):
		for pregunta, valor, direccion, limite in (
			("cuales son las 10 agencias con mejor efectividad en septiembre", "11", "desc", 10),
			("cuales son las 10 agencias con peor efectividad en septiembre", "11", "asc", 10),
			("cuales son los 5 talleres con mejor efectividad en septiembre", "10", "desc", 5),
			("cuales son los 10 audavales con mejor efectividad en septiembre", "12", "desc", 10),
			("cuales son los 10 equipos pesados con mejor efectividad en septiembre", "13", "desc", 10),
		):
			spec = self._preparar(pregunta)
			self.assertEqual(spec["filters"].get("tipo_carga"), ["=", valor], pregunta)
			self.assertEqual(spec["group_by"], ["taller_asignado"], pregunta)
			self.assertEqual(
				spec["order_by"],
				[{"field": "efectividad", "dir": direccion}],
				pregunta,
			)
			self.assertEqual(spec["limit"], limite, pregunta)

	def test_centros_de_reparacion_no_filtra_tipo_carga_taller(self):
		pregunta = (
			"cuales son los centros de reparacion con mejor efectividad de entrega "
			"en la plaza de MTY"
		)
		spec = self._preparar(pregunta)
		self.assertNotIn("tipo_carga", spec["filters"])
		self.assertEqual(spec["filters"].get("id_plaza"), ["=", "MTY"])
		self.assertEqual(spec["group_by"], ["taller_asignado"])
		self.assertEqual(
			spec["order_by"], [{"field": "efectividad", "dir": "desc"}]
		)
		self.assertEqual(spec["limit"], 10)
		self.assertEqual(spec["min_ingresadas"], api._minimo_piezas_porcentaje())
		det = api._pregunta_det(pregunta)
		filtros = api._filtros_para_descomposicion(det, texto_original=pregunta)
		self.assertEqual(
			filtros,
			[{"concepto": "plaza", "valor": "MTY", "operador": "incluir"}],
		)

	def test_centros_de_reparacion_con_tipo_explicito_si_filtra(self):
		spec = self._preparar(
			"centros de reparacion de tipo Taller con mejor efectividad en la plaza de MTY"
		)
		self.assertEqual(spec["filters"].get("tipo_carga"), ["=", "10"])
		self.assertEqual(spec["group_by"], ["taller_asignado"])
		spec = self._preparar(
			"cuales son los centros de reparacion con tipo CDR Agencia y mejor "
			"efectividad en la plaza de MTY"
		)
		self.assertEqual(spec["filters"].get("tipo_carga"), ["=", "11"])
		self.assertEqual(spec["group_by"], ["taller_asignado"])

	def test_ranking_agencias_respeta_estado_explicito_y_marca(self):
		spec = self._preparar(
			"cuales son las 10 agencias con mejor efectividad en el estado de Jalisco"
		)
		self.assertEqual(spec["filters"].get("tipo_carga"), ["=", "11"])
		self.assertEqual(spec["filters"].get("estadolocalidad"), ["=", "Jalisco"])
		self.assertNotIn("id_plaza", spec["filters"])
		spec = self._preparar(
			"cuales son las 10 agencias con mejor efectividad de la marca Nissan en septiembre"
		)
		self.assertEqual(spec["filters"].get("tipo_carga"), ["=", "11"])
		self.assertEqual(spec["filters"].get("marca"), ["=", "NISSAN"])
		self.assertEqual(spec["group_by"], ["taller_asignado"])

	def test_descomposicion_alinea_ciudad_de_entidad_con_plaza(self):
		pregunta = (
			"cuales son las 10 agencias con mejor efectividad de entrega en guadalajara"
		)
		with patch.object(api, "_plazas_de_lugar", return_value=[("GDL", 152)]):
			des = api._descomposicion_semantica(api._pregunta_det(pregunta))
		filtros = {(f["concepto"], f["valor"]) for f in des.get("filtros") or []}
		self.assertIn(("plaza", "GDL"), filtros)
		self.assertNotIn(("estado", "Jalisco"), filtros)
