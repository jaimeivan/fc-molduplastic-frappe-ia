"""Dimensión estatus de Pieza: pivote universal a tres categorías."""

from unittest.mock import patch

import frappe
from frappe.tests.utils import FrappeTestCase

from fc_molduplastic_frappe_ia.molduplastic_ia import (
	api,
	descomposicion,
	estatus_semantico,
	query_executor,
)
from fc_molduplastic_frappe_ia.molduplastic_ia import reglas
from fc_molduplastic_frappe_ia.molduplastic_ia.validate_spec import validar_spec


def _spec(group_by, aggs=None, order_by=None):
	orden = (
		order_by if order_by is not None
		else [{"field": "piezas", "dir": "desc"}]
	)
	return validar_spec(
		{
			"doctype": "Pieza",
			"fields": [],
			"filters": {},
			"aggregations": aggs
			or [
				{
					"func": "count",
					"field": "*",
					"alias": "piezas",
					"filtros": {"recolectable": ["=", 1]},
				}
			],
			"group_by": group_by,
			"order_by": orden,
			"limit": 50,
		}
	)


class TestEstatusSemantico(FrappeTestCase):
	def test_pivote_por_marca_y_estatus_a_tres_columnas(self):
		spec = _spec(["marca", "id_estatus"])
		piv = estatus_semantico.pivotar_spec(spec)
		self.assertEqual(piv["group_by"], ["marca"])
		self.assertEqual(
			[a["alias"] for a in piv["aggregations"]],
			["ingresadas", "recolectadas", "no_recolectadas", "pendientes"],
		)
		self.assertNotIn("id_estatus", piv["aggregations"][0]["filtros"])
		self.assertTrue(
			all(
				a["filtros"].get("recolectable") == ["=", 1]
				for a in piv["aggregations"]
			)
		)
		self.assertEqual(piv["aggregations"][1]["filtros"]["id_estatus"], ["=", 100])
		self.assertEqual(
			piv["aggregations"][2]["filtros"]["id_estatus"],
			[["not_in", ["100"]], ["!=", ""]],
		)
		self.assertEqual(
			piv["aggregations"][3]["filtros"]["id_estatus"], ["is", "empty"]
		)
		self.assertEqual(
			piv["aggregations"][3]["filtros"]["fecha_hora_recoleccion"],
			["is", "empty"],
		)
		self.assertEqual(piv["order_by"], [{"field": "ingresadas", "dir": "desc"}])
		self.assertEqual(api._medida_analizable(piv)["aliases"], ["ingresadas"])
		# Idempotente: ya no queda id_estatus en group_by.
		self.assertEqual(estatus_semantico.pivotar_spec(piv), piv)

	def test_solo_estatus_quita_la_dimension_y_conserva_tres_medidas(self):
		piv = estatus_semantico.pivotar_spec(_spec(["id_estatus"]))
		self.assertEqual(piv["group_by"], [])
		self.assertEqual(
			[a["alias"] for a in piv["aggregations"]],
			["ingresadas", "recolectadas", "no_recolectadas", "pendientes"],
		)

	def test_motivos_no_se_pivotean(self):
		aggs = [
			{
				"func": "count", "field": "*", "alias": "no_recolectadas",
				"filtros": {"id_estatus": ["in", ["200", "206"]]},
			}
		]
		spec = _spec(["id_estatus"], aggs=aggs, order_by=[])
		self.assertIs(estatus_semantico.pivotar_spec(spec), spec)

	def test_multiples_medidas_generan_una_columna_por_categoria(self):
		aggs = [
			{"func": "count", "field": "*", "alias": "piezas", "filtros": {}},
			{
				"func": "sum", "field": "preciovale", "alias": "valor",
				"filtros": {"recolectable": ["=", 1]},
			},
		]
		piv = estatus_semantico.pivotar_spec(_spec(["marca", "id_estatus"], aggs=aggs))
		self.assertEqual(
			[a["alias"] for a in piv["aggregations"]],
			[
				"piezas_ingresadas", "piezas_recolectadas",
				"piezas_no_recolectadas", "piezas_pendientes",
				"valor_ingresadas", "valor_recolectadas",
				"valor_no_recolectadas", "valor_pendientes",
			],
		)

	def test_titulo_reconoce_el_pivote(self):
		piv = estatus_semantico.pivotar_spec(_spec(["marca", "id_estatus"]))
		self.assertEqual(api._titulo_respuesta_base(piv), "Piezas por Marca y Estatus")

	def test_ask_pivotea_e_ingresadas_y_no_duplica_tabla(self):
		frappe.set_user("Administrator")
		self.addCleanup(frappe.set_user, "Administrator")
		info = {
			"proveedor": "DeepSeek", "modelo": "deepseek-chat",
			"tokens_entrada": 10, "tokens_salida": 20, "latencia_ms": 100,
			"costo_estimado_usd": 0.0, "es_fallback": False, "motivo_fallback": "",
			"datos": {},
		}
		spec = {
			"doctype": "Pieza", "fields": [],
			"filters": {
				"fecha_hora_carga": ["between", "2026-11-01 00:00:00", "2026-11-30 23:59:59"],
				"recolectable": ["=", 1],
			},
			"aggregations": [{"func": "count", "field": "*", "alias": "piezas"}],
			"group_by": ["marca", "id_estatus"],
			"order_by": [{"field": "piezas", "dir": "desc"}],
			"limit": 50, "render_chart": None, "out_of_scope": False,
		}
		resultado = {
			"columnas": ["marca", "ingresadas", "recolectadas", "no_recolectadas", "pendientes"],
			"filas": [["Nissan", 1240, 364, 18, 858]],
			"cobertura": {},
		}
		texto = (
			"Piezas por Marca y Estatus\n\n"
			"Del 1 de noviembre de 2026 al 30 de noviembre de 2026\n\n"
			"| Marca | Ingresadas | Recolectadas | No recolectadas | Pendientes |\n"
			"|---|---:|---:|---:|---:|\n"
			"| Nissan | 1240 | 364 | 18 | 858 |"
		)
		with patch.object(api, "_aclaracion_necesaria", return_value=None), \
			patch.object(api, "generate_spec", return_value=(spec, info)), \
			patch.object(api, "ejecutar", return_value=resultado) as ejecutar, \
			patch.object(api, "_analisis_completo", return_value=None), \
			patch.object(api, "explain", return_value=(texto, info)), \
			patch.object(
				api, "_verificar_lectura",
				side_effect=lambda t, *a, **k: (t, "Aprobada", []),
			):
			res = api.ask(
				"Muéstrame el numero de piezas por marca y estatus pieza",
				universo="TODAS",
			)
		self.assertTrue(res.get("ok"), res)
		spec_ejecutado = ejecutar.call_args.args[0]
		self.assertEqual(spec_ejecutado["group_by"], ["marca"])
		self.assertEqual(
			[a["alias"] for a in spec_ejecutado["aggregations"]],
			["ingresadas", "recolectadas", "no_recolectadas", "pendientes"],
		)
		self.assertEqual(
			res["columnas"],
			["Marca", "Ingresadas", "Recolectadas", "No recolectadas", "Pendientes"],
		)
		self.assertNotIn("| Marca | Ingresadas |", res["respuesta"])
		self.assertIn("Piezas por Marca y Estatus", res["respuesta"])

	def test_ejecutar_directo_tambien_pivotea(self):
		spec = _spec(["marca", "id_estatus"])
		capturado = {}

		def falso_ejecutar_spec(un_spec, user, alcance, con_cobertura=True):
			capturado["spec"] = un_spec
			return {
				"columnas": query_executor._columnas_salida(un_spec),
				"filas": [],
				"cobertura": {},
			}

		with patch.object(
			query_executor, "_ejecutar_spec", side_effect=falso_ejecutar_spec
		):
			query_executor.ejecutar(spec, "Administrator", alcance="TODAS")
		self.assertEqual(capturado["spec"]["group_by"], ["marca"])
		self.assertEqual(
			[a["alias"] for a in capturado["spec"]["aggregations"]],
			["ingresadas", "recolectadas", "no_recolectadas", "pendientes"],
		)


