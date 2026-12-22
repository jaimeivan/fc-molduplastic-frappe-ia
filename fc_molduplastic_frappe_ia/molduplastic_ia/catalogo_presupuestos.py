"""Persistencia y caché de presupuestos (`IA Presupuesto`).

La ejecución y los cálculos viven en `presupuestos.py`. Aquí se leen los
presupuestos activos con su alcance de dimensiones y se cachean para las
alertas, los endpoints y el tablero.
"""

import frappe

CLAVE_CACHE_PRESUPUESTOS = "molduplastic_ia:presupuestos:activos"
TTL_CACHE = 600

CAMPOS_DB = (
	"name", "etiqueta", "metrica", "metrica_clave", "periodo", "anio",
	"periodo_numero", "desde", "hasta", "valor_presupuestado", "tolerancia_pct",
	"aseguradora", "estado", "notas", "modified",
)


def limpiar_cache():
	try:
		frappe.cache().delete_value(CLAVE_CACHE_PRESUPUESTOS)
	except Exception:
		pass


def _tabla_disponible():
	try:
		return frappe.db.table_exists("IA Presupuesto")
	except Exception:
		return False


def presupuestos_activos(usa_cache=True):
	"""Lista de presupuestos activos con su alcance de dimensiones."""
	if usa_cache:
		try:
			cacheado = frappe.cache().get_value(CLAVE_CACHE_PRESUPUESTOS)
			if cacheado is not None:
				return cacheado
		except Exception:
			pass
	if not _tabla_disponible():
		return []
	try:
		filas = frappe.get_all(
			"IA Presupuesto",
			filters={"estado": "Activo"},
			fields=list(CAMPOS_DB),
			order_by="etiqueta asc, name asc",
		)
	except Exception:
		filas = []
	salida = []
	for fila in filas:
		try:
			alcance = frappe.get_all(
				"IA Meta Alcance",
				filters={"parent": fila.get("name"), "parenttype": "IA Presupuesto"},
				fields=["dimension", "valor"],
			)
		except Exception:
			alcance = []
		salida.append({**dict(fila), "alcance": alcance})
	try:
		frappe.cache().set_value(
			CLAVE_CACHE_PRESUPUESTOS, salida, expires_in_sec=TTL_CACHE
		)
	except Exception:
		pass
	return salida


def presupuesto_por_nombre(nombre, usa_cache=True):
	for fila in presupuestos_activos(usa_cache=usa_cache):
		if fila.get("name") == nombre:
			return fila
	return None
