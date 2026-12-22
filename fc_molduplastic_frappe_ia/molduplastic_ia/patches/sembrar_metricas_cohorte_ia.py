"""Siembra en `IA Metrica` las métricas de cohorte para cortes (idempotente).

Las métricas base viven en `medidas.py` y se crean como `Validado`; si una fila
ya existe no se toca para no pisar ajustes del catálogo.
"""

import frappe

from fc_molduplastic_frappe_ia.molduplastic_ia import catalogo_metricas, medidas, metricas

METRICAS_COHORTE = (
	"cohorte_ingresadas",
	"cohorte_recolectadas_en_periodo",
	"cohorte_recolectadas_acumuladas",
	"cohorte_pendientes",
	"cohorte_no_recolectadas",
	"cohorte_no_recolectadas_posteriores",
)


def execute():
	if not frappe.db.table_exists("IA Metrica"):
		return
	catalogo_metricas.limpiar_cache()
	for clave in METRICAS_COHORTE:
		if frappe.db.exists("IA Metrica", {"clave": clave}):
			continue
		base = medidas.MEDIDAS.get(clave) or {}
		if not base:
			continue
		doc = frappe.get_doc(
			{
				"doctype": "IA Metrica",
				"clave": clave,
				"etiqueta": base.get("etiqueta") or clave,
				"expresion": clave,
				"estado": "Validado",
				"origen": "Código",
				"unidad": metricas.UNIDAD_POR_MEDIDA.get(clave, "Número"),
				"direccion": metricas.DIRECCION_POR_MEDIDA.get(clave, "Neutral"),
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
