"""Carga el set dorado de evaluación continua (idempotente por id)."""

import frappe

from fc_molduplastic_frappe_ia.molduplastic_ia.evaluacion_continua import sembrar_set_dorado


def execute():
	creadas = sembrar_set_dorado()
	frappe.db.commit()
	if creadas:
		print(f"Set dorado de evaluación continua: {creadas} filas cargadas.")
