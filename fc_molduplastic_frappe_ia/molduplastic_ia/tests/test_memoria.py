"""Fase 3: memoria estructurada y resumen incremental (2026-12-21)."""

import copy
import json
from unittest.mock import patch

import frappe
from frappe.tests.utils import FrappeTestCase

from fc_molduplastic_frappe_ia.molduplastic_ia import (
	agente,
	api,
	interpretacion,
	llm_factory,
	memoria,
)

INFO = {
	"proveedor": "falso",
	"modelo": "modelo-falso",
	"tokens_entrada": 10,
	"tokens_salida": 20,
	"latencia_ms": 100,
	"costo_estimado_usd": 0.0,
	"es_fallback": False,
	"motivo_fallback": "",
}


class _CacheFalsa:
	def __init__(self):
		self.datos = {}

	def get_value(self, clave):
		return copy.deepcopy(self.datos.get(clave))

	def set_value(self, clave, valor, expires_in_sec=None):
		self.datos[clave] = copy.deepcopy(valor)


def _turno(n):
	return {
		"pregunta": f"pregunta {n}",
		"respuesta": f"| col | valor |\n|---|---|\n| a | {n} |\nRespuesta {n} con detalle",
	}


class TestResumenMemoria(FrappeTestCase):
	def test_resumen_puro_toma_solo_turnos_viejos_y_limpia_tablas(self):
		turnos = [_turno(i) for i in range(1, 6)]
		resumen = memoria.construir_resumen(turnos, recientes=2)
		self.assertEqual(resumen["total_turnos"], 5)
		self.assertEqual(resumen["resumidos"], 3)
		self.assertEqual(len(resumen["lineas"]), 3)
		texto = resumen["texto"]
		self.assertIn("T1:", texto)
		self.assertIn("T3:", texto)
		self.assertNotIn("T4:", texto)
		self.assertNotIn("T5:", texto)
		self.assertNotIn("| col |", texto)
		self.assertIn("Respuesta 1 con detalle", texto)

	def test_resumen_omite_lineas_viejas_si_excede_el_tope(self):
		turnos = [_turno(i) for i in range(1, 8)]
		resumen = memoria.construir_resumen(turnos, recientes=0, max_lineas=3)
		self.assertEqual(len(resumen["lineas"]), 3)
		self.assertEqual(resumen["omitidos"], 4)
		self.assertIn("Se omitieron 4 turnos", resumen["texto"])
		self.assertIn("T7:", resumen["texto"])
		self.assertNotIn("T4:", resumen["texto"])

	def test_resumen_incremental_solo_agrega_el_turno_que_sale_de_la_ventana(self):
		cache = _CacheFalsa()
		turnos = [_turno(i) for i in range(1, 6)]

		def fake_cache():
			return cache

		with patch.object(memoria.frappe, "cache", side_effect=fake_cache), \
			patch.object(memoria, "_turnos_de_conversacion", return_value=turnos):
			primero = memoria.resumen_incremental("conv-1", "Administrator", recientes=3)
			self.assertEqual(primero["resumidos"], 2)
			self.assertIn("T2:", primero["texto"])
			self.assertNotIn("T3:", primero["texto"])
			guardado = cache.get_value(memoria._clave_cache("conv-1"))
			self.assertEqual(guardado["cubiertos"], 2)

			turnos.append(_turno(6))
			segundo = memoria.resumen_incremental("conv-1", "Administrator", recientes=3)
		self.assertEqual(segundo["resumidos"], 3)
		self.assertIn("T3:", segundo["texto"])
		self.assertNotIn("T4:", segundo["texto"])
		self.assertEqual(len(segundo["lineas"]), 3)

	def test_resumen_incremental_recalcula_si_la_conversacion_se_acorta(self):
		cache = _CacheFalsa()
		turnos = [_turno(i) for i in range(1, 8)]
		with patch.object(memoria.frappe, "cache", return_value=cache), \
			patch.object(memoria, "_turnos_de_conversacion", return_value=turnos):
			primero = memoria.resumen_incremental("conv-2", "Administrator", recientes=2)
			self.assertEqual(primero["resumidos"], 5)
			turnos[:] = [_turno(i) for i in range(1, 5)]
			segundo = memoria.resumen_incremental("conv-2", "Administrator", recientes=2)
		self.assertEqual(segundo["resumidos"], 2)
		self.assertNotIn("T3:", segundo["texto"])

	def test_bloque_resumen_prohibe_reutilizar_cifras(self):
		self.assertEqual(llm_factory._bloque_resumen(""), "")
		bloque = llm_factory._bloque_resumen("- T1: P: algo → R: otra cosa")
		self.assertIn("NO reutilices las cifras", bloque)
		self.assertIn("T1", bloque)

	def test_mensajes_iniciales_del_agente_incluyen_resumen(self):
		mensajes = agente._mensajes_iniciales(
			"¿y por taller?",
			"SISTEMA",
			[],
			None,
			None,
			resumen_conversacion="- T1: P: algo → R: resumen",
		)
		contenidos = " ".join(m.get("content") or "" for m in mensajes)
		self.assertIn("Resumen de turnos anteriores", contenidos)
		self.assertIn("NO reutilices las cifras", contenidos)


