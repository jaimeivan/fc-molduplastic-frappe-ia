"""Crea la configuración inicial de cortes por dimensión (idempotente).

Las dimensiones de baja cardinalidad se guardan completas; las de alta
cardinalidad usan Top N + resto. El administrador puede editarlas después en
`IA Corte Dimension Config`.
"""

import frappe

from fc_molduplastic_frappe_ia.molduplastic_ia import calidad_datos

CONFIGS = (
	{
		"dimension": "plaza",
		"frecuencia": "Ambos",
		"incluir_todos": 1,
		"top_n": 0,
		"min_piezas": 1,
		"incluir_resto": 1,
	},
	{
		"dimension": "region",
		"frecuencia": "Ambos",
		"incluir_todos": 1,
		"top_n": 0,
		"min_piezas": 1,
		"incluir_resto": 1,
	},
	{
		"dimension": "estado",
		"frecuencia": "Ambos",
		"incluir_todos": 1,
		"top_n": 0,
		"min_piezas": 1,
		"incluir_resto": 1,
	},
	{
		"dimension": "marca",
		"frecuencia": "Ambos",
		"incluir_todos": 1,
		"top_n": 0,
		"min_piezas": 1,
		"incluir_resto": 1,
	},
	{
		"dimension": "tipo_carga",
		"frecuencia": "Ambos",
		"incluir_todos": 1,
		"top_n": 0,
		"min_piezas": 1,
		"incluir_resto": 1,
	},
	{
		"dimension": "estatus",
		"frecuencia": "Ambos",
		"incluir_todos": 1,
		"top_n": 0,
		"min_piezas": 1,
		"incluir_resto": 1,
	},
	{
		"dimension": "pais",
		"frecuencia": "Ambos",
		"incluir_todos": 1,
		"top_n": 0,
		"min_piezas": 1,
		"incluir_resto": 1,
	},
	{
		"dimension": "taller",
		"frecuencia": "Cierre",
		"incluir_todos": 0,
		"top_n": 50,
		"min_piezas": 50,
		"incluir_resto": 1,
	},
	{
		"dimension": "submarca",
		"frecuencia": "Cierre",
		"incluir_todos": 0,
		"top_n": 50,
		"min_piezas": 50,
		"incluir_resto": 1,
	},
	{
		"dimension": "modelo",
		"frecuencia": "Cierre",
		"incluir_todos": 0,
		"top_n": 50,
		"min_piezas": 50,
		"incluir_resto": 1,
	},
	{
		"dimension": "parte",
		"frecuencia": "Cierre",
		"incluir_todos": 0,
		"top_n": 50,
		"min_piezas": 50,
		"incluir_resto": 1,
	},
)


def execute():
	if not frappe.db.table_exists("IA Corte Dimension Config"):
		return
	metricas_base = ", ".join(calidad_datos.METRICAS_CORTE)
	for datos in CONFIGS:
		dimension = datos["dimension"]
		if frappe.db.exists("IA Corte Dimension Config", dimension):
			continue
		fila = dict(datos)
		fila.update(
			{
				"doctype": "IA Corte Dimension Config",
				"activo": 1,
				"metricas": metricas_base,
				"notas": "Configuración inicial automática. Editar según necesidad.",
			}
		)
		frappe.get_doc(fila).insert(ignore_permissions=True)
	frappe.db.commit()
