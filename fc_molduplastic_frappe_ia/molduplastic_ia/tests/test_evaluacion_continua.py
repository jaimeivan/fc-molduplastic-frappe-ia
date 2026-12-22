"""Punto 5: evaluación continua del set dorado, gate de regresión y cola."""

import json
from unittest.mock import patch

import frappe
from frappe.tests.utils import FrappeTestCase

from fc_molduplastic_frappe_ia.molduplastic_ia import api, evaluacion_continua

USUARIO_GNP = "pruebas.gnp@molduplastic.test"
PREFIJO = "TEST-GC-"


def _limpiar():
	for nombre in frappe.get_all(
		"IA Evaluacion Corrida",
		filters={"usuario": "Administrator"},
		pluck="name",
		order_by="creation desc",
		limit=20,
	):
		try:
			# Solo las corridas de prueba tienen resultados con este prefijo o
			# preguntas de prueba; las reales se conservan.
			doc = frappe.get_doc("IA Evaluacion Corrida", nombre)
			if any(
				str(r.id_evaluacion or "").startswith(PREFIJO)
				or str(r.pregunta or "").startswith(PREFIJO)
				for r in doc.resultados or []
			):
				frappe.delete_doc("IA Evaluacion Corrida", nombre, force=True, ignore_permissions=True)
		except Exception:
			pass
	for nombre in frappe.get_all(
		"IA Evaluacion",
		filters={"id": ["like", PREFIJO + "%"]},
		pluck="name",
	):
		frappe.delete_doc("IA Evaluacion", nombre, force=True, ignore_permissions=True)
	for nombre in frappe.get_all(
		"IA Pregunta No Entendida",
		filters={"pregunta": ["like", "%pregunta prueba continua%"]},
		pluck="name",
	):
		frappe.delete_doc("IA Pregunta No Entendida", nombre, force=True, ignore_permissions=True)


def _como(usuario):
	frappe.set_user(usuario)
	frappe.local.roles = None


def _crear_golden(ident= PREFIJO + "01", **cambios):
	_datos = {
		"doctype": "IA Evaluacion",
		"id": ident,
		"pregunta": "pregunta prueba continua de piezas",
		"universo": "TODAS",
		"golden": 1,
		"estado": "Pendiente",
		"intencion_esperada": "general",
		"columna_esperada": "Piezas",
		"fila_esperada": "",
		"valor_esperado": 10,
		"tolerancia": 0.01,
		"exige_analisis": 0,
		"exige_sugerencias": 0,
	}
	_datos.update(cambios)
	if frappe.db.exists("IA Evaluacion", ident):
		frappe.delete_doc("IA Evaluacion", ident, force=True, ignore_permissions=True)
	return frappe.get_doc(_datos).insert(ignore_permissions=True)


