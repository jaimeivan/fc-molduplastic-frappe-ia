"""Metas de negocio (`IA Meta`) por métrica, período y dimensión."""

import datetime
from unittest.mock import patch

import frappe
from frappe.tests.utils import FrappeTestCase

from fc_molduplastic_frappe_ia.molduplastic_ia import (
	api,
	catalogo_metas,
	catalogo_metricas,
	metas,
	metricas,
)
from fc_molduplastic_frappe_ia.molduplastic_ia import llm_factory

PREFIJO = "prueba_metrica_meta_"
ANIO = 2026
MES = 9


def _limpiar():
	for name in frappe.get_all(
		"IA Meta",
		filters={"metrica_clave": ["like", PREFIJO + "%"]},
		pluck="name",
	):
		frappe.delete_doc("IA Meta", name, force=True, ignore_permissions=True)
	for name in frappe.get_all(
		"IA Metrica",
		filters={"clave": ["like", PREFIJO + "%"]},
		pluck="name",
	):
		frappe.delete_doc("IA Metrica", name, force=True, ignore_permissions=True)
	for name in frappe.get_all(
		"IA Meta",
		filters={"metrica_clave": "efectividad", "notas": "prueba_metas"},
		pluck="name",
	):
		frappe.delete_doc("IA Meta", name, force=True, ignore_permissions=True)
	catalogo_metricas.limpiar_cache()
	catalogo_metas.limpiar_cache()


def _crear_metrica(clave, etiqueta, expresion="porcentaje(pendientes, ingresadas)", **cambios):
	datos = {
		"doctype": "IA Metrica",
		"clave": clave,
		"etiqueta": etiqueta,
		"expresion": expresion,
		"estado": "Validado",
		"direccion": "Mayor es mejor",
	}
	datos.update(cambios)
	doc = frappe.get_doc(datos).insert(ignore_permissions=True)
	catalogo_metricas.limpiar_cache()
	return doc


def _crear_meta(metrica_name, metrica_clave=None, **cambios):
	datos = {
		"doctype": "IA Meta",
		"metrica": metrica_name,
		"periodo": "Mes",
		"anio": ANIO,
		"periodo_numero": MES,
		"meta_valor": 20,
		"tolerancia": 0,
		"estado": "Activa",
	}
	datos.update(cambios)
	doc = frappe.get_doc(datos).insert(ignore_permissions=True)
	catalogo_metas.limpiar_cache()
	return doc


def _espec_metrica(**cambios):
	base = {
		"doctype": "Pieza",
		"fields": [],
		"filters": {
			"fecha_hora_carga": [
				"between", "2026-09-01 00:00:00", "2026-09-30 23:59:59",
			],
		},
		"aggregations": [],
		"group_by": [],
		"order_by": [],
		"limit": 50,
	}
	base.update(cambios)
	return base


