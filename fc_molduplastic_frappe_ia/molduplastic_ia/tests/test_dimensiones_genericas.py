"""Dimensiones genéricas («zona», «área»…) y clarificaciones naturales."""

from unittest.mock import patch

import frappe
from frappe.tests.utils import FrappeTestCase

from fc_molduplastic_frappe_ia.molduplastic_ia import (
	aclaracion_usuario,
	api,
	dimensiones_genericas,
)
from fc_molduplastic_frappe_ia.molduplastic_ia import modelo_semantico

INFO = {
	"proveedor": "DeepSeek",
	"modelo": "deepseek-chat",
	"prompt": "p",
	"respuesta": "r",
	"tokens_entrada": 1,
	"tokens_salida": 1,
	"latencia_ms": 1,
	"costo_estimado_usd": 0.0,
	"es_fallback": False,
	"motivo_fallback": "",
}

JERGA = (
	"medida",
	"dimensión",
	"filtro",
	"catálogo",
	"métrica",
	"grano",
	"semántic",
)


class TestDimensionesGenericasPuras(FrappeTestCase):
	def test_metadatos_declaran_familias_geograficas(self):
		self.assertIn("zona", modelo_semantico.DIMENSIONES_GENERICAS["terminos"])
		self.assertEqual(
			modelo_semantico.DIMENSIONES_GENERICAS["terminos"]["zona"],
			("region_pais", "id_plaza", "estadolocalidad"),
		)
		self.assertIn("zona", dimensiones_genericas.vocabulario())

	def test_valor_de_region_resuelve_termino_generico(self):
		filtros = [{"concepto": "region", "valor": "Bajío", "operador": "incluir"}]
		items = dimensiones_genericas.resolver(
			"cuantas piezas pendientes tiene la zona del bajio", filtros=filtros
		)
		self.assertEqual(len(items), 1)
		self.assertEqual(items[0]["tipo"], "filtro_resuelto")
		self.assertEqual(items[0]["campo"], "region_pais")
		self.assertEqual(items[0]["valor"], "Bajío")

	def test_zona_para_agrupar_es_ambigua_entre_dimensiones(self):
		items = dimensiones_genericas.resolver(
			"cuantas piezas pendientes por zona", filtros=[]
		)
		self.assertEqual([i["tipo"] for i in items], ["agrupacion_ambigua"])
		self.assertEqual(
			items[0]["campos"], ["region_pais", "id_plaza", "estadolocalidad"]
		)

	def test_zona_con_varios_filtros_candidatos_es_ambigua(self):
		filtros = [
			{"concepto": "plaza", "valor": "CDMX", "operador": "incluir"},
			{"concepto": "estado", "valor": "Ciudad de México", "operador": "incluir"},
		]
		items = dimensiones_genericas.resolver(
			"cuantas piezas pendientes en la zona de cdmx", filtros=filtros
		)
		self.assertEqual(items[0]["tipo"], "filtro_ambiguo")
		self.assertEqual(
			[c["campo"] for c in items[0]["candidatos"]],
			["id_plaza", "estadolocalidad"],
		)

	def test_zona_sin_valor_pide_precisar(self):
		items = dimensiones_genericas.resolver(
			"cuantas piezas pendientes en la zona", filtros=[]
		)
		self.assertEqual(items[0]["tipo"], "sin_valor")


