"""Fases 9 y 10: estado conversacional formal y observabilidad de decisión."""

import datetime
import json
from unittest.mock import patch

import frappe
from frappe.tests.utils import FrappeTestCase

from fc_molduplastic_frappe_ia.molduplastic_ia import (
	api,
	descomposicion,
	estado_conversacional,
	interpretacion,
	observabilidad,
	orquestacion,
	recuperador_semantico,
)

MARCA = "TEST-F910-"
FECHA = datetime.datetime(2020, 1, 3, 10, 0, 0)


def _spec(**cambios):
	base = {
		"doctype": "Pieza",
		"fields": [],
		"filters": {
			"fecha_hora_carga": [
				"between", "2026-09-01 00:00:00", "2026-09-30 23:59:59",
			],
			"marca": ["=", "Nissan"],
		},
		"aggregations": [
			{"func": "count", "field": "*", "alias": "piezas"}
		],
		"group_by": ["taller_asignado"],
		"order_by": [],
		"limit": 10,
	}
	base.update(cambios)
	return base


def _contexto_previo():
	return {
		"pregunta": "piezas de Nissan por taller en septiembre",
		"consulta_id": "cid-prev",
		"mensaje_id": "msg-prev",
		"universo": "Afirme",
		"spec": _spec(),
		"interpretacion": interpretacion.normalizar(
			{
				"pregunta_interpretada": "piezas de Nissan por taller en septiembre",
				"intencion": "conteo_agrupado",
				"medida": "piezas",
				"dimensiones": ["taller"],
				"filtros": [
					{"concepto": "marca", "valor": "Nissan", "operador": "incluir"}
				],
				"periodo": {"tipo": "mes", "texto": "septiembre"},
				"agrupacion": ["taller"],
			}
		),
		"dimensiones": ["taller"],
		"periodo": {
			"texto": "septiembre",
			"desde": "2026-09-01 00:00:00",
			"hasta": "2026-09-30 23:59:59",
		},
		"drilldown": [],
		"metodologia_base": {"intencion": "general", "presentacion": "tabla"},
	}


class TestEstadoConversacionalFase9(FrappeTestCase):
	def test_deriva_estado_explicito_desde_contexto(self):
		estado = estado_conversacional.desde_contexto(_contexto_previo())
		self.assertEqual(estado["medida_activa"], "piezas")
		self.assertEqual(estado["dimensiones_activas"], ["taller_asignado"])
		self.assertEqual(estado["universo"], "Afirme")
		self.assertEqual(estado["intencion"], "general")
		self.assertEqual(estado["periodo"]["texto"], "septiembre")
		self.assertEqual(estado["periodo"]["desde"], "2026-09-01 00:00:00")
		self.assertTrue(
			any(
				f["campo"] == "marca" and "nissan" in f["valor"]
				for f in estado["filtros_activos"]
			)
		)
		self.assertEqual(
			estado["ultima_consulta"]["pregunta"],
			"piezas de Nissan por taller en septiembre",
		)
		publico = estado_conversacional.publico(estado)
		self.assertIn("Medida: piezas", publico["resumen"])
		self.assertIn("Período: septiembre", publico["resumen"])

	def test_parche_valida_aplica_y_rechaza_desconocidos(self):
		previo = estado_conversacional.desde_contexto(_contexto_previo())
		parche = {
			"dimensiones_activas": ["plaza"],
			"periodo": {
				"tipo": "mes", "texto": "octubre",
				"desde": "2026-10-01 00:00:00", "hasta": "2026-10-31 23:59:59",
			},
		}
		res = estado_conversacional.parchear(previo, parche)
		self.assertTrue(res["aplicado"], res)
		self.assertFalse(res["requiere_aclaracion"])
		self.assertEqual(res["estado"]["dimensiones_activas"], ["id_plaza"])
		self.assertEqual(res["estado"]["periodo"]["texto"], "octubre")
		self.assertEqual(
			[c["tipo"] for c in res["conflictos"]], ["cambio_periodo"]
		)

		mal = estado_conversacional.parchear(previo, {"inventado": 1})
		self.assertFalse(mal["aplicado"])
		self.assertTrue(mal["errores"])
		self.assertEqual(mal["estado"]["medida_activa"], "piezas")

	def test_detecta_cambio_medida_incompatible_y_filtros_contradictorios(self):
		previo = estado_conversacional.desde_contexto(_contexto_previo())
		nuevo = estado_conversacional.parchear(
			previo,
			{
				"medida_activa": "no_recolectadas",
				"filtros_activos": [
					{"campo": "id_estatus", "valor": ["100"], "operador": "incluir"},
					{"campo": "marca", "valor": ["nissan"], "operador": "excluir"},
				],
			},
		)
		self.assertTrue(nuevo["requiere_aclaracion"])
		tipos = {c["tipo"] for c in nuevo["conflictos"]}
		self.assertIn("cambio_medida_incompatible", tipos)

		contradictorio = estado_conversacional.desde_contexto(_contexto_previo())
		contradictorio["filtros_activos"] = [
			{"campo": "marca", "valor": ["nissan"], "operador": "incluir"},
			{"campo": "marca", "valor": ["nissan"], "operador": "excluir"},
		]
		conflictos = estado_conversacional.detectar_conflictos(
			previo, contradictorio
		)
		self.assertIn(
			"filtros_contradictorios", {c["tipo"] for c in conflictos}
		)

		nuevo_estado = estado_conversacional.parchear(
			previo,
			{
				"medida_activa": "no_recolectadas",
				"filtros_activos": [
					{"campo": "id_estatus", "valor": ["100"], "operador": "incluir"}
				],
			},
		)
		self.assertTrue(nuevo_estado["requiere_aclaracion"])
		self.assertIn(
			"cambio_medida_incompatible",
			{c["tipo"] for c in nuevo_estado["conflictos"]},
		)


