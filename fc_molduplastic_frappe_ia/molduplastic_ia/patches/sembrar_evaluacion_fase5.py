"""Carga los casos nuevos de evaluación (Fase 5): set dorado y revisión."""

import frappe

from fc_molduplastic_frappe_ia.molduplastic_ia.evaluacion import sembrar_desde_csv
from fc_molduplastic_frappe_ia.molduplastic_ia.evaluacion_continua import sembrar_set_dorado


def execute():
	creadas_revision = sembrar_desde_csv()
	creadas_dorado = sembrar_set_dorado()
	frappe.db.commit()
	if creadas_revision or creadas_dorado:
		print(
			"Evaluación Fase 5: "
			f"{creadas_revision} preguntas de revisión y {creadas_dorado} del set dorado."
		)
