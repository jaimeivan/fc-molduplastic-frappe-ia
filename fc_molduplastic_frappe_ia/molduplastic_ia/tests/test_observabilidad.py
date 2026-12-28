"""Observabilidad técnica separada de IA Alerta."""

import datetime
from unittest.mock import patch

import frappe
from frappe.tests.utils import FrappeTestCase
from frappe.utils import now_datetime

from fc_molduplastic_frappe_ia.molduplastic_ia import api, observabilidad

MARCA = "TEST-OBS-"
FECHA = datetime.datetime(2020, 1, 2, 10, 0, 0)


def _limpiar():
	eventos = set(
		frappe.get_all(
			"IA Evento Observabilidad",
			filters={"pregunta": ["like", f"%{MARCA}%"]},
			pluck="name",
		)
	) | set(
		frappe.get_all(
			"IA Evento Observabilidad",
			filters={"consulta_id": ["like", f"%{MARCA}%"]},
			pluck="name",
		)
	)
	for nombre in eventos:
		frappe.delete_doc("IA Evento Observabilidad", nombre, force=True, ignore_permissions=True)
	for nombre in frappe.get_all(
		"IA Resumen Observabilidad",
		filters={"titulo": ["like", f"%{MARCA}%"]},
		pluck="name",
	):
		frappe.delete_doc("IA Resumen Observabilidad", nombre, force=True, ignore_permissions=True)
	for nombre in frappe.get_all(
		"IA API Log",
		filters={"consulta_id": ["like", f"%{MARCA}%"]},
		pluck="name",
	):
		frappe.delete_doc("IA API Log", nombre, force=True, ignore_permissions=True)


