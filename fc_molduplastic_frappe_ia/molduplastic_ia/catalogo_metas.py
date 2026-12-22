"""Persistencia y caché de las metas de negocio (`IA Meta`).

La lógica pura de rangos, alcance y cumplimiento vive en `metas.py`. Aquí se
leen las metas activas de la base, se cachean y se ofrecen al aplicador de
métricas y a la efectividad.
"""

import frappe

from fc_molduplastic_frappe_ia.molduplastic_ia import metas

CLAVE_CACHE_METAS = "molduplastic_ia:metas:activas"
TTL_CACHE = 600

CAMPOS_DB = (
	"name", "metrica", "metrica_clave", "etiqueta", "periodo", "anio",
	"periodo_numero", "desde", "hasta", "meta_valor", "tolerancia", "estado",
	"notas", "modified",
)


def limpiar_cache():
	try:
		frappe.cache().delete_value(CLAVE_CACHE_METAS)
	except Exception:
		pass


def _tabla_disponible():
	try:
		return frappe.db.table_exists("IA Meta")
	except Exception:
		return False


def metas_activas(usa_cache=True):
	"""Lista de metas con estado Activa y su alcance de dimensiones."""
	if usa_cache:
		try:
			cacheado = frappe.cache().get_value(CLAVE_CACHE_METAS)
			if cacheado is not None:
				return cacheado
		except Exception:
			pass
	if not _tabla_disponible():
		return []
	try:
		filas = frappe.get_all(
			"IA Meta",
			filters={"estado": "Activa"},
			fields=list(CAMPOS_DB),
			order_by="modified desc",
		)
	except Exception:
		filas = []
	salida = []
	for fila in filas:
		try:
			alcance = frappe.get_all(
				"IA Meta Alcance",
				filters={"parent": fila.get("name")},
				fields=["dimension", "valor"],
			)
		except Exception:
			alcance = []
		salida.append({**dict(fila), "alcance": alcance})
	try:
		frappe.cache().set_value(CLAVE_CACHE_METAS, salida, expires_in_sec=TTL_CACHE)
	except Exception:
		pass
	return salida


def metas_de_metrica(clave, usa_cache=True):
	return [
		meta for meta in metas_activas(usa_cache=usa_cache)
		if meta.get("metrica_clave") == clave
	]


def meta_para_efectividad(spec, resultado, fila):
	"""Meta activa para la métrica base de efectividad en una fila."""
	from fc_molduplastic_frappe_ia.molduplastic_ia import medidas as _medidas

	metas_activas_lista = metas_de_metrica("efectividad")
	if not metas_activas_lista:
		return None
	plan = {"direccion": "Mayor es mejor"}
	for clave in ("efectividad",):
		base = _medidas.definicion(clave) or {}
		if base:
			plan.setdefault("unidad", "Porcentaje")
	meta = metas.resolver_meta(
		metas_activas_lista, "efectividad", spec, resultado=resultado, fila=fila
	)
	if not meta:
		return None
	return {"meta": meta, "plan": plan}


def periodos_de_meta(meta):
	rango = metas.rango_meta(meta)
	if not rango:
		return ""
	return f"{rango[0].isoformat()} a {rango[1].isoformat()}"
