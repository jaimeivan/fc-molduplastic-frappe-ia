"""Equivalencias de valores de catálogo (Fase 14).

Agrupa la normalización genérica de valores (acentos, mayúsculas, singular /
plural) y los grupos declarados en `modelo_semantico.EQUIVALENCIAS_CATALOGO`.
El ejecutor la usa para ampliar filtros de campos con normalización
`singular_plural` (hoy `parte_pieza`: FARO ↔ FAROS, LLANTA ↔ LLANTAS…), sin
perder la grafía canónica del catálogo.

Módulo puro: no importa Frappe.
"""

import re
import unicodedata

from fc_molduplastic_frappe_ia.molduplastic_ia import modelo_semantico as _modelo

VERSION_EQUIVALENCIAS = "2026-12-25.1"


def normalizar_valor(valor):
	"""Mayúsculas sin acentos, con espacios colapsados."""
	texto = "".join(
		c for c in unicodedata.normalize("NFD", str(valor or ""))
		if unicodedata.category(c) != "Mn"
	).upper()
	texto = re.sub(r"[^A-Z0-9 .\-]+", " ", texto)
	return " ".join(texto.split())


def variantes_singular_plural(valor):
	"""Variantes regulares singular/plural de un valor de catálogo."""
	plano = normalizar_valor(valor)
	if not plano:
		return []
	variantes = {plano}
	if not plano.endswith("S"):
		if plano.endswith(("A", "E", "I", "O", "U")):
			variantes.add(plano + "S")
		elif plano.endswith("Z"):
			variantes.add(plano[:-1] + "CES")
		else:
			variantes.add(plano + "ES")
	elif plano.endswith("CES") and len(plano) > 4:
		variantes.add(plano[:-3] + "Z")
	elif plano.endswith("ES") and len(plano) > 4:
		variantes.add(plano[:-2])
	elif plano.endswith(("OS", "AS")) and len(plano) > 3:
		variantes.add(plano[:-1])
	return sorted((v for v in variantes if len(v) >= 3), key=lambda v: (len(v), v))


def campo_usa_equivalencia(campo):
	"""True si el campo declara normalización de equivalencias en el modelo."""
	datos = (_modelo.CATALOGOS_SEMANTICOS or {}).get(str(campo or ""))
	if isinstance(datos, dict) and datos.get("normalizacion") in (
		"singular_plural", "acentos_alias", "mayusculas_acentos",
	):
		# Solo los campos con grupos explícitos o plural se amplían en SQL.
		return (
			datos.get("normalizacion") == "singular_plural"
			or str(campo) in (_modelo.EQUIVALENCIAS_CATALOGO or {})
		)
	return str(campo) in (_modelo.EQUIVALENCIAS_CATALOGO or {})


def grupos_de_campo(campo):
	"""Grupos de equivalencia declarados para un campo."""
	return tuple((_modelo.EQUIVALENCIAS_CATALOGO or {}).get(str(campo or ""), ()))


def variantes_campo(campo, valor, catalogo=None):
	"""Variantes equivalentes de `valor` para `campo`.

	Incluye el valor normalizado, sus variantes singular/plural y los grupos
	declarados en el modelo semántico. Si se pasa `catalogo`, se conservan solo
	las variantes que existen en ese catálogo (comparación normalizada) y se
	devuelve la grafía canónica del catálogo más el original.
	"""
	original = str(valor or "").strip()
	plano = normalizar_valor(original)
	if not plano:
		return []
	variantes = {plano}
	datos = (_modelo.CATALOGOS_SEMANTICOS or {}).get(str(campo or "")) or {}
	if datos.get("normalizacion") == "singular_plural":
		variantes.update(variantes_singular_plural(plano))
	for grupo in grupos_de_campo(campo):
		grupo_normalizado = {normalizar_valor(v) for v in grupo}
		if plano in grupo_normalizado:
			variantes.update(grupo_normalizado)
	if catalogo:
		por_clave = {}
		for item in catalogo:
			clave = normalizar_valor(item)
			if clave and clave not in por_clave:
				por_clave[clave] = str(item)
		salida = []
		for variante in sorted(variantes, key=lambda v: (len(v), v)):
			if variante in por_clave:
				valor_catalogo = por_clave[variante]
				if valor_catalogo not in salida:
					salida.append(valor_catalogo)
		if original and original not in salida:
			salida.insert(0, original)
		return salida
	return sorted(variantes, key=lambda v: (len(v), v))


def grupo_de_valor(campo, valor):
	"""Grupo de equivalencia declarado al que pertenece un valor, o ()."""
	plano = normalizar_valor(valor)
	for grupo in grupos_de_campo(campo):
		if plano in {normalizar_valor(v) for v in grupo}:
			return tuple(grupo)
	return ()


def auditar_equivalencias(catalogo_por_campo):
	"""Detecta grupos/valores duplicados por normalización en un catálogo real.

	Devuelve `{campo: {"grupos": [...], "duplicados": [...]}}` solo para los
	campos con equivalencias declaradas. Útil para revisar datos sucios
	(FAROS con 1 fila frente a FARO con 274.814).
	"""
	salida = {}
	if not isinstance(catalogo_por_campo, dict):
		return salida
	for campo in (_modelo.EQUIVALENCIAS_CATALOGO or {}):
		valores = list(catalogo_por_campo.get(campo) or [])
		if not valores:
			continue
		valores_norm = {normalizar_valor(v): v for v in valores if normalizar_valor(v)}
		grupos = []
		for grupo in grupos_de_campo(campo):
			existentes = [
				valores_norm[normalizar_valor(v)]
				for v in grupo
				if normalizar_valor(v) in valores_norm
			]
			if len(existentes) > 1:
				grupos.append(existentes)
		duplicados = []
		for valor in valores:
			plano = normalizar_valor(valor)
			if not plano:
				continue
			variantes = variantes_singular_plural(plano)
			if len(variantes) > 1 and all(
				v in valores_norm for v in variantes if v != plano
			):
				duplicados.append(
					[valores_norm[v] for v in variantes if v in valores_norm]
				)
		if grupos or duplicados:
			salida[campo] = {
				"grupos": grupos,
				"duplicados": [list(d) for d in duplicados],
			}
	return salida
