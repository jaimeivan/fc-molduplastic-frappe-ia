"""Referencias conversacionales y solicitudes de salida (puro, sin Frappe).

Clasifica estructuralmente si una frase:

- pide un artefacto de salida nuevo («construye una tabla de…»,
  «dame una tabla…», «tabla de piezas por marca»); o
- hace una referencia anafórica al turno anterior («en la tabla»,
  «esos resultados», «de la tabla anterior»).

No usa frases cerradas: combina los metadatos de
`modelo_semantico.REFERENCIAS_CONVERSACIONALES` (deícticos, artefactos,
verbos de solicitud, determinantes y preposiciones) con el contexto
gramatical local de cada mención. Módulo puro.
"""

import re
import unicodedata

from fc_molduplastic_frappe_ia.molduplastic_ia import modelo_semantico as _modelo

VERSION_REFERENCIAS = "2026-12-30.1"

_CONFIG = getattr(_modelo, "REFERENCIAS_CONVERSACIONALES", {}) or {}
_DEICTICOS = frozenset(_CONFIG.get("deicticos") or ())
_ARTEFACTOS = dict(_CONFIG.get("artefactos") or {})
_VERBOS_SOLICITUD = frozenset(_CONFIG.get("verbos_solicitud") or ())
_DETERMINANTES = frozenset(_CONFIG.get("determinantes") or ())
_INDEFINIDOS = frozenset(_CONFIG.get("determinantes_indefinidos") or ())
_PREPOSICIONES = frozenset(_CONFIG.get("preposiciones_contexto") or ())
_COMPLEMENTO = frozenset(_CONFIG.get("marcadores_complemento") or ())


def _plano(texto):
	return " ".join(
		"".join(
			c for c in unicodedata.normalize("NFD", str(texto or ""))
			if unicodedata.category(c) != "Mn"
		).lower().split()
	)


def _tokens(texto):
	plano = _plano(texto)
	return [
		{"word": m.group(0), "start": m.start(), "end": m.end()}
		for m in re.finditer(r"[a-z0-9]+", plano)
	]


def vacio(pregunta=""):
	return {
		"version": VERSION_REFERENCIAS,
		"texto": str(pregunta or ""),
		"deicticos": [],
		"artefactos": [],
		"referencias_anafóricas": [],
		"solicitudes_salida": [],
		"referencia_anafórica": False,
		"es_solicitud_salida": False,
		"presentacion_solicitada": "",
		"evidencia": [],
	}


def _analizar_artefacto(tokens, idx):
	"""Clasifica una mención de artefacto según su contexto local."""
	info = _ARTEFACTOS.get(tokens[idx]["word"]) or {}
	words = [t["word"] for t in tokens]
	word = words[idx]
	prev = words[max(0, idx - 5):idx]
	next_words = words[idx + 1:idx + 4]
	prev1 = words[idx - 1] if idx > 0 else ""
	prev2 = words[idx - 2] if idx > 1 else ""

	deictico_cerca = any(w in _DEICTICOS for w in prev[-3:])
	deictico_despues = any(
		w in ("anterior", "anteriores", "arriba", "previo", "previa", "previos", "previas", "mencionado", "mencionada", "mencionados", "mencionadas")
		for w in next_words[:2]
	)
	determinante = ""
	if prev1 in _DETERMINANTES:
		determinante = prev1
	elif prev2 in _DETERMINANTES and prev1 in ("misma", "mismo", "siguiente", "dicha", "dicho"):
		determinante = prev2
	preposicion_cerca = (
		prev1 in _PREPOSICIONES
		or (prev2 in _PREPOSICIONES and prev1 in _DETERMINANTES)
	)
	verbo_cerca = any(w in _VERBOS_SOLICITUD for w in prev[-4:])
	con_complemento = bool(next_words and next_words[0] in _COMPLEMENTO)
	referencial_por_defecto = bool(info.get("referencial_por_defecto"))

	if deictico_cerca or deictico_despues:
		tipo = "referencia_anafórica"
	elif determinante in _INDEFINIDOS:
		tipo = "solicitud_salida"
	elif preposicion_cerca and not (verbo_cerca and not determinante and not referencial_por_defecto):
		tipo = "referencia_anafórica"
	elif determinante and determinante not in _INDEFINIDOS:
		if con_complemento:
			tipo = "solicitud_salida"
		else:
			tipo = "referencia_anafórica"
	elif verbo_cerca and con_complemento:
		tipo = "solicitud_salida"
	elif idx == 0 and referencial_por_defecto and not con_complemento:
		tipo = "referencia_anafórica"
	elif con_complemento or verbo_cerca or idx == 0:
		tipo = "solicitud_salida"
	elif referencial_por_defecto:
		tipo = "referencia_anafórica"
	else:
		tipo = "solicitud_salida"
	return {
		"word": word,
		"start": tokens[idx]["start"],
		"end": tokens[idx]["end"],
		"tipo": tipo,
		"presentacion": info.get("presentacion") or "",
		"determinante": determinante,
		"verbo_cerca": verbo_cerca,
		"complemento": con_complemento,
	}