class TestEvaluacionContinuaPura(FrappeTestCase):
	def test_extraer_valor_de_tabla_por_columna_y_fila(self):
		respuesta = {
			"columnas": ["Marca", "Ingresadas", "Efectividad"],
			"filas": [
				["Nissan", "987", "32.7%"],
				["Toyota", "358", "35.2%"],
			],
		}
		self.assertEqual(
			evaluacion_continua.extraer_valor(respuesta, "Ingresadas", "Nissan"), 987.0
		)
		self.assertEqual(
			evaluacion_continua.extraer_valor(respuesta, "Efectividad", "Toyota"), 35.2
		)
		# Sin columna explícita: primer número de la fila.
		self.assertEqual(evaluacion_continua.extraer_valor(respuesta, "", "Nissan"), 987.0)
		self.assertIsNone(
			evaluacion_continua.extraer_valor(respuesta, "Ingresadas", "Chevrolet")
		)
		self.assertIsNone(evaluacion_continua.extraer_valor(respuesta, "No existe", "Nissan"))
		self.assertEqual(
			evaluacion_continua.extraer_valor(
				{"columnas": ["Total"], "filas": [["5,434"]]}, "Total", ""
			),
			5434.0,
		)

	def test_evaluar_item_numerico_intencion_y_criterios(self):
		item = {
			"pregunta": "pregunta prueba continua de piezas",
			"columna_esperada": "Piezas",
			"fila_esperada": "",
			"valor_esperado": 10,
			"tolerancia": 0.01,
			"intencion_esperada": "general",
			"exige_analisis": 1,
			"exige_sugerencias": 1,
		}
		respuesta = {
			"ok": True,
			"intencion": "general",
			"columnas": ["Piezas"],
			"filas": [[10]],
			"respuesta": "**Lo que veo**\n- Algo.\n\n**Ojo con esto**\n- Nada.",
			"preguntas_sugeridas": ["¿Y por taller?"],
			"modo_respuesta": "Analítico",
		}
		ev = evaluacion_continua.evaluar_item(respuesta, item, {})
		self.assertTrue(ev["ok"])
		self.assertTrue(ev["numerico_ok"])
		self.assertEqual(ev["valor_obtenido"], 10.0)
		self.assertTrue(ev["intencion_ok"])
		self.assertTrue(ev["analisis_ok"])
		self.assertTrue(ev["sugerencias_ok"])
		self.assertEqual(ev["errores"], [])

		mala = {**respuesta, "filas": [[99]], "intencion": "otra", "respuesta": "Sin lectura",
			"preguntas_sugeridas": []}
		ev_mala = evaluacion_continua.evaluar_item(mala, item, {})
		self.assertFalse(ev_mala["ok"])
		for error in ("numerico", "intencion", "analisis", "sugerencias"):
			self.assertIn(error, ev_mala["errores"])

		solo_numerico = evaluacion_continua.evaluar_item(
			{**respuesta, "filas": [[11]]},
			{**item, "exige_analisis": 0, "exige_sugerencias": 0},
			{},
		)
		self.assertFalse(solo_numerico["ok"])
		self.assertEqual(solo_numerico["error_principal"], "numerico")

		sin_respaldo = evaluacion_continua.evaluar_item(
			{**respuesta, "ok": True},
			{**item, "exige_analisis": 0, "exige_sugerencias": 0, "valor_esperado": None},
			{"verificacion": "Con cifras sin respaldo"},
		)
		self.assertFalse(sin_respaldo["cifras_ok"])
		self.assertIn("cifras_sin_respaldo", sin_respaldo["errores"])

		proveedor = evaluacion_continua.evaluar_item(
			{"ok": False, "mensaje": "El servicio de IA no está disponible: Read timed out"},
			item,
			{},
		)
		self.assertEqual(proveedor["error_principal"], "proveedor")
		saldo = evaluacion_continua.evaluar_item(
			{"ok": False, "mensaje": "El proveedor de IA no tiene saldo (HTTP 402)."},
			item,
			{},
		)
		self.assertEqual(saldo["error_principal"], "proveedor_sin_saldo")

	def test_respuesta_escalar_sin_tabla_lee_la_frase(self):
		item = {
			"pregunta": "pregunta prueba continua de piezas",
			"valor_esperado": 5434,
			"tolerancia": 0.5,
			"intencion_esperada": "",
			"exige_analisis": 0,
			"exige_sugerencias": 0,
		}
		respuesta = {
			"ok": True,
			"intencion": "general",
			"columnas": None,
			"filas": [],
			"modo_respuesta": "Breve",
			"respuesta": (
				"Piezas\n\n"
				"Del 1 de septiembre de 2026 al 30 de septiembre de 2026\n\n"
				"5,434 piezas ingresadas.\n\n"
				"El volumen creció frente al período anterior."
			),
		}
		ev = evaluacion_continua.evaluar_item(respuesta, item, {})
		self.assertTrue(ev["ok"])
		self.assertEqual(ev["valor_obtenido"], 5434.0)
		self.assertTrue(ev["numerico_ok"])
		self.assertNotIn("sin_datos", ev["errores"])

		sin_datos = evaluacion_continua.evaluar_item(
			{
				**respuesta,
				"respuesta": "Piezas\n\nDel 1 de septiembre de 2026 al 30 de septiembre de 2026\n\nNo hay piezas en el período.",
			},
			item,
			{},
		)
		self.assertIn("sin_datos", sin_datos["errores"])
		self.assertFalse(sin_datos["ok"])

	def test_metricas_corrida_y_gate(self):
		items = [
			{
				"ok": True, "ok_basico": True, "numerico_aplica": True, "numerico_ok": True,
				"intencion_aplica": True, "intencion_ok": True, "exige_analisis": True,
				"analisis_ok": True, "exige_sugerencias": True, "sugerencias_ok": True,
				"error_principal": "", "errores": [], "latencia_total_ms": 100,
				"tokens_entrada": 10, "tokens_salida": 5, "costo_estimado_usd": 0.001,
				"es_fallback": False, "correccion_humana": "Bien",
			},
			{
				"ok": False, "ok_basico": True, "numerico_aplica": True, "numerico_ok": False,
				"intencion_aplica": True, "intencion_ok": False, "exige_analisis": True,
				"analisis_ok": False, "exige_sugerencias": True, "sugerencias_ok": False,
				"error_principal": "numerico", "errores": ["intencion", "numerico"],
				"latencia_total_ms": 300, "tokens_entrada": 20, "tokens_salida": 10,
				"costo_estimado_usd": 0.002, "es_fallback": True, "correccion_humana": "Mal: mal",
			},
			{
				"ok": True, "ok_basico": False, "numerico_aplica": False, "numerico_ok": True,
				"intencion_aplica": False, "intencion_ok": True, "exige_analisis": False,
				"analisis_ok": True, "exige_sugerencias": False, "sugerencias_ok": True,
				"error_principal": "timeout", "errores": ["timeout"], "latencia_total_ms": 0,
			},
		]
		met = evaluacion_continua.metricas_corrida(items)
		self.assertEqual(met["total"], 3)
		self.assertEqual(met["ok_count"], 2)
		self.assertEqual(met["ok_pct"], 66.7)
		self.assertEqual(met["exactitud_numerica_pct"], 50.0)
		self.assertEqual(met["fidelidad_intencion_pct"], 50.0)
		self.assertEqual(met["analisis_pct"], 50.0)
		self.assertEqual(met["sugerencias_pct"], 50.0)
		self.assertEqual(met["cobertura_respuesta_pct"], 66.7)
		self.assertEqual(met["latencia_promedio_ms"], 200)
		self.assertEqual(met["fallbacks"], 1)
		self.assertEqual(met["tokens_entrada"], 30)
		self.assertEqual(met["errores_por_tipo"]["numerico"], 1)
		self.assertEqual(met["errores_por_tipo"]["timeout"], 1)
		self.assertEqual(met["correcciones_bien"], 1)
		self.assertEqual(met["correcciones_mal"], 1)
		self.assertEqual(met["precision_humana_pct"], 50.0)

		gate_malo = evaluacion_continua.evaluar_gate(
			met, {"disponible": False, "regresiones": []}, min_exactitud=90, min_ok=90
		)
		self.assertFalse(gate_malo["apto"])
		self.assertTrue(any("Exactitud numérica" in m for m in gate_malo["motivos"]))
		self.assertTrue(any("Tasa de éxito" in m for m in gate_malo["motivos"]))
		gate_bueno = evaluacion_continua.evaluar_gate(
			met, {"disponible": False, "regresiones": []}, min_exactitud=0, min_ok=0
		)
		self.assertTrue(gate_bueno["apto"])
		gate_reg = evaluacion_continua.evaluar_gate(
			met, {"disponible": True, "regresiones": [{"id": "G1"}]},
			min_exactitud=0, min_ok=0,
		)
		self.assertFalse(gate_reg["apto"])
		self.assertIn("regresión", gate_reg["texto"])

	def test_comparar_corridas_regresiones_mejoras_y_deltas(self):
		previos = [
			{"id_evaluacion": "G1", "pregunta": "A", "ok": 1, "numerico_aplica": 1,
				"numerico_ok": 1, "valor_obtenido": 10, "valor_esperado": 10},
			{"id_evaluacion": "G2", "pregunta": "B", "ok": 0, "error_principal": "numerico",
				"numerico_aplica": 1, "numerico_ok": 0, "valor_obtenido": 1, "valor_esperado": 2},
		]
		actuales = [
			{"id_evaluacion": "G1", "pregunta": "A", "ok": 0, "error_principal": "numerico",
				"numerico_aplica": 1, "numerico_ok": 0, "valor_obtenido": 12, "valor_esperado": 10},
			{"id_evaluacion": "G2", "pregunta": "B", "ok": 1, "numerico_aplica": 1,
				"numerico_ok": 1, "valor_obtenido": 2, "valor_esperado": 2},
			{"id_evaluacion": "G3", "pregunta": "Nueva", "ok": 1},
		]
		comp = evaluacion_continua.comparar_corridas(
			actuales, {"ok_pct": 66.7, "exactitud_numerica_pct": 66.7},
			previos, {"ok_pct": 50.0, "exactitud_numerica_pct": 50.0},
		)
		self.assertTrue(comp["disponible"])
		self.assertEqual([r["id"] for r in comp["regresiones"]], ["G1"])
		self.assertEqual([m["id"] for m in comp["mejoras"]], ["G2"])
		self.assertEqual(comp["deltas"]["ok_pct"], 16.7)
		self.assertEqual(comp["deltas"]["exactitud_numerica_pct"], 16.7)
		vacia = evaluacion_continua.comparar_corridas(actuales, {}, [], {})
		self.assertFalse(vacia["disponible"])

	def test_retroalimentacion_vocabulario_catalogo_y_cola(self):
		item = {"pregunta": "kntas pizas ingresaron"}
		with patch(
			"fc_molduplastic_frappe_ia.molduplastic_ia.vocabulario.diagnostico",
			return_value={"desconocidos": ["pizas"]},
		):
			retro = evaluacion_continua.retroalimentacion_de_item(
				item,
				{"respuesta": "No encontré la marca XYZ.", "ok": True},
				{"error_principal": "numerico"},
			)
		tipos = [r["tipo"] for r in retro]
		self.assertIn("vocabulario", tipos)
		self.assertIn("catalogo", tipos)
		self.assertIn("cola", tipos)
		voc = next(r for r in retro if r["tipo"] == "vocabulario")
		self.assertIn("pizas", voc["terminos"])
		self.assertTrue(voc["enviar_cola"])
		self.assertTrue(any(r["tipo"] == "cola" for r in retro))


