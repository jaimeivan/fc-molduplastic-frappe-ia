"""Carga en `IA Causa` las causas de rezago gobernadas que falten (idempotente)."""

import json

import frappe

from fc_molduplastic_frappe_ia.molduplastic_ia import catalogo_causas, causas

REGLAS_REZAGO = {
	"rezago_cohorte_explica_faltante",
	"cohorte_inmadura",
	"rezago_arrastre_alto",
	"rezago_no_recolectado_alto",
	"rezago_cohorte_concentrado_en_dimension",
	"restatement_concentrado_en_dimension",
}


def execute():
	if not frappe.db.table_exists("IA Causa"):
		return
	for fila in causas.CAUSAS_DEFECTO:
		if fila.get("regla") not in REGLAS_REZAGO:
			continue
		if frappe.db.exists("IA Causa", {"clave": fila["clave"]}):
			continue
		frappe.get_doc(
			{
				"doctype": "IA Causa",
				"clave": fila["clave"],
				"titulo": fila.get("titulo") or "",
				"descripcion": fila.get("descripcion") or "",
				"categoria": fila.get("categoria") or "Otros",
				"analisis_tipo": fila.get("analisis_tipo") or "General",
				"regla": fila["regla"],
				"confianza_maxima": fila.get("confianza_maxima") or "Hipotesis",
				"estado": fila.get("estado") or "Validada",
				"activo": fila.get("activo", 1),
				"accion_recomendada": fila.get("accion_recomendada") or "",
				"parametros": json.dumps(fila.get("parametros") or {}, ensure_ascii=False),
				"version": 1,
				"responsable": "Administrator",
			}
		).insert(ignore_permissions=True)
	catalogo_causas.limpiar_cache()
	frappe.db.commit()