class TestEstatusEnPreguntas(FrappeTestCase):
	"""«Con estatus X» es filtro de estatus para todos los valores y no medida."""

	def test_resuelve_catalogo_alias_pseudovalor_y_filtros(self):
		self.assertEqual(
			estatus_semantico.normalizar_valor_estatus("206"),
			("catalogo", "206"),
		)
		self.assertEqual(
			estatus_semantico.normalizar_valor_estatus("Pieza no localizada"),
			("catalogo", "206"),
		)
		self.assertEqual(
			estatus_semantico.normalizar_valor_estatus("pago de daños"),
			("catalogo", "203"),
		)
		self.assertEqual(
			estatus_semantico.normalizar_valor_estatus("pendientes"),
			("pseudovalor", "pendiente"),
		)
		self.assertEqual(
			estatus_semantico.filtros_de_valor("pendiente"),
			{
				"id_estatus": ["is", "empty"],
				"fecha_hora_recoleccion": ["is", "empty"],
			},
		)
		self.assertEqual(
			estatus_semantico.filtros_de_valor("No recolectado"),
			{"id_estatus": ["=", "200"]},
		)

	def test_la_frase_con_estatus_no_se_convierte_en_medida_de_negocio(self):
		casos = {
			"Cual es la cantidad de piezas con estatus pendientes por plaza": (
				"pendientes", ("pendientes",),
			),
			"Cual es la cantidad de piezas con estatus Recolectado por plaza": (
				"piezas", ("recolectadas",),
			),
			"Cual es la cantidad de piezas con estatus No recolectado por plaza": (
				"piezas", ("no_recolectadas",),
			),
			"Cual es la cantidad de piezas con estatus Pieza no localizada por plaza": (
				"piezas", ("no_localizadas",),
			),
		}
		for pregunta, (esperada, ajenas) in casos.items():
			des = descomposicion.descomponer(pregunta)
			self.assertEqual(des["medida"], esperada, pregunta)
			for medida in ajenas:
				if medida == esperada:
					self.assertIn(medida, reglas.medidas_mezcla(pregunta), pregunta)
				else:
					self.assertNotIn(medida, reglas.medidas_mezcla(pregunta), pregunta)

	def test_contrato_y_columnas_para_todos_los_estatus(self):
		casos = (
			(
				"Cual es la cantidad de piezas con estatus pendientes por plaza",
				{
					"id_estatus": ["is", "empty"],
					"fecha_hora_recoleccion": ["is", "empty"],
				},
				"pendientes",
				"Pendientes",
			),
			(
				"Cual es la cantidad de piezas con estatus Recolectado por plaza",
				{"id_estatus": ["=", "100"]},
				"piezas",
				"Recolectadas",
			),
			(
				"Cual es la cantidad de piezas con estatus No recolectado por plaza",
				{"id_estatus": ["=", "200"]},
				"piezas",
				"No recolectadas",
			),
			(
				"Cual es la cantidad de piezas con estatus Pieza no localizada por plaza",
				{"id_estatus": ["=", "206"]},
				"piezas",
				"No localizadas",
			),
			(
				"Cual es la cantidad de piezas con estatus 206 por plaza",
				{"id_estatus": ["=", "206"]},
				"piezas",
				"No localizadas",
			),
			(
				"Cual es la cantidad de piezas con estatus Pago de daños por plaza",
				{"id_estatus": ["=", "203"]},
				"piezas",
				"Piezas",
			),
		)
		for pregunta, filtros_esperados, alias_esperado, etiqueta_esperada in casos:
			qd = api._pregunta_det(pregunta)
			spec = api._spec_sin_modelo(qd)
			self.assertIsNotNone(spec, pregunta)
			spec = api._completar_piezas_por_estatus(spec, qd)
			spec = api._aplicar_periodo(
				spec, api.PERIODO_DEFAULT, qd, None, None
			)
			self.assertEqual(spec["group_by"], ["id_plaza"], pregunta)
			self.assertEqual(
				spec["aggregations"][0]["alias"], alias_esperado, pregunta
			)
			for campo, esperado in filtros_esperados.items():
				self.assertEqual(spec["filters"].get(campo), esperado, pregunta)
			final, _marco, resultado, _rep = api._verificar_contrato_spec(
				spec, qd,
				descomposicion=api._descomposicion_semantica(qd),
				pregunta_det=qd,
			)
			self.assertTrue(resultado.get("cumple"), (pregunta, resultado))
			self.assertTrue(
				(resultado.get("invariantes") or {}).get("cumple"),
				(pregunta, resultado.get("invariantes")),
			)
			filtros_finales = [final.get("filters") or {}] + [
				a.get("filtros") or {} for a in final.get("aggregations") or []
			]
			self.assertTrue(
				any("fecha_hora_carga" in f for f in filtros_finales),
				(pregunta, final),
			)
			columnas_crudas = list(spec.get("group_by") or []) + [
				a.get("alias") for a in spec.get("aggregations") or []
			]
			tabla = api._tabla_para_chat(
				spec,
				{
					"columnas": columnas_crudas,
					"filas": [["CDMX"] + [10] * (len(columnas_crudas) - 1)],
					"cobertura": {},
				},
				[],
			)
			self.assertEqual(
				tabla.get("columnas"), ["Plaza", etiqueta_esperada], pregunta
			)

	def test_etiquetas_de_columna_canonicas(self):
		self.assertEqual(api._titulo_columna("pendientes"), "Pendientes")
		self.assertEqual(api._titulo_columna("recolectadas"), "Recolectadas")
		self.assertEqual(api._titulo_columna("no_localizadas"), "No localizadas")
		self.assertEqual(
			api._etiqueta_columna_resultado(
				"piezas", {"filters": {"id_estatus": ["=", "100"]}}
			),
			"Recolectadas",
		)
		self.assertEqual(
			api._etiqueta_columna_resultado(
				"piezas", {"filters": {"id_estatus": ["is", "empty"]}}
			),
			"Pendientes",
		)

	def test_filtro_interpretado_pendiente_expande_los_dos_campos(self):
		spec = api._aplicar_filtros_interpretacion(
			{"doctype": "Pieza", "filters": {}},
			{"filtros": [{
				"concepto": "estatus", "valor": "Pendiente", "operador": "incluir",
			}]},
		)
		self.assertEqual(spec["filters"]["id_estatus"], ["is", "empty"])
		self.assertEqual(
			spec["filters"]["fecha_hora_recoleccion"], ["is", "empty"]
		)
