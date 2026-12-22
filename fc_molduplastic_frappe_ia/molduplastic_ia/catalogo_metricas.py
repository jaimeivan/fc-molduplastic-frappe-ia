"""Persistencia y caché del catálogo gobernado de métricas (`IA Metrica`).

La lógica pura vive en `metricas.py`. Este módulo lee las métricas validadas de
la base, las prepara y cachea para que el chat pueda reconocerlas por nombre o
sinónimo sin consultar la tabla en cada pregunta.
"""

import frappe

from fc_molduplastic_frappe_ia.molduplastic_ia import medidas as _medidas
from fc_molduplastic_frappe_ia.molduplastic_ia import metricas

CLAVE_CACHE_ACTIVAS = "molduplastic_ia:metricas:activas"
CLAVE_CACHE_PLANES = "molduplastic_ia:metricas:planes"
TTL_CACHE = 600

CAMPOS_DB = (
	"name", "clave", "etiqueta", "expresion", "tipo", "estado", "unidad",
	"direccion", "definicion", "sinonimos", "dimensiones_permitidas",
	"granularidad_minima", "minimo_base", "meta_por_defecto", "version",
	"responsable", "origen", "dependencias", "notas",
)


def limpiar_cache():
	try:
		cache = frappe.cache()
		cache.delete_value(CLAVE_CACHE_ACTIVAS)
		cache.delete_value(CLAVE_CACHE_PLANES)
	except Exception:
		pass


def _tabla_disponible():
	try:
		return frappe.db.table_exists("IA Metrica")
	except Exception:
		return False


def _normalizar_fila(fila):
	salida = dict(fila)
	salida["dimensiones_permitidas"] = metricas.limpiar_dimensiones(
		salida.get("dimensiones_permitidas") or ""
	)
	salida["minimo_base"] = salida.get("minimo_base")
	salida["meta_por_defecto"] = salida.get("meta_por_defecto")
	return salida


def filas_validadas(usa_cache=True):
	"""Filas validadas de `IA Metrica` (incluye las medidas base sembradas)."""
	if usa_cache:
		try:
			cacheado = frappe.cache().get_value(CLAVE_CACHE_ACTIVAS)
			if cacheado is not None:
				return cacheado
		except Exception:
			pass
	if not _tabla_disponible():
		return []
	try:
		filas = frappe.get_all(
			"IA Metrica",
			filters={"estado": "Validado"},
			fields=list(CAMPOS_DB),
			order_by="clave asc",
		)
	except Exception:
		filas = []
	salida = []
	for fila in filas:
		try:
			salida.append(_normalizar_fila(fila))
		except Exception:
			continue
		try:
			frappe.cache().set_value(
				CLAVE_CACHE_ACTIVAS, salida, expires_in_sec=TTL_CACHE
			)
		except Exception:
			pass
	return salida


def definiciones_custom(usa_cache=True, excluir_name=None):
	"""Mapa clave → fila para métricas gobernadas no base."""
	mapa = {}
	for fila in filas_validadas(usa_cache=usa_cache):
		if excluir_name and fila.get("name") == excluir_name:
			continue
		clave = metricas.normalizar_clave(fila.get("clave"))
		if not clave or clave in _medidas.MEDIDAS:
			continue
		mapa[clave] = fila
	return mapa


def planes_activos(usa_cache=True):
	"""Planes listos para evaluar las métricas custom validadas.

	Una métrica con una dependencia rota o un ciclo se omite (no se inventa);
	las demás siguen disponibles. El resultado es serializable para la caché.
	"""
	if usa_cache:
		try:
			cacheado = frappe.cache().get_value(CLAVE_CACHE_PLANES)
			if cacheado is not None:
				return cacheado
		except Exception:
			pass
	filas = filas_validadas(usa_cache=usa_cache)
	mapa = {}
	for fila in filas:
		clave = metricas.normalizar_clave(fila.get("clave"))
		if clave and clave not in _medidas.MEDIDAS:
			mapa[clave] = fila
	planes = []
	for clave, fila in mapa.items():
		try:
			plan = metricas.preparar_metrica(fila, mapa)
		except Exception:
			continue
		if plan.get("clave") in _medidas.MEDIDAS:
			continue
		if plan.get("tipo") != "Fórmula":
			continue
		planes.append(plan)
	planes.sort(key=lambda p: (len(str(p.get("etiqueta") or "")), p.get("clave") or ""), reverse=True)
	try:
		frappe.cache().set_value(CLAVE_CACHE_PLANES, planes, expires_in_sec=TTL_CACHE)
	except Exception:
		pass
	return planes


def buscar_en_pregunta(pregunta):
	"""Plan de la métrica gobernada mencionada en la pregunta, o None."""
	planes = planes_activos()
	if not planes:
		return None
	return metricas.buscar_metrica(pregunta, planes)


def validar_documento(doc):
	"""Valida el documento `IA Metrica` y deja sus campos normalizados.

	Devuelve el diccionario normalizado. Lanza `metricas.MetricaInvalida` con
	un mensaje legible para el administrador.
	"""
	existentes = definiciones_custom(usa_cache=False, excluir_name=doc.name)
	campos = {
		"clave": doc.clave,
		"etiqueta": doc.etiqueta,
		"expresion": doc.expresion,
		"unidad": doc.unidad,
		"direccion": doc.direccion,
		"definicion": doc.definicion,
		"sinonimos": doc.sinonimos,
		"dimensiones_permitidas": doc.dimensiones_permitidas,
		"granularidad_minima": doc.granularidad_minima,
		"minimo_base": doc.minimo_base,
		"meta_por_defecto": doc.meta_por_defecto,
	}
	normal = metricas.validar_definicion(campos, custom_defs=existentes)
	# Si otra métrica ya usa la clave, se rechaza (la clave es el identificador
	# estable; el `name` de la fila es un hash).
	otra = frappe.db.get_value("IA Metrica", {"clave": normal["clave"]}, "name")
	if otra and doc.name != otra:
		raise metricas.MetricaInvalida(
			f"Ya existe una métrica con la clave «{normal['clave']}»."
		)
	return normal
