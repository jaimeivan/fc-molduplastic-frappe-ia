"""Carga los textos de ayuda de la nueva arquitectura que falten (idempotente).

No toca filas existentes ni textos editados por el administrador: solo agrega
las claves `arquitectura_*` de `ayuda.AYUDA_DEFECTO` que aún no estén en
`Molduplastic IA Settings > Ayuda`.
"""

import frappe

from fc_molduplastic_frappe_ia.molduplastic_ia import ayuda


def execute():
	if not frappe.db.table_exists("IA Ayuda"):
		return
	s = frappe.get_single("Molduplastic IA Settings")
	existentes = {
		str(fila.get("clave") or "").strip()
		for fila in (s.get("ayuda") or [])
		if str(fila.get("clave") or "").strip()
	}
	cambios = False
	for fila in ayuda.AYUDA_DEFECTO:
		clave = str(fila.get("clave") or "")
		if not clave.startswith("arquitectura_") or clave in existentes:
			continue
		s.append(
			"ayuda",
			{
				"clave": clave,
				"titulo": fila.get("titulo") or "",
				"contenido": fila.get("contenido") or "",
				"sugerencias": " | ".join(
					ayuda.sugerencias_defecto(clave)
				),
				"activo": 1,
				"orden": fila.get("orden") or 0,
			},
		)
		existentes.add(clave)
		cambios = True
	if cambios:
		s.save(ignore_permissions=True)
