"""Filtros de valor tipados del núcleo semántico (puro, sin Frappe).

Los filtros de valor (plaza, estado, región, taller, marca, submarca, parte,
tipo CDR, modelo, precio, estatus…) se representan como datos tipados:

    {"concepto": "plaza", "valor": "CDMX", "operador": "incluir"}

Este módulo concentra su normalización, agrupación por campo y presentación
legible. La detección contra catálogos vive en el proveedor de catálogo de la
API; las capas puras reciben la lista ya resuelta y la conservan en el marco y
en la lectura semántica. El mismo formato lo consumen el constructor de Query
Spec, la interpretación, el modo agente y la presentación del título.
"""

import re
import unicodedata

VERSION_FILTROS = "2026-12-28.2"

CAMPOS_UBICACION = frozenset({"id_plaza", "estadolocalidad", "region_pais"})

# Campos auxiliares que no identifican un filtro de negocio visible.
CAMPOS_OCULTOS = frozenset({
	"fecha_hora_carga",
	"fecha_hora_recoleccion",
	"fecha_inicio",
	"fecha_completado",
	"recolectable",
	"rutas_validas",
	"aseguradora",
})

# Prefijo natural para el título de la respuesta, por campo real del spec.
PREFIJOS_TITULO = {
	"id_plaza": "de la plaza",
	"estadolocalidad": "del estado",
	"region_pais": "de la región",
	"taller_asignado": "del taller",
	"marca": "de la marca",
	"tipo": "de la submarca",
	"parte_pieza": "del tipo de pieza",
	"tipo_carga": "del tipo CDR",
	"modelo": "del modelo",
	"pais_origen": "del país",
}

ORDEN_TITULO = tuple(PREFIJOS_TITULO.keys())

# Valores de catálogo que colisionan con el nombre genérico de la entidad.
# `Taller` es a la vez valor de `tipo_carga` y la colección genérica "centros
# de reparación/CDR": si la pregunta solo usa la frase genérica (que la
# normalización convierte en "talleres"), no debe convertirse en filtro de
# tipo_carga=10. Con el valor explícito ("talleres", "tipo CDR Taller") sí.
TERMINOS_GENERICOS_ENTIDAD = {
	"taller": (
		r"\b(?:centro|centros)\s+de\s+reparacion\b",
		r"\bcdrs?\b",
	),
}


def _plano(texto):
	return "".join(
		c for c in unicodedata.normalize("NFD", str(texto or ""))
		if unicodedata.category(c) != "Mn"
	).lower()


def es_mencion_generica_entidad(valor_catalogo, texto_original):
	"""True si el texto solo usa la frase genérica de la entidad para un valor.

	Ejemplo: valor de catálogo `Taller` y pregunta original «centros de
	reparación…» → True (no filtrar `tipo_carga=10`). Si además la persona
	escribió explícitamente «taller/talleres» o «tipo CDR Taller» → False.
	"""
	valor = _plano(valor_catalogo).strip()
	patrones = TERMINOS_GENERICOS_ENTIDAD.get(valor)
	if not patrones:
		return False
	texto = _plano(texto_original)
	if not texto:
		return False
	if not any(re.search(patron, texto) for patron in patrones):
		return False
	# Mención explícita del valor concreto (singular/plural): sí es filtro.
	return not bool(re.search(r"\b" + re.escape(valor) + r"(?:es)?\b", texto))


def normalizar(lista):
	"""Devuelve filtros tipados válidos, sin duplicados y en orden estable."""
	salida = []
	vistos = set()
	for item in lista or []:
		if not isinstance(item, dict):
			continue
		concepto = str(item.get("concepto") or "").strip().lower()
		valor = item.get("valor")
		if valor is None:
			continue
		valor = str(valor).strip()
		if not concepto or not valor:
			continue
		operador = str(item.get("operador") or "incluir").strip().lower()
		if operador not in ("incluir", "excluir"):
			operador = "incluir"
		clave = (concepto, valor.casefold(), operador)
		if clave in vistos:
			continue
		vistos.add(clave)
		nuevo = {"concepto": concepto, "valor": valor, "operador": operador}
		for extra in ("campo", "evidencia"):
			if item.get(extra):
				nuevo[extra] = item[extra]
		salida.append(nuevo)
	return salida