def _spec():
	return {
		"doctype": "Pieza",
		"fields": [],
		"filters": {"fecha_hora_carga": ["between", "2026-09-01", "2026-09-30"]},
		"aggregations": [{"func": "count", "field": "*", "alias": "piezas", "filtros": {}}],
		"group_by": [],
		"order_by": [],
		"limit": 1,
		"render_chart": None,
		"out_of_scope": False,
	}


def _interp(**cambios):
	base = {
		"alcance": "consulta",
		"pregunta_interpretada": "¿cuántas piezas ingresaron en septiembre?",
		"intencion": "conteo",
		"medida": "piezas",
		"dimensiones": [],
		"filtros": [],
		"periodo": {"tipo": "mes", "texto": "septiembre"},
		"agrupacion": [],
		"comparacion": None,
		"aclaracion": None,
	}
	base.update(cambios)
	return base


def _resultado_marca():
	return {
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
		"cobertura": {"universo": 18, "campos": {}},
	}


def _resultado_taller():
	return {
		"columnas": [
			"taller_asignado",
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
			["CELLINI", 12, 6, 1, 2, 2, 4, 1, 0, 2, 0],
			["CRASH AUTOMOTRIZ", 9, 3, 0, 1, 1, 5, 0, 0, 0, 0],
		],
		"cobertura": {"universo": 21, "campos": {}},
	}


