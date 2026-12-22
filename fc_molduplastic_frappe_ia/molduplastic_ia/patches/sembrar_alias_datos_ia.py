"""Siembra en `IA Alias Dato` los alias que ya viven en código (idempotente).

Si una fila ya existe para `(campo, alias_normalizado)` no se toca: pudo haber
sido desactivada o editada por el administrador.
"""

import frappe

from fc_molduplastic_frappe_ia.molduplastic_ia import alias_valores


def execute():
	if not frappe.db.table_exists("IA Alias Dato"):
		return
	alias_valores.limpiar_cache()
	for fila in alias_valores.alias_conocidos():
		existente = frappe.db.exists(
			"IA Alias Dato",
			{
				"campo": fila["campo"],
				"alias_normalizado": fila["alias_normalizado"],
			},
		)
		if existente:
			continue
		frappe.get_doc({"doctype": "IA Alias Dato", **fila}).insert(
			ignore_permissions=True
		)
	alias_valores.limpiar_cache()
	frappe.db.commit()
