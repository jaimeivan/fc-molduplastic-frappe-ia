"""Lectura semántica de columnas/proyecciones pedidas en la pregunta (puro).

La fuente de sinónimos y etiquetas es `modelo_semantico.CAMPOS_SALIDA`.
Reconoce dos formas de pedir columnas:

- proyección de salida explícita: «dame el nombre de las piezas…»,
  «dame marca, modelo y precio de las piezas…»;
- columnas agregadas: «con marca, modelo y precio», «agrega la columna de …».

No importa Frappe ni consulta la base.
"""

import re
import unicodedata

from fc_molduplastic_frappe_ia.molduplastic_ia import medidas as _medidas
from fc_molduplastic_frappe_ia.molduplastic_ia import modelo_semantico as _modelo

VERSION_PROYECCIONES = "2026-12-30.1"

_VERBO_PROYECCION = re.compile(
	r"^\s*(?:por\s+favor\s+)?"
	r"(?:(?:quiero|necesito|puedes|me\s+puedes|me)\s+)?"
	r"(?:dame|dime|lista|listar|listado|muestra|muestrame|ensename|indica|"
	r"enumera|detalla|ver|mostrar)\b"
)
_ARTICULO = re.compile(r"^(?:el|la|los|las|un|una|unos|unas)\s+")
_ENTIDAD_SOLA = re.compile(
	r"^(?:piezas?|refacciones?|autopartes?|partes?|talleres?|cdrs?|plazas?|"
	r"marcas?|modelos?|submarcas?|siniestros?)(?:\s|$)"
)


def _plano(texto):
	return " ".join(
		"".join(
			c for c in unicodedata.normalize("NFD", str(texto or ""))
			if unicodedata.category(c) != "Mn"
		).lower().split()
	)


def campo_de_columna(parte, doctype="Pieza", estricto=True):
	"""Campo de salida que nombra una parte de la lista de columnas."""
	texto = _plano(parte)
	texto = re.sub(r"\b(?:columna|columnas)\b", " ", texto)
	texto = re.sub(r"\b(?:la|el|las|los|una|un)\b", " ", texto)
	texto = re.sub(r"\s+", " ", texto).strip()
	texto = re.sub(r"^(?:de|del)\s+", "", texto)
	if not texto:
		return None
	mapa = _modelo.sinonimos_campos_salida(doctype)
	if texto in mapa:
		return mapa[texto]
	if estricto:
		return None
	for nombre, campo in sorted(mapa.items(), key=lambda par: len(par[0]), reverse=True):
		if re.search(rf"(?<![a-z0-9]){re.escape(nombre)}(?![a-z0-9])", texto):
			return campo
	return None


def partes_de_columnas(segmento):
	"""Partes de una lista (“marca, modelo y precio”) sin la cola de la frase."""
	segmento = re.split(
		r"[.;?]|\ba\s+las\b|\bal\b|\ben\b|\bpara\b|\bdel\b"
		r"|\bde\s+las\b|\bde\s+los\b|\bque\b|\bdonde\b",
		segmento or "",
		maxsplit=1,
	)[0]
	return [p.strip() for p in re.split(r",|\by\b|\be\b|/", segmento) if p.strip()]


def _campos_desde_segmento(segmento, doctype, estricto):
	campos = []
	for parte in partes_de_columnas(segmento):
		campo = campo_de_columna(parte, doctype=doctype, estricto=estricto)
		if campo and campo not in campos:
			campos.append(campo)
	return campos


def _proyeccion_imperativa(texto_original, doctype="Pieza"):
	"""Reconoce «dame el nombre de las piezas…» / «lista marca y modelo de…»."""
	plano = _plano(texto_original)
	m = _VERBO_PROYECCION.search(plano)
	if not m:
		return None
	resto = plano[m.end():].strip()
	if not resto:
		return None
	# Quita artículos iniciales solo para inspeccionar; se conserva el texto
	# original para las posiciones de las partes.
	sin_articulo = _ARTICULO.sub("", resto, count=1).strip()
	if not sin_articulo:
		return None
	if _ENTIDAD_SOLA.match(sin_articulo):
		# «dame las piezas…» nombra la entidad, no una columna.
		return None
	# El segmento de columnas termina antes de «de las piezas», «del taller»,
	# «en septiembre», etc. Se prueba el texto completo y luego el recorte.
	campos = _campos_desde_segmento(sin_articulo, doctype, estricto=True)
	if not campos:
		return None
	# Un verbo de listado seguido de una frase nominal de campo debe tener al
	# menos una palabra de campo reconocida; no convertimos oraciones largas
	# con un campo incidental en proyección.
	return {
		"campos": campos,
		"explicito": True,
		"reemplazar": True,
		"origen": "imperativo",
		"etiquetas": [_modelo.etiqueta_campo_salida(c, doctype) for c in campos],
	}


def detectar_proyeccion(pregunta, doctype="Pieza", por_defecto=None):
	"""Devuelve `{campos, explicito, reemplazar, origen, etiquetas}`."""
	base = {
		"campos": [],
		"explicito": False,
		"reemplazar": False,
		"origen": "",
		"etiquetas": [],
		"por_defecto": list(por_defecto or ()),
	}
	if not isinstance(pregunta, str) or not pregunta.strip():
		return base
	# Un ajuste aditivo de medida («agrega el número de piezas») no es una
	# columna aunque contenga la palabra «piezas».
	if _medidas.medidas_en_comando_aditivo(pregunta):
		base["origen"] = "medida_aditiva"
		return base
	imperativa = _proyeccion_imperativa(pregunta, doctype=doctype)
	if imperativa:
		base.update(imperativa)
		return base
	texto = _plano(pregunta)
	explicito = bool(
		re.search(
			r"\bcolumnas?\b|\bagrega(?:r|le|rle)?\b|\banade\b|\bincluye\b"
			r"|\bincluir\b|\bsumale\b|\bque\s+tenga\b|\bque\s+incluya\b"
			r"|\bmostrar\s+tambien\b|\bmuestra\s+tambien\b",
			texto,
		)
	)
	if not explicito and " con " not in texto:
		return base
	if re.search(r"\bcolumnas?\b", texto):
		segmento = re.split(r"\bcolumnas?\b\s*:?\s*", texto, maxsplit=1)[1]
	elif explicito:
		segmento = re.split(
			r"\b(?:agrega(?:r|le|rle)?|anade|incluye|incluir|sumale"
			r"|que\s+tenga|que\s+incluya|mostrar\s+tambien|muestra\s+tambien)\b\s*",
			texto,
			maxsplit=1,
		)[1]
	else:
		segmento = re.split(r"\bcon\b\s+", texto, maxsplit=1)[1]
	campos = _campos_desde_segmento(segmento, doctype, estricto=not explicito)
	if not explicito and len(campos) < 2:
		# “con marca Nissan” es un filtro, no una lista de columnas.
		return base
	if not campos:
		return base
	base.update({
		"campos": campos,
		"explicito": explicito,
		"reemplazar": False,
		"origen": "columnas" if explicito else "con",
		"etiquetas": [_modelo.etiqueta_campo_salida(c, doctype) for c in campos],
	})
	return base
