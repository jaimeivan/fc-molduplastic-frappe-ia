"""Siembra los valores iniciales de observabilidad en el Single (idempotente)."""

import frappe

DEFAULTS = {
	"observabilidad_activa": 1,
	"observabilidad_enviar_correo": 0,
	"observabilidad_destinatarios": "",
	"observabilidad_umbral_spec_rechazada": 1,
	"observabilidad_umbral_fallos": 3,
	"observabilidad_umbral_fallback_pct": 5.0,
	"observabilidad_retencion_dias": 90,
}


def _valor_guardado(campo):
	filas = frappe.db.sql(
		"SELECT value FROM `tabSingles` WHERE doctype = %s AND field = %s",
		("Molduplastic IA Settings", campo),
	)
	if not filas:
		return None, False
	return filas[0][0], True


def execute():
	if not frappe.db.exists("DocType", "Molduplastic IA Settings"):
		return
	settings = frappe.get_single("Molduplastic IA Settings")
	cambios = False
	for campo, valor in DEFAULTS.items():
		guardado, existe = _valor_guardado(campo)
		if not existe or (guardado in (None, "") and valor != ""):
			settings.set(campo, valor)
			cambios = True
	if cambios:
		settings.save(ignore_permissions=True)
