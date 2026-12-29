"""Clasificador de intención no-datos (ayuda, explicación y sugerencia).

Las preguntas que hablan del asistente, de lo que se puede consultar o de
cómo empezar no piden una consulta de Pieza/Recolección/Taller. Este módulo
las reconoce por composición de roles —objeto meta + modal/verbo de consulta—
en vez de enumerar frases completas.

Es puro: no importa Frappe ni consulta catálogos. La decisión final y la
respuesta textual viven en `ayuda.py`; `reglas.parece_consulta_datos` tiene
prioridad para no convertir una consulta de negocio en ayuda.
"""

import re
import unicodedata

from fc_molduplastic_frappe_ia.molduplastic_ia import modelo_semantico as _modelo
from fc_molduplastic_frappe_ia.molduplastic_ia import reglas as _reglas

VERSION_INTENCION_NO_DATOS = "2026-12-29.1"

OBJETOS_META = (
	"medidas", "medida", "metricas", "metrica", "indicadores", "indicador",
	"dimensiones", "dimension", "datos", "dato", "informacion", "preguntas",
	"pregunta", "consultas", "consulta", "reportes", "reporte", "analisis",
	"tablas", "tabla", "graficas", "grafica", "temas", "tema",
	"funciones", "funcion", "capacidades", "capacidad", "herramientas",
	"herramienta", "servicios", "servicio", "conceptos", "concepto",
	"definiciones", "definicion", "ejemplos", "ejemplo", "sugerencias",
	"sugerencia",
)

OBJETO_META_CANONICO = {
	"medida": "medidas",
	"medidas": "medidas",
	"metrica": "medidas",
	"metricas": "medidas",
	"indicador": "medidas",
	"indicadores": "medidas",
	"dimension": "dimensiones",
	"dimensiones": "dimensiones",
}

_OBJ = "(?:" + "|".join(OBJETOS_META) + ")"

# "qué medidas puedo consultar", "cuáles indicadores tiene", "qué información
# manejas", "qué datos existen", etc.
_RE_CAPACIDAD_OBJETO = re.compile(
	r"^\s*(?:que|cuales|cuáles|cuanta|cuantas|qué)\s+"
	r"(?:(?:tipos?\s+de|clases?\s+de|series?\s+de|listado\s+de|lista\s+de)\s+)?"
	r"(?:\w+\s+){0,2}" + _OBJ + r"\b"
	r".*\b(?:puedo|puede|puedes|pueden|podemos|se\s+puede|se\s+pueden|"
	r"tengo|tienes|tiene|tenemos|maneja|manejas|manejan|ofrece|ofreces|"
	r"ofrecen|incluye|incluyen|sirve|sirven|"
	r"consultar|preguntar|medir|analizar|ver|revisar|exportar|descargar)\b"
)

# "qué puedes consultar", "qué se puede analizar", "cómo puedo consultar".
_RE_CAPACIDAD_ACCION = re.compile(
	r"^\s*(?:que|cuales|cuáles|como|cómo)\s+"
	r"(?:me\s+)?(?:puedo|puede|puedes|pueden|podemos|se\s+puede|se\s+pueden)\s+"
	r"(?:consultar|preguntar|pedir|ver|obtener|medir|analizar|revisar|"
	r"exportar|descargar|saber|hacer|empezar|comenzar)\b"
)

# "qué datos hay", "qué indicadores existen", con guarda de dimensión en el
# clasificador para no confundir "qué medidas hay por plaza".
_RE_CAPACIDAD_EXISTENCIA = re.compile(
	r"^\s*(?:que|cuales|cuáles)\s+"
	r"(?:(?:tipos?\s+de|clases?\s+de)\s+)?" + _OBJ + r"\b"
	r".*\b(?:existe|existen|hay|tengo|tienes|tiene|maneja|manejas|ofrece|ofreces)\b"
)

_RE_OPCIONES_META = re.compile(
	r"^\s*(?:que|cuales|cuáles)\s+.*\b(?:opciones?|alternativas?|posibilidades?)\b"
	r".*\b(?:analisis|analizar|consultar|preguntar|medir|revisar|empezar)\b"
)

# "explícame qué medidas puedo consultar", "detállame qué datos manejas".
_RE_EXPLICA_META = re.compile(
	r"\b(?:explica(?:me|lo|nos)?|explicame|detalla(?:me|nos)?|describe(?:me|nos)?|"
	r"cuentame|dime)\b.*\b(?:que|cuales|cuáles|como|cómo)\s+"
	r"(?:me\s+)?(?:puedo|puede|puedes|se\s+puede|tienes|tiene|manejas|maneja|"
	r"ofreces|ofrece|existen|hay)?\s*" + _OBJ + r"\b"
)

