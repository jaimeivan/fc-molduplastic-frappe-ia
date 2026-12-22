"""Persistencia y caché del catálogo de causas (`IA Causa`).

La lógica de reglas y evaluación vive en `causas.py`. Aquí se leen las causas
validadas y activas con su alcance de dimensiones, se cachean y se exponen al
análisis del chat.
"""

import frappe

CLAVE_CACHE_CAUSAS = "molduplastic_ia:causas:activas"
TTL_CACHE = 600

CAMPOS_DB = (
	"name", "clave", "titulo", "descripcion", "categoria", "analisis_tipo",
	"regla", "confianza_maxima", "estado", "activo", "aseguradora",
	"accion_recomendada", "playbook", "responsable", "version",
	"vigencia_desde", "vigencia_hasta", "parametros", "notas", "modified",
)


def limpiar_cache():
	try:
		frappe.cache().delete_value(CLAVE_CACHE_CAUSAS)
	except Exception:
		pass


def _tabla_disponible():
	try:
		return frappe.db.table_exists("IA Causa")
	except Exception:
		return False


def causas_activas(usa_cache=True):
	"""Causas validadas y activas con su alcance por dimensión."""
	if usa_cache:
		try:
			cacheado = frappe.cache().get_value(CLAVE_CACHE_CAUSAS)
			if cacheado is not None:
				return cacheado
		except Exception:
			pass
	if not _tabla_disponible():
		return []
	try:
		filas = frappe.get_all(
			"IA Causa",
			filters={"estado": "Validada", "activo": 1},
			fields=list(CAMPOS_DB),
			# Orden estable del catálogo: editar una causa no cambia el
			# desempate de las causas con la misma relevancia y confianza.
			order_by="clave asc",
		)
	except Exception:
		filas = []
	salida = []
	for fila in filas:
		try:
			alcance = frappe.get_all(
				"IA Meta Alcance",
				filters={"parent": fila.get("name"), "parenttype": "IA Causa"},
				fields=["dimension", "valor"],
			)
		except Exception:
			alcance = []
		salida.append({**dict(fila), "alcance": alcance})
	try:
		frappe.cache().set_value(CLAVE_CACHE_CAUSAS, salida, expires_in_sec=TTL_CACHE)
	except Exception:
		pass
	return salida


def causa_por_nombre(nombre, usa_cache=True):
	for fila in causas_activas(usa_cache=usa_cache):
		if fila.get("name") == nombre:
			return fila
	return None
