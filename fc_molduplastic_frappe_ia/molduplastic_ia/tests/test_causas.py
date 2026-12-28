"""Causas gobernadas: reglas puras, catálogo editable e integración en la lectura."""

from unittest.mock import patch

import frappe
from frappe.tests.utils import FrappeTestCase

from fc_molduplastic_frappe_ia.molduplastic_ia import (
	api,
	catalogo_causas,
	causas,
	causas_operativas,
	llm_factory as F,
)

PREFIJO = "prueba_causa_"


def _analisis_efectividad(**cambios):
	base = {
		"tipo": "efectividad",
		"total": {"ingresadas": 1000, "recolectadas": 250, "pct": 25.0},
		"min_base": 50,
		"comparativos": {},
		"concentracion": None,
		"extremos": {},
		"seguimiento": None,
		"tendencia": [],
		"descomposicion": None,
	}
	base.update(cambios)
	return base


class TestCausasPuras(FrappeTestCase):
	def test_sin_evidencia_no_inventa_causas(self):
		self.assertEqual(causas.evaluar({}), [])
		self.assertEqual(causas.evaluar({"tipo": "efectividad", "total": {}}), [])

	def test_efectividad_caida_por_tasa_y_mezcla(self):
		tasa = _analisis_efectividad(
			descomposicion={
				"diferencia_pp": -8.0,
				"efecto_tasa_pp": -7.0,
				"efecto_mezcla_pp": -0.5,
				"interaccion_pp": -0.5,
			}
		)
		claves = [c["clave"] for c in causas.evaluar(tasa)]
		self.assertIn("efectividad_caida_tasa", claves)
		mezcla = _analisis_efectividad(
			descomposicion={
				"diferencia_pp": -8.0,
				"efecto_tasa_pp": -0.5,
				"efecto_mezcla_pp": -7.0,
				"interaccion_pp": -0.5,
			}
		)
		claves_mezcla = [c["clave"] for c in causas.evaluar(mezcla)]
		self.assertIn("efectividad_caida_mezcla", claves_mezcla)
		self.assertNotIn("efectividad_caida_tasa", claves_mezcla)

	def test_concentracion_y_drivers_generan_causa_con_evidencia(self):
		conc = _analisis_efectividad(
			concentracion={
				"participacion_pct": 75.0,
				"principales": ["A", "B", "C"],
				"total": 200,
			}
		)
		res = causas.evaluar(conc)
		self.assertEqual(res[0]["clave"], "efectividad_concentracion")
		self.assertEqual(res[0]["confianza"], "Evidencia parcial")
		self.assertEqual(res[0]["evidencia"]["principales"], ["A", "B", "C"])
		medida = {
			"tipo": "conteo",
			"total": {"valor": 100},
			"drivers": {
				"delta_total": -50,
				"principales": ["A", "B"],
				"drivers": [
					{"grupo": "A", "delta": -40, "peso_cambio_pct": 80.0},
				],
			},
		}
		res_m = causas.evaluar(medida)
		self.assertEqual(res_m[0]["clave"], "cambio_concentrado_grupo")
		self.assertEqual(res_m[0]["evidencia"]["grupo"], "A")

	def test_calidad_corte_base_y_restatement(self):
		analisis = _analisis_efectividad(
			total={"ingresadas": 10, "recolectadas": 2, "pct": 20.0},
			seguimiento={
				"corte": {
					"en_curso": True,
					"fecha_corte": "2026-12-11",
					"dias_con_datos": 11,
					"rezago_dias": 9,
					"confianza": "Baja",
				},
				"cierre": {"restatement": True, "valor": 20.0, "valor_anterior": 18.0},
			},
		)
		claves = {c["clave"] for c in causas.evaluar(analisis)}
		self.assertIn("calidad_corte", claves)
		self.assertIn("calidad_base_insuficiente", claves)
		self.assertIn("calidad_restatement", claves)

	def test_meta_presupuesto_y_tendencia(self):
		analisis = {
			"tipo": "conteo",
			"total": {"valor": 700},
			"seguimiento": {
				"meta": {
					"valor_meta": 1000,
					"valor": 700,
					"cumplimiento": "No cumple",
				},
				"ritmo": {"faltante": 300, "objetivo": "meta"},
				"presupuesto": {
					"presupuestado": 1000,
					"real": 700,
					"desviacion_esperado_pct": -12.0,
					"direccion": "Mayor es mejor",
				},
				"tendencia": {
					"periodos": 3,
					"direccion": "decreciente",
					"primero": 900,
					"ultimo": 700,
					"diferencia": -200,
				},
			},
		}
		claves = [c["clave"] for c in causas.evaluar(analisis)]
		self.assertIn("meta_brecha", claves)
		self.assertIn("presupuesto_desviacion", claves)
		self.assertIn("tendencia_cambio", claves)

	def test_catalogo_respeta_estado_vigencia_y_tope_de_confianza(self):
		catalogo = [
			{
				"clave": "x_propuesta",
				"estado": "Propuesta",
				"regla": "efectividad_concentracion",
				"parametros": {"min_participacion_pct": 60},
			},
			{
				"clave": "x_vencida",
				"estado": "Validada",
				"regla": "efectividad_concentracion",
				"confianza_maxima": "Confirmada",
				"vigencia_hasta": "2020-01-01",
				"parametros": {"min_participacion_pct": 60},
			},
			{
				"clave": "x_valida",
				"titulo": "Concentración",
				"estado": "Validada",
				"regla": "efectividad_concentracion",
				"confianza_maxima": "Hipotesis",
				"parametros": {"min_participacion_pct": 90},
			},
		]
		analisis = _analisis_efectividad(
			concentracion={"participacion_pct": 95.0, "principales": ["A"], "total": 100}
		)
		res = causas.evaluar(analisis, catalogo, hoy="2026-12-20")
		self.assertEqual([c["clave"] for c in res], ["x_valida"])
		self.assertEqual(res[0]["confianza"], "Hipotesis")
		self.assertNotIn("x_propuesta", [c["clave"] for c in res])

	def test_reglas_operativas_leen_evidencia_del_modulo_operativo(self):
		analisis = {
			"tipo": "conteo",
			"operativo": {
				"pieza_sin_recoleccion": {
					"piezas": 2, "sin_enlace": 1, "enlace_inexistente": 1,
					"total_piezas": 100,
				},
				"pieza_estado_inconsistente": {
					"piezas": 1, "sin_hora": 1,
					"en_recoleccion_cerrada_incompleta": 0, "total_piezas": 100,
				},
				"desalineacion_recolector_taller": {
					"piezas": 1, "recolector_no_coincide": 1,
					"taller_no_coincide": 0, "total_piezas": 100,
				},
				"pieza_sin_ruta": {"piezas": 3, "total_piezas": 100},
				"recoleccion_sin_piezas": {
					"recolecciones": 2, "finalizadas": 1, "abiertas": 1,
					"total_recolecciones": 20,
				},
				"recoleccion_estancada": {
					"recolecciones": 1, "abiertas": 2, "umbral_horas": 24,
					"total_recolecciones": 20,
				},
				"recolector_inactivo_con_carga": {
					"recolecciones": 1, "total_recolecciones": 20,
				},
				"recolector_sin_ruta_en_taller": {
					"recolecciones": 1, "total_recolecciones": 20,
				},
				"taller_sin_cobertura": {"talleres": 1},
			},
		}
		claves = {c["clave"] for c in causas.evaluar(analisis)}
		self.assertLessEqual(len(claves), 3)
		for esperada in (
			"pieza_sin_recoleccion_enlazada",
			"pieza_estado_inconsistente",
			"desalineacion_recolector_taller",
			"pieza_sin_ruta_asignada",
			"recoleccion_sin_piezas",
			"recoleccion_estancada",
			"recolector_inactivo_con_carga",
			"recolector_sin_ruta_en_taller",
			"taller_sin_recolectores_activos",
		):
			catalogo = [c for c in causas.CAUSAS_DEFECTO if c["clave"] == esperada]
			resultado = causas.evaluar(analisis, catalogo)
			self.assertEqual(len(resultado), 1, esperada)
			causa = resultado[0]
			self.assertEqual(causa["clave"], esperada)
			self.assertTrue(causa["accion"])
			self.assertTrue(causa["evidencia"])

	def test_evidencias_operativas_consulta_agregados_y_omite_sin_periodo(self):
		self.assertEqual(causas_operativas.evidencias({}, user="Administrator"), {})
		spec = {
			"doctype": "Pieza",
			"filters": {
				"fecha_hora_carga": [
					"between", "2026-09-01 00:00:00", "2026-09-30 23:59:59",
				],
			},
			"aggregations": [],
		}
		llamadas = []

		def fake_sql(sql, params=None):
			llamadas.append((sql, params))
			if "total_piezas" in sql:
				return [{
					"total_piezas": 100,
					"estado_100_sin_recoleccion": 2,
					"recoleccion_inexistente": 1,
					"estado_100_sin_hora": 3,
					"liberada_sin_asignacion": 4,
					"recolector_no_coincide": 5,
					"taller_no_coincide": 6,
					"recoleccion_cerrada_pieza_incompleta": 7,
				}]
			if "TIMESTAMPDIFF(HOUR" in sql:
				return [
					{
						"name": "r1", "id_estatus": "301",
						"fecha_completado": None, "horas": 30,
						"recolector_activo": 1, "recolector_sin_ruta": 0,
					},
					{
						"name": "r2", "id_estatus": "301",
						"fecha_completado": None, "horas": 5,
						"recolector_activo": 0, "recolector_sin_ruta": 1,
					},
					{
						"name": "r3", "id_estatus": "302",
						"fecha_completado": "2026-09-10", "horas": 2,
						"recolector_activo": 1, "recolector_sin_ruta": 0,
					},
					{
						"name": "r4", "id_estatus": "302",
						"fecha_completado": "2026-09-11", "horas": 2,
						"recolector_activo": 1, "recolector_sin_ruta": 0,
					},
				]
			if "SELECT DISTINCT `id_recoleccion`" in sql:
				return [{"id_recoleccion": "r3"}]
			if "AS talleres" in sql:
				return [{"talleres": 2}]
			return []

		with patch.object(
			causas_operativas, "get_tenant_scope", return_value=("", [])
		), patch.object(causas_operativas, "_sql_dict", side_effect=fake_sql):
			res = causas_operativas.evidencias(spec, user="Administrator")
		self.assertEqual(len(llamadas), 4)
		self.assertEqual(res[causas_operativas.REGLA_PIEZA]["piezas"], 3)
		self.assertEqual(res[causas_operativas.REGLA_ESTADO]["piezas"], 10)
		self.assertEqual(res[causas_operativas.REGLA_ALINEACION]["piezas"], 11)
		self.assertEqual(res[causas_operativas.REGLA_RUTA_PIEZA]["piezas"], 4)
		self.assertEqual(res[causas_operativas.REGLA_REC_SIN_PIEZAS]["recolecciones"], 3)
		self.assertEqual(res[causas_operativas.REGLA_REC_SIN_PIEZAS]["finalizadas"], 1)
		self.assertEqual(res[causas_operativas.REGLA_REC_SIN_PIEZAS]["abiertas"], 2)
		self.assertEqual(res[causas_operativas.REGLA_REC_ESTANCADA]["recolecciones"], 1)
		self.assertEqual(res[causas_operativas.REGLA_REC_INACTIVO]["recolecciones"], 1)
		self.assertEqual(res[causas_operativas.REGLA_REC_SIN_RUTA]["recolecciones"], 1)
		self.assertEqual(res[causas_operativas.REGLA_TALLER_SIN_COBERTURA]["talleres"], 2)

	def test_evidencias_operativas_respeta_alcance_por_doctype_y_campo_fecha(self):
		spec = {
			"doctype": "Pieza",
			"filters": {
				"fecha_hora_recoleccion": [
					"between", "2026-09-01 00:00:00", "2026-09-30 23:59:59",
				],
			},
			"aggregations": [],
		}
		vistas = []

		def fake_scope(doctype, user=None, alcance=None):
			if doctype == "Pieza":
				return "`tabPieza`.`aseguradora` IN (%s)", ["A"]
			return "`tabRecoleccion`.`name` IN (%s)", ["A"]

		def fake_sql(sql, params=None):
			vistas.append((sql, params))
			return []

		with patch.object(
			causas_operativas, "get_tenant_scope", side_effect=fake_scope
		), patch.object(causas_operativas, "_sql_dict", side_effect=fake_sql):
			causas_operativas.evidencias(spec, user="u@test", alcance="A")
		self.assertEqual(len(vistas), 3)
		sql_piezas, params_piezas = vistas[0]
		self.assertIn("`tabPieza`.`fecha_hora_recoleccion` BETWEEN %s AND %s", sql_piezas)
		self.assertIn("`tabPieza`.`recolectable` = 1", sql_piezas)
		self.assertIn("`tabPieza`.`rutas_validas` = '1'", sql_piezas)
		self.assertIn("`tabPieza`.`aseguradora` IN (%s)", sql_piezas)
		self.assertEqual(params_piezas, ["2026-09-01 00:00:00", "2026-09-30 23:59:59", "A"])
		sql_recol, params_recol = vistas[1]
		self.assertNotIn("`tabRecoleccion`.`name` IN (%s)", sql_piezas)
		self.assertEqual(params_recol, ["2026-09-01 00:00:00", "2026-09-30 23:59:59", "A"])
		self.assertIn("`tabRecoleccion`.`name` IN (%s)", sql_recol)

	def test_parametros_invalidos_no_tumban_la_evaluacion(self):
		analisis = _analisis_efectividad(
			concentracion={"participacion_pct": 95.0, "principales": ["A"], "total": 100}
		)
		res = causas.evaluar(
			analisis,
			[{"clave": "rota", "estado": "Validada", "regla": "efectividad_concentracion", "parametros": "no json"}],
		)
		self.assertEqual(res, [])


