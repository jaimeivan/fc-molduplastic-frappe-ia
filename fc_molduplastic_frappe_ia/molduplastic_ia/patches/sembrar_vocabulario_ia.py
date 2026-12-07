"""Carga el vocabulario de código en `IA Vocabulario` (idempotente).

Las reglas siguen viviendo en `vocabulario.REGLAS`; la tabla es la copia
editable: el administrador puede agregar sinónimos nuevos o desactivar una
regla de código. Si una fila ya existe no se toca (pudo haberla desactivado el
administrador).
"""

import frappe

from fc_molduplastic_frappe_ia.molduplastic_ia import vocabulario


def execute():
	if not frappe.db.table_exists("IA Vocabulario"):
		return
	vocabulario.limpiar_cache()
	for termino, canonico in vocabulario.REGLAS:
		clave = vocabulario.normalizar_termino(termino)
		if not clave or frappe.db.exists("IA Vocabulario", {"termino": clave}):
			continue
		frappe.get_doc(
			{
				"doctype": "IA Vocabulario",
				"termino": clave,
				"canonico": canonico,
				"activo": 1,
				"origen": "Código",
			}
		).insert(ignore_permissions=True)
	vocabulario.limpiar_cache()
	frappe.db.commit()
