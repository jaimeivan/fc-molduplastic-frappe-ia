"""Días máximos del análisis completo: de 31 (un mes) a 366 (un año).

El dueño preguntó por qué el asistente contestaba "El análisis completo solo
está disponible para periodos de un mes" cuando pedía un trimestre o un año.
El tope estaba en 31 días. Se sube a un año para que trimestres, semestres y
años se analicen; el presupuesto de tiempo sigue protegiendo la respuesta.

Solo cambia el valor 31 (el default anterior): un valor elegido por el
administrador (60, 90…) se respeta.
"""

import frappe


def execute():
	guardado = frappe.db.sql(
		"SELECT value FROM `tabSingles` WHERE doctype = %s AND field = %s",
		("Molduplastic IA Settings", "dias_maximos_analisis"),
	)
	if guardado and str(guardado[0][0]) != "31":
		return
	s = frappe.get_single("Molduplastic IA Settings")
	s.dias_maximos_analisis = 366
	s.save(ignore_permissions=True)
