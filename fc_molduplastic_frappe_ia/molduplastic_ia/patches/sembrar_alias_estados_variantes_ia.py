"""Siembra alias de estados y variantes remotas/autopronto (idempotente).

Completa `IA Alias Dato` con las variantes de `estadolocalidad` que traen
sufijo REMOTO/AUTOPRONTO y con los nombres de ciudad mapeados a su estado
canónico. Si una fila ya existe para `(campo, alias_normalizado)` no se toca:
pudo haber sido desactivada o editada por el administrador.
"""

import frappe

from fc_molduplastic_frappe_ia.molduplastic_ia import alias_valores


def execute():
	if not frappe.db.table_exists("IA Alias Dato"):
		return
	alias_valores.limpiar_cache()
	for fila in alias_valores.alias_conocidos():
		existente = frappe.db.get_value(
			"IA Alias Dato",
			{
				"campo": fila["campo"],
				"alias_normalizado": fila["alias_normalizado"],
			},
			["name", "alias", "origen"],
			as_dict=True,
		)
		if existente:
			# Conserva la escritura acentuada de las semillas de Código (el
			# alias normalizado no cambia); respeta filas manuales/universo.
			if (
				existente.get("origen") == "Código"
				and existente.get("alias") != fila["alias"]
			):
				frappe.db.set_value(
					"IA Alias Dato", existente["name"], "alias", fila["alias"]
				)
			continue
		frappe.get_doc({"doctype": "IA Alias Dato", **fila}).insert(
			ignore_permissions=True
		)
	alias_valores.limpiar_cache()
	frappe.db.commit()
