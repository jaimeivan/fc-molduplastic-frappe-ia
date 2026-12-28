"""Punto 4: calidad de datos, linaje semántico, confianza y restatements."""

import datetime
import json
from unittest.mock import patch

import frappe
from frappe.tests.utils import FrappeTestCase

from fc_molduplastic_frappe_ia.molduplastic_ia import (
	api,
	calidad,
	calidad_datos,
	linaje,
)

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

PREFIJO_CORTE = "prueba_calidad_"


def _limpiar_cortes():
	if frappe.db.table_exists("IA Corte Dimension"):
		nombres_dim = set(
			frappe.get_all(
				"IA Corte Dimension",
				filters={"periodo": ["like", PREFIJO_CORTE + "%"]},
				pluck="name",
			)
		)
		nombres_dim.update(
			frappe.get_all(
				"IA Corte Dimension",
				filters={"periodo": ["like", "2099-%"]},
				pluck="name",
			)
		)
		for name in nombres_dim:
			frappe.delete_doc(
				"IA Corte Dimension", name, force=True, ignore_permissions=True
			)
	nombres = set(
		frappe.get_all(
			"IA Corte Metrica",
			filters={"periodo": ["like", PREFIJO_CORTE + "%"]},
			pluck="name",
		)
	)
	nombres.update(
		frappe.get_all(
			"IA Corte Metrica",
			filters={"periodo": ["like", "2099-%"]},
			pluck="name",
		)
	)
	for name in nombres:
		frappe.delete_doc("IA Corte Metrica", name, force=True, ignore_permissions=True)


def _resultado_resumen():
	return {
		"columnas": [
			"marca", "total", "recolectadas", "recolectadas_inconsistentes",
			"recolectadas_periodo", "no_recolectadas", "pendientes",
		],
		"filas": [
			["NISSAN", 10, 5, 1, 2, 1, 4],
			["TOYOTA", 8, 0, 0, 0, 1, 7],
		],
		"cobertura": {"universo": 18, "campos": {"marca": {"con_datos": 18, "pct": 100}}},
	}


def _fila_perfil(total=100):
	fila = {"total": total, "fechas_invalidas": 0, "tardanza_promedio": 5, "tardanza_max": 10, "claves_distintas": total}
	for campo in calidad.CAMPOS_CALIDAD:
		fila[f"nulos_{campo}"] = 0
		fila[f"distintos_{campo}"] = 5
	return fila


