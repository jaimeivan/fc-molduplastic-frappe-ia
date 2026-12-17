"""Carga los chips iniciales en las filas de `IA Ayuda` que aún no los tienen.

Idempotente: si la fila ya trae `sugerencias` (aunque el administrador la haya
editado o vaciado), no se toca. Los chips quedan editables en
`Molduplastic IA Settings > Ayuda > Sugerencias`.
"""

import frappe

from fc_molduplastic_frappe_ia.molduplastic_ia import ayuda


def execute():
	if not frappe.db.table_exists("IA Ayuda"):
		return
	s = frappe.get_single("Molduplastic IA Settings")
	cambio = False
	for fila in s.get("ayuda") or []:
		if (fila.get("sugerencias") or "").strip():
			continue
		texto = " | ".join(ayuda.sugerencias_defecto(fila.get("clave")))
		if texto:
			fila.sugerencias = texto
			cambio = True
	if cambio:
		s.save(ignore_permissions=True)