class TestEstadoEnAskFase9(FrappeTestCase):
	def test_ask_expone_y_guarda_estado_conversacional(self):
		frappe.set_user("Administrator")
		self.addCleanup(frappe.set_user, "Administrator")
		spec = _spec()
		info = {
			"proveedor": "falso", "modelo": "m", "tokens_entrada": 1,
			"tokens_salida": 1, "latencia_ms": 1, "costo_estimado_usd": 0.0,
			"es_fallback": False, "motivo_fallback": "",
		}
		with patch.object(api, "_spec_sin_modelo", return_value=None), \
			patch.object(api, "_aclaracion_necesaria", return_value=None), \
			patch.object(api, "generate_spec", return_value=(spec, info)), \
			patch.object(
				api, "ejecutar",
				return_value={"columnas": ["Taller", "Piezas"], "filas": [["A", 5]], "cobertura": {}},
			), \
			patch.object(api, "explain", return_value=("Listo.", dict(info))), \
			patch.object(api, "_analisis_completo", return_value=None):
			res = api.ask(
				"piezas de la marca Nissan por taller en septiembre",
				universo="TODAS",
			)
		self.assertTrue(res.get("ok"), res)
		estado = res.get("estado_conversacional")
		self.assertIsInstance(estado, dict)
		self.assertIn(estado.get("medida_activa"), ("piezas", "ingresadas"))
		self.assertTrue(estado.get("dimensiones_activas"))
		self.assertTrue(estado.get("resumen"))
		self.assertIn("estado_conversacional", res["metodologia"])
		fila = frappe.get_doc("IA Mensaje", res["mensaje_id"])
		datos = json.loads(fila.datos_json)
		self.assertIn("estado_conversacional", datos["contexto"])


