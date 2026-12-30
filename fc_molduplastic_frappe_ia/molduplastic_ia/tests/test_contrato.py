"""Contrato semántico universal, constructor genérico y puerta antes de ejecutar."""

from unittest.mock import patch

import frappe
from frappe.tests.utils import FrappeTestCase

from fc_molduplastic_frappe_ia.molduplastic_ia import (
	api,
	contrato,
	descomposicion,
	interpretacion,
	llm_factory,
	medidas,
	query_executor,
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


def _interp(**cambios):
	base = {
		"alcance": "consulta",
		"pregunta_interpretada": "¿cuántas piezas por marca en septiembre?",
		"intencion": "conteo_agrupado",
		"medida": "piezas",
		"dimensiones": ["marca"],
		"filtros": [],
		"periodo": {"tipo": "mes", "texto": "septiembre"},
		"agrupacion": ["marca"],
		"comparacion": None,
		"aclaracion": None,
	}
	base.update(cambios)
	return interpretacion.normalizar(base)


class TestContratoUniversal(FrappeTestCase):
	def test_marco_resumen_por_marca_pide_medidas_y_agrupacion(self):
		des = descomposicion.descomponer("resumen por marca")
		marco = contrato.construir_marco(des, None)
		self.assertEqual(marco["presentacion"], "resumen_agrupado")
		self.assertEqual(marco["agrupacion"], ["marca"])
		self.assertEqual(
			set(marco["medidas"]),
			{"ingresadas", "recolectadas", "no_recolectadas", "pendientes"},
		)
		self.assertTrue(marco["proyeccion_canonica"])
		self.assertEqual(
			[p["etiqueta"] for p in marco["proyeccion_expandida"]],
			["Ingresadas", "Recolectadas", "No recolectadas", "Pendientes"],
		)
		ids = {o["id"] for o in contrato.obligaciones(marco)}
		self.assertIn("agrupacion:marca", ids)
		self.assertIn("medida:ingresadas", ids)
		self.assertIn("presentacion:resumen_agrupado", ids)

	def test_validar_spec_detecta_dimension_y_medida_faltantes(self):
		marco = contrato.construir_marco(
			descomposicion.descomponer("piezas por marca en septiembre"), None
		)
		obs = contrato.obligaciones(marco)
		spec = {
			"doctype": "Pieza",
			"fields": [],
			"filters": {"fecha_hora_carga": ["between", "2026-09-01", "2026-09-30"]},
			"aggregations": [{"func": "count", "field": "*", "alias": "piezas"}],
			"group_by": [],
			"order_by": [],
			"limit": 10,
			"out_of_scope": False,
		}
		res = contrato.validar_spec(spec, obs)
		self.assertFalse(res["cumple"])
		faltantes = {o["id"] for o in res["faltantes"]}
		self.assertIn("agrupacion:marca", faltantes)
		cubiertas = {o["id"] for o in res["cubiertas"]}
		self.assertIn("medida:piezas", cubiertas)
		self.assertIn("periodo", cubiertas)

	def test_medida_siniestros_no_exige_agrupar_por_siniestro(self):
		# El campo de la medida COUNT DISTINCT no es una agrupación que deba
		# exigir el contrato aunque la descomposición lo haya listado.
		des = {
			"medida": "siniestros",
			"intencion": "conteo_agrupado",
			"dimensiones": ["estado", "siniestro"],
			"agrupacion": ["estado", "siniestro"],
			"periodo": {"tipo": "seleccion", "texto": ""},
		}
		marco = contrato.construir_marco(des, None)
		self.assertEqual(marco["agrupacion"], ["estado"])
		self.assertNotIn(
			"agrupacion:siniestro",
			[o.get("id") for o in contrato.obligaciones(marco)],
		)

	def test_validar_spec_cumple_con_medida_agrupacion_y_periodo(self):
		marco = contrato.construir_marco(
			descomposicion.descomponer("efectividad por taller en septiembre"), None
		)
		obs = contrato.obligaciones(marco)
		spec = {
			"doctype": "Pieza",
			"fields": [],
			"filters": {"fecha_hora_carga": ["between", "2026-09-01", "2026-09-30"]},
			"aggregations": api._aggs_efectividad("2026-09-01", "2026-09-30"),
			"group_by": ["taller_asignado"],
			"order_by": [],
			"limit": 10,
			"out_of_scope": False,
		}
		res = contrato.validar_spec(spec, obs)
		self.assertTrue(res["cumple"], res)
		self.assertEqual(res["cobertura"], 100)

	def test_validar_lectura_puntua_cobertura(self):
		marco = contrato.construir_marco(
			descomposicion.descomponer("piezas por marca en septiembre"), None
		)
		obs = contrato.obligaciones(marco)
		buena = _interp()
		mala = _interp(agrupacion=[], dimensiones=[])
		res_buena = contrato.validar_lectura(buena, obs)
		res_mala = contrato.validar_lectura(mala, obs)
		self.assertTrue(res_buena["cumple"])
		self.assertFalse(res_mala["cumple"])
		self.assertGreater(res_buena["puntaje"], res_mala["puntaje"])

	def test_filtro_parte_acepta_singular_plural_y_filtros_por_agregacion(self):
		obligacion = {"tipo": "filtro", "concepto": "parte", "valor": "FAROS"}
		global_singular = {
			"doctype": "Pieza",
			"filters": {"parte_pieza": ["=", "FARO"]},
			"aggregations": [{"func": "count", "field": "*", "alias": "x"}],
		}
		self.assertTrue(contrato._filtro_en_spec(global_singular, obligacion))
		en_agregacion = {
			"doctype": "Pieza",
			"filters": {},
			"aggregations": [
				{
					"func": "count",
					"field": "*",
					"alias": "no_recolectadas",
					"filtros": {
						"parte_pieza": ["like", "FARO%"],
						"estadolocalidad": ["=", "Yucatán"],
					},
				}
			],
		}
		self.assertTrue(contrato._filtro_en_spec(en_agregacion, obligacion))
		self.assertTrue(
			contrato._filtro_en_spec(
				en_agregacion, {"tipo": "filtro", "concepto": "estado", "valor": "Yucatán"}
			)
		)
		self.assertFalse(
			contrato._filtro_en_spec(
				en_agregacion, {"tipo": "filtro", "concepto": "parte", "valor": "MOTOR"}
			)
		)

	def test_constructor_generico_combina_medidas_dimensiones_y_filtros(self):
		marco = {
			"presentacion": "tabla",
			"medidas": ["recolectadas", "pendientes"],
			"medidas_explicitas": ["recolectadas", "pendientes"],
			"medidas_resumen": [],
			"agrupacion": ["taller"],
			"filtros": [
				{"concepto": "region", "valor": "Norte", "operador": "incluir"}
			],
			"periodo": {"tipo": "mes", "texto": "septiembre"},
			"columnas": [],
		}
		spec = api._construir_spec_generico(
			marco, "2026-09-01 00:00:00", "2026-09-30 23:59:59"
		)
		alias = {a["alias"] for a in spec["aggregations"]}
		self.assertIn("recolectadas", alias)
		self.assertIn("pendientes", alias)
		self.assertEqual(spec["group_by"], ["taller_asignado"])
		self.assertEqual(spec["filters"].get("region_pais"), ["=", "Norte"])
		self.assertTrue(
			contrato.validar_spec(spec, contrato.obligaciones(marco))["cumple"]
		)

	def test_puerta_repara_resumen_por_marca(self):
		pregunta = "resumen por marca"
		det = api._pregunta_det(pregunta)
		with patch.object(api, "_aclaracion_necesaria", return_value=None):
			des = api._descomposicion_semantica(det)
		base = api._spec_sin_modelo(det)
		self.assertIsNotNone(base)
		spec = api._preparar_spec(base, det, "este_mes", pregunta, None, None)
		spec_final, marco, resultado, reparado = api._verificar_contrato_spec(
			spec, pregunta, descomposicion=des, pregunta_det=det
		)
		self.assertTrue(resultado["cumple"], resultado)
		self.assertTrue(reparado)
		self.assertIn("marca", spec_final["group_by"])
		self.assertEqual(marco["presentacion"], "resumen_agrupado")
		self.assertEqual(spec_final["limit"], 10)
		self.assertEqual(
			spec_final["order_by"], [{"field": "total", "dir": "desc"}]
		)
		self.assertTrue(
			contrato.validar_spec(spec_final, contrato.obligaciones(marco))["cumple"]
		)
		self.assertEqual(query_executor._limite_sql(spec_final), 10)

	def test_selector_prefiere_el_candidato_que_cubre_la_agrupacion(self):
		pregunta = "piezas por marca en septiembre"
		det = api._pregunta_det(pregunta)
		with patch.object(api, "_aclaracion_necesaria", return_value=None):
			des = api._descomposicion_semantica(det)
		buena = _interp()
		mala = _interp(agrupacion=[], dimensiones=[])
		candidatos = [
			{
				"origen": "agente",
				"regla": "alternativa del agente",
				"prioridad": 90,
				"etiqueta": "Sin agrupación",
				"interpretacion": mala,
				"valido": True,
			},
			{
				"origen": "agente",
				"regla": "alternativa del agente",
				"prioridad": 90,
				"etiqueta": "Por marca",
				"interpretacion": buena,
				"valido": True,
			},
		]
		decision = api._elegir_interpretacion(
			candidatos,
			des.get("evidencia"),
			descomposicion=des,
			pregunta=pregunta,
		)
		self.assertEqual(decision["accion"], "ejecutar")
		self.assertEqual(decision["elegido"]["etiqueta"], "Por marca")
		sin_agrupacion = next(
			c for c in decision["candidatos"] if c["etiqueta"] == "Sin agrupación"
		)
		self.assertIn("agrupacion:marca", sin_agrupacion["contrato"]["faltantes"])

	def test_ask_resumen_por_marca_ejecuta_la_consulta_agrupada(self):
		frappe.set_user("Administrator")
		self.addCleanup(frappe.set_user, "Administrator")
		resultado = {
			"columnas": [
				"marca",
				"total",
				"recolectadas",
				"recolectadas_inconsistentes",
				"recolectadas_periodo",
				"no_recolectadas",
				"pendientes",
				"inconsistentes_recolectadas",
				"inconsistentes_no_recolectadas",
				"rezagadas_recolectadas",
				"rezagadas_no_recolectadas",
			],
			"filas": [
				["NISSAN", 10, 5, 1, 2, 1, 4, 1, 0, 2, 0],
				["TOYOTA", 8, 0, 0, 0, 1, 7, 0, 0, 0, 0],
			],
			"cobertura": {},
		}
		with patch.object(api, "_aclaracion_necesaria", return_value=None), \
			patch.object(api, "ejecutar", return_value=resultado) as ejecutar, \
			patch.object(api, "explain", return_value=("Listo.", dict(INFO))), \
			patch.object(api, "_analisis_completo", return_value=None):
			res = api.ask("resumen por marca", universo="TODAS")
		self.assertTrue(res.get("ok"), res)
		ejecutar.assert_called()
		spec_ejecutado = ejecutar.call_args.args[0]
		self.assertIn("marca", spec_ejecutado["group_by"])
		self.assertTrue(res["contrato"]["cumple"], res["contrato"])
		self.assertTrue(res["contrato"]["proyeccion_canonica"])
		self.assertEqual(
			res["columnas"],
			["Marca", "Ingresadas", "Recolectadas", "No recolectadas", "Pendientes"],
		)
		marcas = [fila[0] for fila in res["filas"]]
		self.assertEqual(marcas[:2], ["NISSAN", "TOYOTA"])
		self.assertIn("NISSAN", marcas)
		self.assertIn("TOYOTA", marcas)
		self.assertGreater(len(marcas), 2)
		self.assertEqual(res["filas"][0][1:], ["10", "6", "1", "4"])
		self.assertEqual(res["filas"][1][1:], ["8", "0", "1", "7"])
		self.assertTrue(res["contrato"]["salida_proyeccion"]["cumple"])
		self.assertEqual(
			spec_ejecutado.get("order_by"), [{"field": "total", "dir": "desc"}]
		)
		self.assertEqual(spec_ejecutado.get("limit"), 10)

	def test_ask_resumen_por_marca_pasa_por_explain_sin_error(self):
		frappe.set_user("Administrator")
		self.addCleanup(frappe.set_user, "Administrator")
		resultado = {
			"columnas": [
				"marca",
				"total",
				"recolectadas",
				"recolectadas_inconsistentes",
				"recolectadas_periodo",
				"no_recolectadas",
				"pendientes",
				"inconsistentes_recolectadas",
				"inconsistentes_no_recolectadas",
				"rezagadas_recolectadas",
				"rezagadas_no_recolectadas",
			],
			"filas": [["NISSAN", 10, 5, 1, 2, 1, 4, 1, 0, 2, 0]],
			"cobertura": {},
		}
		texto = (
			"Resumen de piezas\n\nDel 1 al 30 de septiembre de 2026\n\n"
			"| Marca | Ingresadas |\n| --- | --- |\n| NISSAN | 10 |"
		)
		with patch.object(api, "_aclaracion_necesaria", return_value=None), \
			patch.object(api, "ejecutar", return_value=resultado), \
			patch.object(api, "_analisis_completo", return_value=None), \
			patch.object(
				llm_factory, "_con_fallback", return_value=(texto, dict(INFO))
			):
			res = api.ask("resumen por marca", universo="TODAS")
		self.assertTrue(res.get("ok"), res)
		self.assertEqual(
			res["columnas"],
			["Marca", "Ingresadas", "Recolectadas", "No recolectadas", "Pendientes"],
		)
		# La tabla del modelo se descarta: la única tabla es la del servidor.
		self.assertNotIn("| Marca | Ingresadas |", res["respuesta"])
		self.assertIn("Resumen de piezas", res["respuesta"])

	def test_tabla_multimedida_no_se_reduce_a_no_recolectadas(self):
		spec = {
			"doctype": "Pieza",
			"fields": [],
			"filters": {},
			"aggregations": api._aggs_resumen(
				"2026-09-01 00:00:00", "2026-09-30 23:59:59"
			),
			"group_by": ["marca"],
			"order_by": [],
			"limit": 50,
		}
		resultado = {
			"columnas": [
				"marca",
				"total",
				"recolectadas",
				"recolectadas_inconsistentes",
				"recolectadas_periodo",
				"no_recolectadas",
				"pendientes",
				"inconsistentes_recolectadas",
				"inconsistentes_no_recolectadas",
				"rezagadas_recolectadas",
				"rezagadas_no_recolectadas",
			],
			"filas": [["NISSAN", 100, 20, 5, 7, 10, 60, 5, 2, 7, 3]],
		}
		datos = {
			"columnas": resultado["columnas"],
			"filas": resultado["filas"],
			"no_recuperadas_por_fila": [10],
			"recolectadas_por_fila": [25],
		}
		out = api._tabla_para_chat(spec, resultado, [], datos)
		self.assertEqual(out["columnas"][0], "Marca")
		self.assertIn("Recolectadas", out["columnas"])
		self.assertGreater(len(out["columnas"]), 2)
		self.assertNotEqual(out["columnas"], ["Marca", "No recolectadas"])

	def test_limite_sql_no_amplia_tablas_multimedida(self):
		spec = {
			"doctype": "Pieza",
			"fields": [],
			"filters": {},
			"aggregations": [
				{"func": "count", "field": "*", "alias": "total"},
				{"func": "count", "field": "*", "alias": "recolectadas"},
				{"func": "count", "field": "*", "alias": "pendientes"},
			],
			"group_by": ["marca"],
			"order_by": [{"field": "total", "dir": "desc"}],
			"limit": 7,
			"out_of_scope": False,
		}
		self.assertEqual(query_executor._limite_sql(spec), 7)

	def test_tabla_cruda_multimedida_respeta_limit(self):
		spec = {
			"doctype": "Pieza",
			"fields": [],
			"filters": {},
			"aggregations": [
				{"func": "count", "field": "*", "alias": "total"},
				{"func": "count", "field": "*", "alias": "pendientes"},
			],
			"group_by": ["marca"],
			"order_by": [{"field": "total", "dir": "desc"}],
			"limit": 2,
		}
		resultado = {
			"columnas": ["marca", "total", "pendientes"],
			"filas": [["NISSAN", 10, 2], ["TOYOTA", 8, 1], ["VW", 5, 0]],
		}
		out = api._tabla_para_chat(spec, resultado, [])
		self.assertEqual(len(out["filas"]), 2)
		self.assertEqual([f[0] for f in out["filas"]], ["NISSAN", "TOYOTA"])


class TestProyeccionExplicita(FrappeTestCase):
	def test_extrae_proyeccion_ordenada_con_etiquetas(self):
		pregunta = (
			"El resumen de la recolección por marca "
			"(ingresadas, recolectadas, no recolectadas, pendientes, "
			"inconsistentes y rezagadas)"
		)
		proy = medidas.extraer_proyeccion(pregunta)
		self.assertEqual(
			[p["etiqueta"] for p in proy],
			[
				"ingresadas",
				"recolectadas",
				"no recolectadas",
				"pendientes",
				"inconsistentes",
				"rezagadas",
			],
		)
		self.assertEqual(
			[p["expresion"] for p in proy],
			[
				"ingresadas",
				"recolectadas",
				"no_recolectadas",
				"pendientes",
				"inconsistentes",
				"rezagadas",
			],
		)
		self.assertEqual(proy[4]["tipo"], "paraguas")
		self.assertEqual(proy[4]["salida"], "submedidas")
		self.assertEqual(
			proy[4]["componentes"],
			["inconsistentes_recolectadas", "inconsistentes_no_recolectadas"],
		)
		self.assertEqual(
			[s["expresion"] for s in proy[4]["submedidas"]],
			["inconsistentes_recolectadas", "inconsistentes_no_recolectadas"],
		)
		self.assertEqual(
			[s["etiqueta"] for s in proy[4]["submedidas"]],
			["Inconsistentes recolectadas", "Inconsistentes no recolectadas"],
		)
		self.assertEqual(proy[5]["resolucion"], "suma")

	def test_el_marco_separa_proyeccion_de_medidas_y_agrupacion(self):
		pregunta = (
			"El resumen de la recolección por marca "
			"(ingresadas, recolectadas, no recolectadas, pendientes, "
			"inconsistentes y rezagadas)"
		)
		des = descomposicion.descomponer(pregunta)
		marco = contrato.construir_marco(des, None, presentacion="resumen_agrupado")
		self.assertEqual(marco["presentacion"], "resumen_agrupado")
		self.assertEqual(marco["agrupacion"], ["marca"])
		self.assertEqual(len(marco["proyeccion"]), 6)
		self.assertEqual(
			marco["medidas_explicitas"],
			[
				"ingresadas",
				"recolectadas",
				"no_recolectadas",
				"pendientes",
				"inconsistentes",
				"rezagadas",
			],
		)
		self.assertEqual(len(marco["supuestos_proyeccion"]), 2)
		ids = {o["id"] for o in contrato.obligaciones(marco)}
		self.assertIn("proyeccion:inconsistentes", ids)
		self.assertIn("proyeccion:rezagadas", ids)
		self.assertNotIn("medida:inconsistentes", ids)

	def test_spec_debe_tener_los_alias_de_la_proyeccion(self):
		pregunta = (
			"El resumen de la recolección por marca "
			"(ingresadas, recolectadas, no recolectadas, pendientes, "
			"inconsistentes y rezagadas)"
		)
		des = descomposicion.descomponer(pregunta)
		marco = contrato.construir_marco(des, None, presentacion="resumen_agrupado")
		obs = contrato.obligaciones(marco)
		spec = {
			"doctype": "Pieza",
			"fields": [],
			"filters": {"fecha_hora_carga": ["between", "2026-09-01", "2026-09-30"]},
			"aggregations": api._aggs_resumen(
				"2026-09-01 00:00:00", "2026-09-30 23:59:59"
			),
			"group_by": ["marca"],
			"order_by": [],
			"limit": 50,
			"out_of_scope": False,
		}
		self.assertTrue(contrato.validar_spec(spec, obs)["cumple"])
		incompleto = dict(spec)
		incompleto["aggregations"] = [
			a
			for a in spec["aggregations"]
			if a["alias"] not in ("rezagadas_recolectadas", "rezagadas_no_recolectadas")
		]
		res = contrato.validar_spec(incompleto, obs)
		self.assertFalse(res["cumple"])
		self.assertIn(
			"proyeccion:rezagadas",
			{o["id"] for o in res["faltantes"]},
		)

	def test_proyectar_resultado_calcula_paraguas_y_conserva_etiquetas(self):
		pregunta = "resumen por marca (ingresadas, recolectadas, inconsistentes y rezagadas)"
		proy = medidas.extraer_proyeccion(pregunta)
		resultado = {
			"columnas": [
				"marca",
				"total",
				"recolectadas",
				"recolectadas_inconsistentes",
				"inconsistentes_recolectadas",
				"inconsistentes_no_recolectadas",
				"rezagadas_recolectadas",
				"rezagadas_no_recolectadas",
			],
			"filas": [["NISSAN", 100, 20, 5, 5, 2, 7, 3]],
			"cobertura": {},
		}
		spec = {"group_by": ["marca"]}
		out = api._proyectar_resultado(resultado, spec, proy)
		self.assertEqual(
			out["columnas"],
			[
				"marca",
				"ingresadas",
				"recolectadas",
				"Inconsistentes recolectadas",
				"Inconsistentes no recolectadas",
				"Rezagadas recolectadas",
				"Rezagadas no recolectadas",
			],
		)
		self.assertEqual(out["filas"], [["NISSAN", 100, 25, 5, 2, 7, 3]])

	def test_proyeccion_respeta_el_limite_del_top(self):
		proy = medidas.proyeccion_canonica(
			("ingresadas", "recolectadas", "no_recolectadas", "pendientes")
		)
		resultado = {
			"columnas": [
				"marca",
				"total",
				"recolectadas",
				"recolectadas_inconsistentes",
				"no_recolectadas",
				"pendientes",
			],
			"filas": [
				["NISSAN", 100, 20, 5, 10, 60],
				["CHEVROLET", 80, 10, 1, 5, 50],
				["VW", 50, 8, 0, 2, 30],
			],
		}
		out = api._proyectar_resultado(
			resultado, {"group_by": ["marca"], "limit": 2}, proy
		)
		self.assertEqual(len(out["filas"]), 2)
		self.assertEqual([f[0] for f in out["filas"]], ["NISSAN", "CHEVROLET"])

	def test_detecta_paraguas_sin_parentesis_y_los_descompone(self):
		pregunta = "dame inconsistentes y rezagadas por marca en septiembre"
		d = descomposicion.descomponer(pregunta)
		self.assertEqual(
			[p["expresion"] for p in d["proyeccion"]],
			["inconsistentes", "rezagadas"],
		)
		self.assertEqual(
			[p["expresion"] for p in d["submedidas"]],
			[
				"inconsistentes_recolectadas",
				"inconsistentes_no_recolectadas",
				"rezagadas_recolectadas",
				"rezagadas_no_recolectadas",
			],
		)
		marco = contrato.construir_marco(d, None)
		self.assertEqual(
			[p["etiqueta"] for p in marco["proyeccion_expandida"]],
			[
				"Inconsistentes recolectadas",
				"Inconsistentes no recolectadas",
				"Rezagadas recolectadas",
				"Rezagadas no recolectadas",
			],
		)

	def test_detecta_submedidas_explicitas_en_la_lista(self):
		pregunta = (
			"piezas por marca (inconsistentes recolectadas, "
			"rezagadas no recolectadas)"
		)
		proy = medidas.extraer_proyeccion(pregunta)
		self.assertEqual(
			[p["expresion"] for p in proy],
			["inconsistentes_recolectadas", "rezagadas_no_recolectadas"],
		)
		self.assertTrue(all(not p["submedidas"] for p in proy))

	def test_ask_pregunta_con_proyeccion_explicita_pinta_columnas_pedidas(self):
		frappe.set_user("Administrator")
		self.addCleanup(frappe.set_user, "Administrator")
		pregunta = (
			"El resumen de la recolección por marca "
			"(ingresadas, recolectadas, no recolectadas, pendientes, "
			"inconsistentes y rezagadas)"
		)
		columnas_raw = [
			"marca",
			"total",
			"recolectadas",
			"recolectadas_inconsistentes",
			"recolectadas_periodo",
			"no_recolectadas",
			"pendientes",
			"inconsistentes_recolectadas",
			"inconsistentes_no_recolectadas",
			"rezagadas_recolectadas",
			"rezagadas_no_recolectadas",
		]
		fila_raw = ["NISSAN", 100, 20, 5, 7, 10, 60, 5, 2, 7, 3]
		resultado = {
			"columnas": columnas_raw,
			"filas": [fila_raw],
			"cobertura": {},
		}
		with patch.object(api, "_aclaracion_necesaria", return_value=None), \
			patch.object(api, "ejecutar", return_value=resultado) as ejecutar, \
			patch.object(api, "explain", return_value=("Listo.", dict(INFO))), \
			patch.object(api, "_analisis_completo", return_value=None):
			res = api.ask(pregunta, universo="TODAS")
		self.assertTrue(res.get("ok"), res)
		self.assertTrue(ejecutar.called, res)
		spec_ejecutado = ejecutar.call_args.args[0]
		self.assertIn("marca", spec_ejecutado["group_by"])
		columnas = [str(c).lower() for c in res["columnas"]]
		self.assertEqual(
			columnas,
			[
				"marca",
				"ingresadas",
				"recolectadas",
				"no recolectadas",
				"pendientes",
				"inconsistentes recolectadas",
				"inconsistentes no recolectadas",
				"rezagadas recolectadas",
				"rezagadas no recolectadas",
			],
		)
		self.assertEqual(
			res["filas"][0],
			["NISSAN", "100", "25", "10", "60", "5", "2", "7", "3"],
		)
		contrato_res = res["contrato"]
		self.assertTrue(contrato_res["salida_proyeccion"]["cumple"])
		self.assertEqual(len(contrato_res["proyeccion"]), 6)
		self.assertEqual(len(contrato_res["proyeccion_expandida"]), 8)
		self.assertEqual(len(contrato_res["submedidas"]), 4)
		self.assertTrue(contrato_res["supuestos_proyeccion"])
