"""Catálogo gobernado de métricas (`IA Metrica`) y su uso en el chat."""

from unittest.mock import patch

import frappe
from frappe.tests.utils import FrappeTestCase

from fc_molduplastic_frappe_ia.molduplastic_ia import (
	api,
	catalogo_metricas,
	metricas,
)
from fc_molduplastic_frappe_ia.molduplastic_ia.validate_spec import validar_spec

USUARIO_GNP = "pruebas.gnp@molduplastic.test"
PREFIJO = "prueba_metrica_"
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


def _limpiar():
	for name in frappe.get_all(
		"IA Metrica",
		filters={"clave": ["like", PREFIJO + "%"]},
		pluck="name",
	):
		frappe.delete_doc("IA Metrica", name, force=True, ignore_permissions=True)
	catalogo_metricas.limpiar_cache()


def _crear(clave, expresion, **cambios):
	permitir = cambios.pop("ignore_permissions", True)
	datos = {
		"doctype": "IA Metrica",
		"clave": clave,
		"etiqueta": cambios.pop("etiqueta", "Métrica de prueba"),
		"expresion": expresion,
		"estado": "Validado",
	}
	datos.update(cambios)
	return frappe.get_doc(datos).insert(ignore_permissions=permitir)


class TestMetricasPuras(FrappeTestCase):
	def test_parsea_y_canoniza_expresion(self):
		ast = metricas.parsear_expresion(
			"Porcentaje(No_LOCALIZADAS,  pendientes)"
		)
		self.assertEqual(ast["operacion"], "porcentaje")
		self.assertEqual(
			metricas.expresion_canonica(ast),
			"porcentaje(no_localizadas, pendientes)",
		)
		self.assertEqual(
			metricas.dependencias_base(ast), ["no_localizadas", "pendientes"]
		)
		self.assertEqual(metricas.unidad_sugerida(ast), "Porcentaje")

	def test_unidad_inferida_moneda_y_numero(self):
		dinero = metricas.parsear_expresion("suma(precio_total, pendientes)")
		self.assertEqual(metricas.unidad_sugerida(dinero), "Moneda")
		numero = metricas.parsear_expresion("razon(siniestros, ingresadas)")
		self.assertEqual(metricas.unidad_sugerida(numero), "Número")

	def test_rechaza_expresiones_invalidas(self):
		for expresion in (
			"",
			"porcentaje(pendientes)",
			"inventada(pendientes, ingresadas)",
			"porcentaje(pendientes, desconocida)",
			"porcentaje(pendientes, ingresadas) extra",
			"porcentaje(pendientes; ingresadas)",
		):
			with self.assertRaises(metricas.MetricaInvalida, msg=expresion):
				metricas.validar_definicion(
					{"clave": "prueba_x", "etiqueta": "X", "expresion": expresion}
				)

	def test_rechaza_ciclos_y_referencia_a_borrador(self):
		# Un ciclo de dos métricas no se puede validar.
		defs = {
			"prueba_a": {"expressión": "x", "expresion": "suma(prueba_b, pendientes)"},
			"prueba_b": {"expresion": "suma(prueba_a, pendientes)"},
		}
		with self.assertRaises(metricas.MetricaInvalida):
			metricas.validar_definicion(
				{
					"clave": "prueba_a",
					"etiqueta": "A",
					"expresion": "suma(prueba_b, pendientes)",
				},
				custom_defs=defs,
			)
		# Referencia a una medida que no existe (una métrica en Borrador no se
		# carga como operandos disponibles).
		with self.assertRaises(metricas.MetricaInvalida):
			metricas.validar_definicion(
				{
					"clave": "prueba_c",
					"etiqueta": "C",
					"expresion": "suma(prueba_borrador, pendientes)",
				},
				custom_defs={},
			)

	def test_metrica_anidada_evalua(self):
		defs = {
			"prueba_ratio": {
				"expresion": "razon(siniestros, ingresadas)",
				"etiqueta": "Siniestralidad",
			},
		}
		plan = metricas.preparar_metrica(
			{
				"clave": "prueba_doble",
				"etiqueta": "Doble",
				"expresion": "porcentaje(prueba_ratio, ingresadas)",
			},
			custom_defs=defs,
		)
		self.assertIn("siniestros", plan["dependencias"])
		self.assertIn("prueba_ratio", plan["custom_asts"])
		valores = {"siniestros": 2, "ingresadas": 10, "pendientes": 1}
		# ratio = 0.2; porcentaje(0.2, 10) = 2.0
		self.assertAlmostEqual(
			metricas.evaluar_metrica(plan, valores), 2.0, places=4
		)

	def test_buscar_metrica_por_etiqueta_sinonimo_y_clave(self):
		planes = [
			metricas.preparar_metrica(
				{
					"clave": "prueba_presion",
					"etiqueta": "Índice de presión",
					"expresion": "porcentaje(pendientes, ingresadas)",
					"sinonimos": "presión de pendientes, indice presion",
				}
			)
		]
		for texto in (
			"dame el índice de presión por región",
			"cuál es la presion de pendientes por taller",
			"muestra prueba presion en septiembre",
		):
			encontrada = metricas.buscar_metrica(texto, planes)
			self.assertTrue(encontrada, texto)
			self.assertEqual(encontrada["clave"], "prueba_presion")
		self.assertIsNone(metricas.buscar_metrica("índice de presiones", planes))

	def test_tabla_conclusion_y_formato(self):
		plan = metricas.preparar_metrica(
			{
				"clave": "prueba_tabla",
				"etiqueta": "Índice",
				"expresion": "porcentaje(pendientes, ingresadas)",
				"unidad": "Porcentaje",
			}
		)
		resultado = {
			"columnas": ["region_pais", "ingresadas", "pendientes"],
			"filas": [["Norte", 200, 50], ["Sur", 100, 10], ["Cero", 0, 0]],
		}
		tabla = metricas.tabla_de_metrica(
			plan, resultado, dimensiones=["region_pais"], etiquetas_dimension=["Región"]
		)
		self.assertEqual(tabla["columnas"], ["Región", "Índice"])
		self.assertEqual(tabla["filas"], [["Norte", "25.0%"], ["Sur", "10.0%"]])
		self.assertTrue(tabla["total"] == 2)
		frase = metricas.conclusion(plan, tabla["filas"], tabla["columnas"])
		self.assertIn("Norte", frase)
		self.assertIn("25.0%", frase)
		self.assertEqual(metricas.formatear_valor(1234.5, "Moneda"), "$1,234.50")
		self.assertEqual(metricas.formatear_valor(25, "Porcentaje"), "25.0%")
		self.assertEqual(metricas.formatear_valor(1234, "Número"), "1,234")


