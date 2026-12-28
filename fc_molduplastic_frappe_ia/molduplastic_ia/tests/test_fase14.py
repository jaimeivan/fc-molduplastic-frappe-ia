"""Fase 14: período canónico, seguimiento tipado, capa semántica y FinOps."""

from datetime import date, datetime

from frappe.tests.utils import FrappeTestCase

from fc_molduplastic_frappe_ia.molduplastic_ia import (
	api,
	equivalencias,
	estado_conversacional,
	modelo_semantico,
	periodo,
	query_executor,
	semantica_gobernada,
	seguridad_finops,
)


class TestPeriodoCanonico(FrappeTestCase):
	def setUp(self):
		self.anio = date.today().year

	def test_parser_unico_cubre_rangos_meses_anios_bloques_y_fechas(self):
		casos = {
			"y entre septiembre y octubre": (
				"rango", f"{self.anio}-09-01 00:00:00",
				f"{self.anio}-10-31 23:59:59", True,
			),
			"septiembre de 2025": (
				"mes", "2025-09-01 00:00:00", "2025-09-30 23:59:59", True,
			),
			"2026": ("anio", "2026-01-01 00:00:00", "2026-12-31 23:59:59", True),
			"entre 2025 y 2026": (
				"rango", "2025-01-01 00:00:00", "2026-12-31 23:59:59", True,
			),
			"primer trimestre de 2026": (
				"trimestre", "2026-01-01 00:00:00", "2026-03-31 23:59:59", True,
			),
			"2do bimestre de 2026": (
				"bimestre", "2026-03-01 00:00:00", "2026-04-30 23:59:59", True,
			),
			"segundo semestre de 2026": (
				"semestre", "2026-07-01 00:00:00", "2026-12-31 23:59:59", True,
			),
			"del 1 al 15 de septiembre": (
				"rango", f"{self.anio}-09-01 00:00:00",
				f"{self.anio}-09-15 23:59:59", True,
			),
			"2026-09-01 a 2026-10-15": (
				"rango", "2026-09-01 00:00:00", "2026-10-15 23:59:59", True,
			),
		}
		for texto, (tipo, desde, hasta, absoluto) in casos.items():
			res = periodo.parsear(texto, hoy=date(2026, 12, 25))
			self.assertIsNotNone(res, texto)
			self.assertEqual(res["tipo"], tipo, texto)
			self.assertEqual(res["desde"], desde, texto)
			self.assertEqual(res["hasta"], hasta, texto)
			self.assertEqual(res["absoluto"], absoluto, texto)

	def test_relativos_y_frases_ambiguas(self):
		hoy = date(2026, 12, 25)
		ayer = periodo.parsear("ayer", hoy=hoy)
		self.assertEqual(ayer["desde"], "2026-12-24 00:00:00")
		self.assertFalse(ayer["absoluto"])
		este_mes = periodo.parsear("este mes", hoy=hoy)
		self.assertEqual(este_mes["desde"], "2026-12-01 00:00:00")
		self.assertEqual(este_mes["hasta"], "2026-12-25 23:59:59")
		self.assertIsNone(periodo.parsear("del mes", hoy=hoy))
		self.assertIsNone(
			periodo.parsear("entre el mes anterior y el actual", hoy=hoy)
		)

	def test_reglas_periodo_publicadas(self):
		reglas = semantica_gobernada.capacidades_periodo()
		self.assertEqual(reglas["version"], periodo.VERSION_PERIODO)
		self.assertIn("rangos_meses", reglas["reglas"])
		self.assertTrue(reglas["reglas"]["rangos_meses"])