class TestObservabilidadFase10(FrappeTestCase):
	def setUp(self):
		self._limpiar()
		frappe.flags.ia_observabilidad = True
		self.addCleanup(setattr, frappe.flags, "ia_observabilidad", False)
		self.addCleanup(self._limpiar)
		frappe.set_user("Administrator")
		self.addCleanup(frappe.set_user, "Administrator")

	def _limpiar(self):
		for nombre in frappe.get_all(
			"IA Evento Observabilidad",
			filters={"pregunta": ["like", f"%{MARCA}%"]},
			pluck="name",
		):
			frappe.delete_doc(
				"IA Evento Observabilidad", nombre, force=True, ignore_permissions=True
			)

	def test_cobertura_retriever_indica_faltantes(self):
		des = descomposicion.descomponer(
			"cuántas piezas no han sido recolectadas por taller en Yucatán"
		)
		rec = recuperador_semantico.recuperar(
			"cuántas piezas no han sido recolectadas por taller",
			valores_catalogo={"estadolocalidad": ["Yucatán"]},
		)
		cob = recuperador_semantico.cobertura(rec, des)
		self.assertIn("pct", cob)
		self.assertIn("metricas_esperadas", cob)
		self.assertIn("dimensiones_esperadas", cob)
		self.assertLessEqual(cob["pct"], 100.0)
		self.assertTrue(cob["metricas_esperadas"] or cob["dimensiones_esperadas"])
		# Cobertura completa si se entrega la dimensión y métrica recuperadas.
		rec_ok = recuperador_semantico.recuperar(
			"no recolectadas por taller",
			valores_catalogo={"estadolocalidad": ["Yucatán"]},
		)
		des_ok = {"medida": "no_recolectadas", "agrupacion": ["taller"], "filtros": []}
		self.assertEqual(
			recuperador_semantico.cobertura(rec_ok, des_ok)["pct"], 100.0
		)

	def test_traza_decision_y_evento_enriquecido(self):
		des = descomposicion.descomponer(
			"cuántas piezas no han sido recolectadas por taller"
		)
		interp = interpretacion.normalizar(
			{
				"pregunta_interpretada": "piezas no recolectadas por taller",
				"intencion": "conteo_agrupado",
				"medida": "no_recolectadas",
				"dimensiones": ["taller"],
				"agrupacion": ["taller"],
				"periodo": {"tipo": "mes", "texto": "septiembre"},
				"filtros": [],
			}
		)
		interp["seleccion"] = {
			"accion": "ejecutar",
			"elegido": {"etiqueta": "No recolectadas por taller", "regla": "agente"},
			"alternativas": [
				{"etiqueta": "Alternativa", "puntuacion": 70}
			],
		}
		estado = estado_conversacional.desde_contexto(_contexto_previo())
		traza = api._traza_decision_turno(
			descomposicion=des,
			interpretacion=interp,
			contrato_info={"cumple": True, "reparado": False},
			resultado_contrato={
				"invariantes": {"cumple": True, "violaciones": []}
			},
			estado=estado,
			info={"recuperacion": {"metricas": ["no_recolectadas"]}},
		)
		for clave in (
			"esqueleto", "descomposicion", "recuperacion", "candidatos",
			"opcion_elegida", "contrato", "invariantes", "reparaciones",
			"aclaracion", "estado_conversacional",
		):
			self.assertIn(clave, traza)
		self.assertEqual(traza["esqueleto"]["medida"], "no_recolectadas")
		self.assertEqual(
			traza["opcion_elegida"]["etiqueta"], "No recolectadas por taller"
		)
		with patch.object(observabilidad, "registrar_evento") as evento:
			api._registrar_traza_orquestacion(
				orquestacion.TrazaOrquestacion("cid-traza"),
				pregunta=f"{MARCA} traza",
				consulta_id="cid-traza",
				decision=traza,
			)
		self.assertTrue(evento.called)
		detalle = evento.call_args.kwargs.get("detalle") or {}
		self.assertIn("decision", detalle)

	def test_tasas_cobertura_aclaracion_reparaciones_y_alertas(self):
		eventos = (
			(
				"contexto_recuperado",
				{"cobertura": {"pct": 50.0, "faltantes": ["dimension:taller"]}},
			),
			("aclaracion_emitida", {"tipos": ["medida_multiple"], "opciones": ["a", "b"]}),
			("aclaracion_aceptada", {"modo": "Aclaración"}),
			("desacuerdo_interpretacion", {"medida_esperada": "no_recolectadas"}),
			("contrato_reparado", {"faltantes_previos": ["filtro:marca"]}),
			("estado_conflicto", {"conflictos": [{"tipo": "cambio_periodo"}]}),
		)
		for indice, (tipo, detalle) in enumerate(eventos):
			observabilidad.registrar_evento(
				tipo,
				severidad="Info",
				pregunta=f"{MARCA} tasa {tipo}",
				consulta_id=f"{MARCA}cid-{indice}",
				operacion="test",
				detalle=detalle,
				cuando=FECHA + datetime.timedelta(minutes=indice),
			)
		resumen = observabilidad.resumir_periodo(
			FECHA - datetime.timedelta(hours=1),
			FECHA + datetime.timedelta(hours=1),
		)
		self.assertEqual(resumen["retriever_cobertura_pct"], 50.0)
		self.assertEqual(resumen["retriever_eventos"], 1)
		self.assertEqual(resumen["aclaracion_aceptada_pct"], 100.0)
		self.assertEqual(resumen["conflictos_estado"], 1)
		self.assertGreaterEqual(resumen["tasa_reparacion_contrato_pct"], 0)
		self.assertIn("retriever", resumen["tasas_categoria"])
		alertas = observabilidad.evaluar_alertas(
			resumen,
			{
				"umbral_spec_rechazada": 99,
				"umbral_fallos": 99,
				"umbral_fallback_pct": 99,
				"umbral_ambiguedad_pct": 99,
				"umbral_aclaracion_aceptada_pct": 101,
				"umbral_catalogo_pct": 99,
				"umbral_contrato_pct": 99,
				"umbral_reparacion_contrato_pct": 1,
				"umbral_interpretacion_pct": 99,
				"umbral_desacuerdo_pct": 1,
				"umbral_ejecucion_pct": 99,
				"umbral_retriever_cobertura_pct": 80,
			},
		)
		codigos = {a["codigo"] for a in alertas}
		self.assertIn("retriever_cobertura_baja", codigos)
		self.assertIn("aclaracion_aceptada_baja", codigos)
		self.assertIn("reparacion_contrato_alta", codigos)

	def test_exporta_dataset_para_futuro_clasificador(self):
		observabilidad.registrar_evento(
			"orquestacion_etapas",
			severidad="Info",
			pregunta=f"{MARCA} dataset",
			consulta_id=f"{MARCA}dataset",
			operacion="ask",
			detalle={
				"decision": {
					"esqueleto": {"medida": "piezas"},
					"recuperacion": {"metricas": ["piezas"]},
					"candidatos": [{"etiqueta": "A"}],
					"opcion_elegida": {"etiqueta": "A"},
					"aclaracion": {"elegida": None},
				}
			},
			cuando=FECHA,
		)
		res = observabilidad.exportar_dataset_clasificador(limite=500)
		self.assertTrue(res["ok"])
		self.assertTrue(res["filas"])
		fila = next(
			f for f in res["filas"] if f.get("consulta_id") == f"{MARCA}dataset"
		)
		self.assertEqual(fila["pregunta"], f"{MARCA} dataset")
		self.assertEqual(fila["esqueleto"]["medida"], "piezas")
		self.assertEqual(fila["opcion_elegida"]["etiqueta"], "A")
