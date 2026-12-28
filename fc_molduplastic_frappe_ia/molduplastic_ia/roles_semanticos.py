"""Roles semánticos tipados para la interpretación de preguntas (Fase 13).

La pregunta se lee como un marco con roles explícitos:

- `medida`: qué se cuenta o mide (una medida canónica de negocio);
- `clasificador`: sustantivo de conteo o parte que acompaña a la medida
  («piezas no recolectadas», «faros no recolectados»), no una segunda medida;
- `filtro`: par concepto/valor de catálogo con operador;
- `dimension`: campo por el que se agrupa;
- `periodo` y `ambiguedades`.

Resuelve la colisión que producía la aclaración falsa de «cuántos faros no han
sido recolectados»: `faros` era a la vez filtro `parte_pieza` y medida `total`.
Aquí cada mención recibe un solo rol y la aclaración por mezcla de medidas solo
se activa cuando hay medidas independientes coordinadas.

También expone las equivalencias singular/plural de `parte_pieza` (`FARO` ↔
`FAROS`, `LLANTA` ↔ `LLANTAS`, `MOTOR` ↔ `MOTORES`) para que el ejecutor no
pierda la fila aislada que quedó capturada en plural.

Módulo puro: no importa Frappe ni consulta la base.
"""

import re
import unicodedata

from fc_molduplastic_frappe_ia.molduplastic_ia import reglas as _reglas
from fc_molduplastic_frappe_ia.molduplastic_ia.modelo_semantico import PATRON_PIEZAS

VERSION_ROLES = "2026-12-24.1"

_RE_PIEZAS = re.compile(
	r"(?<![a-z0-9])(" + PATRON_PIEZAS + r")(?![a-z0-9])", re.IGNORECASE
)
_RE_INTERROGATIVO_CONTEO = re.compile(
	r"\b(?:cuantos?|cuantas?|numero\s+de|cantidad\s+de|conteo\s+de)\b"
)
_RE_PREDICADO_MEDIDA = re.compile(
	r"\b(?:no\s+(?:han\s+sido\s+|fueron\s+|se\s+han\s+|estan\s+)?"
	r"(?:recolectad|recuperad|entregad|localizad)\w*"
	r"|recolectad\w*|recuperad\w*|entregad\w*|pendient\w*"
	r"|ingresad\w*|ingresaron|entraron|siniestr\w*|accident\w*|reclam\w*"
	r"|efectivid\w*|rendimiento\w*|eficienci\w*)\b",
	re.IGNORECASE,
)
_CLASIFICADORES_GENERICOS = frozenset(
	{
		"pieza", "piezas", "volumen", "unidad", "unidades",
		"refaccion", "refacciones", "autoparte", "autopartes",
		"parte", "partes",
	}
)


def _plano(texto):
	return "".join(
		c for c in unicodedata.normalize("NFD", str(texto or ""))
		if unicodedata.category(c) != "Mn"
	).lower()


def _span_clasificador(item):
	return {
		"rol": "clasificador",
		"termino": item.group(1),
		"inicio": item.start(1),
		"fin": item.end(1),
	}


def clasificadores_de_conteo(pregunta):
	"""Sustantivos de conteo/parte mencionados («piezas», «faros», «motores»)."""
	texto = _plano(pregunta)
	return [_span_clasificador(m) for m in _RE_PIEZAS.finditer(texto)]


def _es_parte_por_rol(termino, filtros):
	"""True si el término coincide con un valor de filtro `parte`."""
	plano = _plano(termino)
	for filtro in filtros or []:
		if not isinstance(filtro, dict):
			continue
		if str(filtro.get("concepto") or "").lower() not in ("parte", "parte_pieza"):
			continue
		valor = _plano(filtro.get("valor") or "")
		if valor and (
			plano == valor
			or valor.startswith(plano)
			or plano.startswith(valor)
		):
			return True
	return False


