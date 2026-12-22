"""Carga en `IA Causa` las causas operativas que falten (idempotente).

No toca causas existentes ni ajustes del administrador; agrega las claves
nuevas de `causas.CAUSAS_DEFECTO` relacionadas con Pieza, Recolección y
Recolector.
"""

import json

import frappe

from fc_molduplastic_frappe_ia.molduplastic_ia import catalogo_causas, causas

REGLAS_OPERATIVAS = {
	"pieza_sin_recoleccion",
	"pieza_estado_inconsistente",
	"desalineacion_recolector_taller",
	"pieza_sin_ruta",
	"recoleccion_sin_piezas",
	"recoleccion_estancada",
	"recolector_inactivo_con_carga",
	"recolector_sin_ruta_en_taller",
	"taller_sin_cobertura",
}


def execute():
	if not frappe.db.table_exists("IA Causa"):
		return
	for fila in causas.CAUSAS_DEFECTO:
		if fila.get("regla") not in REGLAS_OPERATIVAS:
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