class TestCalidadPura(FrappeTestCase):
	def test_evaluar_campo_categoria_vs_faltante(self):
		estatus = calidad.evaluar_campo("id_estatus", 100, 40, distintos=3)
		self.assertTrue(estatus["categoria_nulos"])
		self.assertEqual(estatus["nulos_faltantes"], 0)
		self.assertEqual(estatus["nulos_categoria"], 40)
		self.assertEqual(estatus["pct_completitud"], 100.0)
		self.assertEqual(estatus["estado"], "OK")

		taller = calidad.evaluar_campo("taller_asignado", 100, 5, distintos=8)
		self.assertFalse(taller["categoria_nulos"])
		self.assertEqual(taller["nulos_faltantes"], 5)
		self.assertEqual(taller["pct_completitud"], 95.0)
		self.assertEqual(taller["estado"], "Aviso")

		marca = calidad.evaluar_campo("marca", 100, 20, distintos=4)
		self.assertEqual(marca["estado"], "Crítico")
		self.assertEqual(marca["valores_distintos"], 4)
		vacio = calidad.evaluar_campo("marca", 0, 0)
		self.assertEqual(vacio["estado"], "Sin datos")
		self.assertIsNone(vacio["pct_completitud"])

	def test_perfil_calidad_puntaje_y_problemas(self):
		perfil = calidad.perfil_calidad(
			100,
			{
				"marca": {"nulos": 2, "distintos": 5},
				"id_estatus": {"nulos": 40, "distintos": 3},
			},
			duplicados=1,
			fechas_invalidas=1,
			tardanza={"promedio_horas": 30, "max_horas": 72, "umbral_horas": 24},
			generado_en="2026-12-19 10:00:00",
		)
		self.assertEqual(perfil["total"], 100)
		self.assertEqual(perfil["completitud_global_pct"], 99.0)
		self.assertEqual(perfil["duplicados"]["cantidad"], 1)
		self.assertEqual(perfil["duplicados"]["estado"], "Aviso")
		self.assertEqual(perfil["fechas_invalidas"]["cantidad"], 1)
		self.assertEqual(perfil["tardanza"]["estado"], "Aviso")
		tipos = {p["tipo"] for p in perfil["problemas"]}
		self.assertIn("campo_incompleto", tipos)
		self.assertIn("duplicados", tipos)
		self.assertIn("fechas_invalidas", tipos)
		self.assertIn("tardanza_carga", tipos)
		self.assertTrue(0 <= perfil["puntaje"] <= 100)
		self.assertIn(perfil["nivel"], ("Alta", "Media", "Baja"))
		vacio = calidad.perfil_calidad(0, {})
		self.assertEqual(vacio["nivel"], "Sin datos")
		self.assertEqual(vacio["puntaje"], 0)

	def test_evaluar_confianza_dato_parcial_base_y_grupos(self):
		sin = calidad.evaluar_confianza(
			rango=("2026-09-01", "2026-09-30"), corte="2026-09-30", es_porcentaje=True,
			total_base=100, min_base=50,
		)
		self.assertEqual(sin["nivel"], "Alta")
		self.assertEqual(sin["advertencias"], [])

		parcial = calidad.evaluar_confianza(
			rango=("2026-09-01", "2026-09-30"), corte="2026-09-23 10:00:00",
		)
		self.assertEqual(parcial["nivel"], "Media")
		self.assertEqual(parcial["advertencias"][0]["codigo"], "dato_parcial")
		self.assertIn("23 de septiembre de 2026", parcial["advertencias"][0]["mensaje"])
		self.assertIn("30 de septiembre de 2026", parcial["advertencias"][0]["mensaje"])

		poca = calidad.evaluar_confianza(
			es_porcentaje=True, total_base=10, min_base=50,
		)
		self.assertEqual(poca["nivel"], "Baja")
		self.assertEqual(poca["puntaje"], 50)
		self.assertEqual(poca["advertencias"][0]["codigo"], "base_insuficiente")
		self.assertIn("10 piezas", poca["advertencias"][0]["mensaje"])

		grupos = calidad.evaluar_confianza(
			es_porcentaje=True, total_base=100, min_base=50, grupos_bajo_minimo=2,
		)
		codigos = [a["codigo"] for a in grupos["advertencias"]]
		self.assertIn("grupos_bajo_minimo", codigos)
		texto = calidad.texto_advertencias(grupos["advertencias"])
		self.assertIn("**Avisos de confianza**", texto)
		self.assertIn("2 grupo(s)", texto)
		self.assertEqual(calidad.texto_advertencias([]), "")

	def test_comparar_restatement(self):
		inicial = calidad.comparar_restatement(None, 100, etiqueta="Efectividad")
		self.assertFalse(inicial["cambio"])
		self.assertTrue(inicial["inicial"])
		igual = calidad.comparar_restatement(100, 100)
		self.assertFalse(igual["cambio"])
		cambio = calidad.comparar_restatement(100, 120)
		self.assertTrue(cambio["cambio"])
		self.assertEqual(cambio["variacion"], 20.0)
		self.assertEqual(cambio["variacion_pct"], 20.0)
		self.assertEqual(cambio["severidad"], "Alta")
		self.assertIn("restatement detectado", cambio["mensaje"])
		pct = calidad.comparar_restatement(75.0, 75.03, unidad="Porcentaje")
		self.assertFalse(pct["cambio"])
		pct_mal = calidad.comparar_restatement(75.0, 80.0, unidad="Porcentaje")
		self.assertTrue(pct_mal["cambio"])
		self.assertEqual(pct_mal["severidad"], "Alta")
		borrado = calidad.comparar_restatement(100, None)
		self.assertFalse(borrado["cambio"])
		self.assertIsNone(borrado["valor_actual"])

	def test_comparar_seguimiento(self):
		primero = calidad.comparar_seguimiento(None, 10.0, etiqueta="Efectividad")
		self.assertTrue(primero["inicial"])
		self.assertIsNone(primero["variacion"])
		self.assertEqual(primero["valor_actual"], 10.0)
		self.assertIn("primer seguimiento", primero["mensaje"])
		siguiente = calidad.comparar_seguimiento(10.0, 12.5, etiqueta="Efectividad")
		self.assertFalse(siguiente["inicial"])
		self.assertEqual(siguiente["valor_anterior"], 10.0)
		self.assertEqual(siguiente["variacion"], 2.5)
		self.assertEqual(siguiente["variacion_pct"], 25.0)
		self.assertIn("seguimiento en 12.50", siguiente["mensaje"])
		sin = calidad.comparar_seguimiento(10.0, None)
		self.assertIsNone(sin["valor_actual"])
		self.assertIn("sin valor", sin["mensaje"])

	def test_construir_linaje_y_con_sql(self):
		spec = {
			"doctype": "Pieza",
			"fields": [],
			"filters": {"fecha_hora_carga": ["between", "2026-09-01", "2026-09-30"]},
			"aggregations": [
				{"func": "count", "field": "*", "alias": "ingresadas", "filtros": {}},
			],
			"group_by": ["marca"],
			"order_by": [{"field": "ingresadas", "dir": "desc"}],
			"limit": 10,
		}
		compacto = {
			"doctype": "Pieza",
			"fields": [],
			"filters": {"fecha_hora_carga": ["between", "2026-09-01", "2026-09-30"]},
			"aggregations": [{"func": "count", "field": "*", "alias": "ingresadas", "filtros": {}}],
			"group_by": ["marca"],
			"order_by": [{"field": "ingresadas", "dir": "desc"}],
			"limit": 10,
		}
		res = linaje.construir_linaje(
			pregunta="piezas por marca en septiembre",
			pregunta_interpretada="piezas por marca en septiembre",
			intencion="general",
			interpretacion={"pregunta_interpretada": "x", "medida": "ingresadas"},
			metrica={
				"clave": "efectividad", "etiqueta": "Efectividad",
				"expresion": "efectividad", "unidad": "Porcentaje",
				"version": 1, "dependencias": ["efectividad"],
				"fecha_corte": {"fecha_corte": "2026-09-30", "origen": "snapshot"},
			},
			spec=spec,
			consulta=compacto,
			columnas=["Marca", "Ingresadas"],
			mostradas=2,
			total_filas=5,
			cobertura={"universo": 100},
			verificacion={"estado": "Aprobada", "modo": "Código"},
			contrato={"cumple": True},
			confianza={"nivel": "Alta", "puntaje": 100, "advertencias": []},
			corte={"fecha_corte": "2026-09-30", "origen": "snapshot"},
		)
		self.assertEqual(
			[p["etapa"] for p in res["pasos"]],
			["pregunta", "interpretacion", "metrica_formula", "campos_fuente", "consulta", "sql", "resultado", "verificacion"],
		)
		self.assertEqual(res["pregunta"]["original"], "piezas por marca en septiembre")
		self.assertEqual(res["interpretacion"]["medida"], "ingresadas")
		self.assertEqual(res["metrica_formula"]["tipo"], "metrica_gobernada")
		self.assertEqual(res["metrica_formula"]["fecha_corte"]["origen"], "snapshot")
		campos = res["campos_fuente"]["campos"]
		self.assertIn("fecha_hora_carga", campos)
		self.assertIn("marca", campos)
		self.assertEqual(res["campos_fuente"]["tablas"], ["tabPieza"])
		self.assertEqual(res["consulta"]["group_by"], ["marca"])
		self.assertTrue(res["sql"]["reservado"])
		self.assertEqual(res["resultado"]["mostradas"], 2)
		self.assertEqual(res["resultado"]["universo"], 100)
		self.assertEqual(res["verificacion"]["verificacion"]["estado"], "Aprobada")
		con_sql = linaje.con_sql(res, [{"sql": "SELECT 1", "parametros": []}])
		self.assertEqual(con_sql["sql"][0]["sql"], "SELECT 1")
		self.assertEqual(
			next(p for p in con_sql["pasos"] if p["etapa"] == "sql")["detalle"][0]["sql"],
			"SELECT 1",
		)
		self.assertTrue(res["sql"]["reservado"])


