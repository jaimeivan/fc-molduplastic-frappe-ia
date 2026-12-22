"""Siembra la configuración de alertas proactivas en el Single (idempotente).

Solo escribe las filas que aún no existen en `tabSingles` (o están vacías):
un valor guardado por el administrador, incluido un 0, se respeta.
"""

import frappe

DEFAULTS = {
	"alertas_activas": 1,
	"alertas_frecuencia": "Diario",
	"alertas_frescura_horas": 36,
	"alertas_enviar_correo": 0,
	"alertas_crear_conversacion": 1,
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
		if not existe or guardado in (None, ""):
			falta = True
		elif campo == "alertas_frescura_horas":
			try:
				falta = int(guardado or 0) <= 0
			except (TypeError, ValueError):
				falta = True
		else:
			falta = False
		if falta:
			settings.set(campo, valor)
			cambios = True
	if cambios:
		settings.save(ignore_permissions=True)
