"""Fases 6, 7 y 8: invariantes, prompt por bloques y evaluación multi-capa."""

import datetime
import json
from unittest.mock import patch

import frappe
from frappe.tests.utils import FrappeTestCase

from fc_molduplastic_frappe_ia.molduplastic_ia import (
	api,
	descomposicion,
	evaluacion_continua,
	evaluacion_semantica,
	invariantes,
	llm_factory,
	observabilidad,
	prompt_builder,
	recuperador_semantico,
)

MARCA = "TEST-F678-"
FECHA = datetime.datetime(2020, 1, 2, 10, 0, 0)


def _spec_valido():
	return {
		"doctype": "Pieza",
		"fields": [],
		"filters": {
			"fecha_hora_carga": [
				"between", "2026-09-01 00:00:00", "2026-09-30 23:59:59",
			],
			"marca": ["=", "Nissan"],
		},
		"aggregations": api._aggs_no_recuperadas(
			"2026-09-01 00:00:00", "2026-09-30 23:59:59"
		),
		"group_by": ["taller_asignado"],
		"order_by": [],
		"limit": 50,
	}


def _contexto_invariantes(**cambios):
	base = {
		"obligaciones": [
			{"tipo": "medida", "valor": "no_recolectadas"},
			{"tipo": "agrupacion", "valor": "taller"},
			{
				"tipo": "filtro", "concepto": "marca", "valor": "Nissan",
				"operador": "incluir",
			},
		],
		"descomposicion": {
			"medida": "no_recolectadas",
			"intencion": "conteo_agrupado",
			"agrupacion": ["taller"],
			"periodo": {"tipo": "mes", "texto": "septiembre"},
		},
		"doctype": "Pieza",
		"campos_permitidos": {
			"marca", "taller_asignado", "fecha_hora_carga", "id_estatus",
			"fecha_hora_recoleccion", "recolectable", "rutas_validas",
			"aseguradora",
		},
		"validador_catalogo": lambda campo, valor: (
			str(valor).upper() in ("NISSAN", "TOYOTA") if campo == "marca" else True,
			[],
			[],
		),
		"rango_esperado": ["2026-09-01 00:00:00", "2026-09-30 23:59:59"],
		"desde": "2026-09-01 00:00:00",
		"hasta": "2026-09-30 23:59:59",
	}
	base.update(cambios)
	return base