class TestCalidadEnFrappe(FrappeTestCase):
	def setUp(self):
		_limpiar_cortes()
		frappe.set_user("Administrator")
		self.addCleanup(frappe.set_user, "Administrator")
		self.addCleanup(_limpiar_cortes)

	def test_perfil_calidad_sql_mockeado(self):
		fila = _fila_perfil(100)
		fila["nulos_marca"] = 5
		fila["nulos_taller_asignado"] = 0
		fila["nulos_id_estatus"] = 40
		fila["fechas_invalidas"] = 2
		fila["claves_distintas"] = 99
		fila["tardanza_promedio"] = 30
		fila["tardanza_max"] = 80
		with patch.object(frappe.db, "sql", return_value=[fila]) as sql:
			res = calidad_datos.perfil_calidad(
				universo="TODAS", periodo="todo", usa_cache=False
			)
		self.assertTrue(res["ok"], res)
		self.assertTrue(sql.called)
		perfil = res["perfil"]
		self.assertEqual(perfil["total"], 100)
		campos = {c["campo"]: c for c in perfil["campos"]}
		self.assertEqual(campos["marca"]["nulos_faltantes"], 5)
		self.assertEqual(campos["marca"]["estado"], "Aviso")
		self.assertEqual(campos["id_estatus"]["nulos_categoria"], 40)
		self.assertEqual(campos["id_estatus"]["nulos_faltantes"], 0)
		self.assertEqual(perfil["duplicados"]["cantidad"], 1)
		self.assertEqual(perfil["fechas_invalidas"]["cantidad"], 2)
		self.assertEqual(perfil["tardanza"]["promedio_horas"], 30.0)
		self.assertTrue(perfil["problemas"])

	def test_perfil_calidad_endpoint_permisos_y_rango_invalido(self):
		with patch.object(
			api._calidad_datos,
			"perfil_calidad",
			return_value={"ok": True, "perfil": {"total": 1}},
		):
			res = api.perfil_calidad(periodo="ultimos_90", universo="TODAS")
		self.assertTrue(res["ok"])
		self.assertTrue(res.get("actualizado"))
		self.assertIn(api.perfil_calidad, frappe.whitelisted)
		malo = calidad_datos.perfil_calidad(
			universo="TODAS", periodo="personalizado", desde="2026-12-19", hasta="2026-12-01"
		)
		self.assertFalse(malo["ok"])
		frappe.set_user("pruebas.gnp@molduplastic.test")
		with patch.object(
			api._calidad_datos,
			"perfil_calidad",
			return_value={"ok": True, "perfil": {"total": 1}},
		):
			self.assertTrue(api.perfil_calidad(universo="TODAS").get("ok"))
		frappe.set_user("Guest")
		with self.assertRaises(frappe.PermissionError):
			api.perfil_calidad()

	def test_registrar_corte_y_restatement(self):
		periodo = PREFIJO_CORTE + "2026-09"
		primero = calidad_datos.registrar_corte(
			"efectividad", 70, periodo, desde="2026-09-01", hasta="2026-09-30"
		)
		self.assertTrue(primero["ok"])
		self.assertEqual(primero["accion"], "creado")
		self.assertFalse(primero["restatement"])
		igual = calidad_datos.registrar_corte("efectividad", 70, periodo)
		self.assertEqual(igual["accion"], "actualizado")
		self.assertFalse(igual["restatement"])
		self.assertEqual(len(calidad_datos.cortes_metricas(metrica_clave="efectividad")), 1)
		cambio = calidad_datos.registrar_corte("efectividad", 72.5, periodo)
		self.assertEqual(cambio["accion"], "restatement")
		self.assertTrue(cambio["restatement"])
		snapshot = cambio["snapshot"]
		self.assertEqual(snapshot["valor_anterior"], 70.0)
		self.assertEqual(snapshot["variacion"], 2.5)
		ultimo = calidad_datos.ultimo_corte("efectividad", periodo=periodo)
		self.assertEqual(ultimo["valor"], 72.5)
		self.assertEqual(ultimo["restatement"], 1)
		corte = calidad_datos.fecha_corte_metrica("efectividad")
		self.assertEqual(corte["origen"], "snapshot")
		self.assertEqual(corte["valor"], 72.5)
		restatements = calidad_datos.cortes_metricas(solo_restatements=True)
		self.assertEqual(len(restatements), 1)
		self.assertEqual(restatements[0]["periodo"], periodo)

	def test_endpoints_cortes_solo_admin(self):
		periodo = PREFIJO_CORTE + "ep"
		res = api.registrar_corte_metrica(
			"efectividad", 80, periodo, notas="prueba endpoint"
		)
		self.assertTrue(res["ok"])
		listado = api.cortes_metricas(metrica_clave="efectividad")
		self.assertTrue(listado["ok"])
		self.assertTrue(listado["cortes"])
		self.assertIn(api.cortes_metricas, frappe.whitelisted)
		self.assertIn(api.registrar_corte_metrica, frappe.whitelisted)
		frappe.set_user("pruebas.gnp@molduplastic.test")
		with self.assertRaises(frappe.PermissionError):
			api.cortes_metricas()
		with self.assertRaises(frappe.PermissionError):
			api.registrar_corte_metrica("efectividad", 1, periodo)

	def test_ask_linaje_confianza_avisos_y_trazabilidad(self):
		with patch.object(api, "_aclaracion_necesaria", return_value=None), \
			patch.object(api, "ejecutar", return_value=_resultado_resumen()), \
			patch.object(api, "explain", return_value=("Listo.", dict(INFO))), \
			patch.object(api, "_analisis_completo", return_value=None), \
			patch.object(
				api,
				"_frescura_metodologia",
				return_value={
					"desde_texto": "1 de septiembre de 2026",
					"hasta": "2026-08-15 10:00:00",
					"hasta_texto": "15 de agosto de 2026",
					"universo": "Todas las aseguradoras",
				},
			):
			res = api.ask("resumen por marca", universo="TODAS")
		self.assertTrue(res.get("ok"), res)
		self.assertEqual(res.get("confianza", {}).get("nivel"), "Media")
		self.assertTrue(
			any(a.get("codigo") == "dato_parcial" for a in res.get("advertencias_confianza", []))
		)
		self.assertIn("**Avisos de confianza**", res.get("respuesta", ""))
		self.assertIn("Dato parcial", res.get("respuesta", ""))
		linaje_res = res.get("linaje") or {}
		self.assertEqual(linaje_res.get("version"), "2026-12-19.1")
		self.assertTrue(linaje_res.get("pasos"))
		self.assertEqual(linaje_res["sql"].get("reservado"), True)
		self.assertEqual(
			res["metodologia"]["confianza"]["nivel"], "Media"
		)
		self.assertEqual(linaje_res["pasos"][0]["etapa"], "pregunta")
		self.assertTrue(res["metodologia"].get("fecha_corte"))
		doc = frappe.get_doc("IA Conversacion", res["conversacion"])
		fila = next(m for m in doc.mensajes if m.name == res["mensaje_id"])
		datos = json.loads(fila.datos_json)
		self.assertIn("linaje", datos["metodologia"])
		self.assertIn("confianza", datos["contexto"])
		traz = api.trazabilidad_mensaje(res["conversacion"], res["mensaje_id"])
		self.assertTrue(traz["ok"])
		self.assertIn("linaje", traz)
		self.assertTrue(traz["linaje"]["sql"])
		self.assertEqual(traz["linaje"]["sql"][0]["sql"].upper().find("SELECT"), 0)

	def test_confianza_base_insuficiente_y_grupos_excluidos(self):
		spec = {
			"doctype": "Pieza",
			"fields": [],
			"filters": {
				"fecha_hora_carga": ["between", "2026-09-01", "2026-09-30"],
			},
			"aggregations": [
				{"func": "count", "field": "*", "alias": "total", "filtros": {}},
				{"func": "count", "field": "*", "alias": "recolectadas", "filtros": {}},
				{
					"func": "count", "field": "*",
					"alias": "recolectadas_inconsistentes", "filtros": {},
				},
				{
					"func": "count", "field": "*",
					"alias": "recolectadas_periodo", "filtros": {},
				},
			],
			"group_by": [],
			"order_by": [],
			"limit": 1,
		}
		resultado = {
			"columnas": [
				"total", "recolectadas", "recolectadas_inconsistentes",
				"recolectadas_periodo",
			],
			"filas": [[10, 5, 0, 0]],
			"cobertura": {},
		}
		with patch.object(api, "_frescura_metodologia", return_value={}), \
			patch.object(api, "_config_analisis", return_value={"min_piezas_porcentaje": 50}):
			conf = api._confianza_de_respuesta(
				spec, resultado, {}, None, "TODAS", {}
			)
		# La efectividad es una razón observada: no se le impone el piso de base.
		self.assertFalse(
			any(a.get("codigo") == "base_insuficiente" for a in conf["advertencias"])
		)
		self.assertEqual(conf["nivel"], "Alta")

		spec_grupo = {
			**spec,
			"group_by": ["marca"],
			"min_ingresadas": 50,
		}
		resultado_grupo = {
			"columnas": [
				"marca", "total", "recolectadas",
				"recolectadas_inconsistentes", "recolectadas_periodo",
			],
			"filas": [
				["A", 100, 80, 0, 0],
				["B", 10, 5, 0, 0],
			],
			"cobertura": {},
		}
		with patch.object(api, "_frescura_metodologia", return_value={}), \
			patch.object(api, "_config_analisis", return_value={"min_piezas_porcentaje": 50}):
			conf_grupo = api._confianza_de_respuesta(
				spec_grupo, resultado_grupo, {}, None, "TODAS", {}
			)
		self.assertFalse(
			any(a.get("codigo") == "grupos_bajo_minimo" for a in conf_grupo["advertencias"])
		)
		self.assertEqual(conf_grupo["nivel"], "Alta")

	def test_corte_seguimiento_no_marca_restatement(self):
		periodo = PREFIJO_CORTE + "seguimiento"
		primero = calidad_datos.registrar_corte(
			"efectividad", 10.0, periodo, tipo_corte="Seguimiento",
			origen="Automatico",
		)
		self.assertTrue(primero["ok"])
		self.assertEqual(primero["accion"], "seguimiento")
		self.assertFalse(primero["restatement"])
		self.assertEqual(primero["tipo_corte"], "Seguimiento")
		self.assertTrue(primero["comparacion"]["inicial"])
		self.assertIsNone(primero["comparacion"]["valor_anterior"])
		segundo = calidad_datos.registrar_corte(
			"efectividad", 12.5, periodo, tipo_corte="Seguimiento",
		)
		self.assertEqual(segundo["accion"], "seguimiento")
		self.assertFalse(segundo["restatement"])
		self.assertEqual(segundo["snapshot"].valor_anterior, 10.0)
		self.assertEqual(segundo["snapshot"].variacion, 2.5)
		self.assertEqual(segundo["snapshot"].variacion_pct, 25.0)
		seguimientos = calidad_datos.cortes_metricas(
			metrica_clave="efectividad", tipo_corte="Seguimiento"
		)
		self.assertEqual(len(seguimientos), 2)
		self.assertTrue(all(not c["restatement"] for c in seguimientos))

		cierre = calidad_datos.registrar_corte(
			"efectividad", 11.0, periodo, tipo_corte="Cierre"
		)
		self.assertEqual(cierre["accion"], "creado")
		self.assertEqual(cierre["tipo_corte"], "Cierre")
		cierre2 = calidad_datos.registrar_corte(
			"efectividad", 11.5, periodo, tipo_corte="Cierre"
		)
		self.assertEqual(cierre2["accion"], "restatement")
		self.assertTrue(cierre2["restatement"])
		self.assertEqual(
			calidad_datos.ultimo_corte(
				"efectividad", periodo=periodo, tipo_corte="Seguimiento"
			)["valor"],
			12.5,
		)
		self.assertEqual(
			calidad_datos.ultimo_corte(
				"efectividad", periodo=periodo, tipo_corte="Cierre"
			)["valor"],
			11.5,
		)
		self.assertEqual(
			len(calidad_datos.cortes_metricas(metrica_clave="efectividad", tipo_corte="Cierre")),
			2,
		)

	def test_registrar_cortes_quincenales_cubre_12_metricas_y_cohortes(self):
		aseguradora = frappe.get_all("Aseguradora", pluck="name", limit=1)[0]
		ahora = datetime.datetime(2099, 12, 16, 3, 0)
		self.assertEqual(len(calidad_datos.METRICAS_CORTE), 12)
		self.assertEqual(len(calidad_datos.METRICAS_COHORTE), 6)
		self.assertEqual(len(calidad_datos.METRICAS_CORTE_TOTAL), 18)
		for clave in (
			"efectividad", "ingresadas", "recolectadas", "no_recolectadas",
			"pendientes", "precio_total", "no_localizadas",
			"inconsistentes_recolectadas", "inconsistentes_no_recolectadas",
			"rezagadas_recolectadas", "rezagadas_no_recolectadas", "siniestros",
		):
			self.assertIn(clave, calidad_datos.METRICAS_CORTE)
		for clave in (
			"cohorte_ingresadas", "cohorte_recolectadas_en_periodo",
			"cohorte_recolectadas_acumuladas", "cohorte_pendientes",
			"cohorte_no_recolectadas", "cohorte_no_recolectadas_posteriores",
		):
			self.assertIn(clave, calidad_datos.METRICAS_COHORTE)
			self.assertTrue(frappe.db.exists("IA Metrica", {"clave": clave}))
		with patch.object(
			calidad_datos, "_aseguradoras_corte", return_value=[aseguradora]
		), patch.object(
			calidad_datos, "_valor_metricas_para_corte", return_value=10.0
		) as medir:
			res = calidad_datos.registrar_cortes_quincenales(
				ahora=ahora, forzar=True, incluir_dimensiones=False
			)
		self.assertTrue(res["ok"], res)
		self.assertEqual(res["metricas"], 12)
		self.assertEqual(res["metricas_cohorte"], 6)
		self.assertEqual(res["creados"], 12)
		self.assertEqual(res["seguimientos"], 12)
		self.assertEqual(res["cohortes"], 36)
		self.assertEqual(res["cohortes_omitidos"], 0)
		self.assertEqual(res["restatements"], 0)
		self.assertEqual(res["errores"], 0)
		self.assertEqual(medir.call_count, 60)
		filas = frappe.get_all(
			"IA Corte Metrica",
			filters={
				"aseguradora": aseguradora,
				"periodo": ["in", ["2099-07", "2099-08", "2099-09", "2099-10", "2099-11", "2099-12"]],
			},
			fields=["tipo_corte", "periodo", "restatement", "metrica_clave"],
		)
		self.assertEqual(len(filas), 60)
		cierres = [f for f in filas if f["tipo_corte"] == "Cierre"]
		seguimientos = [f for f in filas if f["tipo_corte"] == "Seguimiento"]
		self.assertEqual(len(cierres), 12)
		self.assertEqual(len(seguimientos), 48)
		self.assertTrue(all(f["periodo"] == "2099-11" for f in cierres))
		cohortes = [
			f for f in seguimientos if f["metrica_clave"] in calidad_datos.METRICAS_COHORTE
		]
		self.assertEqual(len(cohortes), 36)
		self.assertTrue(all(not f["restatement"] for f in filas))
		hist = calidad_datos.historial_cohorte(
			"2099-12", aseguradora=aseguradora, metrica_clave="cohorte_ingresadas"
		)
		self.assertEqual(len(hist), 1)
		self.assertEqual(hist[0]["periodo"], "2099-12")
		self.assertEqual(hist[0]["tipo_corte"], "Seguimiento")

		with patch.object(
			calidad_datos, "_aseguradoras_corte", return_value=[aseguradora]
		), patch.object(
			calidad_datos, "_valor_metricas_para_corte", return_value=10.0
		) as medir:
			otra = calidad_datos.registrar_cortes_quincenales(
				ahora=ahora, forzar=True, incluir_dimensiones=False
			)
		self.assertEqual(otra["seguimientos"], 0)
		self.assertEqual(otra["cohortes"], 0)
		self.assertEqual(otra["cohortes_omitidos"], 36)
		self.assertEqual(otra["omitidos"], 12)
		self.assertEqual(otra["actualizados"], 12)
		self.assertEqual(medir.call_count, 12)
		self.assertEqual(
			len(
				frappe.get_all(
					"IA Corte Metrica",
					filters={
						"aseguradora": aseguradora,
						"periodo": ["in", ["2099-07", "2099-08", "2099-09", "2099-10", "2099-11", "2099-12"]],
					},
					pluck="name",
				)
			),
			60,
		)
		omitido = calidad_datos.registrar_cortes_quincenales(
			ahora=datetime.datetime(2099, 12, 17, 3, 0), forzar=False
		)
		self.assertTrue(omitido.get("omitido"))

	def test_tarea_cortes_quincenal_endpoint_y_post_sincronizacion(self):
		with patch.object(calidad_datos.frappe, "enqueue") as enqueue:
			res = calidad_datos.tarea_cortes_quincenales(
				datetime.datetime(2099, 12, 16, 3, 0)
			)
		self.assertTrue(res["ok"])
		self.assertTrue(res["encolado"])
		self.assertEqual(res["job_name"], "ia-cortes-quincenales-2099-12-16")
		enqueue.assert_called_once()
		kwargs = enqueue.call_args.kwargs
		self.assertIn("calidad_datos.registrar_cortes_quincenales", enqueue.call_args.args[0])
		self.assertEqual(kwargs["queue"], "long")
		self.assertTrue(kwargs["forzar"])
		with patch.object(calidad_datos.frappe, "enqueue") as enqueue2:
			fuera = calidad_datos.tarea_cortes_quincenales(
				datetime.datetime(2099, 12, 15, 3, 0)
			)
		self.assertTrue(fuera.get("omitido"))
		enqueue2.assert_not_called()
		with patch.object(
			calidad_datos,
			"registrar_cortes_quincenales",
			return_value={"ok": True, "creados": 12},
		) as registrar:
			post = calidad_datos.registrar_cortes_post_sincronizacion(
				datetime.datetime(2099, 12, 19, 3, 0)
			)
		self.assertTrue(post["ok"])
		registrar.assert_called_with(
			ahora=datetime.datetime(2099, 12, 19, 3, 0),
			forzar=True,
			origen="Sincronizacion",
			incluir_seguimiento=False,
		)
		with patch.object(
			api._calidad_datos,
			"registrar_cortes_quincenales",
			return_value={"ok": True, "creados": 1},
		) as ejecutar:
			salida = api.ejecutar_cortes_quincenales(1, 1, encolar=0)
		self.assertTrue(salida["ok"])
		ejecutar.assert_called_once_with(
			forzar=True, origen="Automatico", incluir_seguimiento=True
		)
		with patch.object(api.frappe, "enqueue") as encolar:
			encolado = api.ejecutar_cortes_quincenales(1, 1, encolar=1)
		self.assertTrue(encolado["ok"])
		self.assertTrue(encolado["encolado"])
		encolar.assert_called_once()
		self.assertEqual(encolar.call_args.kwargs["incluir_seguimiento"], True)
		self.assertEqual(encolar.call_args.kwargs["forzar"], True)
		self.assertIn(api.ejecutar_cortes_quincenales, frappe.whitelisted)
		frappe.set_user("pruebas.gnp@molduplastic.test")
		with self.assertRaises(frappe.PermissionError):
			api.ejecutar_cortes_quincenales()
		hooks = frappe.get_hooks("scheduler_events") or {}
		self.assertTrue(
			any(
				"calidad_datos.tarea_cortes_quincenales" in item
				for item in hooks.get("daily") or []
			)
		)

	def test_pagina_calidad_existe(self):
		self.assertTrue(frappe.db.exists("Page", "calidad-ia"))

