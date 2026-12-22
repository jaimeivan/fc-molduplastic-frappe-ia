"""Índices para las consultas de historial de `IA Corte Dimension` (idempotente)."""

import frappe

INDICES = (
	("idx_ia_corte_dim_hist", ["aseguradora", "periodo", "dimension", "fecha_corte"]),
	("idx_ia_corte_dim_valor", ["metrica_clave", "dimension", "valor_dimension", "fecha_corte"]),
	("idx_ia_corte_dim_corte", ["corte", "dimension"]),
)


def execute():
	if not frappe.db.table_exists("IA Corte Dimension"):
		return
	for nombre, campos in INDICES:
		try:
			frappe.db.add_index("IA Corte Dimension", list(campos), nombre)
		except Exception:
			frappe.log_error(
				title="IA: índice de corte por dimensión",
				message=f"{nombre}: {frappe.get_traceback()}",
			)
	frappe.db.commit()
