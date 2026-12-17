"""Carga los textos iniciales de `Molduplastic IA Settings > Ayuda` (idempotente).

El administrador es el dueño de estos textos: si una fila ya existe no se
toca (pudo haberla editado o desactivado). Si la tabla está vacía se llenan
las entradas de `ayuda.AYUDA_DEFECTO`.
"""

import frappe

from fc_molduplastic_frappe_ia.molduplastic_ia import ayuda


def execute():
	if not frappe.db.table_exists("IA Ayuda"):
		return
	s = frappe.get_single("Molduplastic IA Settings")
	if s.get("ayuda"):
		return
	for fila in ayuda.AYUDA_DEFECTO:
		s.append(
			"ayuda",
			{
				"clave": fila["clave"],
				"titulo": fila.get("titulo") or "",
				"contenido": fila.get("contenido") or "",
				"sugerencias": " | ".join(
					ayuda.sugerencias_defecto(fila["clave"])
				),
				"activo": 1,
				"orden": fila.get("orden") or 0,
			},
		)
	s.save(ignore_permissions=True)