class TestMetasPuras(FrappeTestCase):
	def test_rango_meta_mes_trimestre_anio_personalizado(self):
		self.assertEqual(
			metas.rango_meta({"periodo": "Mes", "anio": 2026, "periodo_numero": 2}),
			(datetime.date(2026, 2, 1), datetime.date(2026, 2, 28)),
		)
		self.assertEqual(
			metas.rango_meta({"periodo": "Trimestre", "anio": 2026, "periodo_numero": 3}),
			(datetime.date(2026, 7, 1), datetime.date(2026, 9, 30)),
		)
		self.assertEqual(
			metas.rango_meta({"periodo": "Año", "anio": 2026}),
			(datetime.date(2026, 1, 1), datetime.date(2026, 12, 31)),
		)
		self.assertEqual(
			metas.rango_meta(
				{"periodo": "Personalizado", "desde": "2026-09-01", "hasta": "2026-09-15"}
			),
			(datetime.date(2026, 9, 1), datetime.date(2026, 9, 15)),
		)

	def test_periodo_coincide_con_mes_parcial(self):
		meta = {"periodo": "Mes", "anio": 2026, "periodo_numero": 9}
		self.assertTrue(
			metas.periodo_coincide(
				meta,
				(datetime.date(2026, 9, 1), datetime.date(2026, 9, 18)),
			)
		)
		self.assertFalse(
			metas.periodo_coincide(
				meta,
				(datetime.date(2026, 9, 1), datetime.date(2026, 10, 2)),
			)
		)
		anual = {"periodo": "Año", "anio": 2026}
		self.assertTrue(
			metas.periodo_coincide(
				anual, (datetime.date(2026, 1, 1), datetime.date(2026, 12, 31))
			)
		)

	def test_alcance_coincide_por_filtro_y_por_fila(self):
		meta = {"alcance": [{"dimension": "region", "valor": "Norte"}]}
		spec = _espec_metrica(filters={"region_pais": ["=", "NORTE"]})
		self.assertTrue(metas.alcance_coincide(meta, spec))
		self.assertFalse(
			metas.alcance_coincide(meta, _espec_metrica(filters={"region_pais": ["=", "Sur"]}))
		)
		spec_grupo = _espec_metrica(group_by=["taller_asignado"])
		self.assertTrue(
			metas.alcance_coincide(meta, spec_grupo, fila_dims={"taller_asignado": "CEL"})
			is False
		)
		meta_taller = {"alcance": [{"dimension": "taller", "valor": "CELLINI"}]}
		self.assertTrue(
			metas.alcance_coincide(
				meta_taller, spec_grupo, fila_dims={"taller_asignado": "CELLINI"}
			)
		)
		self.assertFalse(
			metas.alcance_coincide(
				meta_taller, spec_grupo, fila_dims={"taller_asignado": "CRASH"}
			)
		)
		meta_sub = {"alcance": [{"dimension": "submarca", "valor": "Versa"}]}
		self.assertTrue(
			metas.alcance_coincide(
				meta_sub,
				_espec_metrica(filters={"tipo": ["like", "VERSA%"]}),
			)
		)

	def test_resolver_meta_prefiere_la_de_alcance(self):
		global_meta = {
			"name": "g", "metrica_clave": "m", "periodo": "Mes", "anio": 2026,
			"periodo_numero": 9, "meta_valor": 20, "estado": "Activa", "alcance": [],
		}
		region_meta = {
			**global_meta, "name": "r", "meta_valor": 30,
			"alcance": [{"dimension": "region", "valor": "Norte"}],
		}
		spec = _espec_metrica(group_by=["region_pais"])
		res_norte = metas.resolver_meta(
			[global_meta, region_meta], "m", spec,
			resultado={"columnas": ["region_pais"]}, fila=["Norte"],
		)
		res_sur = metas.resolver_meta(
			[global_meta, region_meta], "m", spec,
			resultado={"columnas": ["region_pais"]}, fila=["Sur"],
		)
		self.assertEqual(res_norte["name"], "r")
		self.assertEqual(res_sur["name"], "g")

	def test_resolver_meta_prefiere_el_periodo_mas_especifico(self):
		anual = {
			"name": "anual", "metrica_clave": "m", "periodo": "Año", "anio": 2026,
			"periodo_numero": 0, "meta_valor": 75, "estado": "Activa", "alcance": [],
		}
		mensual = {
			"name": "mensual", "metrica_clave": "m", "periodo": "Mes", "anio": 2026,
			"periodo_numero": 9, "meta_valor": 80, "estado": "Activa", "alcance": [],
		}
		spec = _espec_metrica()
		meta = metas.resolver_meta([anual, mensual], "m", spec)
		self.assertEqual(meta["name"], "mensual")
		otro_mes = metas.resolver_meta(
			[anual, mensual], "m",
			_espec_metrica(filters={"fecha_hora_carga": ["between", "2026-10-01", "2026-10-31"]}),
		)
		self.assertEqual(otro_mes["name"], "anual")

	def test_evaluar_meta_direccion_y_tolerancia(self):
		mayor = metas.evaluar_meta({"meta_valor": 75, "tolerancia": 5}, 80, {"direccion": "Mayor es mejor"})
		self.assertEqual(mayor["cumplimiento"], "Cumple")
		alerta = metas.evaluar_meta({"meta_valor": 75, "tolerancia": 5}, 72, {"direccion": "Mayor es mejor"})
		self.assertEqual(alerta["cumplimiento"], "Alerta")
		mal = metas.evaluar_meta({"meta_valor": 75, "tolerancia": 5}, 60, {"direccion": "Mayor es mejor"})
		self.assertEqual(mal["cumplimiento"], "No cumple")
		menor_ok = metas.evaluar_meta({"meta_valor": 10, "tolerancia": 5}, 8, {"direccion": "Menor es mejor"})
		self.assertEqual(menor_ok["cumplimiento"], "Cumple")
		menor_alerta = metas.evaluar_meta({"meta_valor": 10, "tolerancia": 5}, 12, {"direccion": "Menor es mejor"})
		self.assertEqual(menor_alerta["cumplimiento"], "Alerta")
		neutral = metas.evaluar_meta({"meta_valor": 100, "tolerancia": 5}, 104, {"direccion": "Neutral"})
		self.assertEqual(neutral["cumplimiento"], "En meta")
		self.assertEqual(
			metas.evaluar_meta({"meta_valor": 100, "tolerancia": 0}, 80, {"direccion": "Neutral"})["cumplimiento"],
			"Por debajo",
		)

	def test_clave_unica_meta(self):
		a = {
			"metrica_clave": "x", "periodo": "Mes", "anio": 2026, "periodo_numero": 9,
			"alcance": [{"dimension": "region", "valor": "Norte"}],
		}
		b = {
			"metrica_clave": "x", "periodo": "Mes", "anio": 2026, "periodo_numero": 9,
			"alcance": [{"dimension": "region", "valor": "norte"}],
		}
		self.assertEqual(metas.clave_unica_meta(a), metas.clave_unica_meta(b))
		self.assertNotEqual(
			metas.clave_unica_meta(a),
			metas.clave_unica_meta({**a, "periodo_numero": 10}),
		)