class TestMetricasGobernadas(FrappeTestCase):
	def setUp(self):
		_limpiar()
		frappe.set_user("Administrator")
		self.addCleanup(frappe.set_user, "Administrator")
		self.addCleanup(_limpiar)

	def test_migracion_sembro_las_medidas_base(self):
		filas = catalogo_metricas.filas_validadas(usa_cache=False)
		claves = {f["clave"] for f in filas}
		self.assertIn("efectividad", claves)
		self.assertIn("pendientes", claves)
		self.assertIn("precio_total", claves)
		efectividad = next(f for f in filas if f["clave"] == "efectividad")
		self.assertEqual(efectividad["tipo"], "Medida base")
		self.assertEqual(efectividad["unidad"], "Porcentaje")

	def test_crear_valida_normaliza_version_y_cache(self):
		doc = _crear(
			PREFIJO + "presion",
			"porcentaje( pendientes , ingresadas )",
			etiqueta="Índice de presión",
			sinonimos="presión de pendientes | presion",
			dimensiones_permitidas="region, marca",
		)
		self.assertEqual(doc.tipo, "Fórmula")
		self.assertEqual(doc.unidad, "Porcentaje")
		self.assertEqual(doc.version, 1)
		self.assertEqual(doc.dependencias, "ingresadas, pendientes")
		self.assertEqual(doc.dimensiones_permitidas, "region, marca")
		planes = catalogo_metricas.planes_activos(usa_cache=False)
		self.assertIn(PREFIJO + "presion", {p["clave"] for p in planes})
		# Cambiar la expresión incrementa la versión y limpia la caché.
		doc.expresion = "razon(pendientes, ingresadas)"
		doc.save(ignore_permissions=True)
		self.assertEqual(doc.version, 2)
		self.assertEqual(doc.unidad, "Porcentaje")
		catalogo_metricas.limpiar_cache()
		plan = next(
			p
			for p in catalogo_metricas.planes_activos(usa_cache=False)
			if p["clave"] == PREFIJO + "presion"
		)
		self.assertEqual(plan["expresion"], "razon(pendientes, ingresadas)")

	def test_borrador_no_entra_al_chat(self):
		_crear(
			PREFIJO + "borrador",
			"porcentaje(pendientes, ingresadas)",
			estado="Borrador",
			etiqueta="Métrica borrador",
		)
		self.assertIsNone(
			api._pide_metrica("dame la métrica borrador por región")
		)
		self.assertNotIn(
			PREFIJO + "borrador",
			{c["clave"] for c in catalogo_metricas.planes_activos(usa_cache=False)},
		)

	def test_rechaza_duplicado_y_expresion_invalida(self):
		_crear(PREFIJO + "uno", "porcentaje(pendientes, ingresadas)", etiqueta="Uno")
		with self.assertRaises(frappe.ValidationError):
			_crear(PREFIJO + "uno", "porcentaje(pendientes, ingresadas)", etiqueta="Otro")
		with self.assertRaises(frappe.ValidationError):
			_crear(PREFIJO + "malo", "porcentaje(pendientes)", etiqueta="Malo")

	def test_pregunta_metrica_gobernada_usa_su_spec_y_responde_sin_modelo(self):
		_crear(
			PREFIJO + "presion",
			"porcentaje(pendientes, ingresadas)",
			etiqueta="Índice de presión",
			sinonimos="presión de pendientes",
			dimensiones_permitidas="region",
		)
		catalogo_metricas.limpiar_cache()
		pregunta = "dame el índice de presión por región en septiembre"
		self.assertTrue(api._pide_metrica(pregunta))
		self.assertEqual(api.intencion_de_pregunta(pregunta), "metrica_gobernada")
		spec = {
			"doctype": "Pieza",
			"fields": [],
			"filters": {},
			"aggregations": [{"func": "count", "field": "*", "alias": "piezas"}],
			"group_by": [],
			"order_by": [],
			"limit": 1,
		}
		out = api._completar_metrica(spec, pregunta)
		validar_spec(out)
		alias = {a["alias"] for a in out["aggregations"]}
		self.assertIn("pendientes", alias)
		self.assertIn("ingresadas", alias)
		self.assertEqual(out["group_by"], ["region_pais"])
		# Una dimensión no permitida no se agrupa.
		otro = api._completar_metrica(
			dict(spec), "dame el índice de presión por marca en septiembre"
		)
		self.assertEqual(otro["group_by"], [])

		resultado = {
			"columnas": ["region_pais", "ingresadas", "pendientes"],
			"filas": [["Norte", 200, 50], ["Occidente", 100, 10]],
			"cobertura": {},
		}
		with patch.object(api, "_aclaracion_necesaria", return_value=None), \
			patch.object(api, "ejecutar", return_value=resultado), \
			patch.object(api, "_fila_total", return_value=None), \
			patch.object(api, "explain") as explain:
			res = api.ask(pregunta, universo="TODAS")
		self.assertTrue(res.get("ok"), res)
		self.assertFalse(explain.called)
		self.assertEqual(res["columnas"], ["Región", "Índice de presión"])
		self.assertEqual(res["filas"], [["Norte", "25.0%"], ["Occidente", "10.0%"]])
		self.assertEqual(res["intencion"], "metrica_gobernada")
		self.assertIn("Índice de presión por Región", res["respuesta"])
		self.assertIn("25.0%", res["respuesta"])
		met = res["metodologia"]
		self.assertEqual(met["metrica"]["clave"], PREFIJO + "presion")
		self.assertIn("Índice de presión", met["definiciones"])
		self.assertEqual(
			met["definiciones"]["Índice de presión"]["tipo"], "metrica_gobernada"
		)

	def test_metrica_con_meta_por_defecto_la_muestra(self):
		_crear(
			PREFIJO + "meta",
			"porcentaje(pendientes, ingresadas)",
			etiqueta="Índice con meta",
			unidad="Porcentaje",
			meta_por_defecto=30,
		)
		catalogo_metricas.limpiar_cache()
		resultado = {
			"columnas": ["ingresadas", "pendientes"],
			"filas": [[100, 20]],
			"cobertura": {},
		}
		with patch.object(api, "_aclaracion_necesaria", return_value=None), \
			patch.object(api, "ejecutar", return_value=resultado), \
			patch.object(api, "_fila_total", return_value=None), \
			patch.object(api, "explain") as explain:
			res = api.ask(
				"dame el índice con meta en septiembre", universo="TODAS"
			)
		self.assertTrue(res.get("ok"), res)
		self.assertFalse(explain.called)
		self.assertEqual(res["columnas"], ["Índice con meta"])
		self.assertEqual(res["filas"], [["20.0%"]])
		self.assertIn("Meta de referencia: 30.0%.", res["respuesta"])

	def test_catalogo_metodologia_expone_metrica_gobernada(self):
		_crear(
			PREFIJO + "catalogo",
			"porcentaje(pendientes, ingresadas)",
			etiqueta="Índice de catálogo",
		)
		catalogo_metricas.limpiar_cache()
		catalogo = api.metodologia_catalogo()
		self.assertIn(
			PREFIJO + "catalogo",
			{c["clave"] for c in catalogo.get("metricas_gobernadas", [])},
		)

	def test_no_admin_no_crea_metricas(self):
		frappe.set_user(USUARIO_GNP)
		with self.assertRaises(frappe.PermissionError):
			_crear(
				PREFIJO + "ajena",
				"porcentaje(pendientes, ingresadas)",
				etiqueta="Ajena",
				ignore_permissions=False,
			)
