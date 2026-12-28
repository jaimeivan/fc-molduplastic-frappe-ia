"""Tests de ui_bootstrap y del aislamiento de tenant en los indicadores."""

from unittest.mock import patch

import frappe
from frappe.tests.utils import FrappeTestCase

from fc_molduplastic_frappe_ia.molduplastic_ia import api, llm_factory, ui_api
from fc_molduplastic_frappe_ia.molduplastic_ia.permissions import lista_aseguradoras

USUARIO_GNP = "pruebas.gnp@molduplastic.test"


def _usuario(email, roles=()):
	doc = frappe.get_doc(
		{
			"doctype": "User",
			"email": email,
			"first_name": "Ui",
			"last_name": "Test",
			"user_type": "System User",
			"send_welcome_email": 0,
		}
	).insert(ignore_permissions=True)
	for rol in roles:
		doc.add_roles(rol)
	return doc.name


class TestBootstrap(FrappeTestCase):
	def setUp(self):
		frappe.set_user("Administrator")
		self.addCleanup(frappe.set_user, "Administrator")

	def test_admin_ve_todas_las_aseguradoras(self):
		datos = ui_api.ui_bootstrap()
		self.assertTrue(datos["es_admin"])
		self.assertEqual(datos["universo_por_defecto"], "TODAS")
		self.assertEqual(len(datos["aseguradoras"]), len(lista_aseguradoras()))
		self.assertTrue(datos["modulos"]["plantillas"])

	def test_usuario_normal_solo_ve_las_suyas(self):
		frappe.set_user(USUARIO_GNP)
		datos = ui_api.ui_bootstrap()
		self.assertFalse(datos["es_admin"])
		self.assertEqual(datos["universo_por_defecto"], "6")
		self.assertEqual([str(a["name"]) for a in datos["aseguradoras"]], ["6"])
		self.assertFalse(datos["modulos"]["plantillas"])

	def test_system_manager_cuenta_como_admin(self):
		usuario = _usuario("ui.sm@molduplastic.test", roles=("System Manager",))
		frappe.set_user(usuario)
		datos = ui_api.ui_bootstrap()
		self.assertTrue(datos["es_admin"])
		self.assertEqual(datos["universo_por_defecto"], "TODAS")
		self.assertEqual(len(datos["aseguradoras"]), len(lista_aseguradoras()))

	def test_guest_no_entra(self):
		frappe.set_user("Guest")
		with self.assertRaises(frappe.PermissionError):
			ui_api.ui_bootstrap()


class TestTenantEnIndicadores(FrappeTestCase):
	def setUp(self):
		frappe.set_user(USUARIO_GNP)
		self.addCleanup(frappe.set_user, "Administrator")

	def test_no_escapa_de_su_tenant(self):
		with self.assertRaises(frappe.PermissionError):
			ui_api.ui_guardar_indicador({"indicador": "ajena", "aseguradora": "7"})

	def test_toma_su_aseguradora_si_no_manda(self):
		res = ui_api.ui_guardar_indicador({"indicador": "propia"})
		self.assertEqual(str(res["indicador"]["aseguradora"]), "6")

	def test_admin_puede_dejarla_vacia(self):
		frappe.set_user("Administrator")
		res = ui_api.ui_guardar_indicador({"indicador": "global"})
		self.assertFalse(res["indicador"]["aseguradora"])

	def test_admin_puede_elegir_una(self):
		frappe.set_user("Administrator")
		res = ui_api.ui_guardar_indicador({"indicador": "de hdi", "aseguradora": "7"})
		self.assertEqual(str(res["indicador"]["aseguradora"]), "7")