class TestAclaracionesNaturales(FrappeTestCase):
	def setUp(self):
		frappe.set_user("Administrator")
		self.addCleanup(frappe.set_user, "Administrator")

	def test_zona_con_bajio_no_es_termino_desconocido_ni_ambiguo(self):
		pregunta = "cuantas piezas pendientes tiene la zona del bajio"
		det = api._pregunta_det(pregunta)
		self.assertEqual(api._desconocidos_consulta(det), [])
		self.assertIsNone(api._aclaracion_necesaria(det))
		des = api._descomposicion_semantica(det, texto_original=pregunta)
		self.assertTrue(
			any(e.get("componente") == "dimension_generica" for e in des["evidencia"])
		)

	def test_ask_ejecuta_zona_del_bajio_como_region_sin_modelo(self):
		pregunta = "cuantas piezas pendientes tiene la zona del bajio"
		resultado = {
			"columnas": ["pendientes"],
			"filas": [[10]],
			"cobertura": {},
		}
		with patch.object(api, "generate_spec") as generar, \
			patch.object(api, "ejecutar", return_value=resultado) as ejecutar, \
			patch.object(api, "explain", return_value=("Listo.", INFO)), \
			patch.object(api, "_analisis_completo", return_value=None), \
			patch.object(
				api,
				"_llamada_normalizacion_lexica",
				side_effect=AssertionError("no debe normalizar zona con modelo"),
			) as normalizar:
			res = api.ask(pregunta, universo="TODAS")
		self.assertTrue(res["ok"], res)
		generar.assert_not_called()
		ejecutar.assert_called()
		normalizar.assert_not_called()
		spec = ejecutar.call_args_list[0].args[0]
		self.assertEqual(spec["filters"].get("region_pais"), ["=", "Bajío"])
		self.assertNotIn("id_plaza", spec["filters"])

	def test_zona_para_agrupar_ofrece_chips_naturales_por_dimension(self):
		pregunta = "cuantas piezas pendientes por zona"
		with patch.object(api, "generate_spec") as generar, \
			patch.object(api, "ejecutar") as ejecutar:
			res = api.ask(pregunta, universo="TODAS")
		self.assertTrue(res["ok"], res)
		self.assertEqual(res.get("sugerencias_modo"), "Aclaración")
		generar.assert_not_called()
		ejecutar.assert_not_called()
		texto = res["respuesta"]
		self.assertIn("Entendí que quieres consultar piezas pendientes.", texto)
		self.assertIn("«zona»", texto)
		self.assertIn("región, plaza o estado", texto)
		for termino in JERGA:
			self.assertNotIn(termino, texto.lower(), termino)
		chips = res["preguntas_sugeridas"]
		self.assertEqual(
			chips,
			[
				"¿Cuántas piezas pendientes hay por región?",
				"¿Cuántas piezas pendientes hay por plaza?",
				"¿Cuántas piezas pendientes hay por estado?",
			],
		)

	def test_zona_de_cdmx_ofrece_preguntas_completas_y_conserva_medida(self):
		pregunta = "cuantas piezas pendientes en la zona de cdmx"
		with patch.object(api, "generate_spec") as generar, \
			patch.object(api, "ejecutar") as ejecutar:
			res = api.ask(pregunta, universo="TODAS")
		self.assertTrue(res["ok"], res)
		self.assertEqual(res.get("sugerencias_modo"), "Aclaración")
		generar.assert_not_called()
		ejecutar.assert_not_called()
		texto = res["respuesta"]
		self.assertIn("Entendí que quieres consultar piezas pendientes.", texto)
		self.assertIn("«CDMX»", texto)
		chips = res["preguntas_sugeridas"]
		self.assertIn("¿Cuántas piezas pendientes hay en la plaza CDMX?", chips)
		self.assertIn(
			"¿Cuántas piezas pendientes hay en el estado Ciudad de México?", chips
		)
		self.assertTrue(all(":" not in chip for chip in chips))

	def test_chips_de_zona_se_ejecutan_al_hacer_clic(self):
		for chip, esperado in (
			(
				"¿Cuántas piezas pendientes hay por región?",
				("region_pais", None),
			),
			(
				"¿Cuántas piezas pendientes hay en la plaza CDMX?",
				(None, ("id_plaza", "CDMX")),
			),
			(
				"¿Cuántas piezas pendientes hay en el estado Ciudad de México?",
				(None, ("estadolocalidad", "Ciudad de México")),
			),
		):
			with self.subTest(chip=chip):
				with patch.object(api, "generate_spec") as generar, \
					patch.object(api, "ejecutar") as ejecutar, \
					patch.object(api, "explain", return_value=("Listo.", INFO)), \
					patch.object(api, "_analisis_completo", return_value=None):
					ejecutar.return_value = {
						"columnas": ["x"], "filas": [[1]], "cobertura": {},
					}
					res = api.ask(
						chip, universo="TODAS", sugerencia_modo="Aclaración"
					)
				self.assertTrue(res["ok"], res)
				generar.assert_not_called()
				ejecutar.assert_called()
				spec = ejecutar.call_args_list[0].args[0]
				campo_grupo, filtro = esperado
				if campo_grupo:
					self.assertEqual(spec.get("group_by"), [campo_grupo])
				if filtro:
					self.assertEqual(spec["filters"].get(filtro[0]), ["=", filtro[1]])

	def test_mensaje_de_ambiguedad_incluye_lectura_y_preguntas_naturales(self):
		aclaracion = api._aclaracion_necesaria("piezas de León en septiembre")
		self.assertIsNotNone(aclaracion)
		mensaje = aclaracion["pregunta"]
		self.assertIn("Entendí que quieres contar piezas en septiembre.", mensaje)
		self.assertIn("¿A qué te refieres con «LEON»", mensaje)
		self.assertIn("submarca", mensaje.lower())
		self.assertIn("plaza", mensaje.lower())
		self.assertIn("estado", mensaje.lower())
		for opcion in aclaracion["opciones"]:
			self.assertTrue(opcion.startswith("¿") and opcion.endswith("?"), opcion)
			self.assertIn("en septiembre", opcion)
			self.assertNotIn(": piezas de León", opcion)

	def test_consulta_con_submarca_no_se_confunde_con_ranking_danado(self):
		pregunta = "¿Cuántas piezas hay en la submarca LEON en septiembre?"
		self.assertFalse(api._pide_submarcas_danadas(pregunta))
		self.assertTrue(
			api._pide_submarcas_danadas("¿Qué submarcas generan más piezas dañadas?")
		)
		with patch.object(api, "generate_spec") as generar, \
			patch.object(api, "ejecutar") as ejecutar, \
			patch.object(api, "explain", return_value=("Listo.", INFO)), \
			patch.object(api, "_analisis_completo", return_value=None):
			ejecutar.return_value = {
				"columnas": ["piezas"], "filas": [[1]], "cobertura": {},
			}
			res = api.ask(
				pregunta, universo="TODAS", sugerencia_modo="Aclaración"
			)
		self.assertTrue(res["ok"], res)
		generar.assert_not_called()
		ejecutar.assert_called()

	def test_helpers_de_aclaracion_conservan_filtros_y_periodo(self):
		des = {
			"medida": "pendientes",
			"filtros": [{"concepto": "region", "valor": "Bajío"}],
			"periodo": {"tipo": "mes", "texto": "septiembre"},
		}
		preguntas = aclaracion_usuario.preguntas_para_dimensiones(
			des, ("region_pais", "id_plaza")
		)
		self.assertEqual(
			preguntas,
			[
				"¿Cuántas piezas pendientes hay por región en la región Bajío en septiembre?",
				"¿Cuántas piezas pendientes hay por plaza en la región Bajío en septiembre?",
			],
		)
		mensaje = aclaracion_usuario.mensaje_con_interpretacion(
			des, "¿Qué prefieres?"
		)
		self.assertTrue(
			mensaje.startswith(
				"Entendí que quieres consultar piezas pendientes en la región Bajío en septiembre."
			)
		)
