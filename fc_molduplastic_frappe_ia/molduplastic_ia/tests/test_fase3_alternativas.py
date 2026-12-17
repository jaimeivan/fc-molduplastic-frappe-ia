"""Fase 3: selector/ranking de candidatos e integración híbrida (2026-12-16).

Pruebas de `api._elegir_interpretacion` y del flujo `ask` híbrido: si hay una
lectura clara se ejecuta; si hay ambigüedad material o empate entre lecturas
distintas se pide aclaración con chips sin consultar la base; el chip elegido
no vuelve a preguntar y la decisión queda en la interpretación guardada.
"""

import copy
from unittest.mock import patch

import frappe
from frappe.tests.utils import FrappeTestCase

from fc_molduplastic_frappe_ia.molduplastic_ia import api, interpretacion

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
	return interpretacion.normalizar(base)


def _spec():
	return {
		"doctype": "Pieza",
		"fields": [],
		"filters": {"fecha_hora_carga": ["between", "2026-09-01", "2026-09-30"]},
		"aggregations": [{"func": "count", "field": "*", "alias": "piezas"}],
		"group_by": [],
		"order_by": [],
		"limit": 1,
		"render_chart": None,
		"out_of_scope": False,
	}


class TestElegirInterpretacion(FrappeTestCase):
	def _candidatos_y_descomposicion(self, pregunta):
		det = api._pregunta_det(pregunta)
		with patch.object(api, "_aclaracion_necesaria", return_value=None):
			descomposicion = api._descomposicion_semantica(det)
			candidatos = api._candidatos_deterministas(
				det, descomposicion=descomposicion
			)
		return candidatos, descomposicion

	def test_entrega_pide_aclaracion_con_dos_opciones(self):
		pregunta = "¿Cuáles son las 5 plazas con menor entrega de piezas en septiembre?"
		candidatos, descomposicion = self._candidatos_y_descomposicion(pregunta)
		decision = api._elegir_interpretacion(
			candidatos,
			descomposicion["evidencia"],
			descomposicion=descomposicion,
			pregunta=pregunta,
		)
		self.assertEqual(decision["accion"], "aclarar")
		self.assertIsNone(decision["elegido"])
		opciones = decision["aclaracion"]["opciones"]
		self.assertGreaterEqual(len(opciones), 2)
		self.assertTrue(any("Efectividad de recolección" in o for o in opciones))
		self.assertTrue(any("Piezas recolectadas" in o for o in opciones))

	def test_vehiculos_pide_aclaracion_entre_tres_dimensiones(self):
		pregunta = "¿Qué vehículos tienen más siniestros?"
		candidatos, descomposicion = self._candidatos_y_descomposicion(pregunta)
		decision = api._elegir_interpretacion(
			candidatos,
			descomposicion["evidencia"],
			descomposicion=descomposicion,
			pregunta=pregunta,
		)
		self.assertEqual(decision["accion"], "aclarar")
		opciones = decision["aclaracion"]["opciones"]
		self.assertEqual(len(opciones), 3)
		self.assertTrue(any("Submarca (tipo)" in o for o in opciones))
		self.assertTrue(any("Marca" in o for o in opciones))
		self.assertTrue(any("Año modelo" in o for o in opciones))

	def test_lectura_unica_ejecuta(self):
		pregunta = "piezas de la marca Nissan en septiembre"
		candidatos, descomposicion = self._candidatos_y_descomposicion(pregunta)
		decision = api._elegir_interpretacion(
			candidatos,
			descomposicion["evidencia"],
			descomposicion=descomposicion,
			pregunta=pregunta,
		)
		self.assertEqual(decision["accion"], "ejecutar")
		self.assertIsNotNone(decision["elegido"])
		self.assertEqual(
			decision["elegido"]["interpretacion"]["medida"], "piezas"
		)

	def test_la_evidencia_determinista_desempata(self):
		evidencia = [
			{"componente": "medida", "valor": "efectividad", "regla": "x"},
			{"componente": "agrupacion", "valor": ["taller"], "regla": "x"},
			{"componente": "periodo", "valor": {"tipo": "mes", "texto": "septiembre"}, "regla": "x"},
		]
		buena = _interp(
			pregunta_interpretada="efectividad por taller en septiembre",
			medida="efectividad",
			intencion="efectividad",
			agrupacion=["taller"],
			periodo={"tipo": "mes", "texto": "septiembre"},
		)
		mala = _interp(
			pregunta_interpretada="piezas por marca en 2026",
			medida="piezas",
			intencion="conteo",
			agrupacion=["marca"],
			periodo={"tipo": "anio", "texto": "2026"},
		)
		candidatos = [
			{
				"origen": "agente",
				"regla": "alternativa del agente",
				"prioridad": 90,
				"etiqueta": "Buena",
				"interpretacion": buena,
				"valido": True,
			},
			{
				"origen": "agente",
				"regla": "alternativa del agente",
				"prioridad": 90,
				"etiqueta": "Mala",
				"interpretacion": mala,
				"valido": True,
			},
		]
		decision = api._elegir_interpretacion(
			candidatos, evidencia, descomposicion={"ambiguedades": []}, pregunta="x"
		)
		self.assertEqual(decision["accion"], "ejecutar")
		self.assertEqual(decision["elegido"]["etiqueta"], "Buena")

	def test_empate_de_lecturas_distintas_pide_aclaracion(self):
		candidatos = [
			{
				"origen": "agente",
				"regla": "alternativa del agente",
				"prioridad": 90,
				"etiqueta": "Piezas",
				"interpretacion": _interp(pregunta_interpretada="¿cuántas piezas?", medida="piezas", intencion="conteo"),
				"valido": True,
			},
			{
				"origen": "agente",
				"regla": "alternativa del agente",
				"prioridad": 90,
				"etiqueta": "Recolectadas",
				"interpretacion": _interp(pregunta_interpretada="¿cuántas recolectadas?", medida="recolectadas", intencion="conteo"),
				"valido": True,
			},
		]
		decision = api._elegir_interpretacion(candidatos, [], descomposicion=None, pregunta="¿cuántas piezas?")
		self.assertEqual(decision["accion"], "aclarar")
		self.assertGreaterEqual(len(decision["aclaracion"]["opciones"]), 2)

	def test_sin_candidatos_devuelve_sin_candidatos(self):
		decision = api._elegir_interpretacion([], [])
		self.assertEqual(decision["accion"], "sin_candidatos")
		self.assertIsNone(decision["elegido"])