def analizar(pregunta, descomposicion=None):
	"""Devuelve el análisis estructural de referencias del turno."""
	texto = str(pregunta or "")
	base = vacio(texto)
	tokens = _tokens(texto)
	if not tokens:
		return base
	deicticos = [
		{"word": t["word"], "start": t["start"], "end": t["end"]}
		for t in tokens if t["word"] in _DEICTICOS
	]
	artefactos = [
		_analizar_artefacto(tokens, i)
		for i, t in enumerate(tokens)
		if t["word"] in _ARTEFACTOS
	]
	anafóricas = [a for a in artefactos if a["tipo"] == "referencia_anafórica"]
	solicitudes = [a for a in artefactos if a["tipo"] == "solicitud_salida"]
	presentacion = next(
		(a.get("presentacion") for a in solicitudes if a.get("presentacion")),
		"",
	)
	evidencia = []
	for item in deicticos:
		evidencia.append({
			"componente": "referencia_deictica",
			"valor": item["word"],
			"inicio": item["start"],
			"fin": item["end"],
		})
	for item in artefactos:
		evidencia.append({
			"componente": f"artefacto_{item['tipo']}",
			"valor": item["word"],
			"inicio": item["start"],
			"fin": item["end"],
		})
	return {
		**base,
		"deicticos": deicticos,
		"artefactos": artefactos,
		"referencias_anafóricas": anafóricas + deicticos,
		"solicitudes_salida": solicitudes,
		"referencia_anafórica": bool(deicticos or anafóricas),
		"es_solicitud_salida": bool(solicitudes),
		"presentacion_solicitada": presentacion,
		"evidencia": evidencia,
	}


def tiene_tema_propio(descomposicion, analisis=None):
	"""True si el turno trae contenido semántico suficiente para ser consulta nueva.

	Una referencia anafórica fuerte («esos mismos…», «esa tabla…») mantiene la
	dependencia del turno anterior. Un artefacto pedido como salida nueva
	(«construye una tabla…») no es referencia.
	"""
	des = descomposicion if isinstance(descomposicion, dict) else {}
	if analisis and analisis.get("referencia_anafórica"):
		return False
	medida = str(des.get("medida") or "").strip().lower()
	medidas_solicitadas = [
		str(m).strip().lower() for m in (des.get("medidas_solicitadas") or [])
		if str(m).strip()
	]
	dims = list(des.get("dimensiones") or []) + list(des.get("agrupacion") or [])
	intencion = str(des.get("intencion") or "").strip().lower()
	if medida and medida not in ("otra",):
		return True
	if medidas_solicitadas:
		return True
	if intencion in ("resumen", "comparacion", "catalogo"):
		return True
	if intencion in ("listado", "conteo_agrupado", "ranking", "efectividad") and dims:
		return bool(des.get("comparacion") or intencion == "listado")
	return bool(des.get("comparacion"))


def es_solicitud_con_sujeto(pregunta, descomposicion, analisis=None):
	"""True si la frase es una petición completa que nombra su propio sujeto.

	Empieza con un verbo de solicitud («muestrame…», «dame…»), trae dimensión o
	agrupación propia y una intención de listado, ranking o conteo, y no hace
	ninguna referencia anafórica al turno anterior.
	"""
	des = descomposicion if isinstance(descomposicion, dict) else {}
	tokens = _tokens(pregunta)
	if not tokens or tokens[0]["word"] not in _VERBOS_SOLICITUD:
		return False
	if analisis is None:
		analisis = analizar(pregunta, descomposicion=des)
	if analisis.get("referencia_anafórica"):
		return False
	dims = list(des.get("dimensiones") or []) + list(des.get("agrupacion") or [])
	intencion = str(des.get("intencion") or "").strip().lower()
	return bool(dims) and intencion in ("listado", "ranking", "conteo_agrupado", "conteo_entidad")


def resumen(analisis):
	"""Resumen serializable para trazas y pruebas."""
	if not isinstance(analisis, dict):
		return {}
	return {
		"version": analisis.get("version") or VERSION_REFERENCIAS,
		"referencia_anafórica": bool(analisis.get("referencia_anafórica")),
		"es_solicitud_salida": bool(analisis.get("es_solicitud_salida")),
		"presentacion_solicitada": analisis.get("presentacion_solicitada") or "",
		"deicticos": [d.get("word") for d in analisis.get("deicticos") or []],
		"artefactos": [
			{"word": a.get("word"), "tipo": a.get("tipo")}
			for a in analisis.get("artefactos") or []
		],
	}
