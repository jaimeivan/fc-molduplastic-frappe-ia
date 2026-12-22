"""Alias administrables de valores de datos (`IA Alias Dato`)."""

import frappe
from frappe.tests.utils import FrappeTestCase

from fc_molduplastic_frappe_ia.molduplastic_ia import alias_valores, api

USUARIO_GNP = "pruebas.gnp@molduplastic.test"


class TestAliasDatos(FrappeTestCase):
	def setUp(self):
		self._limpios = []
		alias_valores.limpiar_cache()

	def tearDown(self):
		for nombre in self._limpios:
			if frappe.db.exists("IA Alias Dato", nombre):
				frappe.delete_doc("IA Alias Dato", nombre, force=True, ignore_permissions=True)
		alias_valores.limpiar_cache()

	def _crear(self, **campos):
		doc = frappe.get_doc(
			{
				"doctype": "IA Alias Dato",
				"campo": "estadolocalidad",
				"alias": "JAL.",
				"valor_canonico": "Jalisco",
				"estado": "Validado",
				"activo": 1,
				**campos,
			}
		).insert(ignore_permissions=True)
		self._limpios.append(doc.name)
		alias_valores.limpiar_cache()
		return doc

	def test_alias_conocidos_incluye_estado_mexico_cdmx_region_y_pais(self):
		filas = {
			(fila["campo"], fila["alias_normalizado"]): fila["valor_canonico"]
			for fila in alias_valores.alias_conocidos()
		}
		self.assertEqual(filas[("estadolocalidad", "mexico")], "Estado de México")
		self.assertEqual(filas[("estadolocalidad", "edo mex")], "Estado de México")
		self.assertEqual(filas[("estadolocalidad", "edomex")], "Estado de México")
		self.assertEqual(filas[("estadolocalidad", "cdmx")], "Ciudad de México")
		self.assertEqual(filas[("estadolocalidad", "distrito federal")], "Ciudad de México")
		self.assertEqual(filas[("estadolocalidad", "cd de mexico")], "Ciudad de México")
		self.assertEqual(
			filas[("region_pais", "edomex")], "CDMX y Área Metropolitana"
		)
		self.assertEqual(filas[("pais_origen", "eeuu")], "ESTADOS UNIDOS")

	def test_la_semilla_ya_esta_en_la_tabla(self):
		self.assertTrue(
			frappe.db.exists(
				"IA Alias Dato",
				{
					"campo": "estadolocalidad",
					"alias_normalizado": "mexico",
					"valor_canonico": "Estado de México",
					"estado": "Validado",
				},
			)
		)

	def test_doctype_normaliza_y_expande_variantes(self):
		doc = self._crear(alias="  JAL.  ")
		self.assertEqual(doc.alias, "JAL.")
		self.assertEqual(doc.alias_normalizado, "jal.")
		self.assertEqual(doc.origen, "Manual")
		self.assertTrue(doc.validado_por)
		self.assertTrue(doc.fecha_validacion)
		self.assertEqual(
			alias_valores.resolver_valor("estadolocalidad", "jal."), "Jalisco"
		)
		variantes = alias_valores.variantes_de_valor("estadolocalidad", "Jalisco")
		self.assertIn("Jalisco", variantes)
		self.assertIn("JAL.", variantes)

	def test_rechaza_canonico_invalido_alias_igual_y_duplicado(self):
		with self.assertRaises(frappe.ValidationError):
			self._crear(alias="JAL2", valor_canonico="Estado Inventado")
		with self.assertRaises(frappe.ValidationError):
			self._crear(alias="Jalisco", valor_canonico="Jalisco")
		self._crear(alias="JAL.", valor_canonico="Jalisco")
		with self.assertRaises(frappe.ValidationError):
			frappe.get_doc(
				{
					"doctype": "IA Alias Dato",
					"campo": "estadolocalidad",
					"alias": "jal.",
					"valor_canonico": "Jalisco",
					"estado": "Validado",
				}
			).insert(ignore_permissions=True)

	def test_solo_valida_activo_se_aplica_y_cache_se_invalida(self):
		doc = self._crear(alias="JAL2", estado="Propuesto")
		self.assertEqual(alias_valores.resolver_valor("estadolocalidad", "JAL2"), "JAL2")
		doc.estado = "Validado"
		doc.activo = 1
		doc.save(ignore_permissions=True)
		alias_valores.limpiar_cache()
		self.assertEqual(alias_valores.resolver_valor("estadolocalidad", "jal2"), "Jalisco")
		doc.activo = 0
		doc.save(ignore_permissions=True)
		alias_valores.limpiar_cache()
		self.assertEqual(alias_valores.resolver_valor("estadolocalidad", "JAL2"), "JAL2")

	def test_condicion_de_estado_mexico_expande_alias_de_los_tenants(self):
		condicion = api._condicion_de_estado("Estado de México")
		self.assertEqual(condicion[0], "in")
		variantes = {api._texto_normalizado(valor) for valor in condicion[1]}
		self.assertIn("estado de mexico", variantes)
		self.assertIn("mexico", variantes)
		self.assertIn("edo mex", variantes)
		claves = api._claves_del_estado("Estado de México")
		self.assertIn("mexico", claves)

	def test_listado_filtra_estado_mexico_con_variantes_de_pieza(self):
		spec = {
			"doctype": "Pieza",
			"fields": [],
			"filters": {},
			"aggregations": [],
			"group_by": [],
		}
		out = api._completar_valor_especifico(
			spec, "lista los talleres del estado de mexico"
		)
		condicion = out["filters"]["estadolocalidad"]
		self.assertEqual(condicion[0], "in")
		variantes = {api._texto_normalizado(valor) for valor in condicion[1]}
		self.assertIn("mexico", variantes)
		self.assertIn("edo mex", variantes)


class TestAliasUniverso(FrappeTestCase):
	def setUp(self):
		alias_valores.limpiar_cache()
		self._creados = []

	def tearDown(self):
		for nombre in self._creados:
			if frappe.db.exists("IA Alias Dato", nombre):
				frappe.delete_doc("IA Alias Dato", nombre, force=True, ignore_permissions=True)
		alias_valores.limpiar_cache()

	def _crear(self, alias, canonico, universo):
		doc = frappe.get_doc(
			{
				"doctype": "IA Alias Dato",
				"campo": "estadolocalidad",
				"alias": alias,
				"valor_canonico": canonico,
				"universo": universo,
				"estado": "Validado",
				"activo": 1,
			}
		).insert(ignore_permissions=True)
		self._creados.append(doc.name)
		alias_valores.limpiar_cache()
		return doc

	def test_alias_de_universo_no_aplica_a_otros(self):
		self._crear("CDMX2", "Ciudad de México", "6")
		self.assertEqual(
			alias_valores.resolver_valor("estadolocalidad", "CDMX2", universo="6"),
			"Ciudad de México",
		)
		self.assertEqual(
			alias_valores.resolver_valor("estadolocalidad", "CDMX2", universo="1"),
			"CDMX2",
		)
		self.assertEqual(
			alias_valores.resolver_valor("estadolocalidad", "CDMX2"), "CDMX2"
		)