class TestCortesDimension(FrappeTestCase):
	def setUp(self):
		_limpiar_cortes()
		frappe.set_user("Administrator")
		self.addCleanup(frappe.set_user, "Administrator")
		self.addCleanup(_limpiar_cortes)

	def test_corte_dimension_cierre_seguimiento_reconciliacion_e_historial(self):
		periodo = PREFIJO_CORTE + "dim-2026-09"
		padre = calidad_datos.registrar_corte(
			"ingresadas", 100, periodo,
			desde="2026-09-01", hasta="2026-09-30", tipo_corte="Cierre",
		)
		corte = padre["snapshot"]["name"]
		a = calidad_datos.registrar_corte_dimension(
			corte, "marca", "NISSAN", 60, orden=1, participacion_pct=60,
		)
		self.assertEqual(a["accion"], "creado")
		self.assertEqual(a["snapshot"].valor_legible, "NISSAN")
		self.assertEqual(a["snapshot"].es_otros, 0)
		b = calidad_datos.registrar_corte_dimension(
			corte, "marca", "TOYOTA", 40, orden=2, participacion_pct=40,
		)
		self.assertEqual(b["accion"], "creado")
		recon = calidad_datos.reconciliar_dimension(corte, "marca")
		self.assertTrue(recon["ok"], recon)
		self.assertEqual(recon["suma"], 100.0)
		self.assertEqual(recon["esperado"], 100.0)
		igual = calidad_datos.registrar_corte_dimension(
			corte, "marca", "NISSAN", 60, orden=1, participacion_pct=60,
		)
		self.assertEqual(igual["accion"], "actualizado")
		self.assertEqual(
			len(frappe.get_all("IA Corte Dimension", filters={"corte": corte})), 2
		)
		cambio = calidad_datos.registrar_corte_dimension(
			corte, "marca", "NISSAN", 55, orden=1, participacion_pct=55,
		)
		self.assertEqual(cambio["accion"], "restatement")
		self.assertTrue(cambio["restatement"])
		self.assertEqual(cambio["snapshot"].valor_anterior, 60.0)
		calidad_datos.registrar_corte_dimension(
			corte, "marca", "TOYOTA", 45, orden=2, participacion_pct=45,
		)
		recon2 = calidad_datos.reconciliar_dimension(corte, "marca")
		self.assertTrue(recon2["ok"], recon2)
		self.assertEqual(recon2["suma"], 100.0)

		hist = calidad_datos.historial_corte(
			"ingresadas", periodo=periodo, dimension="marca",
			valor_dimension="NISSAN",
		)
		self.assertEqual([f["valor"] for f in hist], [60.0, 55.0])
		self.assertTrue(all(f["dimension"] == "marca" for f in hist))

		pseg = calidad_datos.registrar_corte(
			"ingresadas", 100, periodo, tipo_corte="Seguimiento"
		)
		corte_seg = pseg["snapshot"]["name"]
		s1 = calidad_datos.registrar_corte_dimension(
			corte_seg, "marca", "NISSAN", 50, orden=1
		)
		self.assertEqual(s1["accion"], "seguimiento")
		self.assertEqual(s1["tipo_corte"], "Seguimiento")
		self.assertFalse(s1["restatement"])
		pseg2 = calidad_datos.registrar_corte(
			"ingresadas", 100, periodo, tipo_corte="Seguimiento"
		)
		s2 = calidad_datos.registrar_corte_dimension(
			pseg2["snapshot"]["name"], "marca", "NISSAN", 52, orden=1
		)
		self.assertEqual(s2["accion"], "seguimiento")
		self.assertEqual(s2["snapshot"].valor_anterior, 50.0)
		self.assertEqual(s2["snapshot"].variacion, 2.0)
		hist_seg = calidad_datos.historial_corte(
			"ingresadas", periodo=periodo, tipo_corte="Seguimiento",
			dimension="marca", valor_dimension="NISSAN",
		)
		self.assertEqual([f["valor"] for f in hist_seg], [50.0, 52.0])

		# Métrica no aditiva: la reconciliación no aplica.
		pef = calidad_datos.registrar_corte(
			"efectividad", 50, periodo, tipo_corte="Cierre"
		)
		self.assertEqual(pef["accion"], "creado")
		calidad_datos.registrar_corte_dimension(
			pef["snapshot"]["name"], "marca", "NISSAN", 40, orden=1
		)
		recon_ef = calidad_datos.reconciliar_dimension(
			pef["snapshot"]["name"], "marca"
		)
		self.assertTrue(recon_ef["ok"])
		self.assertFalse(recon_ef["aplica"])

	def test_seleccion_por_dimension_top_otros_y_metricas_cohorte(self):
		filas = [
			{
				"valor_dimension": "NISSAN", "valor_legible": "NISSAN",
				"valores": {
					"ingresadas": 60, "cohorte_ingresadas": 60,
					"recolectadas": 30, "efectividad": 50.0,
					"rezagadas_recolectadas": 0, "rezagadas_no_recolectadas": 0,
					"siniestros": 5,
				},
			},
			{
				"valor_dimension": "TOYOTA", "valor_legible": "TOYOTA",
				"valores": {
					"ingresadas": 40, "cohorte_ingresadas": 40,
					"recolectadas": 10, "efectividad": 25.0,
					"rezagadas_recolectadas": 2, "rezagadas_no_recolectadas": 1,
					"siniestros": 3,
				},
			},
		]
		cfg = {
			"dimension": "marca", "top_n": 1, "min_piezas": 1,
			"incluir_todos": 0, "incluir_resto": 1,
		}
		res = calidad_datos._filas_dimension_para_metrica(filas, cfg, "ingresadas")
		self.assertTrue(res["completo"])
		self.assertEqual([f["valor"] for f in res["filas"]], [60.0, 40.0])
		otros = res["filas"][-1]
		self.assertTrue(otros["es_otros"])
		self.assertEqual(otros["valor_dimension"], calidad_datos.VALOR_OTROS)
		self.assertEqual(otros["valor_legible"], "Otros")
		self.assertEqual([f["participacion_pct"] for f in res["filas"]], [60.0, 40.0])

		ef = calidad_datos._filas_dimension_para_metrica(filas, cfg, "efectividad")
		self.assertEqual([f["valor"] for f in ef["filas"]], [50.0, 25.0])
		self.assertIsNone(ef["filas"][-1]["participacion_pct"])

		sin_resto = dict(cfg, incluir_resto=0)
		res_sin = calidad_datos._filas_dimension_para_metrica(
			filas, sin_resto, "ingresadas"
		)
		self.assertFalse(res_sin["completo"])
		self.assertEqual(len(res_sin["filas"]), 1)
		self.assertEqual(res_sin["excluidos"], 1)

		minimo = dict(cfg, min_piezas=50, top_n=0)
		res_min = calidad_datos._filas_dimension_para_metrica(
			filas, minimo, "ingresadas"
		)
		self.assertEqual([f["valor"] for f in res_min["filas"]], [60.0, 40.0])
		self.assertTrue(res_min["filas"][-1]["es_otros"])

		sini = calidad_datos._filas_dimension_para_metrica(filas, cfg, "siniestros")
		self.assertEqual(len(sini["filas"]), 1)
		self.assertFalse(sini["completo"])

		raw = {
			"total": 10, "a1": 4, "a2": 1, "no_rec": 2, "pend": 3,
			"inc_no_rec": 1, "no_loc": 1, "precio": 1000, "siniestros": 2,
			"rez_rec": 5, "rez_no_rec": 6, "coh_rec_acum": 6,
			"coh_no_rec": 2, "coh_no_rec_post": 1,
		}
		valores = calidad_datos._valores_metricas_desde_raw(raw)
		self.assertEqual(valores["ingresadas"], 10.0)
		self.assertEqual(valores["recolectadas"], 5.0)
		self.assertEqual(valores["inconsistentes_recolectadas"], 1.0)
		self.assertEqual(valores["inconsistentes_no_recolectadas"], 1.0)
		self.assertEqual(valores["rezagadas_recolectadas"], 5.0)
		self.assertEqual(valores["rezagadas_no_recolectadas"], 6.0)
		self.assertEqual(valores["efectividad"], 50.0)
		self.assertEqual(valores["cohorte_recolectadas_acumuladas"], 6.0)
		self.assertEqual(valores["cohorte_no_recolectadas_posteriores"], 1.0)
		self.assertEqual(
			calidad_datos.valor_legible_dimension("estatus", "206"),
			"Pieza no localizada",
		)
		self.assertEqual(
			calidad_datos.valor_legible_dimension("taller", ""),
			"Sin taller asignado",
		)

	def test_cortes_dimension_automaticos_reconcilian_con_padre(self):
		aseguradora = frappe.get_all("Aseguradora", pluck="name", limit=1)[0]
		ahora = datetime.datetime(2099, 12, 16, 3, 0)
		cfg = {
			"name": "marca", "dimension": "marca", "activo": 1,
			"frecuencia": "Cierre", "incluir_todos": 0, "top_n": 1,
			"min_piezas": 1, "incluir_resto": 1,
			"metricas": "ingresadas,recolectadas",
		}
		valores = [
			{
				"valor_dimension": "NISSAN", "valor_legible": "NISSAN",
				"valores": {
					"ingresadas": 60, "cohorte_ingresadas": 60,
					"recolectadas": 30, "rezagadas_recolectadas": 0,
					"rezagadas_no_recolectadas": 0,
				},
			},
			{
				"valor_dimension": "TOYOTA", "valor_legible": "TOYOTA",
				"valores": {
					"ingresadas": 40, "cohorte_ingresadas": 40,
					"recolectadas": 10, "rezagadas_recolectadas": 0,
					"rezagadas_no_recolectadas": 0,
				},
			},
		]

		def medir(metrica_clave, desde, hasta, aseguradora_arg, **kwargs):
			if metrica_clave == "ingresadas":
				return 100.0
			if metrica_clave == "recolectadas":
				return 40.0
			return 0.0

		with patch.object(
			calidad_datos, "_aseguradoras_corte", return_value=[aseguradora]
		), patch.object(
			calidad_datos, "_valor_metricas_para_corte", side_effect=medir
		), patch.object(
			calidad_datos, "_valores_dimension_corte", return_value=valores
		):
			res = calidad_datos.registrar_cortes_quincenales(
				ahora=ahora, forzar=True, metricas=["ingresadas", "recolectadas"],
				incluir_cohortes=False, incluir_dimensiones=True,
				dimensiones=[cfg],
			)
		self.assertTrue(res["ok"], res)
		self.assertEqual(res["reconciliaciones_ok"], 2)
		self.assertEqual(res["reconciliaciones_fallidas"], 0)
		self.assertEqual(res["errores"], 0)
		self.assertEqual(res["dimensiones"], 4)
		filas = frappe.get_all(
			"IA Corte Dimension",
			filters={"periodo": "2099-11", "dimension": "marca"},
			fields=[
				"corte", "metrica_clave", "valor_dimension", "valor_legible",
				"valor", "es_otros", "orden", "participacion_pct", "tipo_corte",
			],
			order_by="metrica_clave asc, orden asc",
		)
		self.assertEqual(len(filas), 4)
		ingresadas = [f for f in filas if f["metrica_clave"] == "ingresadas"]
		self.assertEqual([f["valor"] for f in ingresadas], [60.0, 40.0])
		self.assertEqual([f["valor_legible"] for f in ingresadas], ["NISSAN", "Otros"])
		self.assertTrue(ingresadas[1]["es_otros"])
		self.assertEqual([f["participacion_pct"] for f in ingresadas], [60.0, 40.0])
		self.assertTrue(all(f["tipo_corte"] == "Cierre" for f in filas))
		recon = calidad_datos.reconciliar_dimension(ingresadas[0]["corte"], "marca")
		self.assertTrue(recon["ok"], recon)
		self.assertEqual(recon["suma"], 100.0)
		self.assertEqual(recon["esperado"], 100.0)

	def test_cortes_dimension_cohorte_en_periodos_recientes(self):
		aseguradora = frappe.get_all("Aseguradora", pluck="name", limit=1)[0]
		ahora = datetime.datetime(2099, 12, 16, 3, 0)
		cfg = {
			"name": "marca", "dimension": "marca", "activo": 1,
			"frecuencia": "Seguimiento", "incluir_todos": 0, "top_n": 1,
			"min_piezas": 1, "incluir_resto": 1,
			"metricas": "cohorte_ingresadas",
		}
		valores = [
			{
				"valor_dimension": "NISSAN", "valor_legible": "NISSAN",
				"valores": {"cohorte_ingresadas": 70},
			},
			{
				"valor_dimension": "TOYOTA", "valor_legible": "TOYOTA",
				"valores": {"cohorte_ingresadas": 30},
			},
		]

		def medir(metrica_clave, desde, hasta, aseguradora_arg, **kwargs):
			return 100.0 if metrica_clave == "cohorte_ingresadas" else 0.0

		with patch.object(
			calidad_datos, "_aseguradoras_corte", return_value=[aseguradora]
		), patch.object(
			calidad_datos, "_valor_metricas_para_corte", side_effect=medir
		), patch.object(
			calidad_datos, "_valores_dimension_corte", return_value=valores
		):
			res = calidad_datos.registrar_cortes_quincenales(
				ahora=ahora, forzar=True, metricas=["ingresadas"],
				incluir_cohortes=True, incluir_dimensiones=True,
				dimensiones=[cfg],
			)
		self.assertTrue(res["ok"], res)
		self.assertEqual(res["errores"], 0)
		self.assertEqual(res["reconciliaciones_fallidas"], 0)
		# 6 períodos de cohorte (mes actual + 5 anteriores) x 2 filas (Top 1 + Otros).
		self.assertEqual(res["dimensiones"], 12)
		self.assertEqual(res["seguimientos_dimension"], 12)
		hist = calidad_datos.historial_cohorte(
			"2099-11", aseguradora=aseguradora, dimension="marca",
			valor_dimension="NISSAN",
		)
		self.assertEqual(len(hist), 1)
		self.assertEqual(hist[0]["valor"], 70.0)
		self.assertEqual(hist[0]["tipo_corte"], "Seguimiento")
		self.assertEqual(hist[0]["periodo"], "2099-11")

	def test_configuracion_dimensiones_y_metricas_cohorte(self):
		self.assertTrue(frappe.db.exists("DocType", "IA Corte Dimension"))
		self.assertTrue(frappe.db.exists("DocType", "IA Corte Dimension Config"))
		configs = calidad_datos._config_dimensiones_corte(activas=False)
		dimensiones = {c["dimension"] for c in configs}
		self.assertIn("plaza", dimensiones)
		self.assertIn("marca", dimensiones)
		self.assertIn("taller", dimensiones)
		self.assertEqual(
			calidad_datos.normalizar_metricas_config("ingresadas, recolectadas"),
			"ingresadas, recolectadas",
		)
		with self.assertRaises(Exception):
			calidad_datos.normalizar_metricas_config("inventada")
		with self.assertRaises(frappe.ValidationError):
			frappe.get_doc(
				{
					"doctype": "IA Corte Dimension Config",
					"dimension": "inventada",
					"frecuencia": "Ambos",
				}
			).insert(ignore_permissions=True)