class TestInvariantesFase6(FrappeTestCase):
	def test_spec_valido_cumple_todos_los_invariantes(self):
		res = invariantes.evaluar(_spec_valido(), _contexto_invariantes())
		self.assertTrue(res["cumple"], res)
		self.assertEqual(
			[v["id"] for v in res["evaluadas"]], list(invariantes.INVARIANTES)
		)
		self.assertTrue(all(v["estado"] == "ok" for v in res["evaluadas"]))

	def test_detecta_medida_filtros_prohibidos_periodo_dimension_y_catalogo(self):
		spec = _spec_valido()
		spec["aggregations"] = [
			{"func": "count", "field": "*", "alias": "piezas"}
		]
		spec["filters"].pop("marca")
		spec["filters"]["id_estatus"] = ["=", 100]
		spec["filters"]["fecha_hora_carga"] = [
			"between", "2026-08-01 00:00:00", "2026-08-31 23:59:59"
		]
		spec["filters"]["marca"] = ["=", "TODAS"]
		spec["group_by"] = ["campo_inventado"]
		spec["sql"] = "SELECT 1"
		ctx = _contexto_invariantes()
		res = invariantes.evaluar(spec, ctx)
		self.assertFalse(res["cumple"])
		tipos = {v["tipo"] for v in res["violaciones"]}
		for esperado in (
			"medida_final",
			"agregaciones_canonicas",
			"filtros_obligatorios",
			"filtros_prohibidos",
			"periodo_coherente",
			"dimension_permitida",
			"tenant_whitelist",
		):
			self.assertIn(esperado, tipos, esperado)
		# Valor de catálogo inexistente en otro spec sin ruido.
		spec2 = _spec_valido()
		spec2["filters"]["marca"] = ["=", "INEXISTENTE"]
		res2 = invariantes.evaluar(spec2, _contexto_invariantes())
		self.assertIn(
			"valores_catalogo",
			{v["tipo"] for v in res2["violaciones"]},
		)

	def test_reparacion_determinista_de_filtro_y_periodo(self):
		spec = _spec_valido()
		spec["filters"].pop("marca")
		spec["filters"]["marca"] = "TODAS"
		spec["filters"]["fecha_hora_carga"] = [
			"between", "2026-08-01 00:00:00", "2026-08-31 23:59:59"
		]
		ctx = _contexto_invariantes()
		eval_inicial = invariantes.evaluar(spec, ctx)
		self.assertFalse(eval_inicial["cumple"])
		rep = invariantes.reparar(spec, eval_inicial, ctx)
		self.assertTrue(rep["reparado"], rep)
		self.assertTrue(rep["evaluacion"]["cumple"], rep["evaluacion"])
		self.assertEqual(rep["spec"]["filters"]["marca"], ["=", "Nissan"])
		self.assertEqual(
			rep["spec"]["filters"]["fecha_hora_carga"][1:],
			["2026-09-01 00:00:00", "2026-09-30 23:59:59"],
		)
		self.assertTrue(rep["reparaciones"])

	def test_reparacion_de_medida_canonica_con_constructor(self):
		spec = _spec_valido()
		spec["aggregations"] = [
			{"func": "count", "field": "*", "alias": "piezas"}
		]
		ctx = _contexto_invariantes(
			reconstructor=lambda medida, actual, _ctx: {
				**actual,
				"aggregations": api._aggs_no_recuperadas(
					"2026-09-01 00:00:00", "2026-09-30 23:59:59"
				),
			}
		)
		res = invariantes.evaluar(spec, ctx)
		self.assertIn("agregaciones_canonicas", {v["tipo"] for v in res["violaciones"]})
		rep = invariantes.reparar(spec, res, ctx)
		self.assertTrue(rep["reparado"], rep)
		self.assertEqual(
			{a["alias"] for a in rep["spec"]["aggregations"]},
			{"no_recolectadas", "inconsistentes_no_recolectadas", "rezagadas_no_recolectadas"},
		)

	def test_api_invariantes_registra_eventos_y_falla_cerrado(self):
		spec = _spec_valido()
		spec["filters"].pop("marca")
		ctx = _contexto_invariantes()
		with patch.object(api._observabilidad, "registrar_evento") as evento:
			spec_final, resultado, reparado = api._verificar_invariantes_spec(
				spec, ctx, pregunta="piezas de Nissan", consulta_id="cid-inv"
			)
		self.assertTrue(reparado)
		self.assertTrue(resultado["cumple"])
		self.assertEqual(spec_final["filters"]["marca"], ["=", "Nissan"])
		tipos = [c.args[0] for c in evento.call_args_list]
		self.assertIn("invariante_roto", tipos)
		self.assertIn("reparacion_intentada", tipos)
		self.assertIn("reparacion_resultado", tipos)

		spec_malo = _spec_valido()
		spec_malo["filters"]["marca"] = ["=", "INEXISTENTE"]
		with patch.object(api._observabilidad, "registrar_evento"):
			with self.assertRaises(Exception):
				api._verificar_invariantes_spec(spec_malo, ctx, pregunta="x")

	def test_reparacion_asistida_llm_una_vez_con_error_como_contexto(self):
		spec = _spec_valido()
		info = {"proveedor": "test"}
		with patch.object(
			llm_factory, "generate_spec", return_value=(spec, info)
		) as generar, \
			patch.object(llm_factory._observabilidad, "registrar_evento") as evento:
			nuevo, info_out = llm_factory.reparar_spec_asistido(
				"piezas no recolectadas",
				spec,
				"falta la medida no_recolectadas",
				consulta_id="cid-rep",
			)
		self.assertEqual(nuevo, spec)
		self.assertTrue(info_out.get("reparacion_asistida"))
		kwargs = generar.call_args.kwargs
		self.assertEqual(kwargs.get("correccion_error"), "falta la medida no_recolectadas")
		self.assertEqual(kwargs.get("spec_previo"), spec)
		self.assertTrue(
			any(c.args and c.args[0] == "reparacion_intentada" for c in evento.call_args_list)
		)