class TestObservabilidad(FrappeTestCase):
	def setUp(self):
		frappe.flags.ia_observabilidad = True
		self.addCleanup(setattr, frappe.flags, "ia_observabilidad", False)
		self.addCleanup(_limpiar)
		_limpiar()

	def test_registrar_evento_deduplica_y_acumula(self):
		nombre = observabilidad.registrar_evento(
			"medida_reparada",
			severidad="Info",
			pregunta=f"{MARCA} cuantos faros no han sido recolectados",
			operacion="interpretacion",
			medida_esperada="no_recolectadas",
			medida_final="piezas",
			detalle={"x": 1},
			cuando=FECHA,
		)
		otro = observabilidad.registrar_evento(
			"medida_reparada",
			severidad="Advertencia",
			pregunta=f"{MARCA} cuantos faros no han sido recolectados",
			operacion="interpretacion",
			medida_esperada="no_recolectadas",
			medida_final="piezas",
			detalle={"x": 1},
			cuando=FECHA + datetime.timedelta(hours=1),
		)
		self.assertEqual(nombre, otro)
		doc = frappe.get_doc("IA Evento Observabilidad", nombre)
		self.assertEqual(doc.veces, 2)
		self.assertEqual(doc.severidad, "Advertencia")
		self.assertEqual(doc.medida_esperada, "no_recolectadas")
		self.assertEqual(doc.medida_final, "piezas")

	def test_resumen_y_alertas_tecnicas(self):
		observabilidad.registrar_evento(
			"spec_rechazada",
			severidad="Critica",
			pregunta=f"{MARCA} spec rechazada",
			consulta_id=f"{MARCA}cid",
			operacion="generate_spec",
			detalle={"error": "filtro:parte:faros"},
			cuando=FECHA,
		)
		observabilidad.registrar_evento(
			"contrato_incumplido",
			severidad="Critica",
			pregunta=f"{MARCA} contrato",
			operacion="contrato",
			detalle={"faltantes": ["filtro:parte:faros"]},
			cuando=FECHA,
		)
		for i in range(3):
			observabilidad.registrar_evento(
				"respuesta_vacia",
				severidad="Info",
				pregunta=f"{MARCA} vacia {i}",
				operacion="respuesta",
				cuando=FECHA + datetime.timedelta(minutes=i),
			)
		resumen = observabilidad.resumir_periodo(
			FECHA - datetime.timedelta(hours=1),
			FECHA + datetime.timedelta(hours=2),
		)
		self.assertGreaterEqual(resumen["spec_rechazadas"], 1)
		self.assertGreaterEqual(resumen["errores_contrato"], 1)
		self.assertGreaterEqual(resumen["respuesta_vacia"], 3)
		alertas = observabilidad.evaluar_alertas(
			resumen,
			{
				"umbral_spec_rechazada": 1,
				"umbral_fallos": 2,
				"umbral_fallback_pct": 5.0,
			},
		)
		codigos = {a["codigo"] for a in alertas}
		self.assertIn("spec_rechazada", codigos)
		self.assertIn("contrato_incumplido", codigos)

	def test_revision_sin_datos_guarda_resumen_sin_correo(self):
		with patch.object(observabilidad, "config_observabilidad", return_value={
			**observabilidad.DEFAULTS_CONFIG,
			"destinatarios": "ops@example.com",
			"enviar_correo": True,
		}), patch.object(observabilidad.frappe, "sendmail") as mail:
			res = observabilidad.ejecutar_revision(
				horas=24, frecuencia="Diaria", ahora=FECHA,
				forzar=True, enviar_correo=False,
			)
		self.assertTrue(res["ok"])
		self.assertFalse(res["enviado"])
		self.assertEqual(res["estado"], "Sin novedades")
		self.assertTrue(frappe.db.exists("IA Resumen Observabilidad", res["resumen"]))
		mail.assert_not_called()
		frappe.delete_doc(
			"IA Resumen Observabilidad", res["resumen"], force=True, ignore_permissions=True
		)

	def test_revision_envia_correo_solo_con_alerta_tecnica(self):
		observabilidad.registrar_evento(
			"spec_rechazada",
			severidad="Critica",
			pregunta=f"{MARCA} faros",
			consulta_id=f"{MARCA}f",
			operacion="generate_spec",
			detalle={"error": "spec rechazada"},
			cuando=FECHA,
		)
		cfg = {
			**observabilidad.DEFAULTS_CONFIG,
			"enviar_correo": True,
			"destinatarios": "ops@example.com",
		}
		with patch.object(observabilidad, "config_observabilidad", return_value=cfg), \
			patch.object(observabilidad.frappe, "sendmail") as mail:
			res = observabilidad.ejecutar_revision(
				horas=24, frecuencia="Diaria",
				ahora=FECHA + datetime.timedelta(hours=2), forzar=True,
			)
		self.assertTrue(res["enviado"])
		self.assertEqual(res["estado"], "Enviado")
		mail.assert_called_once()
		self.assertIn("ops@example.com", mail.call_args.kwargs["recipients"])
		self.assertTrue(frappe.db.exists("IA Resumen Observabilidad", res["resumen"]))
		frappe.delete_doc(
			"IA Resumen Observabilidad", res["resumen"], force=True, ignore_permissions=True
		)

	def test_no_crea_ia_alerta_de_negocio(self):
		antes = frappe.db.count("IA Alerta")
		observabilidad.registrar_evento(
			"spec_rechazada",
			severidad="Critica",
			pregunta=f"{MARCA} alerta separada",
			detalle={"error": "x"},
			cuando=FECHA,
		)
		self.assertEqual(frappe.db.count("IA Alerta"), antes)

	def test_log_llamada_registra_evento_de_spec_rechazada(self):
		api._log_llamada(
			{}, "generate_spec", "Spec rechazada", f"{MARCA}cid-log",
			"Administrator", None, error="filtro:parte:faros",
		)
		eventos = frappe.get_all(
			"IA Evento Observabilidad",
			filters={"consulta_id": f"{MARCA}cid-log"},
			fields=["name", "tipo_evento", "severidad"],
		)
		self.assertTrue(eventos)
		self.assertEqual(eventos[0]["tipo_evento"], "spec_rechazada")
		self.assertEqual(eventos[0]["severidad"], "Critica")
