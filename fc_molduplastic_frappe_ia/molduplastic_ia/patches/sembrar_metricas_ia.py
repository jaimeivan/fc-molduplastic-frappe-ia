"""Carga las medidas base en `IA Metrica` (idempotente).

Las medidas siguen viviendo en `medidas.py`; la tabla es el catálogo editable:
el administrador puede agregar fórmulas gobernadas y ver la definición de cada
medida base. Si una fila ya existe no se toca, para no pisar ajustes hechos en
el catálogo.
"""

import frappe

from fc_molduplastic_frappe_ia.molduplastic_ia import catalogo_metricas, medidas, metricas


def execute():
	if not frappe.db.table_exists("IA Metrica"):
		return
	catalogo_metricas.limpiar_cache()
	for clave, base in medidas.MEDIDAS.items():
		if frappe.db.exists("IA Metrica", {"clave": clave}):
			continue
		unidad = metricas.UNIDAD_POR_MEDIDA.get(clave, "Número")
		direccion = metricas.DIRECCION_POR_MEDIDA.get(clave, "Neutral")
		doc = frappe.get_doc(
			{
				"doctype": "IA Metrica",
				"clave": clave,
				"etiqueta": base.get("etiqueta") or clave,
				"expresion": clave,
				"estado": "Validado",
				"origen": "Código",
				"unidad": unidad,
				"direccion": direccion,
				"definicion": base.get("definicion") or "",
				"sinonimos": "",
				"dimensiones_permitidas": "",
				"granularidad_minima": "Mes",
				"version": 1,
				"responsable": "Administrator",
			}
		)
		doc.insert(ignore_permissions=True)
	catalogo_metricas.limpiar_cache()
	frappe.db.commit()