# Peticiones de sugerencia sobre qué hacer/consultar, no sobre datos.
_RE_SUGERENCIA = re.compile(
	r"\b(?:que\s+me\s+)?(?:recomiendas|sugieres|aconsejas|propones)\b"
	r".*\b(?:consultar|preguntar|medir|analizar|revisar|hacer|empezar|comenzar|"
	r"buscar|comparar)\b"
	r"|\b(?:dame|sugiere|sugiereme|recomienda|recomiendame|propone|proponme)\s+"
	r"(?:ideas?|ejemplos?|preguntas?|sugerencias?|temas?|formas?)\b"
	r"|\b(?:que|cuales)\s+(?:preguntas?|consultas?|analisis|ejemplos?|temas?)\s+"
	r"(?:me\s+)?(?:recomiendas|sugieres|puedo\s+(?:hacer|consultar|preguntar|"
	r"empezar)|se\s+pueden\s+hacer)\b"
	r"|\b(?:ideas?|ejemplos?|preguntas?)\s+(?:de|para|sobre)\s+"
	r"(?:que\s+)?(?:consultar|preguntar|analizar|medir|revisar|hacer|empezar)\b"
	r"|\b(?:que|como|por\s+donde)\s+(?:puedo|puede)\s+(?:empezar|comenzar|arrancar)\b"
)

_DIMENSIONES = (
	"taller", "talleres", "plaza", "plazas", "region", "regiones",
	"estado", "estados", "marca", "marcas", "submarca", "submarcas",
	"modelo", "modelos", "tipo", "tipos", "parte", "partes", "pieza",
	"piezas", "siniestro", "siniestros", "cdr", "cdrs",
)


def _plano(texto):
	texto = str(texto or "")
	texto = "".join(
		c for c in unicodedata.normalize("NFD", texto)
		if unicodedata.category(c) != "Mn"
	)
	return " ".join(texto.lower().split())


def _menciona_dimension_de_dato(texto):
	return bool(
		re.search(
			r"\b(?:por|en|de)\s+(?:la\s+|el\s+|las\s+|los\s+)?(?:"
			+ "|".join(_DIMENSIONES) + r")\b",
			texto,
		)
	)


def _menciona_termino_negocio(texto):
	"""True si aparece una medida o dimensión del negocio en la pregunta."""
	candidatos = set(_DIMENSIONES)
	for base in _modelo.MEDIDAS.values():
		for alias in (base.get("etiqueta"),) + tuple(base.get("alias") or ()):
			if alias:
				candidatos.add(_plano(alias))
	for frase, _ in _modelo.DIMENSIONES_TEXTO:
		if frase:
			candidatos.add(_plano(frase))
	for candidato in sorted(candidatos, key=len, reverse=True):
		if len(candidato) < 3:
			continue
		if re.search(r"\b" + re.escape(candidato) + r"\b", texto):
			return True
	return False


def _objeto_meta(texto):
	"""Objeto canónico solicitado (medidas, dimensiones…), o cadena vacía."""
	for palabra in sorted(OBJETO_META_CANONICO, key=len, reverse=True):
		if re.search(r"\b" + re.escape(palabra) + r"\b", texto):
			return OBJETO_META_CANONICO[palabra]
	return ""


def analizar(pregunta):
	"""Devuelve `{tipo, confianza, evidencia, objeto}` o None.

	`tipo` usa la taxonomía de respuesta de `ayuda.detectar_tipo`:
	`capacidades` o `sugerencia`. `objeto` identifica qué catálogo se pidió
	(`medidas`, `dimensiones`…) para responder solo ese listado cuando aplica.
	Las explicaciones de negocio y definiciones siguen su camino propio en
	`ayuda.py`.
	"""
	texto = _plano(pregunta).strip("¿?¡!.,;: ")
	if not texto:
		return None
	if _reglas.parece_consulta_datos(pregunta):
		return None
	objeto = _objeto_meta(texto)
	if (
		_RE_CAPACIDAD_OBJETO.search(texto)
		or _RE_CAPACIDAD_ACCION.search(texto)
		or _RE_OPCIONES_META.search(texto)
	):
		return {
			"tipo": "capacidades",
			"confianza": 0.95,
			"evidencia": "objeto meta + modal/verbo de consulta",
			"objeto": objeto,
		}
	if _RE_EXPLICA_META.search(texto):
		return {
			"tipo": "capacidades",
			"confianza": 0.9,
			"evidencia": "petición de explicación sobre objeto meta",
			"objeto": objeto,
		}
	if _RE_CAPACIDAD_EXISTENCIA.search(texto):
		if _menciona_dimension_de_dato(texto):
			return None
		return {
			"tipo": "capacidades",
			"confianza": 0.9,
			"evidencia": "existencia de objeto meta sin dimensión de datos",
			"objeto": objeto,
		}
	if _RE_SUGERENCIA.search(texto):
		if _menciona_termino_negocio(texto):
			# "¿qué talleres me recomiendas revisar?" es una consulta/análisis
			# de negocio, no una sugerencia sobre el uso del asistente.
			return None
		return {
			"tipo": "sugerencia",
			"confianza": 0.95,
			"evidencia": "verbo de sugerencia + objeto de consulta",
			"objeto": objeto,
		}
	return None


def tipo(pregunta):
	info = analizar(pregunta)
	return info.get("tipo") if info else None