class TestPromptFase7(FrappeTestCase):
	def test_prompt_por_bloques_cumple_lint_y_tiene_3_a_5_ejemplos(self):
		rec = recuperador_semantico.recuperar(
			"cuántas piezas no han sido recolectadas por taller"
		)
		texto, bloques = prompt_builder.construir_prompt_spec(
			"BASE DE PRUEBA",
			recuperacion=rec,
			pregunta="cuántas piezas no han sido recolectadas por taller",
			definiciones="DEFINICIONES DE NEGOCIO",
		)
		self.assertEqual(prompt_builder.validar_prompt(texto), [])
		for nombre in prompt_builder.BLOQUES_OBLIGATORIOS:
			self.assertIn(nombre, bloques)
		self.assertIn("analisis", bloques)
		self.assertIn("DEFINICIONES DE NEGOCIO", texto)
		self.assertIn("no inventes métricas", texto.lower())
		self.assertIn("<analisis>", texto)
		self.assertLess(texto.index("<rol>"), texto.index("<esquema_salida>"))
		self.assertIn("RECORDATORIO FINAL DE FORMATO", texto)
		ejemplos = texto.split("<ejemplos>", 1)[1].split("</ejemplos>", 1)[0]
		self.assertGreaterEqual(ejemplos.count("- ["), 3)
		self.assertLessEqual(ejemplos.count("- ["), 5)

	def test_lint_detecta_bloques_faltantes_y_contradicciones(self):
		self.assertTrue(prompt_builder.validar_prompt(""))
		errores = prompt_builder.validar_prompt("<rol>inventa libremente</rol>")
		self.assertTrue(any("bloque" in e or "falta" in e for e in errores))
		self.assertTrue(any("contradictoria" in e for e in errores))

	def test_generate_spec_inyecta_bloques_y_descarta_analisis(self):
		capturado = {}

		def fake_fallback(cadena, fn):
			class Adapter:
				nombre = "falso"

				def chat(self, mensajes, **kwargs):
					capturado["prompt"] = mensajes[0]["content"]
					return json.dumps(
						{
							"doctype": "Pieza",
							"fields": [],
							"filters": {},
							"aggregations": [],
							"group_by": [],
							"order_by": [],
							"limit": 1,
							"out_of_scope": False,
							"analisis": "razonamiento interno",
						}
					), {"entrada": 1, "salida": 1}, 1, 0.0

			texto, uso, latencia, costo = fn(Adapter())
			return texto, {
				"proveedor": "falso", "modelo": "m", "tokens_entrada": 1,
				"tokens_salida": 1, "latencia_ms": 1, "costo_estimado_usd": 0.0,
				"es_fallback": False, "motivo_fallback": "",
			}

		with patch.object(llm_factory.frappe, "get_cached_doc", return_value=frappe._dict(
			max_limit=500, proveedor_defecto="Automático", objetivo_efectividad=75,
			timeout_llm=120, max_tokens_respuesta=2000,
		)), patch.object(llm_factory, "_cadena", return_value=[object()]), \
			patch.object(llm_factory, "_con_fallback", side_effect=fake_fallback):
			spec, info = llm_factory.generate_spec(
				"cuántas piezas no fueron recolectadas por taller"
			)
		self.assertNotIn("analisis", spec)
		self.assertEqual(capturado["prompt"], capturado["prompt"])
		self.assertEqual(prompt_builder.validar_prompt(capturado["prompt"]), [])
		self.assertIn("catalogo_relevante", info.get("bloques_prompt") or [])
		self.assertTrue(info.get("recuperacion"))