class TestOperacionesSeguimientoTipadas(FrappeTestCase):
	def test_operaciones_extraidas(self):
		ops = estado_conversacional.operaciones_seguimiento(
			"y entre septiembre y octubre"
		)
		self.assertEqual(ops[0]["tipo"], "cambiar_periodo")
		self.assertEqual(ops[0]["periodo"]["texto"], "entre septiembre y octubre")
		self.assertTrue(ops[0]["absoluto"])

		agrupacion = estado_conversacional.operaciones_seguimiento("y por plaza?")
		self.assertEqual(
			agrupacion,
			[{"tipo": "cambiar_agrupacion", "campos": ["id_plaza"]}],
		)
		quitar = estado_conversacional.operaciones_seguimiento(
			"quita el filtro de marca"
		)
		self.assertEqual(
			quitar,
			[{"tipo": "quitar_filtro", "campos": ["marca"]}],
		)

	def test_spec_seguimiento_aplica_periodo_filtro_y_agrupacion(self):
		contexto = {
			"pregunta": "piezas de la marca Nissan por marca en septiembre",
			"periodo": {
				"desde": "2026-09-01 00:00:00",
				"hasta": "2026-09-30 23:59:59",
			},
			"spec": {
				"doctype": "Pieza",
				"fields": [],
				"filters": {
					"marca": ["=", "Nissan"],
					"fecha_hora_carga": [
						"between", "2026-09-01 00:00:00",
						"2026-09-30 23:59:59",
					],
				},
				"aggregations": [
					{"func": "count", "field": "*", "alias": "piezas"}
				],
				"group_by": ["marca"],
				"order_by": [],
				"limit": 50,
			},
		}
		rango = [f"{self.anio_actual()}-09-01 00:00:00", f"{self.anio_actual()}-10-31 23:59:59"]
		contexto["periodo"] = {
			"desde": rango[0], "hasta": rango[1],
		}
		contexto["spec"]["filters"]["fecha_hora_carga"] = ["between", *rango]
		con_periodo = api._spec_seguimiento_datos(
			contexto, "y entre septiembre y octubre"
		)
		self.assertEqual(
			con_periodo["filters"]["fecha_hora_carga"], ["between", *rango]
		)
		self.assertEqual(con_periodo["filters"]["marca"], ["=", "Nissan"])
		sin_filtro = api._spec_seguimiento_datos(contexto, "quita el filtro de marca")
		self.assertNotIn("marca", sin_filtro["filters"])
		por_taller = api._spec_seguimiento_datos(contexto, "y por taller?")
		self.assertEqual(por_taller["group_by"], ["taller_asignado"])

	def anio_actual(self):
		return date.today().year


class TestCapaSemanticaGobernada(FrappeTestCase):
	def test_publicacion_valida_con_jerarquias_equivalencias_y_periodo(self):
		validacion = semantica_gobernada.validar_publicacion()
		self.assertTrue(validacion["ok"], validacion)
		publicado = semantica_gobernada.publicar_modelo()
		self.assertIn("geografia", publicado["jerarquias"])
		self.assertIn("vehiculo", publicado["jerarquias"])
		self.assertIn("FARO", publicado["equivalencias"]["parte_pieza"][0])
		self.assertIn("rangos_meses", publicado["reglas_periodo"])
		self.assertIn("Jerarquía geografia", semantica_gobernada.resumen_para_prompt())
		self.assertTrue(modelo_semantico.validar_modelo() == [])

	def test_equivalencias_generales_y_auditoria_de_catalogo(self):
		self.assertEqual(
			equivalencias.variantes_campo("parte_pieza", "faros"),
			["FARO", "FAROS"],
		)
		con_catalogo = equivalencias.variantes_campo(
			"parte_pieza", "FARO", catalogo=["FARO", "FAROS", "MOTOR"]
		)
		self.assertEqual(sorted(con_catalogo), ["FARO", "FAROS"])
		self.assertEqual(
			equivalencias.variantes_campo("marca", "Nissan"), ["NISSAN"]
		)
		auditoria = equivalencias.auditar_equivalencias(
			{"parte_pieza": ["FARO", "FAROS", "MOTOR"]}
		)
		self.assertIn("parte_pieza", auditoria)
		self.assertTrue(auditoria["parte_pieza"]["grupos"])

	def test_ejecutor_amplia_campos_equivalentes_y_no_marca(self):
		self.assertEqual(
			equivalencias.variantes_campo("parte_pieza", "faros"),
			query_executor._expandir_equivalencias(
				"parte_pieza", ["=", "faros"]
			)[1],
		)
		condicion = query_executor._expandir_equivalencias(
			"marca", ["=", "Nissan"]
		)
		self.assertEqual(condicion, ["=", "Nissan"])


