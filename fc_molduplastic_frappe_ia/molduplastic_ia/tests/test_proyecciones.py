"""Proyección estructural de columnas y aclaración de «no recolectables»."""

from unittest.mock import patch

import frappe
from frappe.tests.utils import FrappeTestCase

from fc_molduplastic_frappe_ia.molduplastic_ia import (
	api,
	lexico_asistido,
	modelo_semantico,
	nucleo_semantico,
	proyecciones,
)

USUARIO_GNP = "pruebas.gnp@molduplastic.test"
INFO = {
	"proveedor": "DeepSeek",
	"modelo": "deepseek-chat",
	"prompt": "p",
	"respuesta": "r",
	"tokens_entrada": 10,
	"tokens_salida": 20,
	"latencia_ms": 100,
	"costo_estimado_usd": 0.0,
	"es_fallback": False,
	"motivo_fallback": "",
}


class TestMetadataProyecciones(FrappeTestCase):
	def test_campos_salida_derivan_sinonimos_y_etiquetas(self):
		sinonimos = modelo_semantico.sinonimos_campos_salida("Pieza")
		self.assertEqual(sinonimos["nombre"], "piezades")
		self.assertEqual(sinonimos["nombre de las piezas"], "piezades")
		self.assertEqual(sinonimos["marca"], "marca")
		self.assertEqual(sinonimos["precio"], "preciovale")
		self.assertEqual(
			modelo_semantico.etiqueta_campo_salida("piezades"), "Nombre pieza"
		)
		self.assertEqual(
			list(modelo_semantico.CAMPOS_SALIDA_POR_DEFECTO["Pieza"]),
			api.COLUMNAS_PRIORIDAD,
		)

	def test_vocabulario_conocido_incluye_columnas_y_recolectable(self):
		for pregunta in (
			"Dame el nombre de las piezas no recolectadas de la plaza CDMX",
			"Dame el nombre de las piezas no recolectables de la plaza CDMX",
		):
			with self.subTest(pregunta=pregunta):
				self.assertEqual(
					[item.get("termino") for item in api._desconocidos_consulta(pregunta)],
					[],
				)
		# Los huecos reales siguen siendo huecos.
		self.assertTrue(
			lexico_asistido.detectar_desconocidos("dame la pizza de las piezas")
		)

	def test_parser_proyeccion_imperativo_y_legado(self):
		casos = (
			(
				"Dame el nombre de las piezas no recolectables de la plaza CDMX",
				["piezades"], True, True,
			),
			(
				"dame marca, modelo y precio de las piezas del taller CELLINI",
				["marca", "modelo", "preciovale"], True, True,
			),
			(
				"dame las piezas del taller CELLINI con marca, modelo y precio",
				["marca", "modelo", "preciovale"], False, False,
			),
			(
				"agrega la columna de región",
				["region_pais"], True, False,
			),
			(
				"dame las piezas de la marca Nissan en septiembre",
				[], False, False,
			),
		)
		for pregunta, campos, explicito, reemplazar in casos:
			with self.subTest(pregunta=pregunta):
				info = proyecciones.detectar_proyeccion(pregunta)
				self.assertEqual(info["campos"], campos)
				self.assertEqual(info["explicito"], explicito)
				self.assertEqual(info["reemplazar"], reemplazar)
				self.assertEqual(api._columnas_pedidas(pregunta), (campos, explicito))

	def test_lectura_semantica_lleva_la_proyeccion(self):
		lectura = nucleo_semantico.construir_lectura(
			"Dame el nombre de las piezas de la plaza CDMX"
		)
		self.assertEqual(lectura["proyeccion_salida"], ["piezades"])
		self.assertTrue(lectura["proyeccion_explicita"])
		self.assertTrue(lectura["proyeccion_reemplaza"])
		self.assertEqual(lectura["proyeccion_origen"], "imperativo")