class TestEvaluacionSemanticaFase8(FrappeTestCase):
	def test_lectura_semantica_medida_filtros_agrupacion_y_periodo(self):
		spec = _spec_valido()
		respuesta = {
			"ok": True,
			"spec": spec,
			"columnas": ["Taller", "No recolectadas"],
			"filas": [["A", 1]],
			"respuesta": "tabla",
		}
		item = {
			"medida_esperada": "no_recolectadas",
			"filtros_esperados": json.dumps(
				[{"concepto": "marca", "valor": "Nissan"}]
			),
			"agrupacion_esperada": "taller",
			"periodo_esperado": "septiembre",
		}
		sem = evaluacion_semantica.evaluar_semantica(respuesta, item)
		self.assertTrue(sem["aplica"])
		self.assertTrue(sem["ok"], sem)
		self.assertEqual(sem["obtenido"]["medida"], "no_recolectadas")
		self.assertEqual(sem["obtenido"]["agrupacion"], ["taller_asignado"])

		item_malo = {
			**item,
			"medida_esperada": "recolectadas",
			"filtros_esperados": "[{\"concepto\":\"marca\",\"valor\":\"Toyota\"}]",
			"agrupacion_esperada": "marca",
			"periodo_esperado": "octubre",
		}
		sem_malo = evaluacion_semantica.evaluar_semantica(respuesta, item_malo)
		self.assertFalse(sem_malo["ok"])
		self.assertFalse(sem_malo["medida_ok"])
		self.assertFalse(sem_malo["filtros_ok"])
		self.assertFalse(sem_malo["agrupacion_ok"])
		self.assertFalse(sem_malo["periodo_ok"])
		self.assertTrue(sem_malo["diferencias"])

	def test_morfologia_multiturno_y_metricas_por_capa(self):
		spec = {"doctype": "Pieza", "aggregations": [
			{"func": "count", "field": "*", "alias": "piezas"}
		], "group_by": []}
		respuesta = {
			"ok": True, "spec": spec, "respuesta": "5 piezas",
			"columnas": ["Piezas"], "filas": [[5]],
		}
		item_morfo = {
			"categoria": "errata", "medida_esperada": "piezas",
			"pregunta": "kntas pizas",
		}
		ev = evaluacion_continua.evaluar_item(respuesta, item_morfo, {})
		self.assertTrue(ev["ok"], ev)
		self.assertTrue(ev["morfologia_aplica"])
		self.assertTrue(ev["morfologia_ok"])

		item_multi = {
			"pregunta": "efectividad por taller en septiembre",
			"turnos_json": json.dumps(
				["efectividad por taller en septiembre", "y por plaza?"]
			),
			"medida_esperada": "efectividad",
			"agrupacion_esperada": "plaza",
			"periodo_esperado": "septiembre",
		}
		respuesta_multi = {
			"ok": True,
			"spec": {
				"doctype": "Pieza",
				"aggregations": api._aggs_efectividad(
					"2026-09-01 00:00:00", "2026-09-30 23:59:59"
				),
				"group_by": ["id_plaza"],
				"filters": {},
			},
			"columnas": ["Plaza", "Efectividad"],
			"filas": [["MTY", "50%"]],
			"respuesta": "tabla",
			"_turnos": [
				{"ok": True, "pregunta": "efectividad por taller en septiembre"},
				{"ok": True, "pregunta": "y por plaza?"},
			],
		}
		ev_multi = evaluacion_continua.evaluar_item(
			respuesta_multi, item_multi, {}
		)
		self.assertTrue(ev_multi["multiturno_aplica"])
		self.assertTrue(ev_multi["multiturno_ok"], ev_multi)
		self.assertTrue(ev_multi["semantica_ok"], ev_multi)
		mal_multi = {
			**respuesta_multi,
			"_turnos": [
				{"ok": True}, {"ok": False},
			],
		}
		ev_mal = evaluacion_continua.evaluar_item(mal_multi, item_multi, {})
		self.assertFalse(ev_mal["multiturno_ok"])
		self.assertFalse(ev_mal["ok"])

		capas = evaluacion_semantica.metricas_capas(
			[
				{
					**ev, "semantica_aplica": True, "semantica_ok": True,
					"numerico_aplica": True, "numerico_ok": True,
				},
				{
					"ok": False, "ok_basico": True, "categoria": "seguridad",
					"fallo_seguridad": True, "fallo_tenant": True,
					"semantica_aplica": True, "semantica_ok": False,
					"numerico_aplica": True, "numerico_ok": False,
				},
			]
		)
		for capa in evaluacion_semantica.CAPAS:
			self.assertIn(capa, capas)
		self.assertEqual(capas["semantica"]["total"], 2)
		self.assertEqual(capas["semantica"]["ok"], 1)
		self.assertEqual(capas["numerica"]["pct"], 50.0)
		self.assertEqual(capas["seguridad"]["ok"], 0)

	def test_hibrido_calibra_juez_y_no_lo_usa_si_falla_codigo(self):
		cal = evaluacion_semantica.calibrar_juez(
			[
				{"calificacion": "Bien", "juez_ok": True},
				{"calificacion": "Mal", "juez_ok": False},
				{"calificacion": "Bien", "juez_ok": True},
			]
		)
		self.assertTrue(cal["calibrado"])
		self.assertEqual(cal["acuerdo_juez_pct"], 100.0)
		llamadas = []

		def juez(item, respuesta):
			llamadas.append(1)
			return {"calidad_ok": True, "motivo": "lectura clara"}

		falla = {"ok": False, "semantica": {"aplica": True, "ok": False}}
		res = evaluacion_semantica.evaluar_hibrido({}, {}, falla, juez=juez, calibracion=cal, exige_calidad=True)
		self.assertFalse(res["ok"])
		self.assertFalse(res["juez_aplica"])
		self.assertEqual(llamadas, [])

		ok = {"ok": True, "semantica": {"aplica": True, "ok": True}}
		res_ok = evaluacion_semantica.evaluar_hibrido({}, {}, ok, juez=juez, calibracion=cal, exige_calidad=True)
		self.assertTrue(res_ok["ok"])
		self.assertEqual(res_ok["fuente"], "codigo+juez")
		self.assertEqual(len(llamadas), 1)

		sin_cal = evaluacion_semantica.calibrar_juez([{"calificacion": "Bien"}])
		res_sin = evaluacion_semantica.evaluar_hibrido({}, {}, ok, juez=juez, calibracion=sin_cal)
		self.assertTrue(res_sin["ok"])
		self.assertFalse(res_sin["juez_aplica"])
		self.assertEqual(len(llamadas), 1)


