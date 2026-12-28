"""Preguntas de catálogo: ¿existe la plaza Monterrey?"""

from unittest.mock import patch

import frappe
from frappe.tests.utils import FrappeTestCase

from fc_molduplastic_frappe_ia.molduplastic_ia import api
from fc_molduplastic_frappe_ia.molduplastic_ia.regiones import region_de
from fc_molduplastic_frappe_ia.molduplastic_ia.validate_spec import (
	SpecInvalida,
	validar_spec,
)

USUARIO_GNP = "pruebas.gnp@molduplastic.test"


class TestCatalogo(FrappeTestCase):
	def test_existe_la_plaza_de_una_ciudad(self):
		self.assertEqual(
			api._pide_catalogo("existe la plaza monterrey?"),
			("existe", "plaza", "monterrey"),
		)
		self.assertEqual(
			api._texto_catalogo("EXISTE_CATALOGO: plaza|monterrey"),
			"No hay una plaza llamada Monterrey; la plaza que corresponde a "
			"Monterrey es MTY (región Norte).",
		)

	def test_existe_la_plaza_por_codigo(self):
		self.assertEqual(
			api._texto_catalogo("EXISTE_CATALOGO: plaza|MTY"),
			"Sí, la plaza MTY existe (región Norte).",
		)

	def test_cual_es_la_plaza_de_una_ciudad(self):
		self.assertEqual(
			api._pide_catalogo("¿cuál es la plaza de Monterrey?"),
			("plaza_de", None, "monterrey"),
		)
		self.assertEqual(
			api._texto_catalogo("CATALOGO_PLAZA_DE: monterrey"),
			"La plaza de Monterrey es MTY (región Norte).",
		)

	def test_plazas_de_un_estado(self):
		self.assertEqual(
			api._texto_catalogo("CATALOGO_PLAZAS_DE: nuevo leon"),
			"En Nuevo León la plaza es MTY.",
		)

	def test_existe_taller_marca_submarca_estado_region(self):
		self.assertIn(
			"Sí, el taller CELLINI existe",
			api._texto_catalogo("EXISTE_CATALOGO: taller|CELLINI"),
		)
		self.assertIn(
			"Sí, la marca TESLA existe",
			api._texto_catalogo("EXISTE_CATALOGO: marca|Tesla"),
		)
		self.assertIn(
			"Sí, hay", api._texto_catalogo("EXISTE_CATALOGO: submarca|Versa")
		)
		self.assertIn(
			"(región Occidente)",
			api._texto_catalogo("EXISTE_CATALOGO: estado|Jalisco"),
		)
		self.assertIn(
			"Sí, la región Norte existe",
			api._texto_catalogo("EXISTE_CATALOGO: region|Norte"),
		)

	def test_una_marca_inexistente_lo_dice(self):
		texto = api._texto_catalogo("EXISTE_CATALOGO: marca|NOEXISTE")
		self.assertTrue(texto.startswith("No encontré esa marca"), texto)

	def test_lista_de_plazas(self):
		texto = api._texto_catalogo("CATALOGO_LISTA: plazas")
		self.assertIn("Hay 38 plazas", texto)
		self.assertIn("Norte: MTY", texto)

	def test_region_de_una_plaza(self):
		self.assertEqual(region_de("MTY"), "Norte")
		self.assertEqual(region_de("GDL"), "Occidente")
		self.assertEqual(
			api._texto_catalogo("REGION_DE: MTY"),
			"MTY está en la región Norte.",
		)

	def test_las_preguntas_de_datos_no_entran_al_catalogo(self):
		for pregunta in (
			"¿cuántas piezas hay en la plaza MTY?",
			"recolecciones por plaza en noviembre",
			"efectividad por plaza en septiembre",
			"piezas de la marca Nissan",
			"lista de talleres de la marca Nissan",
			"lista de talleres en septiembre",
			"estados con más piezas",
			"cuantas regiones hay",
		):
			self.assertIsNone(api._pide_catalogo(pregunta), pregunta)

	def test_valores_de_catalogo_se_piden_sin_medida_ni_periodo(self):
		for pregunta, accion, campo in (
			("estados de la república", "lista_valores", "estado"),
			("estados de la republica", "lista_valores", "estado"),
			("dame los estados", "lista_valores", "estado"),
			("regiones", "lista_valores", "region"),
			("cuales son las regiones", "lista_valores", "region"),
			("tipos cdr", "lista_valores", "tipo_carga"),
			("dame los tipos cdr", "lista_valores", "tipo_carga"),
			("lista de talleres", "lista_valores", "taller"),
			("dame las plazas", "lista_valores", "plaza"),
			("lista de plazas", "lista_plazas", None),
			(
				"dame las regiones del país y sus estados",
				"tabla_regiones",
				None,
			),
		):
			info = api._pide_catalogo(pregunta)
			self.assertIsNotNone(info, pregunta)
			self.assertEqual(info[0], accion, pregunta)
			if campo:
				self.assertEqual(info[1], campo, pregunta)

	def test_texto_de_listas_de_catalogo(self):
		catalogos = {
			"tipo_carga_map": {
				"Taller": "10",
				"Agencia": "11",
				"Audavales": "12",
				"Equipo Pesado": "13",
			},
			"taller_asignado": ["Taller Sur", "Taller Norte"],
			"id_plaza": ["MTY", "GDL"],
			"marca": ["Nissan", "Toyota"],
			"tipo": ["Versa"],
			"estadolocalidad": ["Jalisco"],
		}
		with patch.object(api, "_catalogos_de_valores", return_value=catalogos):
			estados = api._texto_catalogo("CATALOGO_VALORES: estado")
			regiones = api._texto_catalogo("CATALOGO_VALORES: region")
			tipos = api._texto_catalogo("CATALOGO_VALORES: tipo_carga")
			talleres = api._texto_catalogo("CATALOGO_VALORES: taller")
		self.assertIn("Estados de la República (32):", estados)
		self.assertIn("- Aguascalientes", estados)
		self.assertIn("- Zacatecas", estados)
		self.assertIn("Regiones (7):", regiones)
		self.assertIn("- Norte", regiones)
		self.assertIn("- Pacífico", regiones)
		self.assertIn("Tipos CDR (4):", tipos)
		for tipo in ("Agencia", "Audavales", "Equipo Pesado", "Taller"):
			self.assertIn(f"- {tipo}", tipos)
		self.assertIn("Talleres (2):", talleres)
		self.assertIn("- Taller Norte", talleres)
		self.assertIn("- Taller Sur", talleres)

	def test_ask_valores_de_catalogo_sin_modelo_ni_periodo(self):
		frappe.set_user(USUARIO_GNP)
		self.addCleanup(frappe.set_user, "Administrator")
		catalogos = {
			"tipo_carga_map": {
				"Taller": "10",
				"Agencia": "11",
				"Audavales": "12",
				"Equipo Pesado": "13",
			},
			"taller_asignado": ["Taller Norte", "Taller Sur"],
			"id_plaza": ["MTY", "GDL"],
			"marca": ["Nissan"],
			"tipo": ["Versa"],
			"estadolocalidad": ["Jalisco"],
		}
		with patch.object(api, "_catalogos_de_valores", return_value=catalogos):
			for pregunta, contiene in (
				("estados de la republica", "Aguascalientes"),
				("regiones", "Pacífico"),
				("tipos cdr", "Audavales"),
				("lista de talleres", "Taller Norte"),
				("lista de plazas", "Norte: MTY"),
			):
				with patch.object(api, "generate_spec") as generar, \
					patch.object(api, "ejecutar") as ejecutar, \
					patch.object(api, "explain") as explicar:
					res = api.ask(
						pregunta, periodo="personalizado",
						desde="2026-01-01", hasta="2026-01-31",
					)
				self.assertTrue(res["ok"], (pregunta, res))
				self.assertTrue(res.get("sin_consulta"), pregunta)
				self.assertIn(contiene, res["respuesta"], pregunta)
				self.assertNotIn("Del 1 de enero", res["respuesta"], pregunta)
				generar.assert_not_called()
				ejecutar.assert_not_called()
				explicar.assert_not_called()

	def test_el_spec_es_respuesta_directa_y_valida(self):
		spec = api._spec_sin_modelo("existe la plaza monterrey?")
		self.assertEqual(
			spec, {"respuesta_directa": "EXISTE_CATALOGO: plaza|monterrey"}
		)
		self.assertEqual(
			validar_spec(spec),
			{"respuesta_directa": "EXISTE_CATALOGO: plaza|monterrey"},
		)

	def test_tokens_invalidos_se_rechazan(self):
		for token in (
			"EXISTE_CATALOGO: intruso|Monterrey",
			"EXISTE_CATALOGO: plaza|",
			"CATALOGO_PLAZA_DE: ",
			"CATALOGO_LISTA: talleres",
			"CATALOGO_VALORES: intruso",
		):
			with self.assertRaises(SpecInvalida):
				validar_spec({"respuesta_directa": token})

	def test_ask_contesta_sin_tabla_ni_modelo(self):
		frappe.set_user(USUARIO_GNP)
		self.addCleanup(frappe.set_user, "Administrator")
		with patch.object(api, "generate_spec") as generar, \
			patch.object(api, "ejecutar") as ejecutar, \
			patch.object(api, "explain") as explicar:
			res = api.ask("existe la plaza monterrey?", universo="TODAS")
		self.assertTrue(res["ok"], res)
		self.assertTrue(res.get("sin_consulta"))
		self.assertIn("MTY", res["respuesta"])
		self.assertIn("Monterrey", res["respuesta"])
		self.assertIsNone(res.get("columnas"))
		generar.assert_not_called()
		ejecutar.assert_not_called()
		explicar.assert_not_called()

	def test_la_intencion_es_catalogo(self):
		self.assertEqual(
			api.intencion_de_pregunta("existe la plaza monterrey?"), "catalogo"
		)

	def test_un_valor_inexistente_en_una_dimension_se_indica(self):
		self.assertEqual(
			api._pide_valor_inexistente("piezas de la marca XYZ en septiembre"),
			("marca", "XYZ"),
		)
		self.assertEqual(
			api._pide_valor_inexistente("piezas del taller NOEXISTE en septiembre"),
			("taller", "NOEXISTE"),
		)
		self.assertEqual(
			api._pide_valor_inexistente("piezas de la plaza Monterrey en septiembre"),
			("plaza", "Monterrey"),
		)
		self.assertIn(
			"no encontré la marca",
			api._texto_valor_inexistente("marca", "XYZ").lower(),
		)
		self.assertIn(
			"MTY", api._texto_valor_inexistente("plaza", "Monterrey")
		)

	def test_los_valores_existentes_no_se_marcan(self):
		for pregunta in (
			"piezas de la marca Nissan en septiembre",
			"piezas del taller CELLINI en septiembre",
			"piezas de la plaza MTY en septiembre",
			"piezas de la submarca Versa en septiembre",
			"piezas de la parte FACIA en septiembre",
			"piezas del estado Jalisco en septiembre",
		):
			self.assertIsNone(api._pide_valor_inexistente(pregunta), pregunta)

	def test_las_frases_genericas_no_se_marcan(self):
		for pregunta in (
			"piezas por taller",
			"piezas del taller asignado",
			"talleres con más piezas",
			"estado de la recolección",
			"piezas con las columnas marca y modelo",
			"piezas modelo 2024",
		):
			self.assertIsNone(api._pide_valor_inexistente(pregunta), pregunta)

	def test_las_frases_de_ranking_no_se_confunden_con_valores(self):
		for pregunta in (
			"¿qué marcas tienen más siniestros en septiembre?",
			"partes más dañadas en septiembre",
			"¿qué tipo de pieza se recolecta menos?",
			"marcas de autos con más siniestros en septiembre",
			"¿qué talleres tienen más piezas?",
			"¿cuáles son las submarcas con más piezas?",
		):
			self.assertIsNone(api._pide_valor_inexistente(pregunta), pregunta)

	def test_el_spec_del_valor_inexistente_es_respuesta_directa(self):
		spec = api._spec_sin_modelo("piezas de la marca XYZ en septiembre")
		self.assertEqual(
			spec, {"respuesta_directa": "VALOR_INEXISTENTE: marca|XYZ"}
		)
		self.assertEqual(
			validar_spec(spec),
			{"respuesta_directa": "VALOR_INEXISTENTE: marca|XYZ"},
		)

	def test_ask_avisa_del_valor_inexistente_sin_tabla_ni_modelo(self):
		frappe.set_user(USUARIO_GNP)
		self.addCleanup(frappe.set_user, "Administrator")
		with patch.object(api, "generate_spec") as generar, \
			patch.object(api, "ejecutar") as ejecutar, \
			patch.object(api, "explain") as explicar:
			res = api.ask(
				"piezas de la marca XYZ en septiembre",
				periodo="personalizado", desde="2026-09-01", hasta="2026-09-30",
				universo="TODAS",
			)
		self.assertTrue(res["ok"], res)
		self.assertTrue(res.get("sin_consulta"))
		self.assertIn("No encontré la marca", res["respuesta"])
		self.assertIn("xyz", res["respuesta"].lower())
		self.assertIsNone(res.get("columnas"))
		# Sin sugerencias del catálogo no se inventan chips.
		self.assertEqual(res.get("preguntas_sugeridas"), [])
		self.assertEqual(res.get("sugerencias_modo"), "")
		generar.assert_not_called()
		ejecutar.assert_not_called()
		explicar.assert_not_called()

	def test_opciones_de_valor_inexistente_corrige_mencion(self):
		opciones = api._opciones_de_valor_inexistente(
			"piezas de la marca NISSN en septiembre", "marca", "NISSN"
		)
		self.assertTrue(opciones)
		self.assertTrue(opciones[0].startswith("Marca "))
		self.assertIn("NISSN", "piezas de la marca NISSN en septiembre")
		self.assertNotIn("NISSN", opciones[0])
		self.assertIn("en septiembre", opciones[0])

	def test_ask_valor_inexistente_mapeado_responde_con_chip_utilizable(self):
		frappe.set_user(USUARIO_GNP)
		self.addCleanup(frappe.set_user, "Administrator")
		pregunta = (
			"cuales son los centros de reparacion con mejor efectividad "
			"de entrega en la plaza de Monterrey"
		)
		with patch.object(api, "generate_spec") as generar, \
			patch.object(api, "ejecutar") as ejecutar, \
			patch.object(api, "explain") as explicar:
			res = api.ask(
				pregunta,
				periodo="personalizado", desde="2026-11-01", hasta="2026-11-30",
				universo="TODAS",
			)
		self.assertTrue(res["ok"], res)
		self.assertIn("MTY", res["respuesta"])
		chips = res.get("preguntas_sugeridas") or []
		self.assertTrue(chips, res)
		self.assertEqual(res.get("sugerencias_modo"), "Aclaración")
		self.assertTrue(chips[0].startswith("Plaza MTY:"), chips)
		self.assertNotIn("Monterrey", chips[0])
		# El chip ya no vuelve a caer en el aviso de valor inexistente ni en
		# una aclaración: se puede ejecutar directo al hacer clic.
		self.assertIsNone(api._pide_valor_inexistente(chips[0]))
		self.assertIsNone(api._aclaracion_necesaria(chips[0]))
		generar.assert_not_called()
		ejecutar.assert_not_called()
		explicar.assert_not_called()