class TestMetasEnElChat(FrappeTestCase):
	def setUp(self):
		_limpiar()
		frappe.set_user("Administrator")
		self.addCleanup(frappe.set_user, "Administrator")
		self.addCleanup(_limpiar)

	def test_validacion_y_duplicado(self):
		metric = _crear_metrica(PREFIJO + "base", "Índice base")
		meta = _crear_meta(
			metric.name,
			etiqueta="Meta Norte",
			alcance=[{"dimension": "region", "valor": "Norte"}],
		)
		self.assertEqual(meta.metrica_clave, PREFIJO + "base")
		self.assertEqual(meta.etiqueta, "Meta Norte")
		self.assertEqual(meta.alcance[0].dimension, "region")
		with self.assertRaises(frappe.ValidationError):
			_crear_meta(
				metric.name,
				etiqueta="Duplicada",
				alcance=[{"dimension": "region", "valor": "norte"}],
			)
		with self.assertRaises(frappe.ValidationError):
			_crear_meta(metric.name, periodo="Personalizado")
		with self.assertRaises(frappe.ValidationError):
			_crear_meta(metric.name, alcance=[{"dimension": "inventada", "valor": "x"}])
		# Tolerancia negativa se normaliza a 0.
		otra = _crear_meta(metric.name, periodo_numero=10, tolerancia=-3)
		self.assertEqual(otra.tolerancia, 0)

	def test_ask_metrica_gobernada_con_metas_por_region_y_global(self):
		metric = _crear_metrica(
			PREFIJO + "presion",
			"Índice de presión",
			sinonimos="presión de pendientes",
			dimensiones_permitidas="region",
		)
		_crear_meta(metric.name, meta_valor=20, tolerancia=0)
		_crear_meta(
			metric.name,
			etiqueta="Meta Norte",
			meta_valor=30,
			tolerancia=5,
			alcance=[{"dimension": "region", "valor": "Norte"}],
		)
		metas_activas = catalogo_metas.metas_de_metrica(PREFIJO + "presion")
		self.assertEqual(len(metas_activas), 2)
		resultado = {
			"columnas": ["region_pais", "ingresadas", "pendientes"],
			"filas": [
				["Norte", 200, 50],
				["Occidente", 100, 10],
				["Sur", 100, 30],
			],
			"cobertura": {},
		}
		with patch.object(api, "_aclaracion_necesaria", return_value=None), \
			patch.object(api, "ejecutar", return_value=resultado), \
			patch.object(api, "_fila_total", return_value=None), \
			patch.object(api, "explain") as explain:
			res = api.ask(
				"dame el índice de presión por región en septiembre",
				universo="TODAS",
			)
		self.assertTrue(res.get("ok"), res)
		self.assertFalse(explain.called)
		self.assertEqual(
			res["columnas"],
			["Región", "Índice de presión", "Meta", "Cumplimiento"],
		)
		self.assertEqual(
			res["filas"],
			[
				["Sur", "30.0%", "20.0%", "Cumple"],
				["Norte", "25.0%", "30.0%", "Alerta"],
				["Occidente", "10.0%", "20.0%", "No cumple"],
			],
		)
		self.assertIn(
			"Metas aplicadas: 1 cumplen, 1 en alerta y 1 no cumplen de 3 grupos.",
			res["respuesta"],
		)
		met = res["metodologia"]
		self.assertEqual(met["metrica"]["clave"], PREFIJO + "presion")
		self.assertTrue(met["metrica"]["validacion_salida"]["cumple"])
		self.assertEqual(len(met["metrica"]["metas"]), 2)

	def test_meta_no_aplica_a_otro_periodo_o_inactiva(self):
		metric = _crear_metrica(PREFIJO + "fuera", "Índice fuera")
		_crear_meta(metric.name, meta_valor=30)
		resultado = {
			"columnas": ["ingresadas", "pendientes"],
			"filas": [[100, 10]],
			"cobertura": {},
		}
		with patch.object(api, "_aclaracion_necesaria", return_value=None), \
			patch.object(api, "ejecutar", return_value=resultado), \
			patch.object(api, "_fila_total", return_value=None), \
			patch.object(api, "explain") as explain:
			res = api.ask(
				"dame el índice fuera en octubre", universo="TODAS"
			)
		self.assertTrue(res.get("ok"), res)
		self.assertFalse(explain.called)
		self.assertEqual(res["columnas"], ["Índice fuera"])
		self.assertNotIn("Meta:", res["respuesta"])
		# Poner la meta Inactiva también la saca del cruce.
		meta = catalogo_metas.metas_de_metrica(PREFIJO + "fuera")[0]
		doc = frappe.get_doc("IA Meta", meta["name"])
		doc.estado = "Inactiva"
		doc.save(ignore_permissions=True)
		catalogo_metas.limpiar_cache()
		self.assertEqual(catalogo_metas.metas_de_metrica(PREFIJO + "fuera"), [])

	def test_meta_explicita_reemplaza_meta_por_defecto(self):
		metric = _crear_metrica(
			PREFIJO + "defecto",
			"Índice con meta",
			meta_por_defecto=30,
		)
		_crear_meta(
			metric.name,
			meta_valor=25,
			tolerancia=0,
			alcance=[{"dimension": "region", "valor": "Norte"}],
		)
		resultado = {
			"columnas": ["ingresadas", "pendientes"],
			"filas": [[100, 20]],
			"cobertura": {},
		}
		with patch.object(api, "_aclaracion_necesaria", return_value=None), \
			patch.object(api, "ejecutar", return_value=resultado), \
			patch.object(api, "_fila_total", return_value=None), \
			patch.object(api, "explain") as explain:
			res = api.ask(
				"dame el índice con meta de la región Norte en septiembre",
				universo="TODAS",
			)
		self.assertTrue(res.get("ok"), res)
		self.assertFalse(explain.called)
		self.assertEqual(
			res["columnas"], ["Índice con meta", "Meta", "Cumplimiento"]
		)
		self.assertEqual(res["filas"], [["20.0%", "25.0%", "No cumple"]])
		self.assertIn("Meta: 25.0% · Cumplimiento: No cumple.", res["respuesta"])
		self.assertNotIn("Meta de referencia", res["respuesta"])

	def test_meta_de_efectividad_ajusta_vs_objetivo(self):
		metric = frappe.db.get_value(
			"IA Metrica", {"clave": "efectividad"}, "name"
		)
		self.assertTrue(metric)
		global_meta = _crear_meta(metric, meta_valor=50, tolerancia=0, notas="prueba_metas")
		norte = _crear_meta(
			metric,
			meta_valor=90,
			tolerancia=0,
			notas="prueba_metas",
			alcance=[{"dimension": "region", "valor": "Norte"}],
		)
		spec = {
			"doctype": "Pieza",
			"fields": [],
			"filters": {
				"fecha_hora_carga": [
					"between", "2026-09-01 00:00:00", "2026-09-30 23:59:59",
				],
			},
			"aggregations": api._aggs_efectividad(
				"2026-09-01 00:00:00", "2026-09-30 23:59:59"
			),
			"group_by": ["region_pais"],
			"order_by": [],
			"limit": 50,
		}
		resultado = {
			"columnas": [
				"region_pais", "total", "recolectadas",
				"recolectadas_inconsistentes", "recolectadas_periodo",
			],
			"filas": [["Norte", 100, 80, 0, 0], ["Sur", 100, 60, 0, 0]],
		}
		porcentajes = llm_factory._porcentajes(spec, resultado)
		self.assertEqual(len(porcentajes), 2)
		norte_pct, sur_pct = porcentajes
		self.assertEqual(norte_pct["meta_valor"], 90)
		self.assertEqual(norte_pct["vs_objetivo"], "Por debajo")
		self.assertEqual(sur_pct["meta_valor"], 50)
		self.assertEqual(sur_pct["vs_objetivo"], "Por encima")
		self.assertTrue(global_meta.name and norte.name)

	def test_mapa_efectividad_usa_meta_por_region_y_tolerancia(self):
		metric = frappe.db.get_value(
			"IA Metrica", {"clave": "efectividad"}, "name"
		)
		_crear_meta(
			metric,
			periodo="Año",
			anio=2027,
			periodo_numero=0,
			meta_valor=75,
			tolerancia=25,
			notas="prueba_metas",
		)
		_crear_meta(
			metric,
			periodo="Año",
			anio=2027,
			periodo_numero=0,
			meta_valor=90,
			tolerancia=5,
			notas="prueba_metas",
			alcance=[{"dimension": "region", "valor": "Norte"}],
		)
		spec = {
			"doctype": "Pieza",
			"fields": [],
			"filters": {
				"fecha_hora_carga": [
					"between", "2027-09-01 00:00:00", "2027-09-30 23:59:59",
				],
			},
			"aggregations": api._aggs_efectividad(
				"2027-09-01 00:00:00", "2027-09-30 23:59:59"
			),
			"group_by": ["region_pais"],
			"order_by": [],
			"limit": 50,
		}
		resultado = {
			"columnas": [
				"region_pais", "total", "recolectadas",
				"recolectadas_inconsistentes", "recolectadas_periodo",
			],
			"filas": [
				# 88%: con la meta global 75% sería verde; con la de Norte
				# (90%, tolerancia 5) es Alerta amarilla.
				["Norte", 100, 88, 0, 0],
				# 70%: meta global 75 ±25 -> Alerta amarilla.
				["Sur", 100, 70, 0, 0],
				# 40%: debajo de 50% -> No cumple roja.
				["Occidente", 100, 40, 0, 0],
				# 80%: meta global -> Cumple verde.
				["Centro", 100, 80, 0, 0],
			],
		}
		columnas, filas = api._tabla_mapa_efectividad(spec, resultado)
		self.assertEqual(columnas[-1], "Mapa")
		por_region = {fila[0]: fila[-1] for fila in filas}
		self.assertEqual(por_region["Centro"], "🟢")
		self.assertEqual(por_region["Norte"], "🟡")
		self.assertEqual(por_region["Sur"], "🟡")
		self.assertEqual(por_region["Occidente"], "🔴")

	def test_mapa_efectividad_sin_meta_usa_regla_heredada(self):
		spec = {
			"doctype": "Pieza",
			"fields": [],
			"filters": {
				"fecha_hora_carga": [
					"between", "2024-09-01 00:00:00", "2024-09-30 23:59:59",
				],
			},
			"aggregations": api._aggs_efectividad(
				"2024-09-01 00:00:00", "2024-09-30 23:59:59"
			),
			"group_by": ["region_pais"],
			"order_by": [],
			"limit": 50,
		}
		resultado = {
			"columnas": [
				"region_pais", "total", "recolectadas",
				"recolectadas_inconsistentes", "recolectadas_periodo",
			],
			"filas": [
				["Verde", 100, 80, 0, 0],
				["Amarillo", 100, 60, 0, 0],
				["Rojo", 100, 40, 0, 0],
			],
		}
		with patch.object(api, "objetivo_efectividad", return_value=75):
			columnas, filas = api._tabla_mapa_efectividad(spec, resultado)
		por_region = {fila[0]: fila[-1] for fila in filas}
		self.assertEqual(por_region["Verde"], "🟢")
		self.assertEqual(por_region["Amarillo"], "🟡")
		self.assertEqual(por_region["Rojo"], "🔴")

	def test_prompt_incluye_metrica_gobernada(self):
		metric = _crear_metrica(
			PREFIJO + "prompt",
			"Índice de presión",
			sinonimos="presión de pendientes",
			direccion="Menor es mejor",
			meta_por_defecto=15,
		)
		_crear_meta(metric.name, meta_valor=12)
		bloque = llm_factory._bloque_metricas_gobernadas()
		self.assertIn("Índice de presión", bloque)
		self.assertIn("porcentaje(pendientes, ingresadas)", bloque)
		self.assertIn("Unidad: Porcentaje", bloque)
		self.assertIn("Dirección: Menor es mejor", bloque)
		self.assertIn("presion de pendientes", bloque)

	def test_validar_salida_de_metrica(self):
		plan = metricas.preparar_metrica(
			{
				"clave": "prueba_salida",
				"etiqueta": "Índice",
				"expresion": "porcentaje(pendientes, ingresadas)",
			}
		)
		self.assertTrue(metricas.validar_salida(plan, ["Región", "Índice"])["cumple"])
		self.assertFalse(metricas.validar_salida(plan, ["Región", "Otro"])["cumple"])