class TestContextoEstructuradoYMemoria(FrappeTestCase):
	def setUp(self):
		frappe.set_user("Administrator")
		self.addCleanup(frappe.set_user, "Administrator")

	def _ask_normal(self, pregunta, resultado, conversacion=None, **extra):
		kwargs = {
			"conversacion": conversacion,
			"universo": "TODAS",
		}
		kwargs.update(extra)
		with patch.object(api, "_aclaracion_necesaria", return_value=None), \
			patch.object(api, "ejecutar", return_value=resultado), \
			patch.object(api, "explain", return_value=("Listo.", dict(INFO))), \
			patch.object(api, "_analisis_completo", return_value=None), \
			patch.object(api, "_frescura_metodologia", return_value={}):
			return api.ask(pregunta, **kwargs)

	def test_guardar_interpretacion_supuestos_dimensiones_y_consultas_en_contexto(self):
		datos_agente = {
			"canal": "datos",
			"spec": _spec(),
			"interpretacion": interpretacion.normalizar(
				_interp(
					pregunta_interpretada="¿cuántas piezas de la marca Nissan en septiembre?",
					filtros=[{"concepto": "marca", "valor": "Nissan"}],
					agrupacion=["taller"],
					supuestos=["Interpreté 'entrega' como recolección"],
				)
			),
		}
		info = dict(INFO)
		info["interpretacion"] = datos_agente["interpretacion"]
		with patch.object(api, "_modo_agente_habilitado", return_value=True), \
			patch.object(api._agente, "ejecutar", return_value=(datos_agente, info)), \
			patch.object(api, "generate_spec"), \
			patch.object(api, "_spec_sin_modelo"), \
			patch.object(
				api, "ejecutar",
				return_value={"columnas": ["piezas"], "filas": [[1]], "cobertura": {}},
			), \
			patch.object(api, "explain", return_value=("Listo.", dict(info))), \
			patch.object(api, "_analisis_completo", return_value=None), \
			patch.object(api, "_registrar_pregunta_no_entendida"):
			res = api.ask("¿cuántas piezas de la marca Nissan en septiembre?",
				universo="TODAS")
		self.assertTrue(res.get("ok"), res)
		fila = frappe.get_doc("IA Mensaje", res["mensaje_id"])
		datos = json.loads(fila.datos_json)
		ctx = datos.get("contexto") or {}
		self.assertEqual(
			ctx.get("interpretacion", {}).get("medida"), "piezas"
		)
		self.assertIn("marca", [f.get("campo") for f in ctx["filtros"]])
		self.assertIn("taller", ctx.get("dimensiones") or [])
		self.assertIn(
			"Interpreté 'entrega' como recolección", ctx.get("supuestos") or []
		)
		self.assertTrue(str(ctx.get("periodo", {}).get("desde", "")).startswith("2026-09-01"))
		self.assertEqual(ctx.get("universo"), "Todas las aseguradoras")
		self.assertTrue(ctx.get("spec"))
		ctx_recuperado = api._contexto_ultimo_turno(res["conversacion"], "Administrator")
		herramienta = agente.herramienta_contexto_conversacion(
			agente.ContextoAgente("y por taller?", user="Administrator",
				contexto_previo=ctx_recuperado, max_consultas=1, max_pasos=2,
				presupuesto_seg=30, max_tokens=1000)
		)
		self.assertTrue(herramienta["ok"])
		resumen = herramienta["contexto"]
		self.assertIn("interpretacion", resumen)
		self.assertIn("dimensiones", resumen)
		self.assertIn("supuestos", resumen)
		self.assertIn("periodo", resumen)
		self.assertIn("filtros", resumen)
		self.assertIn("spec", resumen)
		self.assertEqual(resumen["interpretacion"]["medida"], "piezas")

	def test_seguimiento_conserva_contexto_tras_turno_de_ayuda(self):
		primero = self._ask_normal("resumen por marca en septiembre", _resultado_marca())
		ayuda = self._ask_normal("¿qué es un CDR?", None, conversacion=primero["conversacion"])
		self.assertTrue(ayuda.get("ok"), ayuda)
		with patch.object(api, "_aclaracion_necesaria", return_value=None), \
			patch.object(api, "ejecutar", return_value=_resultado_taller()) as ejecutar, \
			patch.object(api, "explain", return_value=("Listo.", dict(INFO))), \
			patch.object(api, "_analisis_completo", return_value=None), \
			patch.object(api, "_frescura_metodologia", return_value={}):
			seg = api.ask(
				"¿Y por taller?",
				conversacion=primero["conversacion"],
				universo="TODAS",
			)
		self.assertTrue(seg.get("ok"), seg)
		self.assertEqual(seg.get("seguimiento", {}).get("tipo"), "datos")
		self.assertEqual(
			seg.get("seguimiento", {}).get("base_mensaje_id"), primero["mensaje_id"]
		)
		spec_ejecutado = ejecutar.call_args.args[0]
		self.assertEqual(spec_ejecutado.get("group_by"), ["taller_asignado"])
		self.assertEqual(
			seg.get("columnas"),
			["Taller", "Ingresadas", "Recolectadas", "No recolectadas", "Pendientes"],
		)

	def test_resumen_largo_se_pasa_al_agente(self):
		primero = self._ask_normal("resumen por marca en septiembre", _resultado_marca())
		datos_agente = {
			"canal": "datos",
			"spec": _spec(),
			"interpretacion": interpretacion.normalizar(_interp()),
		}
		info = dict(INFO)
		info["interpretacion"] = datos_agente["interpretacion"]
		with patch.object(api, "_modo_agente_habilitado", return_value=True), \
			patch.object(api._agente, "ejecutar", return_value=(datos_agente, info)) as ejecutar_agente, \
			patch.object(api._memoria, "texto_resumen", return_value="RESUMEN LARGO X"), \
			patch.object(api, "generate_spec"), \
			patch.object(api, "_spec_sin_modelo"), \
			patch.object(
				api, "ejecutar",
				return_value={"columnas": ["piezas"], "filas": [[1]], "cobertura": {}},
			), \
			patch.object(api, "explain", return_value=("Listo.", dict(info))), \
			patch.object(api, "_analisis_completo", return_value=None), \
			patch.object(api, "_registrar_pregunta_no_entendida"):
			res = api.ask(
				"¿y por taller?",
				conversacion=primero["conversacion"],
				universo="TODAS",
			)
		self.assertTrue(res.get("ok"), res)
		self.assertEqual(
			ejecutar_agente.call_args.kwargs.get("resumen_conversacion"),
			"RESUMEN LARGO X",
		)
		self.assertEqual(
			ejecutar_agente.call_args.kwargs.get("contexto_previo", {}).get("pregunta"),
			"resumen por marca en septiembre",
		)