class TestEvaluacionContinuaFrappe(FrappeTestCase):
	def setUp(self):
		_limpiar()
		frappe.set_user("Administrator")
		self.addCleanup(frappe.set_user, "Administrator")
		self.addCleanup(_limpiar)

	def test_sembrar_set_dorado_es_idempotente_y_tiene_golden(self):
		creadas = evaluacion_continua.sembrar_set_dorado()
		self.assertEqual(creadas, 0)
		filas = frappe.get_all(
			"IA Evaluacion",
			filters={"golden": 1},
			fields=["id", "valor_esperado", "tolerancia", "intencion_esperada"],
		)
		self.assertGreaterEqual(len([f for f in filas if str(f["id"]).startswith("G")]), 11)
		g01 = next(f for f in filas if f["id"] == "G01")
		self.assertEqual(g01["valor_esperado"], 5434.0)
		self.assertEqual(g01["intencion_esperada"], "resumen")

	def test_corrida_con_mock_guarda_resultado_metricas_y_gate(self):
		_crear_golden(PREFIJO + "01")
		respuesta = {
			"ok": True,
			"conversacion": "conv-prueba",
			"consulta_id": "cid-prueba",
			"intencion": "general",
			"respuesta": "**Lo que veo**\n- Hay 10 piezas.",
			"columnas": ["Piezas"],
			"filas": [[10]],
			"preguntas_sugeridas": ["¿Y por taller?"],
			"modo_respuesta": "Analítico",
			"spec": {"doctype": "Pieza", "fields": [], "filters": {}, "aggregations": [],
				"group_by": [], "order_by": [], "limit": 1},
			"pregunta_interpretada": "",
		}
		with patch.object(api, "ask", return_value=respuesta), \
			patch.object(evaluacion_continua, "logs_de_consulta", return_value={}), \
			patch.object(evaluacion_continua, "_correccion_humana", return_value=""):
			res = evaluacion_continua.ejecutar_corrida(
				origen="Manual", universo="TODAS", comparar=False,
				evaluaciones=[PREFIJO + "01"], registrar_cola=False,
			)
		self.assertTrue(res["ok"], res)
		self.assertTrue(res["apto"], res)
		self.assertEqual(res["metricas"]["total"], 1)
		self.assertEqual(res["metricas"]["exactitud_numerica_pct"], 100.0)
		corrida = frappe.get_doc("IA Evaluacion Corrida", res["corrida"])
		self.assertEqual(corrida.apto, 1)
		self.assertEqual(len(corrida.resultados), 1)
		fila = corrida.resultados[0]
		self.assertEqual(fila.id_evaluacion, PREFIJO + "01")
		self.assertEqual(fila.ok, 1)
		self.assertEqual(fila.numerico_ok, 1)
		self.assertEqual(fila.valor_obtenido, 10.0)
		detalle = api.evaluacion_corrida_detalle(res["corrida"])
		self.assertTrue(detalle["ok"])
		self.assertEqual(detalle["corrida"]["metricas"]["total"], 1)
		self.assertTrue(detalle["resultados"][0]["ok"])

	def test_segunda_corrida_detecta_regresion_y_bloquea_gate(self):
		_crear_golden(PREFIJO + "01")
		buena = {
			"ok": True, "intencion": "general", "respuesta": "**Lo que veo**",
			"columnas": ["Piezas"], "filas": [[10]], "consulta_id": "cid-ok",
		}
		mala = {
			"ok": True, "intencion": "general", "respuesta": "**Lo que veo**",
			"columnas": ["Piezas"], "filas": [[99]], "consulta_id": "cid-mal",
		}
		with patch.object(api, "ask", return_value=buena), \
			patch.object(evaluacion_continua, "logs_de_consulta", return_value={}), \
			patch.object(evaluacion_continua, "_correccion_humana", return_value=""):
			primera = evaluacion_continua.ejecutar_corrida(
				universo="TODAS", comparar=False, evaluaciones=[PREFIJO + "01"],
				registrar_cola=False,
			)
		self.assertTrue(primera["apto"])
		with patch.object(api, "ask", return_value=mala), \
			patch.object(evaluacion_continua, "logs_de_consulta", return_value={}), \
			patch.object(evaluacion_continua, "_correccion_humana", return_value=""):
			segunda = evaluacion_continua.ejecutar_corrida(
				universo="TODAS", comparar=True, evaluaciones=[PREFIJO + "01"],
				registrar_cola=False,
			)
		self.assertFalse(segunda["apto"])
		self.assertEqual(len(segunda["comparativa"]["regresiones"]), 1)
		self.assertEqual(segunda["comparativa"]["comparada_con"], primera["corrida"])
		doc = frappe.get_doc("IA Evaluacion Corrida", segunda["corrida"])
		self.assertEqual(doc.apto, 0)
		self.assertEqual(doc.regresiones, 1)
		self.assertIn("regresión", doc.motivo_gate)

	def test_fallo_alimenta_cola_y_retroalimentacion(self):
		_crear_golden(PREFIJO + "02", pregunta="pregunta prueba continua de piezas fallida")
		fallo = {
			"ok": False,
			"mensaje": "No pude construir una consulta válida: campo raro",
		}
		with patch.object(api, "ask", return_value=fallo), \
			patch.object(evaluacion_continua, "logs_de_consulta", return_value={}), \
			patch.object(evaluacion_continua, "_correccion_humana", return_value=""), \
			patch(
				"fc_molduplastic_frappe_ia.molduplastic_ia.vocabulario.diagnostico",
				return_value={"desconocidos": ["raro"]},
			):
			res = evaluacion_continua.ejecutar_corrida(
				universo="TODAS", comparar=False, evaluaciones=[PREFIJO + "02"],
				registrar_cola=True,
			)
		self.assertFalse(res["apto"])
		self.assertTrue(any(r["tipo"] == "vocabulario" for r in res["retroalimentacion"]))
		self.assertTrue(any(r["tipo"] == "cola" for r in res["retroalimentacion"]))
		filas = frappe.get_all(
			"IA Pregunta No Entendida",
			filters={"pregunta": "pregunta prueba continua de piezas fallida"},
			fields=["name", "motivo", "terminos", "intencion"],
		)
		self.assertEqual(len(filas), 1)
		self.assertEqual(filas[0]["motivo"], "Fallo de evaluación")
		self.assertIn("raro", filas[0]["terminos"])
		self.assertEqual(filas[0]["intencion"], "evaluacion_continua")

	def test_tarea_programada_endpoints_y_permisos(self):
		with patch.object(evaluacion_continua.frappe, "enqueue") as encolar, \
			patch.object(
				evaluacion_continua.frappe,
				"get_cached_doc",
				return_value=frappe._dict(evaluacion_activa=1, evaluacion_universo="TODAS"),
			):
			res = evaluacion_continua.tarea_evaluacion_continua()
		self.assertTrue(res["ok"])
		self.assertTrue(res["encolado"])
		self.assertIn("ejecutar_corrida", encolar.call_args.args[0])
		self.assertEqual(encolar.call_args.kwargs["queue"], "long")
		self.assertTrue(encolar.call_args.kwargs["comparar"])
		with patch.object(evaluacion_continua.frappe, "enqueue") as encolar2, \
			patch.object(
				evaluacion_continua.frappe,
				"get_cached_doc",
				return_value=frappe._dict(evaluacion_activa=0, evaluacion_universo="TODAS"),
			):
			omitida = evaluacion_continua.tarea_evaluacion_continua()
		self.assertTrue(omitida.get("omitido"))
		encolar2.assert_not_called()

		for nombre in (
			api.ejecutar_evaluacion_continua,
			api.evaluacion_corridas,
			api.evaluacion_corrida_detalle,
		):
			self.assertIn(nombre, frappe.whitelisted)
		with patch.object(
			evaluacion_continua,
			"ejecutar_corrida",
			return_value={"ok": True, "corrida": "x"},
		) as ejecutar:
			res = api.ejecutar_evaluacion_continua(universo="TODAS", comparar=0, encolar=0)
		self.assertTrue(res["ok"])
		ejecutar.assert_called_once()
		self.assertEqual(ejecutar.call_args.kwargs["origen"], "Endpoint")
		with patch.object(api.frappe, "enqueue") as encolar:
			encolado = api.ejecutar_evaluacion_continua(universo="Afirme", comparar=1, encolar=1)
		self.assertTrue(encolado["encolado"])
		encolar.assert_called_once()
		self.assertIn("ejecutar_corrida", encolar.call_args.args[0])
		listado = api.evaluacion_corridas(limite=5)
		self.assertTrue(listado["ok"])

		_como(USUARIO_GNP)
		self.addCleanup(_como, "Administrator")
		for llamada in (
			lambda: api.ejecutar_evaluacion_continua(encolar=0),
			lambda: api.evaluacion_corridas(),
			lambda: api.evaluacion_corrida_detalle("x"),
		):
			with self.assertRaises(frappe.PermissionError):
				llamada()

	def test_docTypes_pagina_y_hook_semanal(self):
		for doctype in ("IA Evaluacion Corrida", "IA Evaluacion Resultado", "IA Agregado"):
			self.assertTrue(frappe.db.exists("DocType", doctype), doctype)
		self.assertTrue(frappe.db.exists("Page", "evaluacion-ia"))
		hooks = frappe.get_hooks("scheduler_events") or {}
		self.assertTrue(
			any(
				"evaluacion_continua.tarea_evaluacion_continua" in item
				for item in hooks.get("weekly") or []
			)
		)