class TestErrorServicioNoDisponible(FrappeTestCase):
	def setUp(self):
		frappe.set_user(USUARIO_GNP)
		self.addCleanup(frappe.set_user, "Administrator")

	def test_api_ask_muestra_mensaje_generico_sin_detalle_del_proveedor(self):
		detalle = "Ningún proveedor disponible: timeout interno de deepseek"
		with patch.object(
			api, "generate_spec",
			side_effect=llm_factory.LLMConfigError(detalle),
		):
			res = api.ask("¿cuántas piezas hay?")
		self.assertFalse(res["ok"])
		self.assertEqual(
			res["mensaje"], llm_factory.MENSAJE_SERVICIO_IA_NO_DISPONIBLE
		)
		self.assertIn("servicio de IA no está disponible", res["mensaje"])
		self.assertIn("correo electrónico al administrador", res["mensaje"])
		self.assertNotIn("Ningún proveedor", res["mensaje"])
		self.assertNotIn("deepseek", res["mensaje"])
		self.assertNotIn("timeout", res["mensaje"])
		self.assertTrue(res.get("consulta_id"))

	def test_ui_ask_muestra_el_mismo_mensaje_generico(self):
		detalle = "Ningún proveedor disponible: HTTP 503 upstream"
		with patch.object(
			api, "generate_spec",
			side_effect=llm_factory.LLMConfigError(detalle),
		):
			res = ui_api.ui_ask("¿cuántas piezas hay?")
		self.assertFalse(res["ok"])
		self.assertEqual(
			res["mensaje"], llm_factory.MENSAJE_SERVICIO_IA_NO_DISPONIBLE
		)
		self.assertNotIn("Ningún proveedor", res["mensaje"])
		self.assertNotIn("HTTP 503", res["mensaje"])

	def test_ui_ask_seguimiento_conserva_ficha_y_cambia_periodo(self):
		with patch.object(api, "generate_spec") as generar, \
			patch.object(api, "explain") as explicar:
			primera = ui_api.ui_ask(
				"ficha de taller GWM SOLANA ACUEDUCTO",
				universo="6",
			)
			conv = primera.get("conversacion") or ""
			self.addCleanup(self._borrar_conversacion, conv)
			seguimiento = ui_api.ui_ask(
				"en septiembre",
				conversacion=conv,
				universo="6",
			)
		self.assertTrue(primera.get("ok"), primera)
		self.assertTrue(seguimiento.get("ok"), seguimiento)
		self.assertEqual(seguimiento.get("seguimiento", {}).get("tipo"), "datos")
		self.assertEqual(seguimiento["columnas"], ["Concepto", "Valor"])
		self.assertEqual(
			seguimiento["presentacion"]["columnas"], ["Concepto", "Valor"]
		)
		self.assertEqual(
			[f[0] for f in seguimiento["presentacion"]["filas"]],
			[
				"Ingresadas",
				"Recolectadas",
				"Rezagadas recolectadas",
				"No recolectadas",
				"Pendientes",
				"Efectividad",
				"Marcas",
				"Tipo CDR",
				"Variación de efectividad vs período anterior",
			],
		)
		self.assertIn(["Tipo CDR", "Agencia"], seguimiento["presentacion"]["filas"])
		self.assertIn("Ficha del taller GWM SOLANA ACUEDUCTO", seguimiento["respuesta"])
		self.assertIn("1 de septiembre de 2026", seguimiento["respuesta"])
		self.assertEqual(
			seguimiento["spec"]["filters"]["taller_asignado"],
			["=", "GWM SOLANA ACUEDUCTO"],
		)
		self.assertEqual(
			seguimiento["spec"]["filters"]["fecha_hora_carga"][1:],
			["2026-09-01 00:00:00", "2026-09-30 23:59:59"],
		)
		generar.assert_not_called()
		explicar.assert_not_called()

	def test_ui_ask_cambio_de_tema_no_hereda_filtros_de_la_ficha(self):
		with patch.object(api, "generate_spec") as generar, \
			patch.object(api, "explain") as explicar, \
			patch.object(api, "_llamada_normalizacion_lexica", side_effect=RuntimeError("sin modelo")):
			primera = ui_api.ui_ask(
				"ficha de taller GWM SOLANA ACUEDUCTO",
				universo="6",
			)
			conv = primera.get("conversacion") or ""
			self.addCleanup(self._borrar_conversacion, conv)
			segunda = ui_api.ui_ask(
				"ficha de CELLINI",
				conversacion=conv,
				universo="6",
			)
		self.assertTrue(segunda.get("ok"), segunda)
		self.assertTrue(segunda["seguimiento"]["cambio_tema"])
		self.assertEqual(segunda["seguimiento"]["relacion"], "cambio_tema")
		self.assertEqual(
			segunda["spec"]["filters"]["taller_asignado"], ["=", "CELLINI"]
		)
		self.assertIn("Ficha del taller CELLINI", segunda["respuesta"])
		self.assertEqual(segunda["columnas"], ["Concepto", "Valor"])
		generar.assert_not_called()
		explicar.assert_not_called()

	def _borrar_conversacion(self, conv):
		if not conv:
			return
		for mensaje in frappe.get_all(
			"IA Mensaje", filters={"parent": conv}, pluck="name"
		):
			frappe.delete_doc("IA Mensaje", mensaje, force=True, ignore_permissions=True)
		if frappe.db.exists("IA Conversacion", conv):
			frappe.delete_doc(
				"IA Conversacion", conv, force=True, ignore_permissions=True
			)

	def test_ui_ask_ficha_taller_presentacion_concepto_valor(self):
		with patch.object(api, "generate_spec") as generar, \
			patch.object(api, "explain") as explicar:
			res = ui_api.ui_ask(
				"ficha de taller GWM SOLANA ACUEDUCTO",
				periodo="personalizado",
				desde="2026-09-01",
				hasta="2026-09-30",
			)
		self.assertTrue(res.get("ok"), res)
		self.assertNotIn("No entendí", res.get("respuesta") or "")
		self.assertEqual(res["columnas"], ["Concepto", "Valor"])
		self.assertEqual(res["presentacion"]["columnas"], ["Concepto", "Valor"])
		self.assertEqual(
			[f[0] for f in res["presentacion"]["filas"]],
			[
				"Ingresadas",
				"Recolectadas",
				"Rezagadas recolectadas",
				"No recolectadas",
				"Pendientes",
				"Efectividad",
				"Marcas",
				"Tipo CDR",
				"Variación de efectividad vs período anterior",
			],
		)
		self.assertIn(["Tipo CDR", "Agencia"], res["presentacion"]["filas"])
		self.assertEqual(
			res["spec"]["filters"]["taller_asignado"],
			["=", "GWM SOLANA ACUEDUCTO"],
		)
		generar.assert_not_called()
		explicar.assert_not_called()