def agrupar_por_campo(lista, campo_de):
	"""Agrupa valores del mismo campo y operador (un solo `in`/`like`/etc.).

	`campo_de(filtro)` traduce el concepto a campo real del DocType o devuelve
	None si el concepto no aplica al doctype.
	"""
	grupos = []
	for filtro in normalizar(lista):
		tratar = campo_de(filtro) if callable(campo_de) else None
		campo = tratar if isinstance(tratar, str) else (tratar or {}).get("campo")
		if not campo and isinstance(filtro.get("campo"), str):
			campo = filtro["campo"]
		campo = str(campo or "").strip()
		if not campo:
			continue
		grupo = next(
			(
				g for g in grupos
				if g["campo"] == campo and g["operador"] == filtro["operador"]
			),
			None,
		)
		if grupo is None:
			grupo = {
				"campo": campo,
				"operador": filtro["operador"],
				"valores": [],
			}
			grupos.append(grupo)
		if filtro["valor"] not in grupo["valores"]:
			grupo["valores"].append(filtro["valor"])
	return grupos


def campos_presentes(lista, campo_de):
	"""Campos reales que representan la lista de filtros tipados."""
	campos = []
	for grupo in agrupar_por_campo(lista, campo_de):
		if grupo["campo"] not in campos:
			campos.append(grupo["campo"])
	return campos


def _valores_de_condicion(cond):
	"""Valores legibles de una condición SQL del spec (para títulos)."""
	if not isinstance(cond, list) or not cond:
		return []
	if isinstance(cond[0], list):
		valores = []
		for sub in cond:
			valores.extend(_valores_de_condicion(sub))
		return valores
	op = str(cond[0] or "").lower()
	if op == "between":
		return []
	if op == "is":
		return []
	if op in ("in", "not_in", "in_like"):
		crudo = cond[1] if len(cond) > 1 else []
		if not isinstance(crudo, (list, tuple)):
			crudo = [crudo]
		return [str(v).strip("%") for v in crudo if str(v).strip()]
	if op in ("like", "not_like"):
		valor = str(cond[1] if len(cond) > 1 else "").strip("%")
		return [valor] if valor else []
	if len(cond) > 1 and not isinstance(cond[1], dict):
		valor = str(cond[1]).strip()
		return [valor] if valor else []
	return []


def sufijo_titulo(spec, prefijos=None):
	"""Sufijo natural del título con los filtros de negocio del spec.

	Ejemplo: ``" de la plaza CDMX"`` o ``" de la plaza CDMX y del taller X"``.
	Se deriva del spec que de verdad se ejecutó, no de la pregunta.
	"""
	if not isinstance(spec, dict):
		return ""
	filtros = spec.get("filters")
	if not isinstance(filtros, dict) or not filtros:
		return ""
	mapa = prefijos if isinstance(prefijos, dict) else PREFIJOS_TITULO
	partes = []
	for campo in list(ORDEN_TITULO) + [
		c for c in filtros.keys() if c not in ORDEN_TITULO
	]:
		if campo in CAMPOS_OCULTOS or campo not in mapa or campo not in filtros:
			continue
		cond = filtros.get(campo)
		if not cond:
			continue
		valores = _valores_de_condicion(cond)
		if not valores:
			continue
		# Evita repetir valores y limita el largo del título.
		unicos = []
		for valor in valores:
			if valor not in unicos:
				unicos.append(valor)
		if not unicos:
			continue
		texto_valor = " y ".join(unicos[:4])
		if len(unicos) > 4:
			texto_valor += f" (+{len(unicos) - 4})"
		partes.append(f"{mapa[campo]} {texto_valor}")
	if not partes:
		return ""
	if len(partes) == 1:
		return " " + partes[0]
	return " " + ", ".join(partes[:-1]) + " y " + partes[-1]
