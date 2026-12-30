"""Resolución estructural de dimensiones genéricas («zona», «área»…) (puro).

Un término genérico no es por sí mismo una columna: representa una familia de
dimensiones candidatas (p. ej. zona → región, plaza, estado). Si el turno trae
un valor de catálogo reconocido en una de esas dimensiones (p. ej. «Bajío» →
región), el término queda resuelto a esa dimensión. Si hay varias lecturas o
ninguna, el analizador devuelve una ambigüedad para pedir precisión con chips
concretos. Módulo puro: no importa Frappe ni consulta la base.
"""

import re
import unicodedata

from fc_molduplastic_frappe_ia.molduplastic_ia import modelo_semantico as _modelo

VERSION_DIMENSIONES_GENERICAS = "2026-12-30.1"

_CONFIG = getattr(_modelo, "DIMENSIONES_GENERICAS", {}) or {}
_TERMINOS = dict(_CONFIG.get("terminos") or {})
_ETIQUETAS = dict(_CONFIG.get("etiquetas") or {})
_PLURAL = dict(_CONFIG.get("etiquetas_plural") or {})
_ARTICULOS = dict(_CONFIG.get("articulos") or {})


def _plano(texto):
	return " ".join(
		"".join(
			c for c in unicodedata.normalize("NFD", str(texto or ""))
			if unicodedata.category(c) != "Mn"
		).lower().split()
	)


def vocabulario():
	"""Palabras de los términos genéricos (no son términos desconocidos)."""
	palabras = set()
	for termino in _TERMINOS:
		palabras.update(re.findall(r"[a-z0-9]+", _plano(termino)))
	return palabras


def etiqueta_dimension(campo):
	campo = str(campo or "").strip().lower()
	return _ETIQUETAS.get(campo) or ""


def etiqueta_plural_dimension(campo):
	campo = str(campo or "").strip().lower()
	return _PLURAL.get(campo) or (_ETIQUETAS.get(campo) and _ETIQUETAS[campo] + "s") or ""


def articulo_dimension(campo):
	return _ARTICULOS.get(str(campo or "").strip().lower()) or "la"


def _campo_de_concepto(concepto):
	clave = str(concepto or "").strip().lower()
	if not clave:
		return ""
	mapa = _modelo.CONCEPTO_A_CAMPO_POR_DOCTYPE.get("Pieza") or {}
	if clave in mapa:
		return mapa[clave]
	if clave in _modelo.CONCEPTO_A_CAMPO:
		return _modelo.CONCEPTO_A_CAMPO[clave]
	if clave in _modelo.DIMENSIONES_PIEZA:
		return clave
	return clave


def _candidatos_de_filtros(filtros, dimensiones, termino):
	candidatos = []
	vistos = set()
	for filtro in filtros or []:
		if not isinstance(filtro, dict):
			continue
		concepto = str(filtro.get("concepto") or filtro.get("campo") or "").strip()
		valor = filtro.get("valor")
		if valor is None or str(valor).strip() == "":
			continue
		campo = _campo_de_concepto(concepto)
		if campo not in dimensiones:
			continue
		clave = (campo, _plano(valor))
		if clave in vistos:
			continue
		vistos.add(clave)
		candidatos.append({
			"campo": campo,
			"concepto": concepto or campo,
			"valor": str(valor).strip(),
			"etiqueta": etiqueta_dimension(campo),
			"termino": termino,
		})
	return candidatos


def resolver(pregunta, filtros=None):
	"""Analiza las menciones genéricas y su resolución contra los filtros."""
	texto = _plano(pregunta)
	if not texto:
		return []
	items = []
	usados = []
	for termino in sorted(_TERMINOS, key=len, reverse=True):
		patron = r"(?<![a-z0-9])" + re.escape(_plano(termino)) + r"(?![a-z0-9])"
		for match in re.finditer(patron, texto):
			inicio, fin = match.start(), match.end()
			if any(not (fin <= a or inicio >= b) for a, b in usados):
				continue
			usados.append((inicio, fin))
			dimensiones = tuple(_TERMINOS.get(termino) or ())
			etiquetas = [etiqueta_dimension(d) for d in dimensiones if etiqueta_dimension(d)]
			antes = texto[:inicio]
			es_agrupacion = bool(re.search(
				r"(?:\bpor|\bagrupad[oa]s?\s+por|\bseparad[oa]s?\s+por)\s+"
				r"(?:(?:la|el|las|los)\s+)?$",
				antes,
			))
			candidatos = _candidatos_de_filtros(filtros, dimensiones, termino)
			base = {
				"termino": termino,
				"inicio": inicio,
				"fin": fin,
				"campos": list(dimensiones),
				"etiquetas": etiquetas,
				"etiquetas_plural": [
					etiqueta_plural_dimension(d) for d in dimensiones
				],
			}
			if es_agrupacion:
				items.append({**base, "tipo": "agrupacion_ambigua"})
			elif len(candidatos) == 1:
				item = candidatos[0]
				items.append({
					**base,
					"tipo": "filtro_resuelto",
					"campo": item["campo"],
					"concepto": item["concepto"],
					"valor": item["valor"],
					"etiqueta": item["etiqueta"],
				})
			elif len(candidatos) > 1:
				items.append({
					**base,
					"tipo": "filtro_ambiguo",
					"candidatos": candidatos,
				})
			else:
				items.append({**base, "tipo": "sin_valor"})
	return items


def resueltos(pregunta, filtros=None):
	return [
		item for item in resolver(pregunta, filtros=filtros)
		if item.get("tipo") == "filtro_resuelto"
	]


def pendientes(pregunta, filtros=None):
	return [
		item for item in resolver(pregunta, filtros=filtros)
		if item.get("tipo") != "filtro_resuelto"
	]
