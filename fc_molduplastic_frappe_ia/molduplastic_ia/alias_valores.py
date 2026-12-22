"""Alias administrables de valores de datos (`IA Alias Dato`).

Un alias liga una variante escrita en los datos con el valor canónico que usa
el asistente por campo (`estadolocalidad`, `region_pais`, `pais_origen`, etc.).
Solo se aplican filas `Validado` y `activo`; las propuestas de sincronización
quedan en `Propuesto` hasta que el administrador las revise.
"""

import unicodedata

import frappe

CAMPOS = (
	"estadolocalidad",
	"region_pais",
	"pais_origen",
	"marca",
	"tipo",
	"taller_asignado",
	"id_plaza",
	"parte_pieza",
	"modelo",
	"tipo_carga",
	"siniestro",
)

CLAVE_CACHE = "molduplastic_ia:alias_datos"
SEGUNDOS_CACHE = 600


def normalizar_alias(texto):
	"""Forma de comparación: sin acentos, minúsculas y espacios simples."""
	plano = "".join(
		c
		for c in unicodedata.normalize("NFD", str(texto or ""))
		if unicodedata.category(c) != "Mn"
	)
	return " ".join(plano.split()).lower()


def canonico_valido(campo, valor):
	"""Valor canónico del catálogo para el campo, o None si no existe.

	Para los catálogos cerrados (estados, regiones y países) exige un valor
	conocido; para las demás dimensiones devuelve el texto recortado.
	"""
	texto = " ".join(str(valor or "").split())
	if not texto:
		return None
	clave = normalizar_alias(texto)
	if campo == "estadolocalidad":
		from fc_molduplastic_frappe_ia.molduplastic_ia import regiones

		for canon in regiones.ESTADOS:
			if normalizar_alias(canon) == clave:
				return canon
		return None
	if campo == "region_pais":
		from fc_molduplastic_frappe_ia.molduplastic_ia import regiones

		for canon in regiones.REGIONES:
			if normalizar_alias(canon) == clave:
				return canon
		return None
	if campo == "pais_origen":
		from fc_molduplastic_frappe_ia.molduplastic_ia import api

		for canon in getattr(api, "PAISES_CATALOGO", ()):
			if normalizar_alias(canon) == clave:
				return canon
		return None
	return texto


def alias_conocidos():
	"""Alias que ya viven en código, en forma de filas para `IA Alias Dato`.

	Fuentes: `regiones.ALIAS_ESTADO`, las variantes de CDMX de Pieza,
	`REGIONES_ALIAS` y `ALIAS_PAIS`. Se omiten los alias iguales a su canónico
	y los duplicados normalizados.
	"""
	from fc_molduplastic_frappe_ia.molduplastic_ia import regiones

	filas = []
	vistos = set()

	def agregar(campo, alias, canonico):
		canon = canonico_valido(campo, canonico)
		if not alias or not canon:
			return
		norm = normalizar_alias(alias)
		if not norm or norm == normalizar_alias(canon):
			return
		clave = (campo, norm)
		if clave in vistos:
			return
		vistos.add(clave)
		filas.append(
			{
				"campo": campo,
				"alias": " ".join(str(alias).split()),
				"alias_normalizado": norm,
				"valor_canonico": canon,
				"universo": "",
				"estado": "Validado",
				"activo": 1,
				"origen": "Código",
				"notas": "Alias migrado del código.",
			}
		)

	for alias, estado in regiones.ALIAS_ESTADO.items():
		agregar("estadolocalidad", alias, estado)
	# Variantes de CDMX que usa Pieza además de las abreviaturas de estado.
	from fc_molduplastic_frappe_ia.molduplastic_ia import api

	for alias in getattr(api, "VARIANTES_CDMX_PIEZA", ()):
		agregar("estadolocalidad", alias, "Ciudad de México")
	for alias, region in getattr(api, "REGIONES_ALIAS", {}).items():
		agregar("region_pais", alias, region)
	for alias, pais in getattr(api, "ALIAS_PAIS", {}).items():
		agregar("pais_origen", alias, pais)
	return filas


def limpiar_cache():
	"""Invalida los alias cacheados (lo llama el DocType al guardar/borrar)."""
	try:
		frappe.cache().delete_value(CLAVE_CACHE)
	except Exception:
		pass


def _filas_vigentes():
	"""Filas `Validado` + `activo` de la tabla, cacheadas 10 minutos.

	Si la tabla aún no existe (instalación antes del parche), usa los alias
	conocidos de código para no romper las consultas durante la migración.
	"""
	try:
		cache = frappe.cache()
		guardadas = cache.get_value(CLAVE_CACHE)
		if guardadas is not None:
			return guardadas
	except Exception:
		cache = None
	try:
		filas = frappe.get_all(
			"IA Alias Dato",
			filters={"estado": "Validado", "activo": 1},
			fields=[
				"campo", "alias", "alias_normalizado",
				"valor_canonico", "universo",
			],
			limit_page_length=0,
		)
	except Exception:
		return alias_conocidos()
	try:
		if cache is not None:
			cache.set_value(CLAVE_CACHE, filas, expires_in_sec=SEGUNDOS_CACHE)
	except Exception:
		pass
	return filas


def _aplica(fila, universo=None):
	propio = str(fila.get("universo") or "").strip()
	if not propio:
		return True
	return bool(universo) and str(universo).strip() == propio


def _filas_del_campo(campo, universo=None):
	filas = [
		fila for fila in _filas_vigentes()
		if fila.get("campo") == campo and _aplica(fila, universo)
	]
	# Un alias específico del universo gana sobre el global si comparten texto.
	if universo:
		filas.sort(key=lambda fila: 0 if str(fila.get("universo") or "").strip() else 1)
	return filas


def resolver_valor(campo, valor, universo=None):
	"""Valor canónico para un alias (o el mismo valor si no tiene alias)."""
	if valor is None:
		return valor
	clave = normalizar_alias(valor)
	if not clave:
		return valor
	filas = _filas_del_campo(campo, universo)
	for fila in filas:
		if fila.get("alias_normalizado") == clave or normalizar_alias(fila.get("alias")) == clave:
			return fila.get("valor_canonico") or valor
	for fila in filas:
		if normalizar_alias(fila.get("valor_canonico")) == clave:
			return fila.get("valor_canonico") or valor
	return valor


def variantes_de_valor(campo, valor, universo=None):
	"""Canónico + todos sus alias validados, para filtrar con `IN`."""
	if valor is None:
		return []
	canonico = resolver_valor(campo, valor, universo)
	clave_canon = normalizar_alias(canonico)
	variantes = []

	def agregar(item):
		if not item:
			return
		texto = str(item)
		if not texto.strip():
			return
		if any(normalizar_alias(texto) == normalizar_alias(v) for v in variantes):
			return
		variantes.append(texto)

	agregar(canonico)
	for fila in _filas_del_campo(campo, universo):
		if normalizar_alias(fila.get("valor_canonico")) == clave_canon:
			agregar(fila.get("alias"))
	return variantes