def analizar(pregunta, descomposicion=None, filtros=None):
	"""Devuelve el marco de roles tipados de la pregunta.

	`descomposicion` es opcional; si no se pasa se calcula con
	`descomposicion.descomponer` (import perezoso para evitar ciclos).
	`filtros` puede venir ya resuelto por la API; si no, se usan los de la
	descomposición.
	"""
	texto = str(pregunta or "")
	datos = descomposicion if isinstance(descomposicion, dict) else None
	if datos is None:
		try:
			from fc_molduplastic_frappe_ia.molduplastic_ia import descomposicion as _desc

			datos = _desc.descomponer(texto)
		except Exception:
			datos = {}
	filtros = list(filtros if filtros is not None else (datos.get("filtros") or []))
	medida = str(datos.get("medida") or "").strip().lower()
	clasificadores = clasificadores_de_conteo(texto)
	for item in clasificadores:
		termino = _plano(item.get("termino"))
		item["es_parte"] = _es_parte_por_rol(item["termino"], filtros) or (
			termino not in _CLASIFICADORES_GENERICOS
		)

	medidas_mezcla = list(_reglas.medidas_mezcla(texto))
	# Si la única medida de mezcla es `total` y viene de un clasificador de
	# conteo (p. ej. «cuántos faros por estado»), el rol es conteo genérico, no
	# una mezcla. Si hay una medida canónica de predicado, esa manda.
	medidas_independientes = list(medidas_mezcla)
	conflictos = []
	if len(set(medidas_independientes)) >= 2:
		conflictos.append(
			{
				"tipo": "medida_multiple",
				"medidas": list(medidas_independientes),
				"mensaje": (
					"la pregunta coordina más de una medida sin una sola lectura"
				),
			}
		)
	elif (
		medidas_independientes == ["total"]
		and clasificadores
		and not _RE_INTERROGATIVO_CONTEO.search(_plano(texto))
	):
		# “piezas por estado” sin cuantificador sigue siendo conteo de piezas;
		# no hay conflicto, solo una medida.
		pass
	requiere_aclaracion = bool(conflictos)

	roles = []
	if medida and medida != "otra":
		roles.append({"rol": "medida", "valor": medida})
	for filtro in filtros:
		if not isinstance(filtro, dict):
			continue
		roles.append(
			{
				"rol": "filtro",
				"concepto": filtro.get("concepto") or "",
				"valor": filtro.get("valor") or "",
				"operador": filtro.get("operador") or "incluir",
			}
		)
	for clasificador in clasificadores:
		roles.append(dict(clasificador))
	for dimension in datos.get("agrupacion") or []:
		roles.append({"rol": "dimension", "valor": dimension})
	periodo = datos.get("periodo")
	if isinstance(periodo, dict) and periodo.get("tipo") not in (
		None, "", "seleccion", "desconocido"
	):
		roles.append(
			{
				"rol": "periodo",
				"tipo": periodo.get("tipo") or "",
				"texto": periodo.get("texto") or "",
			}
		)

	# Medida efectiva: la canónica de la descomposición; si no hay, la única
	# medida independiente (un conteo con clasificador se queda como piezas).
	medida_efectiva = medida if medida and medida != "otra" else ""
	if not medida_efectiva and len(set(medidas_independientes)) == 1:
		medida_efectiva = "piezas" if medidas_independientes[0] == "total" else medidas_independientes[0]

	return {
		"version": VERSION_ROLES,
		"pregunta": texto,
		"rol_principal": "medida" if medida_efectiva else "",
		"medida": medida,
		"medida_efectiva": medida_efectiva,
		"medidas_mezcla": medidas_mezcla,
		"medidas_independientes": medidas_independientes,
		"clasificadores": clasificadores,
		"tiene_clasificador_parte": any(
			c.get("es_parte") for c in clasificadores
		),
		"predicado_medida": bool(_RE_PREDICADO_MEDIDA.search(_plano(texto))),
		"conflictos": conflictos,
		"requiere_aclaracion": requiere_aclaracion,
		"roles": roles,
	}


def roles_para_prompt(analisis=None):
	"""Resumen compacto y serializable de los roles para depuración/traza."""
	if not isinstance(analisis, dict):
		return {}
	return {
		"medida": analisis.get("medida") or "",
		"medida_efectiva": analisis.get("medida_efectiva") or "",
		"medidas_independientes": list(analisis.get("medidas_independientes") or []),
		"clasificadores": [
			{
				"termino": c.get("termino"),
				"es_parte": bool(c.get("es_parte")),
			}
			for c in (analisis.get("clasificadores") or [])
			if isinstance(c, dict)
		],
		"requiere_aclaracion": bool(analisis.get("requiere_aclaracion")),
	}


def variantes_parte_pieza(valor):
	"""Variantes singular/plural equivalentes de un valor de catálogo (delegado)."""
	from fc_molduplastic_frappe_ia.molduplastic_ia import equivalencias as _equivalencias

	return _equivalencias.variantes_singular_plural(valor)