class TestCausasLecturaYPrompt(FrappeTestCase):
	def _pack(self, causas_pack=None, **cambios):
		analisis = {
			"tipo": "conteo",
			"medida": "piezas",
			"func": "count",
			"periodo": {"desde": "2026-09-01 00:00:00", "hasta": "2026-09-30 23:59:59"},
			"periodo_parcial": False,
			"total": {"valor": 150},
			"comparativos": {
				"periodo_anterior": {
					"sin_datos": False, "valor": 120, "variacion": 30, "variacion_pct": 25.0,
				},
				"mismo_periodo_ano_anterior": {"sin_datos": True, "desactivado": True},
			},
			"objetivo": None,
			"concentracion": None,
			"extremos": {},
			"pronostico": {},
			"tendencia": [],
			"sin_base": [],
		}
		analisis.update(cambios)
		pack = {"analisis": analisis, "hallazgos": [], "sugerencias": []}
		if causas_pack is not None:
			pack["causas"] = causas_pack
		return pack

	def test_lectura_usa_causas_calculadas_con_confianza(self):
		pack = self._pack(
			causas_pack=[
				{
					"clave": "efectividad_caida_tasa",
					"explicacion": "Podría deberse a una menor tasa de recolección dentro de los grupos.",
					"confianza": "Evidencia parcial",
					"accion": "Revisar el ritmo de recolección.",
				}
			]
		)
		texto = api._lectura_en_codigo(pack)
		self.assertIn("**Ojo con esto**", texto)
		self.assertIn("Podría deberse a una menor tasa", texto)
		self.assertIn("confianza: evidencia parcial", texto)
		self.assertIn("**Qué te sugiero**", texto)
		self.assertIn("Revisar el ritmo de recolección.", texto)
		self.assertNotIn("sugiere que el cambio es reciente", texto)

	def test_sin_causas_y_con_movimiento_dice_que_no_se_puede_afirmar(self):
		texto = api._lectura_en_codigo(self._pack(causas_pack=[]))
		self.assertIn("Con estos datos no se puede afirmar una causa", texto)

	def test_prompt_analitico_incluye_causas_y_confianza(self):
		self.assertIn('"causas"', F.SYSTEM_EXPLAIN_ANALITICO)
		self.assertIn("confianza", F.SYSTEM_EXPLAIN_ANALITICO)
		self.assertIn("incluye SIEMPRE hasta tres", F.SYSTEM_EXPLAIN_ANALITICO)

	def test_lectura_muestra_causa_con_titulo_y_avisa_si_no_hay(self):
		pack = self._pack(
			causas_pack=[
				{
					"clave": "efectividad_concentracion",
					"titulo": "No recolectadas concentradas en pocos grupos",
					"explicacion": (
						"La mayor parte de las piezas no recolectadas se concentra "
						"en pocos grupos; el resultado depende de ellos."
					),
					"confianza": "Evidencia parcial",
				}
			]
		)
		texto = api._lectura_en_codigo(pack)
		self.assertIn("No recolectadas concentradas en pocos grupos", texto)
		self.assertIn("confianza: evidencia parcial", texto)

	def test_agregar_causas_a_lectura_cuando_el_modelo_las_omite(self):
		texto = (
			"Efectividad por Plaza\n\n"
			"**Lo que veo**\n"
			"- La efectividad del período fue 28.0%.\n\n"
			"**Ojo con esto**\n"
			"- La concentración explica el resultado.\n\n"
			"**Qué te sugiero**\n"
			"- Revisar plazas."
		)
		pack = self._pack(
			causas_pack=[
				{
					"clave": "efectividad_concentracion",
					"titulo": "No recolectadas concentradas en pocos grupos",
					"explicacion": (
						"La mayor parte de las piezas no recolectadas se concentra "
						"en pocos grupos; el resultado depende de ellos."
					),
					"confianza": "Evidencia parcial",
				},
				{
					"clave": "calidad_corte",
					"titulo": "Corte de información parcial",
					"explicacion": "Valide la fecha real de corte antes de concluir.",
					"confianza": "Confirmada",
				},
			]
		)
		salida = api._agregar_causas_a_lectura(texto, pack)
		self.assertIn("No recolectadas concentradas en pocos grupos: La mayor parte", salida)
		self.assertIn("Corte de información parcial: Valide", salida)
		self.assertLess(salida.index("**Ojo con esto**"), salida.index("**Qué te sugiero**"))

	def test_metricas_de_recoleccion_no_aplican_a_precio_ni_siniestros(self):
		analisis = {
			"tipo": "conteo",
			"operativo": {
				"pieza_sin_recoleccion": {
					"piezas": 2, "sin_enlace": 1, "enlace_inexistente": 1,
					"total_piezas": 100,
				},
			},
		}
		catalogo = [
			c for c in causas.CAUSAS_DEFECTO
			if c["clave"] == "pieza_sin_recoleccion_enlazada"
		]
		self.assertEqual(
			causas.evaluar(analisis, catalogo, metricas={"dinero"}), []
		)
		self.assertEqual(
			causas.evaluar(analisis, catalogo, metricas={"siniestros"}), []
		)
		self.assertEqual(
			[c["clave"] for c in causas.evaluar(
				analisis, catalogo, metricas={"recoleccion", "siniestros"}
			)],
			["pieza_sin_recoleccion_enlazada"],
		)

	def test_clasifica_metricas_y_dimensiones_de_la_pregunta(self):
		precio = {
			"doctype": "Pieza", "group_by": ["marca"],
			"aggregations": [{"func": "sum", "field": "preciovale", "alias": "precios"}],
		}
		self.assertEqual(api._metricas_de_causas(precio), {"dinero"})
		self.assertEqual(api._dimensiones_de_causas(precio), ["marca"])
		siniestros = {
			"doctype": "Pieza", "group_by": ["id_plaza", "marca"],
			"aggregations": [
				{"func": "count_distinct", "field": "siniestro", "alias": "siniestros"},
			],
		}
		self.assertEqual(api._metricas_de_causas(siniestros), {"siniestros"})
		self.assertEqual(
			api._dimensiones_de_causas(siniestros), ["plaza", "marca"]
		)
		mixta = {
			"doctype": "Pieza", "group_by": ["region_pais"],
			"aggregations": [
				{"func": "count", "field": "*", "alias": "total"},
				{"func": "count_distinct", "field": "siniestro", "alias": "siniestros"},
				{"func": "sum", "field": "preciovale", "alias": "precios"},
			],
		}
		self.assertEqual(
			api._metricas_de_causas(mixta),
			{"recoleccion", "siniestros", "dinero"},
		)
		self.assertEqual(api._dimensiones_de_causas(mixta), ["region"])

	def test_especifica_y_de_la_dimension_se_prioriza_sobre_general(self):
		analisis = _analisis_efectividad(
			concentracion={
				"participacion_pct": 63.4,
				"principales": ["MTY", "CDMX"],
				"total": 1000,
			},
			seguimiento={
				"corte": {
					"en_curso": True,
					"fecha_corte": "2026-12-11",
					"dias_con_datos": 11,
					"rezago_dias": 10,
					"confianza": "Baja",
				}
			},
		)
		catalogo = [
			c for c in causas.CAUSAS_DEFECTO
			if c["clave"] in ("calidad_corte", "efectividad_concentracion")
		]
		res = causas.evaluar(analisis, catalogo, dimension="plaza")
		self.assertEqual(res[0]["clave"], "efectividad_concentracion")
		self.assertIn("calidad_corte", [c["clave"] for c in res])