class TestSupuestosTerminologia(FrappeTestCase):
	def test_supuestos_incluyen_distincion_solo_si_la_pregunta_pide_recolectable(self):
		sin = api._supuestos_interpretacion(
			{"supuestos": ["Asumí una agrupación por estado."]},
			pregunta="¿Cuántas piezas se recolectaron en septiembre?",
		)
		self.assertNotIn(api.SUPUESTO_TERMINOLOGIA_RECOLECTABLE, sin)
		self.assertEqual(sin, ["Asumí una agrupación por estado."])

		supuestos = api._supuestos_interpretacion(
			{"supuestos": ["Asumí una agrupación por estado."]},
			pregunta="¿Cuántas piezas recolectables hay en septiembre?",
		)
		self.assertEqual(supuestos[0], api.SUPUESTO_TERMINOLOGIA_RECOLECTABLE)
		texto = supuestos[0]
		self.assertIn("recolectable", texto)
		self.assertIn("recolectado", texto)
		self.assertIn("no recolectable", texto)
		self.assertIn("no recolectada", texto)
		self.assertFalse(api._es_supuesto_de_periodo(texto))
		# Sin interpretación también aplica si la pregunta menciona «recolectable»,
		# pero no si solo habla de piezas no recolectadas.
		self.assertIn(
			api.SUPUESTO_TERMINOLOGIA_RECOLECTABLE,
			api._supuestos_interpretacion(
				None, pregunta="piezas no recolectables en septiembre"
			),
		)
		self.assertNotIn(
			api.SUPUESTO_TERMINOLOGIA_RECOLECTABLE,
			api._supuestos_interpretacion(
				None, pregunta="piezas no recolectadas en septiembre"
			),
		)
		self.assertNotIn(
			api.SUPUESTO_TERMINOLOGIA_RECOLECTABLE,
			api._supuestos_interpretacion(
				{"pregunta_interpretada": "piezas recolectables"},
				pregunta="piezas no recolectadas en septiembre",
			),
		)


class TestSeguridadYFinOps(FrappeTestCase):
	def test_redaccion_preserva_datos_normales_y_cubre_secretos(self):
		texto = (
			"correo ana@example.com, Bearer sk-ABC123456789, "
			"del 2026-09-01 al 2026-10-31, 1,234 piezas"
		)
		limpio = seguridad_finops.redactar_texto(texto)
		self.assertNotIn("ana@example.com", limpio)
		self.assertNotIn("sk-ABC123456789", limpio)
		self.assertIn("2026-09-01", limpio)
		self.assertIn("1,234 piezas", limpio)
		detalle = seguridad_finops.redactar_detalle({"prompt": texto, "n": 2})
		self.assertNotIn("ana@example.com", detalle["prompt"])
		self.assertEqual(detalle["n"], 2)

	def test_presupuesto_y_retencion(self):
		self.assertEqual(
			seguridad_finops.evaluar_presupuesto(800, 1000)["estado"], "aviso"
		)
		self.assertEqual(
			seguridad_finops.evaluar_presupuesto(1200, 1000)["estado"], "excedido"
		)
		self.assertEqual(
			seguridad_finops.evaluar_presupuesto(10, 0)["estado"], "sin_limite"
		)
		self.assertTrue(
			seguridad_finops.debe_purgar("2026-01-01 10:00:00", 90, "2026-12-25 10:00:00")
		)
		self.assertFalse(
			seguridad_finops.debe_purgar("2026-12-20 10:00:00", 90, "2026-12-25 10:00:00")
		)
		self.assertFalse(seguridad_finops.debe_purgar("2026-01-01", 0))
		self.assertFalse(seguridad_finops.debe_purgar("no-es-fecha", 30))
