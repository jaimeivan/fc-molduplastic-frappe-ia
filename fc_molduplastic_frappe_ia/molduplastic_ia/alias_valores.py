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

# Abreviaturas y variantes observadas en `tabPieza.estadolocalidad` que no
# salen del catálogo de ciudades/estados pero sí tienen un estado inequívoco.
ALIAS_LOCALIDAD_ADICIONALES = {
	"CD. JUAREZ": "Chihuahua",
	"CD. OBREGON": "Sonora",
	"CD. CUAUHTEMOC": "Chihuahua",
	"CD. DELICIAS": "Chihuahua",
	"CD. DEL CARMEN": "Campeche",
	"PTO VALLARTA": "Jalisco",
	"BAJA CALIF NTE": "Baja California",
	"BAJA CALIF SUR": "Baja California Sur",
	"SAN LUIS POTOS": "San Luis Potosí",
	"NVO CASAS GRANDES": "Chihuahua",
	"NUEVO CASAS GR": "Chihuahua",
	"MONTERREY NL": "Nuevo León",
	"PUEBLA PRESENCIAL 3": "Puebla",
	"PARRAL": "Chihuahua",
	"NOGALES": "Sonora",
	"IGUALA": "Guerrero",
	"LAZARO CARDENA": "Michoacán",
	"AZCAPOTZALCO": "Ciudad de México",
	"SAN MIGUEL ALLENDE": "Guanajuato",
}

CLAVE_CACHE = "molduplastic_ia:alias_datos"
CLAVE_EXPR_CANONICA = "molduplastic_ia:alias:estado:sql"
SEGUNDOS_CACHE = 600
SEGUNDOS_EXPR = 24 * 60 * 60


def normalizar_alias(texto):
	"""Forma de comparación: sin acentos, minúsculas y espacios simples."""
	original = str(texto or "")
	texto_base = original
	try:
		# La base arrastra mojibake histórico ("MÃ©xico", "Nuevo LeÃ³n").
		reparado = original.encode("latin-1").decode("utf-8")
		if reparado != original:
			texto_base = reparado
	except (UnicodeEncodeError, UnicodeDecodeError):
		pass
	plano = "".join(
		c
		for c in unicodedata.normalize("NFD", texto_base)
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

	for alias, estado in sorted(
		regiones.ALIAS_ESTADO.items(),
		key=lambda par: (par[0].isascii(), par[0]),
	):
		agregar("estadolocalidad", alias, estado)

	# Variantes de CDMX que usa Pieza además de las abreviaturas de estado.
	from fc_molduplastic_frappe_ia.molduplastic_ia import api

	for alias in getattr(api, "VARIANTES_CDMX_PIEZA", ()):
		agregar("estadolocalidad", alias, "Ciudad de México")

	# Sufijos que la fuente de datos agrega a la localidad ("MONTERREY REMOTO",
	# "CANCUN AUTOPRONTO"). Todo valor remoto/autopronto pertenece al estado de
	# la ciudad o estado base; no es un estado distinto.
	sufijos = tuple(getattr(regiones, "SUFIJOS", ("", " REMOTO", " AUTOPRONTO")))

	def agregar_localidad(base, canonico):
		for sufijo in sufijos:
			agregar("estadolocalidad", f"{base}{sufijo}", canonico)

	for alias, estado in regiones.ALIAS_ESTADO.items():
		agregar_localidad(alias, estado)
	# La fuente también escribe "CD MX REMOTO" (con espacio entre CD y MX).
	agregar_localidad("CD MX", "Ciudad de México")
	for estado in regiones.ESTADOS:
		for sufijo in sufijos:
			if sufijo:
				agregar("estadolocalidad", f"{estado}{sufijo}", estado)
	for ciudad, estado in regiones.CIUDADES.items():
		agregar_localidad(ciudad, estado)
	for alias, estado in ALIAS_LOCALIDAD_ADICIONALES.items():
		agregar_localidad(alias, estado)

	for alias, region in getattr(api, "REGIONES_ALIAS", {}).items():
		agregar("region_pais", alias, region)
	for alias, pais in getattr(api, "ALIAS_PAIS", {}).items():
		agregar("pais_origen", alias, pais)
	return filas


def limpiar_cache():
	"""Invalida los alias cacheados (lo llama el DocType al guardar/borrar)."""
	for clave in (CLAVE_CACHE, CLAVE_EXPR_CANONICA):
		try:
			frappe.cache().delete_value(clave)
		except Exception:
			pass


def _variantes_literal(texto):
	"""Formas con las que puede venir escrito un valor en `estadolocalidad`.

	Incluye mayúsculas, versión sin acentos y la mojibake histórica; así el
	CASE de SQL unifica las variantes reales de la base.
	"""
	base = " ".join(str(texto or "").strip().split())
	if not base:
		return []
	arriba = base.upper()
	sin_acentos = "".join(
		c for c in unicodedata.normalize("NFD", arriba)
		if unicodedata.category(c) != "Mn"
	)
	formas = {arriba, sin_acentos}
	# El mojibake se genera desde la forma original (antes de UPPER) porque
	# "México" → "MÃ©xico" y "MÃ‰XICO" no son la misma cadena.
	for origen in (base, base.lower(), arriba, sin_acentos):
		try:
			mojibake = origen.encode("utf-8").decode("latin-1").upper()
		except UnicodeError:
			mojibake = origen.upper()
		formas.add(mojibake)
	return sorted(formas)


def _mapa_canonico_estado():
	"""canonico -> literales que lo representan, desde `IA Alias Dato` global."""
	mapa = {}
	for fila in _filas_vigentes():
		if fila.get("campo") != "estadolocalidad":
			continue
		if str(fila.get("universo") or "").strip():
			# El SQL agregado no conoce el tenant: los alias por universo se
			# aplican solo al filtrar. El alias global es el que agrupa.
			continue
		canonico = str(fila.get("valor_canonico") or "").strip()
		if not canonico:
			continue
		destino = mapa.setdefault(canonico, set())
		for texto in (canonico, fila.get("alias")):
			for literal in _variantes_literal(texto):
				destino.add(literal)
	return mapa


def expresion_canonica_estado(col="`tabPieza`.`estadolocalidad`"):
	"""CASE SQL que unifica las variantes de `estadolocalidad` en su canónico.

	Se arma desde los alias validados de `IA Alias Dato` (globales), se cachea
	en Redis y se invalida al guardar/borrar un alias o limpiar la caché.
	"""
	try:
		cache = frappe.cache()
		guardada = cache.get_value(CLAVE_EXPR_CANONICA)
	except Exception:
		cache = None
		guardada = None
	if guardada:
		return guardada
	mapa = _mapa_canonico_estado()
	if not mapa:
		return col
	partes = ["CASE"]
	for canonico in sorted(mapa):
		lits = sorted(mapa[canonico])
		if not lits:
			continue
		valores = ", ".join(frappe.db.escape(v) for v in lits)
		partes.append(
			f" WHEN UPPER(TRIM({col})) IN ({valores}) "
			f"THEN {frappe.db.escape(canonico)}"
		)
	partes.append(f" ELSE {col} END")
	expresion = "".join(partes)
	if cache is not None:
		try:
			cache.set_value(CLAVE_EXPR_CANONICA, expresion, expires_in_sec=SEGUNDOS_EXPR)
		except Exception:
			pass
	return expresion


def sufijo_variante(valor):
	"""True si el valor ya trae un sufijo de localidad remota/autopronto."""
	texto = normalizar_alias(valor)
	return any(texto.endswith(normalizar_alias(s)) for s in (" REMOTO", " AUTOPRONTO"))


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