class TestCausasDocType(FrappeTestCase):
	def setUp(self):
		self._limpiar()
		frappe.set_user("Administrator")
		self.addCleanup(frappe.set_user, "Administrator")
		self.addCleanup(self._limpiar)

	def _limpiar(self):
		for name in frappe.get_all(
			"IA Causa", filters={"clave": ["like", PREFIJO + "%"]}, pluck="name"
		):
			frappe.delete_doc("IA Causa", name, force=True, ignore_permissions=True)
		catalogo_causas.limpiar_cache()

	def _doc(self, clave=None, **cambios):
		datos = {
			"doctype": "IA Causa",
			"clave": clave or PREFIJO + "base",
			"titulo": "Causa de prueba",
			"categoria": "Datos y calidad",
			"analisis_tipo": "General",
			"regla": "calidad_corte",
			"confianza_maxima": "Evidencia parcial",
			"estado": "Validada",
			"activo": 1,
			"parametros": '{"max_confianza": "Media"}',
		}
		datos.update(cambios)
		return frappe.get_doc(datos)

	def test_valida_clave_regla_parametros_y_duplicado(self):
		doc = self._doc(clave="Prueba Causa Base")
		doc.insert(ignore_permissions=True)
		self.assertEqual(doc.clave, PREFIJO + "base")
		with self.assertRaises(frappe.ValidationError):
			self._doc(clave=PREFIJO + "base", titulo="Otra").insert(ignore_permissions=True)
		with self.assertRaises(frappe.ValidationError):
			self._doc(clave=PREFIJO + "regla", regla="no_existe").insert(ignore_permissions=True)
		with self.assertRaises(frappe.ValidationError):
			self._doc(clave=PREFIJO + "json", parametros="{malo").insert(ignore_permissions=True)
		with self.assertRaises(frappe.ValidationError):
			self._doc(
				clave=PREFIJO + "vigencia",
				vigencia_desde="2026-12-20",
				vigencia_hasta="2026-12-01",
			).insert(ignore_permissions=True)

	def test_cache_expone_solo_validadas_activas(self):
		doc = self._doc(clave=PREFIJO + "activa")
		doc.insert(ignore_permissions=True)
		catalogo_causas.limpiar_cache()
		claves = {
			c["clave"] for c in catalogo_causas.causas_activas(usa_cache=False)
		}
		self.assertIn(PREFIJO + "activa", claves)
		doc.estado = "Retirada"
		doc.save(ignore_permissions=True)
		catalogo_causas.limpiar_cache()
		claves = {
			c["clave"] for c in catalogo_causas.causas_activas(usa_cache=False)
		}
		self.assertNotIn(PREFIJO + "activa", claves)

	def test_evaluacion_usa_catalogo_y_causa_integrada(self):
		analisis = _analisis_efectividad(
			seguimiento={
				"corte": {
					"en_curso": True,
					"fecha_corte": "2026-12-11",
					"dias_con_datos": 11,
					"rezago_dias": 9,
					"confianza": "Baja",
				}
			}
		)
		with patch.object(
			api, "_catalogo_causas_para", return_value=causas.CAUSAS_DEFECTO
		), patch.object(
			causas_operativas, "evidencias", return_value={}
		):
			eval = api._evaluar_causas_del_analisis(
				analisis, {"filters": {}}, None, user="Administrator", alcance="TODAS"
			)
		self.assertTrue(any(c["clave"] == "calidad_corte" for c in eval))

	def test_evaluacion_de_precio_no_adjunta_evidencia_operativa_ni_rezago(self):
		spec = {
			"doctype": "Pieza",
			"filters": {"fecha_hora_carga": ["between", "2026-09-01", "2026-09-30"]},
			"group_by": ["marca"],
			"aggregations": [{"func": "sum", "field": "preciovale", "alias": "precios"}],
		}
		analisis = {"tipo": "dinero", "total": {"valor": 1000}}
		with patch.object(
			api, "_catalogo_causas_para", return_value=causas.CAUSAS_DEFECTO
		), patch.object(
			causas_operativas, "evidencias"
		) as op, patch.object(
			api._causas_rezago, "evidencias"
		) as rz:
			api._evaluar_causas_del_analisis(
				analisis, spec, None, user="Administrator", alcance="TODAS"
			)
		op.assert_not_called()
		rz.assert_not_called()

	def test_evaluacion_individual_no_adjunta_evidencia_global(self):
		spec = {
			"doctype": "Pieza",
			"filters": {
				"fecha_hora_carga": ["between", "2026-09-01", "2026-09-30"],
				"taller_asignado": ["=", "ULTRA FAST BODY SHOP"],
			},
			"group_by": [],
			"aggregations": [
				{"func": "count", "field": "*", "alias": "pendientes"}
			],
		}
		analisis = {"tipo": "conteo", "total": {"valor": 238}}
		with patch.object(
			api, "_catalogo_causas_para", return_value=causas.CAUSAS_DEFECTO
		), patch.object(
			causas_operativas, "evidencias"
		) as op, patch.object(
			api._causas_rezago, "evidencias"
		) as rz:
			res = api._evaluar_causas_del_analisis(
				analisis, spec, "Afirme", user="Administrator", alcance="1"
			)
		op.assert_not_called()
		rz.assert_not_called()
		self.assertEqual(res, [])

	def test_evaluacion_integra_evidencia_operativa_en_causas(self):
		analisis = {"tipo": "conteo", "total": {"valor": 100}}
		catalogo = [
			c for c in causas.CAUSAS_DEFECTO
			if c["clave"] == "pieza_sin_recoleccion_enlazada"
		]
		with patch.object(api, "_catalogo_causas_para", return_value=catalogo), \
			patch.object(
				causas_operativas, "evidencias",
				return_value={
					causas_operativas.REGLA_PIEZA: {
						"piezas": 5, "sin_enlace": 2, "enlace_inexistente": 3,
						"total_piezas": 100,
					},
				},
			) as evid:
			res = api._evaluar_causas_del_analisis(
				analisis,
				{"doctype": "Pieza", "filters": {"fecha_hora_carga": ["between", "2026-09-01", "2026-09-30"]}},
				None, user="Administrator", alcance="TODAS",
			)
		evid.assert_called_once()
		self.assertEqual(analisis["operativo"][causas_operativas.REGLA_PIEZA]["piezas"], 5)
		self.assertEqual(res[0]["clave"], "pieza_sin_recoleccion_enlazada")
		self.assertEqual(res[0]["confianza"], "Confirmada")
