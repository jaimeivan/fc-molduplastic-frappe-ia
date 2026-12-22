"""Siembra la configuración del punto 5 en el Single (idempotente).

Solo escribe filas ausentes o vacías en `tabSingles`: un valor del
administrador (incluido un 0) se respeta.
"""

import frappe

DEFAULTS = {
	"cache_agregados_activa": 1,
	"materializacion_activa": 1,
	"cache_agregados_ttl_seg": 600,
	"materializacion_ttl_seg": 3600,
	"evaluacion_activa": 1,
	"evaluacion_universo": "TODAS",
	"evaluacion_min_exactitud": 90,
	"evaluacion_min_ok": 90,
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
			settings.set(campo, valor)
			cambios = True
	if cambios:
		settings.save(ignore_permissions=True)