class TestAclaracionRecolectable(FrappeTestCase):
	def setUp(self):
		frappe.set_user(USUARIO_GNP)
		self.addCleanup(frappe.set_user, "Administrator")

	def test_aclara_no_recolectables_sin_consultar(self):
		pregunta = "Dame el nombre de las piezas no recolectables de la plaza CDMX"
		with patch.object(api, "ejecutar") as ejecutar, \
			patch.object(api, "generate_spec") as generar, \
			patch.object(api, "_guardar_mensajes", return_value="m1"):
			res = api.ask(pregunta, universo="TODAS")
		self.assertTrue(res.get("ok"), res)
		self.assertEqual(res.get("sugerencias_modo"), "Aclaración")
		texto = res["respuesta"]
		self.assertIn("no se pueden recoger", texto.lower())
		self.assertIn("no recolectadas", texto.lower())
		self.assertIn("no pudieron recolectarse", texto.lower())
		for termino in (
			"recolectable", "estatus", "200-206", "campo", "universo",
			"catálogo", "medida", "dimensión", "semántic", "filtro",
		):
			self.assertNotIn(termino, texto.lower())
		opciones = res["preguntas_sugeridas"]
		self.assertEqual(len(opciones), 2)
		self.assertIn("no recolectadas", opciones[0])
		self.assertIn("no se pueden recoger", opciones[1])
		self.assertNotIn("recolectable", " ".join(opciones).lower())
		ejecutar.assert_not_called()
		generar.assert_not_called()

	def test_opcion_no_recolectadas_lista_nombres_proyectados(self):
		pregunta = "Dame el nombre de las piezas no recolectadas de la plaza CDMX"
		resultado = {
			"columnas": ["piezades"],
			"filas": [["FARO I."], ["FACIA DEL."]],
			"cobertura": {},
		}
		with patch.object(api, "ejecutar", return_value=resultado) as ejecutar, \
			patch.object(api, "generate_spec") as generar, \
			patch.object(api, "explain") as explicar, \
			patch.object(api, "_guardar_mensajes", return_value="m2"), \
			patch.object(api, "_log_llamada", return_value=None):
			res = api.ask(pregunta, universo="TODAS")
		self.assertTrue(res.get("ok"), res)
		spec = ejecutar.call_args.args[0]
		self.assertEqual(spec["fields"], ["piezades"])
		self.assertEqual(spec["aggregations"], [])
		self.assertEqual(spec["filters"]["id_plaza"], ["=", "CDMX"])
		self.assertEqual(
			spec["filters"]["id_estatus"],
			["in", ["200", "201", "202", "203", "204", "205", "206"]],
		)
		self.assertEqual(res["columnas"], ["Nombre pieza"])
		self.assertEqual(res["filas"], [["FARO I."], ["FACIA DEL."]])
		self.assertIn("Piezas no recolectadas de la plaza CDMX", res["respuesta"])
		generar.assert_not_called()
		explicar.assert_not_called()

	def test_opcion_no_se_pueden_recoger_explica_sin_consultar(self):
		pregunta = "Dame el nombre de las piezas que no se pueden recoger de la plaza CDMX"
		with patch.object(api, "ejecutar") as ejecutar, \
			patch.object(api, "generate_spec") as generar, \
			patch.object(api, "_guardar_mensajes", return_value="m3"):
			res = api.ask(pregunta, universo="TODAS")
		self.assertTrue(res.get("ok"), res)
		self.assertTrue(res.get("sin_consulta"))
		self.assertIn("información disponible", res["respuesta"])
		self.assertIn("no se pueden recoger", res["respuesta"])
		for termino in (
			"recolectable", "estatus", "campo", "universo", "catálogo",
			"medida", "dimensión", "semántic", "filtro",
		):
			self.assertNotIn(termino, res["respuesta"].lower())
		ejecutar.assert_not_called()
		generar.assert_not_called()

	def test_error_de_consulta_no_muestra_jerga_tecnica(self):
		res = api._respuesta_error_spec(
			"El Query Spec no cumple los invariantes semánticos: "
			"valores_catalogo:tipo:leon%",
			"c1",
		)
		self.assertIn("No pude construir una consulta válida", res["mensaje"])
		for termino in (
			"query spec", "invariante", "valores_catalogo", "semántic", "leon%",
		):
			self.assertNotIn(termino, res["mensaje"].lower())
