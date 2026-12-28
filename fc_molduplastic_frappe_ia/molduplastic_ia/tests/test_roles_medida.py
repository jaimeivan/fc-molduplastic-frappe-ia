"""Desambiguación de roles entre medida, clasificador de conteo y filtro.

Regresión del reporte del dueño:
“Cuantos faros no han sido recolectados en el estado de yucatan” se quedaba en
una aclaración de “combina piezas y no recolectadas” porque `faros` coincidía
con el patrón de piezas y se contaba como una segunda medida `total`.
"""

from unittest.mock import patch

import frappe
from frappe.tests.utils import FrappeTestCase

from fc_molduplastic_frappe_ia.molduplastic_ia import api, reglas, roles_semanticos, query_executor

USUARIO_GNP = "pruebas.gnp@molduplastic.test"

INFO = {
	"proveedor": "DeepSeek", "modelo": "deepseek-chat", "prompt": "p",
	"respuesta": "r", "tokens_entrada": 10, "tokens_salida": 20,
	"latencia_ms": 100, "costo_estimado_usd": 0.0, "es_fallback": False,
	"motivo_fallback": "",
}


class TestRolesMedida(FrappeTestCase):
	def test_faros_no_recolectados_es_una_medida_y_un_filtro(self):
		pregunta = (
			"Cuantos faros no han sido recolectados en el estado de yucatan"
		)
		pregunta_det = api._pregunta_det(pregunta)
		self.assertEqual(reglas.medidas_mezcla(pregunta_det), ["no_recolectadas"])
		self.assertIsNone(api._aclaracion_poco_especifica(pregunta_det))
		des = api._descomposicion_semantica(pregunta_det)
		self.assertEqual(des["medida"], "no_recolectadas")
		conceptos = {f["concepto"]: f["valor"] for f in des["filtros"]}
		self.assertEqual(conceptos.get("estado"), "Yucatán")
		self.assertIn(conceptos.get("parte"), ("FARO", "FAROS"))

	def test_piezas_no_recolectadas_tampoco_se_convierte_en_total(self):
		pregunta = (
			"cuantas piezas no han sido recolectadas por taller en septiembre"
		)
		pregunta_det = api._pregunta_det(pregunta)
		self.assertEqual(reglas.medidas_mezcla(pregunta_det), ["no_recolectadas"])
		self.assertIsNone(api._aclaracion_poco_especifica(pregunta_det))

	def test_umbral_de_piezas_no_es_medida(self):
		for pregunta in (
			"efectividad por taller con al menos 500 piezas",
			"efectividad por taller y al menos 500 piezas",
			"efectividad por taller con 100 piezas o más",
		):
			pregunta_det = api._pregunta_det(pregunta)
			self.assertEqual(reglas.medidas_mezcla(pregunta_det), ["efectividad"], pregunta)
			self.assertIsNone(api._aclaracion_poco_especifica(pregunta_det), pregunta)

	def test_roles_tipados_y_equivalencia_singular_plural(self):
		pregunta = "Cuantos faros no han sido recolectados en el estado de yucatan"
		analisis = roles_semanticos.analizar(api._pregunta_det(pregunta))
		self.assertEqual(analisis["medida_efectiva"], "no_recolectadas")
		self.assertFalse(analisis["requiere_aclaracion"])
		self.assertTrue(analisis["tiene_clasificador_parte"])
		self.assertEqual(
			[rol["rol"] for rol in analisis["roles"]],
			["medida", "clasificador"],
		)
		self.assertEqual(
			roles_semanticos.variantes_parte_pieza("FARO"), ["FARO", "FAROS"]
		)
		self.assertEqual(
			roles_semanticos.variantes_parte_pieza("LLANTAS"),
			["LLANTA", "LLANTAS"],
		)
		self.assertEqual(
			roles_semanticos.variantes_parte_pieza("MOTORES"),
			["MOTOR", "MOTORES"],
		)
		self.assertEqual(
			roles_semanticos.variantes_parte_pieza("LUCES"), ["LUZ", "LUCES"]
		)
		des = api._descomposicion_semantica(api._pregunta_det(pregunta))
		self.assertEqual(des["roles"]["medida_efectiva"], "no_recolectadas")
		self.assertFalse(des["roles"]["requiere_aclaracion"])

	def test_ejecutor_amplia_parte_pieza_a_singular_y_plural(self):
		condicion = query_executor._condicion_simple(
			"tabPieza", "parte_pieza", ["=", "FARO"]
		)
		self.assertIn("IN (%s, %s)", condicion)
		self.assertEqual(
			sorted(query_executor._params_de(["=", "FARO"], "parte_pieza")),
			["FARO", "FAROS"],
		)
		# Otros campos no se tocan.
		self.assertEqual(
			query_executor._params_de(["=", "Nissan"], "marca"), ["Nissan"]
		)

	def test_mezcla_real_y_orden_se_conservan(self):
		mezcla = (
			"muestrame informacion por estado,efectividad,recolectadas,"
			"no recolectadas,siniestros,total"
		)
		self.assertEqual(
			reglas.medidas_mezcla(api._pregunta_det(mezcla)),
			["efectividad", "recolectadas", "no_recolectadas", "siniestros", "total"],
		)
		self.assertTrue(api._pide_mezcla_medidas(api._pregunta_det(mezcla)))

		agrega = "efectividad por region y agrega el total de piezas y de siniestros"
		self.assertTrue(api._pide_mezcla_medidas(api._pregunta_det(agrega)))

		mixta = "recolectadas y siniestros por estado"
		self.assertEqual(
			reglas.medidas_mezcla(api._pregunta_det(mixta)),
			["recolectadas", "siniestros"],
		)
		self.assertTrue(api._pide_mezcla_medidas(api._pregunta_det(mixta)))

	def test_ambiguedad_real_sigue_pidiendo_aclaracion(self):
		pregunta = "siniestralidad y con menor efectividad de entrega"
		self.assertEqual(
			reglas.medidas_mezcla(api._pregunta_det(pregunta)),
			["siniestros", "efectividad"],
		)
		self.assertIsNotNone(api._aclaracion_poco_especifica(pregunta))

	def test_ask_faros_no_recolectados_no_pide_aclaracion(self):
		frappe.set_user(USUARIO_GNP)
		self.addCleanup(frappe.set_user, "Administrator")
		spec_modelo = {
			"doctype": "Pieza",
			"fields": [],
			"filters": {
				"fecha_hora_carga": [
					"between", "2026-09-01 00:00:00", "2026-09-30 23:59:59",
				],
				"estadolocalidad": ["=", "Yucatán"],
				"parte_pieza": ["in", ["FARO", "FAROS"]],
			},
			"aggregations": [
				{"func": "count", "field": "*", "alias": "no_recolectadas"}
			],
			"group_by": [],
			"order_by": [],
			"limit": 1,
		}
		espec = {"coordenadas": []}

		def capturar(spec, *args, **kwargs):
			espec["spec"] = spec
			return {"columnas": ["No recolectadas"], "filas": [[7]], "cobertura": {}}

		with patch.object(api, "generate_spec", return_value=(spec_modelo, INFO)), \
			patch.object(api, "ejecutar", side_effect=capturar), \
			patch.object(api, "explain", return_value=("Listo.", dict(INFO))), \
			patch.object(api, "_analisis_completo", return_value=None):
			res = api.ask(
				"Cuantos faros no han sido recolectados en el estado de yucatan",
				periodo="personalizado", desde="2026-09-01", hasta="2026-09-30",
			)
		self.assertTrue(res.get("ok"), res)
		self.assertNotIn("No estoy seguro", res.get("respuesta") or "")
		spec = espec.get("spec") or {}
		filtros = spec.get("filters") or {}
		self.assertEqual(filtros.get("estadolocalidad"), ["=", "Yucatán"])
		self.assertIn("parte_pieza", filtros)
		alias = {
			str(a.get("alias") or "").lower()
			for a in spec.get("aggregations") or []
			if isinstance(a, dict)
		}
		self.assertIn("no_recolectadas", alias)
		self.assertFalse(spec.get("group_by"))

	def test_pieza_es_medida_o_dimension_segun_su_rol(self):
		casos = (
			(
				"Construye una tabla que muestre número de siniestros por pieza",
				"siniestros",
				["parte"],
				"parte_pieza",
			),
			("siniestros por tipo de pieza", "siniestros", ["parte"], "parte_pieza"),
			("siniestros por cada pieza", "siniestros", ["parte"], "parte_pieza"),
			("siniestros por parte", "siniestros", ["parte"], "parte_pieza"),
			("cuántas piezas por siniestro", "piezas", ["siniestro"], "siniestro"),
			("piezas por pieza", "piezas", ["parte"], "parte_pieza"),
			("precio promedio por pieza", "precio_promedio", ["parte"], "parte_pieza"),
			("efectividad por pieza", "efectividad", ["parte"], "parte_pieza"),
		)
		for pregunta, medida, agrupacion, campo in casos:
			det = api._pregunta_det(pregunta)
			des = api._descomposicion_semantica(det)
			self.assertEqual(des["medida"], medida, pregunta)
			self.assertEqual(des["agrupacion"], agrupacion, pregunta)
			self.assertEqual(api._dimension_por_frase(det), campo, pregunta)

		# Fuera de la cláusula de agrupación «pieza» sigue siendo la medida.
		sin_por = api._pregunta_det("cuántas piezas ingresaron en septiembre")
		self.assertEqual(api._descomposicion_semantica(sin_por)["medida"], "ingresadas")
		self.assertIsNone(api._dimension_por_frase(sin_por))
		self.assertEqual(api._descomposicion_semantica(sin_por)["agrupacion"], [])
		# El «por siniestro» del promedio de piezas sigue siendo dimensión.
		des_prom = api._descomposicion_semantica(
			"promedio de piezas por siniestro de la marca Nissan en septiembre"
		)
		self.assertEqual(des_prom["medida"], "piezas")
		self.assertEqual(des_prom["agrupacion"], ["siniestro"])
		self.assertTrue(
			api._pide_promedio_siniestro(
				"promedio de piezas por siniestro de la marca Nissan"
			)
		)
		self.assertFalse(api._pide_promedio_siniestro("promedio de siniestros por pieza"))
		# Un umbral numérico de piezas no cambia la medida siniestros.
		des_umbral = api._descomposicion_semantica(
			"siniestros por taller con al menos 500 piezas"
		)
		self.assertEqual(des_umbral["medida"], "siniestros")
		self.assertEqual(des_umbral["agrupacion"], ["taller"])

	def test_ask_siniestros_por_pieza_repara_medida_y_agrupacion(self):
		frappe.set_user(USUARIO_GNP)
		self.addCleanup(frappe.set_user, "Administrator")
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
			"group_by": ["piezades"],
			"order_by": [{"field": "piezas", "dir": "desc"}],
			"limit": 1,
		}

		def capturar(spec, *args, **kwargs):
			return {
				"columnas": ["parte_pieza", "siniestros"],
				"filas": [["FACIA", 10], ["FARO", 5]],
				"cobertura": {},
			}

		with patch.object(
			api, "generate_spec", return_value=(spec_modelo, INFO)
		), patch.object(api, "ejecutar", side_effect=capturar), patch.object(
			api, "explain", return_value=("Listo.", dict(INFO))
		), patch.object(
			api, "_analisis_completo", return_value=None
		), patch.object(
			api,
			"_llamada_normalizacion_lexica",
			side_effect=RuntimeError("sin modelo"),
		):
			res = api.ask(
				"Construye una tabla que muestre número de siniestros por pieza",
				periodo="personalizado",
				desde="2026-09-01",
				hasta="2026-09-30",
			)
		self.assertTrue(res.get("ok"), res)
		spec = (res.get("metodologia") or {}).get("consulta") or {}
		self.assertEqual(spec.get("group_by"), ["parte_pieza"])
		aggs = spec.get("aggregations") or []
		self.assertEqual(len(aggs), 1)
		self.assertEqual(aggs[0].get("func"), "count_distinct")
		self.assertEqual(aggs[0].get("field"), "siniestro")
		self.assertEqual(aggs[0].get("alias"), "siniestros")
		self.assertEqual(spec.get("order_by"), [{"field": "siniestros", "dir": "desc"}])
		self.assertGreaterEqual(int(spec.get("limit") or 0), 50)