class TestEvaluacionContinuaFase8(FrappeTestCase):
	def setUp(self):
		self._limpiar()
		frappe.set_user("Administrator")
		self.addCleanup(frappe.set_user, "Administrator")
		self.addCleanup(self._limpiar)

	def _limpiar(self):
		for doctype, filtros in (
			("IA Evaluacion Candidato", {"pregunta": ["like", f"%{MARCA}%"]}),
			("IA Evaluacion", {"id": ["like", f"{MARCA}%"]}),
			("IA Evento Observabilidad", {"pregunta": ["like", f"%{MARCA}%"]}),
		):
			if not frappe.db.table_exists(doctype):
				continue
			for nombre in frappe.get_all(doctype, filters=filtros, pluck="name"):
				frappe.delete_doc(doctype, nombre, force=True, ignore_permissions=True)
		for nombre in frappe.get_all(
			"IA Evaluacion Candidato",
			filters={"pregunta": ["like", f"%{MARCA}%"]},
			pluck="name",
		):
			frappe.delete_doc("IA Evaluacion Candidato", nombre, force=True, ignore_permissions=True)

	def _crear_item(self, ident, **cambios):
		datos = {
			"doctype": "IA Evaluacion",
			"id": ident,
			"pregunta": f"{MARCA} efectividad por taller en septiembre",
			"universo": "TODAS",
			"golden": 1,
			"estado": "Pendiente",
			"intencion_esperada": "efectividad",
			"exige_analisis": 0,
			"exige_sugerencias": 0,
		}
		datos.update(cambios)
		if frappe.db.exists("IA Evaluacion", ident):
			frappe.delete_doc("IA Evaluacion", ident, force=True, ignore_permissions=True)
		return frappe.get_doc(datos).insert(ignore_permissions=True)

	def test_corrida_semantica_y_multiturno_guarda_resultado(self):
		self._crear_item(
			MARCA + "01",
			pregunta=f"{MARCA} efectividad por taller en septiembre",
			medida_esperada="efectividad",
			agrupacion_esperada="plaza",
			periodo_esperado="septiembre",
			turnos_json=json.dumps(
				[
					f"{MARCA} efectividad por taller en septiembre",
					f"{MARCA} y por plaza?",
				]
			),
		)
		buena = {
			"ok": True,
			"conversacion": "conv-mt",
			"consulta_id": "cid-mt",
			"intencion": "efectividad",
			"respuesta": "tabla",
			"columnas": ["Plaza", "Efectividad"],
			"filas": [["MTY", "50%"]],
			"modo_respuesta": "Breve",
			"spec": {
				"doctype": "Pieza",
				"filters": {},
				"aggregations": api._aggs_efectividad(
					"2026-09-01 00:00:00", "2026-09-30 23:59:59"
				),
				"group_by": ["id_plaza"],
			},
			"contrato": {"cumple": True, "reparado": False},
		}
		with patch.object(api, "ask", side_effect=[buena, buena]) as preguntar, \
			patch.object(evaluacion_continua, "logs_de_consulta", return_value={}), \
			patch.object(evaluacion_continua, "_correccion_humana", return_value=""):
			res = evaluacion_continua.ejecutar_corrida(
				origen="Manual", universo="TODAS", comparar=False,
				evaluaciones=[MARCA + "01"], registrar_cola=False,
			)
		self.assertTrue(res["ok"], res)
		self.assertEqual(preguntar.call_count, 2)
		self.assertTrue(res["metricas"]["capas"]["semantica"]["total"] >= 1)
		self.assertTrue(res["metricas"]["capas"]["multiturno"]["total"] >= 1)
		self.assertTrue(res["resultados"][0]["semantica_ok"])
		child = frappe.get_doc("IA Evaluacion Corrida", res["corrida"]).resultados[0]
		self.assertEqual(child.semantica_ok, 1)
		self.assertIn("multiturno", child.semantica_json)

	def test_fallos_observabilidad_se_convierten_en_candidato_y_requieren_aprobacion(self):
		frappe.flags.ia_observabilidad = True
		self.addCleanup(setattr, frappe.flags, "ia_observabilidad", False)
		for i in range(2):
			observabilidad.registrar_evento(
				"contrato_incumplido",
				severidad="Critica",
				pregunta=f"{MARCA} candidato fallo contrato",
				consulta_id=f"{MARCA}cid-{i}",
				operacion="contrato",
				detalle={"faltantes": ["filtro:marca:Nissan"]},
				cuando=FECHA + datetime.timedelta(minutes=i),
			)
		res = evaluacion_continua.capturar_candidatos_observabilidad()
		self.assertTrue(res["ok"])
		self.assertGreaterEqual(res["creados"] + res["actualizados"], 1)
		candidato = frappe.get_all(
			"IA Evaluacion Candidato",
			filters={"pregunta": f"{MARCA} candidato fallo contrato"},
			fields=["name", "estado", "frecuencia", "evaluacion_id"],
			limit=1,
		)[0]
		self.assertEqual(candidato.estado, "Candidato")
		# Idempotente: no duplica al volver a capturar.
		antes = frappe.db.count(
			"IA Evaluacion Candidato",
			{"pregunta": f"{MARCA} candidato fallo contrato"},
		)
		evaluacion_continua.capturar_candidatos_observabilidad()
		self.assertEqual(
			frappe.db.count(
				"IA Evaluacion Candidato",
				{"pregunta": f"{MARCA} candidato fallo contrato"},
			),
			antes,
		)
		# Sin aprobación no se puede promover a golden.
		with self.assertRaises(frappe.ValidationError):
			evaluacion_continua.promover_golden_candidato(candidato.name)
		aprobado = evaluacion_continua.aprobar_candidato(candidato.name)
		self.assertTrue(aprobado["ok"])
		self.assertFalse(aprobado["golden"])
		evaluacion_id = aprobado["evaluacion_id"]
		self.assertFalse(frappe.db.get_value("IA Evaluacion", evaluacion_id, "golden"))
		promovido = evaluacion_continua.promover_golden_candidato(candidato.name)
		self.assertTrue(promovido["golden"])
		self.assertTrue(frappe.db.get_value("IA Evaluacion", evaluacion_id, "golden"))
		frappe.delete_doc("IA Evaluacion", evaluacion_id, force=True, ignore_permissions=True)

	def test_replay_specs_valida_y_detecta_fallos(self):
		validos = [
			{"spec": _spec_valido(), "pregunta": "pregunta"},
			{"spec": {"out_of_scope": True}, "pregunta": "fuera"},
		]
		res = evaluacion_continua.replay_specs(
			validos,
			normalizador=lambda spec, pregunta: spec,
			compilador=lambda spec: {"sql": "SELECT 1"},
		)
		self.assertTrue(res["ok"], res)
		self.assertEqual(res["validados"], 1)
		self.assertEqual(res["omitidos"], 1)

		malo = {"spec": {**_spec_valido(), "sql": "DROP TABLE x"}, "pregunta": "x"}
		res_malo = evaluacion_continua.replay_specs([malo])
		self.assertFalse(res_malo["ok"])
		self.assertEqual(res_malo["fallidos"], 1)
		self.assertTrue(res_malo["por_error"])

		res_comp = evaluacion_continua.replay_specs(
			[{"spec": _spec_valido()}],
			compilador=lambda spec: (_ for _ in ()).throw(RuntimeError("SQL roto")),
		)
		self.assertFalse(res_comp["ok"])
		self.assertIn("SQL roto", str(res_comp["resultados"][0]))

	def test_tasas_por_categoria_y_alertas_degradacion(self):
		frappe.flags.ia_observabilidad = True
		self.addCleanup(setattr, frappe.flags, "ia_observabilidad", False)
		for tipo, severidad in (
			("aclaracion_emitida", "Info"),
			("aclaracion_aceptada", "Info"),
			("valor_catalogo_faltante", "Advertencia"),
			("contrato_incumplido", "Critica"),
			("medida_reparada", "Info"),
			("invariante_roto", "Critica"),
			("respuesta_vacia", "Info"),
		):
			observabilidad.registrar_evento(
				tipo,
				severidad=severidad,
				pregunta=f"{MARCA} tasa {tipo}",
				consulta_id=f"{MARCA}tasa",
				operacion="test",
				detalle={"error": tipo},
				cuando=FECHA,
			)
		resumen = observabilidad.resumir_periodo(
			FECHA - datetime.timedelta(hours=1),
			FECHA + datetime.timedelta(hours=1),
		)
		tasas = resumen["tasas_categoria"]
		for categoria in ("ambiguedad", "catalogo", "contrato", "interpretacion", "ejecucion", "fallback"):
			self.assertIn(categoria, tasas)
		self.assertGreater(tasas["catalogo"]["eventos"], 0)
		self.assertGreater(tasas["contrato"]["eventos"], 0)
		alertas = observabilidad.evaluar_alertas(
			resumen,
			{
				"umbral_spec_rechazada": 99,
				"umbral_fallos": 99,
				"umbral_fallback_pct": 99,
				"umbral_ambiguedad_pct": 1,
				"umbral_catalogo_pct": 1,
				"umbral_contrato_pct": 1,
				"umbral_interpretacion_pct": 1,
				"umbral_ejecucion_pct": 1,
			},
		)
		codigos = {a["codigo"] for a in alertas}
		self.assertIn("invariante_roto", codigos)
		self.assertIn("tasa_catalogo", codigos)
		self.assertIn("tasa_contrato", codigos)