class TestAskHibridoFase3(FrappeTestCase):
	def setUp(self):
		frappe.set_user("Administrator")

	def _ask(self, pregunta, interp, spec=None, sugerencia_modo=None):
		info = dict(INFO)
		info["interpretacion"] = interp
		spec = copy.deepcopy(spec or _spec())
		with patch.object(api, "_spec_sin_modelo", return_value=None), \
			patch.object(api, "_aclaracion_necesaria", return_value=None), \
			patch.object(api, "generate_spec", return_value=(spec, info)), \
			patch.object(
				api, "ejecutar",
				return_value={"columnas": ["siniestros"], "filas": [[10]], "cobertura": {}},
			) as ejecutar, \
			patch.object(api, "explain", return_value=("Listo.", dict(INFO))), \
			patch.object(api, "_analisis_completo", return_value=None):
			res = api.ask(
				pregunta, universo="TODAS", sugerencia_modo=sugerencia_modo
			)
		return res, ejecutar

	def test_pregunta_ambigua_pide_aclaracion_sin_consultar(self):
		pregunta = "¿Qué vehículos tienen más siniestros?"
		interp = _interp(
			pregunta_interpretada=pregunta,
			medida="siniestros",
			intencion="conteo",
			dimensiones=["submarca"],
			agrupacion=["submarca"],
			periodo={"tipo": "seleccion", "texto": ""},
			orden="desc",
		)
		res, ejecutar = self._ask(pregunta, interp)
		self.assertTrue(res.get("ok"), res)
		self.assertEqual(res.get("sugerencias_modo"), "Aclaración")
		self.assertGreaterEqual(len(res.get("preguntas_sugeridas") or []), 2)
		ejecutar.assert_not_called()

	def test_el_chip_de_aclaracion_no_vuelve_a_preguntar_y_ejecuta(self):
		pregunta = "¿Qué vehículos tienen más siniestros?"
		interp = _interp(
			pregunta_interpretada=pregunta,
			medida="siniestros",
			intencion="conteo",
			dimensiones=["submarca"],
			agrupacion=["submarca"],
			periodo={"tipo": "seleccion", "texto": ""},
			orden="desc",
		)
		res, ejecutar = self._ask(
			pregunta, interp, sugerencia_modo="Aclaración"
		)
		self.assertTrue(res.get("ok"), res)
		self.assertNotEqual(res.get("sugerencias_modo"), "Aclaración")
		ejecutar.assert_called()

	def test_la_decision_queda_en_la_interpretacion(self):
		pregunta = "¿cuántas piezas de la marca Nissan en septiembre?"
		interp = _interp(
			pregunta_interpretada=pregunta,
			medida="piezas",
			intencion="conteo",
			periodo={"tipo": "mes", "texto": "septiembre"},
		)
		res, ejecutar = self._ask(pregunta, interp)
		self.assertTrue(res.get("ok"), res)
		ejecutar.assert_called()
		seleccion = (res.get("interpretacion") or {}).get("seleccion")
		self.assertIsInstance(seleccion, dict)
		self.assertEqual(seleccion.get("accion"), "ejecutar")
		self.assertIsNotNone(seleccion.get("elegido"))
