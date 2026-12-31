"""Reglas semánticas compartidas por API, contrato, descomposición y ayuda.

Fuente única de:

- dimensiones del negocio y sus frases (singular/plural/alias);
- campo real de cada concepto por DocType;
- palabras genéricas que nunca deben convertirse en valor de catálogo;
- medidas de la mezcla y orden explícito/implícito de sus tablas;
- dirección de orden en lenguaje natural;
- detección básica de pregunta de datos para no desviarla a ayuda.

Módulo puro: no importa Frappe ni consulta la base.
"""

import re
import unicodedata

from fc_molduplastic_frappe_ia.molduplastic_ia import morfologia as _morfologia
from fc_molduplastic_frappe_ia.molduplastic_ia import estatus_semantico as _estatus_semantico
from fc_molduplastic_frappe_ia.molduplastic_ia.modelo_semantico import (
	CONCEPTO_A_CAMPO,
	CONCEPTO_A_CAMPO_POR_DOCTYPE,
	DIMENSIONES_POR_CONTEXTO,
	DIMENSIONES_POR_TEXTO,
	DIMENSIONES_TEXTO,
	_RE_DIMENSION,
)


def sin_acentos(texto):
	"""Minúsculas sin acentos (mismo formato de búsqueda en todos los módulos)."""
	return "".join(
		c for c in unicodedata.normalize("NFD", str(texto or ""))
		if unicodedata.category(c) != "Mn"
	).lower()


def texto_rango_entre_meses(texto):
	"""Texto normalizado de la mención de rango entre meses (o cadena vacía)."""
	from fc_molduplastic_frappe_ia.molduplastic_ia import periodo as _periodo

	return _periodo.texto_rango_meses(texto)


def rango_entre_meses(texto, anio_actual=None):
	"""Rango inclusivo entre dos meses: «entre septiembre y octubre» → Sep 1 a Oct 31.

	Delegado a `periodo.py` (fuente única del parser temporal).
	"""
	from fc_molduplastic_frappe_ia.molduplastic_ia import periodo as _periodo

	return _periodo.parsear_rango_meses(texto, anio_actual=anio_actual)


# Formas de negar la recolección/entrega y la localización: la fuente única es
# `morfologia.py`; aquí se conservan los nombres históricos usados por API y
# descomposición.
_AUXILIARES_NEGACION = _morfologia.AUXILIARES_NEGACION
PATRON_NO_RECOLECTADA = _morfologia.PATRON_NO_RECOLECTADA
RE_NO_RECOLECTADA = _morfologia.RE_NO_RECOLECTADA
PATRON_NO_LOCALIZADA = _morfologia.PATRON_NO_LOCALIZADA
RE_NO_LOCALIZADA = _morfologia.RE_NO_LOCALIZADA


def es_no_recolectada(texto):
	"""True si el texto niega la recolección/entrega en cualquier conjugación."""
	return _morfologia.es_no_recolectada(texto)


def es_no_localizada(texto):
	"""True si el texto niega la localización en cualquier conjugación."""
	return _morfologia.es_no_localizada(texto)


def enmascarar_no_recolectadas(texto):
	"""Reemplaza las negaciones por espacios para no contarlas como positivas."""
	return _morfologia.enmascarar_no_recolectadas(texto)


def norm_mayus(texto):
	"""Mayúsculas sin acentos, para comparar valores de catálogo."""
	return sin_acentos(texto).upper()


# (frases que se pueden escribir, concepto semántico). Incluye alias de todas
# las dimensiones; de aquí se derivan tanto la descomposición como la API.

# Dimensiones que en Pieza se pueden agrupar. `mes` y `anio` no son
# dimensiones de agrupación de la API (las series tienen su propio camino).
_CONCEPTOS_SIN_CAMPO_PIEZA = {"mes", "anio"}
DIMENSIONES_POR_FRASE = {
	frase: CONCEPTO_A_CAMPO[concepto]
	for frase, concepto in DIMENSIONES_TEXTO
	if concepto in CONCEPTO_A_CAMPO and concepto not in _CONCEPTOS_SIN_CAMPO_PIEZA
}

# Alias que solo son dimensión después de un marcador de agrupación («por
# pieza», «por cada pieza»). Se mantienen fuera de DIMENSIONES_POR_FRASE para
# que «_dimension_de_la_pregunta» no vea «pieza» como dimensión en cualquier
# mención de la medida.
DIMENSIONES_POR_CONTEXTO_CAMPO = {
	alias: CONCEPTO_A_CAMPO[concepto]
	for alias, concepto in DIMENSIONES_POR_CONTEXTO.items()
	if concepto in CONCEPTO_A_CAMPO
}

_CLAVES_DIMENSION_CUANTIFICADA = sorted(
	DIMENSIONES_POR_FRASE, key=len, reverse=True
)
RE_CUANTIFICADOR_DIMENSION = re.compile(
	r"\b(?:todas?|todos?|cada|cualquier|cualesquiera|ambos?|ambas?)\s+"
	r"(?:(?:las?|los?|el|la)\s+)?"
)
RE_DIMENSION_CUANTIFICADA = re.compile(
	r"\b(?:todas?|todos?|cada|cualquier|cualesquiera|ambos?|ambas?)\s+"
	r"(?:(?:las?|los?|el|la)\s+)?("
	+ "|".join(re.escape(k) for k in _CLAVES_DIMENSION_CUANTIFICADA)
	+ r")\b"
)

# Preguntas de un total/escalar: “de todas las marcas/talleres/plazas…” acota
# el universo completo, no es una agrupación por esa dimensión. No incluye
# cualquier mención de medida: “efectividad de todas las plazas” sí es un
# desglose por plaza y “piezas de todas las marcas” también.
RE_CONSULTA_TOTAL = re.compile(
	r"\b(?:suma|sumar|sumatoria|total|totales|monto|montos|importe|importes)\b"
	r"|\ben\s+pesos\b"
	r"|\bcuant[oa]s?\s+(?:piezas?|ingresad\w*|recolect\w*|no\s+recolectad\w*"
	r"|pendientes?|siniestros?)\b"
	r"|\bcuanto\s+(?:es|suma|suman|vale|valen|cuesta|cuestan)\b"
	r"|\bcual\s+es\s+(?:el|la)\s+(?:total|suma|monto|valor|importe|precio"
	r"|numero|cantidad|promedio)\b"
	r"|\bnumero\s+total\b|\bconteo\s+total\b"
	r"|\b(?:precio\s+promedio|promedio\s+de|promedio\s+en)\b"
)


def es_consulta_total(texto):
	"""True si la pregunta pide un total/escalar (no un desglose por dimensión)."""
	return bool(RE_CONSULTA_TOTAL.search(sin_acentos(texto)))


RE_ALCANCE_NACIONAL = re.compile(
	r"\b(?:en\s+)?(?:todo\s+el\s+pais|el\s+pais\s+completo|a\s+nivel\s+nacional|nivel\s+nacional)\b"
)


def quitar_alcance_nacional(texto):
	"""Quita «en todo el país» / «a nivel nacional»: es el alcance, no una agrupación por país."""
	return RE_ALCANCE_NACIONAL.sub(" ", texto or "")


def dimension_cuantificada(texto):
	"""Dimensión pedida como “de todas las plazas”, “todos los talleres”, etc."""
	m = RE_DIMENSION_CUANTIFICADA.search(texto or "")
	return DIMENSIONES_POR_FRASE.get(m.group(1)) if m else None

# Palabras del habla normal que también existen como `tipo` en la base (dato
# sucio): no deben convertirse en filtro ("los autos que más siniestros…").
PALABRAS_GENERICAS = {
	"AUTO", "AUTOS", "CARRO", "CARROS", "CAMION", "CAMIONES", "MOTO", "MOTOS",
	"VEHICULO", "VEHICULOS", "PIEZA", "PIEZAS", "UNIDAD", "UNIDADES", "FLOTA",
	"MARCA", "MARCAS", "SUBMARCA", "SUBMARCAS", "MODELO", "MODELOS",
	"COLUMNA", "COLUMNAS",
	# Formas verbales que coinciden con valores del catálogo de `tipo` ("Van",
	# "Va"…): "¿cómo van las recolecciones?" no debe filtrar la submarca Van.
	"VA", "VAN", "VAMOS", "ESTA", "ESTAN", "ESTAMOS", "SON", "HAY", "TIENE",
	"TIENEN", "HACE", "HACEN", "PINTA", "AVANZA", "VIENE", "QUEDA",
	"QUEDANDO", "EVOLUCIONA", "COMPORTA",
}

CANDIDATOS_GENERICOS = {
	"pieza", "piezas", "recoleccion", "recolecciones", "periodo", "mes", "ano",
	"vehiculo", "modelo", "marca", "taller", "plaza", "estado", "region",
	"parte", "pais", "tipo", "carga", "cdr", "asignado", "asignada", "sin",
	"con", "por", "de", "del", "la", "el", "los", "las", "que", "mas",
	"menos", "cada", "todos", "todas", "todo", "toda", "total", "general",
	"cualquier", "cualquiera", "cualesquiera", "ambos", "ambas", "resto",
	"demas", "ningun", "ninguna", "ninguno",
	"auto", "autos", "carro", "carros", "vehiculos", "camion", "camiones",
	"moto", "motos", "unidad", "unidades", "origen",
	# Plurales de la dimensión: “las regiones del país y sus estados” no es un
	# valor de región.
	"marcas", "talleres", "plazas", "estados", "regiones", "partes", "paises",
	"modelos", "refacciones", "submarcas", "tipos", "agencias", "sucursales",
	"fabricantes", "armadoras", "cdrs", "estatus",
}

PALABRAS_NO_VALOR = CANDIDATOS_GENERICOS | {
	"tienen", "tiene", "tener", "hay", "haber", "existen", "existe", "son", "es",
	"se", "su", "sus", "lo", "le", "les", "y", "e", "o", "u", "en", "para",
	"mayor", "mayores", "menor", "menores", "mejor", "mejores", "peor", "peores",
	"mas", "menos", "mucho", "muchos", "mucha", "muchas", "poco", "pocos",
	"alta", "altas", "alto", "altos", "baja", "bajas", "bajo", "bajos",
	"siniestro", "siniestros", "efectividad", "rendimiento", "porcentaje",
	"recolecta", "recolectan", "recolectar", "recolectada", "recolectadas",
	"recolectado", "recolectados", "recuperada", "recuperadas", "recuperado",
	"recuperados", "entregada", "entregadas", "entregado", "entregados",
	"volumen", "promedio", "promedios", "top", "cual", "cuales", "cuanto",
	"cuanta", "cuantos", "cuantas", "informacion", "datos", "resumen", "ficha",
	"detalle", "distinta", "distintas", "distinto", "distintos", "danada",
	"danadas", "danado", "danados", "usada", "usadas", "usado", "usados",
	"frecuente", "frecuentes", "comun", "comunes", "aparecen", "aparece",
	"genera", "generan", "generar", "produce", "producen", "producir",
	"al", "del", "segun", "durante", "entre",
	"agrega", "agregar", "agregale", "anade", "anadir", "incluye", "incluir",
	"sumale", "suma", "pon", "poner", "muestra", "muestrame", "dame", "lista",
	"listar", "ver", "ensename", "indica", "quiero", "necesito", "favor",
}


def palabras_genericas_valor():
	"""Palabras del habla normal que nunca deben ser un valor de catálogo.

	Une `PALABRAS_GENERICAS` (valores sucios de `tipo`) con `PALABRAS_NO_VALOR`
	(verbos, medidas, cuantificadores y conectores), normalizado a mayúsculas
	sin acentos.
	"""
	return {
		sin_acentos(str(p)).upper()
		for p in (PALABRAS_GENERICAS | PALABRAS_NO_VALOR)
	}


# --- Medidas de la mezcla y orden -----------------------------------------

MEDIDAS_MEZCLA = (
	("efectividad", _morfologia.patron("efectividad")),
	("no_recolectadas", _morfologia.PATRON_NO_RECOLECTADA),
	("recolectadas", _morfologia.patron("recolectadas")),
	("pendientes", _morfologia.patron("pendientes")),
	("siniestros", _morfologia.patron("siniestros")),
	(
		"total",
		_morfologia.patron("total")
		+ r"|"
		+ _morfologia.patron("ingresadas")
		+ r"|"
		+ _morfologia.patron("piezas"),
	),
)

RE_MEDIDA_EN_TEXTO = (
	r"(?:"
	+ _morfologia.patron("efectividad")
	+ r"|"
	+ _morfologia.PATRON_NO_RECOLECTADA
	+ r"|"
	+ _morfologia.patron("recolectadas")
	+ r"|"
	+ _morfologia.patron("siniestros")
	+ r"|"
	+ _morfologia.patron("total")
	+ r"|"
	+ _morfologia.patron("ingresadas")
	+ r"|"
	+ _morfologia.patron("piezas")
	+ r")"
)

_FILLER_MEDIDAS = (
	r"(?:(?:agrega|agregar|agregale|anade|anadir|incluye|incluir|sumale)\s+)?"
	r"(?:(?:de|del|el|la|los|las|un|una)\s+)*"
)

RE_MEDIDAS_UNIDAS = (
	rf"\b{RE_MEDIDA_EN_TEXTO}\s+(?:y|e)\s+{_FILLER_MEDIDAS}"
	rf"{RE_MEDIDA_EN_TEXTO}\b"
)

RE_VERBO_MEDIDA = (
	r"\b(?:agrega|agregar|agregale|anade|anadir|incluye|incluir|sumale)\b"
	rf"(?:\s+\w+){{0,4}}\s+{RE_MEDIDA_EN_TEXTO}\b"
)

ETIQUETAS_ORDEN_MEZCLA = {
	"efectividad": "Efectividad",
	"recolectadas": "Recolectadas",
	"no_recolectadas": "No recolectadas",
	"pendientes": "Pendientes",
	"siniestros": "Siniestros",
	"total": "Total(ingresadas)",
}

ALIAS_SQL_MEZCLA = {
	"recolectadas": "recolectadas",
	"no_recolectadas": "no_recolectadas",
	"pendientes": "pendientes",
	"siniestros": "siniestros",
	"total": "total",
}


def medidas_en_lista(texto, claves):
	"""¿Las medidas están enumeradas en la pregunta (coma o “y”/“e”)?"""
	if len(set(claves)) < 2:
		return False
	if "columna" in texto:
		return False
	if "," in texto or "/" in texto or ":" in texto:
		return True
	return bool(re.search(RE_MEDIDAS_UNIDAS, texto) or re.search(RE_VERBO_MEDIDA, texto))


def _buscar_medida(clave, patron, texto):
	if clave == "recolectadas":
		texto = enmascarar_no_recolectadas(texto)
	return re.search(patron, texto)


_RE_COORDINACION_MEDIDAS = re.compile(
	r"(?:,|/|;|:|\by\b|\be\b|\bagrega\w*\b|\bincluye\w*\b|\bsuma\w*\b|"
	r"\btambien\b|\bademas\b)"
)


def _en_umbral_de_conteo(texto, inicio):
	"""True si el conteo genérico es un umbral (“500 piezas”, “al menos 100”)."""
	antes = texto[max(0, inicio - 48) : inicio]
	return bool(
		re.search(
			r"(?:\bal\s+menos|\bpor\s+lo\s+menos|\bmas\s+de|\bmenos\s+de|"
			r"\bmas\s+que|\bmenos\s+que|\bcomo\s+minimo|\bminimo|\bcon|"
			r"\bpasan|\bpasen|\bsuperan)\s+(?:de\s+)?\d[\d.,]*\s*"
			r"(?:o\s+mas\s+|o\s+menos\s+)?$"
			r"|\b\d[\d.,]*\s*(?:o\s+mas\s+|o\s+menos\s+)?$",
			antes,
		)
	)


def _es_conteo_generico(item):
	"""True si el match de `total` vino de un sustantivo de conteo, no de la palabra total."""
	if item.get("clave") != "total":
		return False
	texto = str(item.get("texto") or "").strip()
	# `total`, `totales` o una forma de `ingresadas` son medidas explícitas.
	return not bool(re.search(r"\b(?:total|totales|ingres\w*)\b", texto))


def _medidas_con_span(texto):
	"""Coincidencias de medidas con su posición, ya desambiguadas por rol.

	Un sustantivo de conteo (“piezas”, “faros”, “motores”…) seguido de una
	medida calificativa (“no recolectadas”, “pendientes”, “recolectadas”…) es
	el clasificador de esa medida, no una segunda medida `total`. Solo se
	conserva como `total` cuando hay una coordinación explícita (“piezas y
	recolectadas”, “total de piezas y siniestros”) o cuando no compite con otra
	medida. Los umbrales (“al menos 500 piezas”) tampoco son una medida.
	"""
	texto = _estatus_semantico.enmascarar_mencion_estatus(str(texto or ""))
	halladas = []
	for clave, patron in MEDIDAS_MEZCLA:
		m = _buscar_medida(clave, patron, texto)
		if not m:
			continue
		item = {
			"clave": clave,
			"inicio": m.start(),
			"fin": m.end(),
			"texto": texto[m.start() : m.end()],
		}
		if _es_conteo_generico(item) and _en_umbral_de_conteo(texto, m.start()):
			continue
		halladas.append(item)
	halladas.sort(key=lambda x: (x["inicio"], x["clave"]))
	filtradas = []
	for item in halladas:
		if _es_conteo_generico(item):
			otros = [o for o in halladas if o is not item]
			if otros:
				# La coordinación con la medida más cercana decide si el
				# sustantivo es una medida más o el clasificador de la siguiente.
				cercano = min(
					otros,
					key=lambda o: min(
						abs(o["inicio"] - item["fin"]),
						abs(item["inicio"] - o["fin"]),
					),
				)
				if cercano["inicio"] >= item["fin"]:
					entre = texto[item["fin"] : cercano["inicio"]]
				else:
					entre = texto[cercano["fin"] : item["inicio"]]
				if not _RE_COORDINACION_MEDIDAS.search(entre):
					continue
		filtradas.append(item)
	return filtradas


def medidas_mezcla(pregunta):
	"""Medidas nombradas, en el orden en que aparecen en la pregunta."""
	texto = sin_acentos(pregunta or "").lower()
	return [item["clave"] for item in _medidas_con_span(texto)]


def medida_en_texto_orden(segmento):
	"""Primera medida de la mezcla mencionada en un fragmento."""
	texto = sin_acentos(segmento or "").lower()
	halladas = _medidas_con_span(texto)
	if not halladas:
		return None
	return halladas[0]["clave"]


def orden_explicito_mezcla(pregunta):
	"""Medida que la persona pidió ordenar explícitamente, si la nombró."""
	texto = sin_acentos(pregunta or "").lower()
	if not texto:
		return None
	for verbo in re.finditer(r"\borden\w*|\btop\s+\d+", texto):
		resto = texto[verbo.end():]
		for m in re.finditer(r"\bpor\s+([^.,;?]+)", resto):
			segmento = re.split(r"\by\b", m.group(1), maxsplit=1)[0]
			campo = medida_en_texto_orden(segmento)
			if campo:
				return campo
	direccion = r"(?:de\s+)?(?:mayor\s+a\s+menor|menor\s+a\s+mayor|ascendente|descendente)"
	m = re.search(rf"\b{direccion}\s+por\s+([^.,;?]+)", texto)
	if m:
		segmento = re.split(r"\by\b", m.group(1), maxsplit=1)[0]
		campo = medida_en_texto_orden(segmento)
		if campo:
			return campo
	m = re.search(rf"\bpor\s+([^.,;?]+?)\s+{direccion}\b", texto)
	if m:
		campo = medida_en_texto_orden(m.group(1))
		if campo:
			return campo
	return None


def _texto_sin_umbral(plano):
	texto = re.sub(r"\b(?:al|por\s+lo)\s+menos\b", " ", plano or "")
	texto = re.sub(r"\b(?:mas|menos|mayor|menor)\s+(?:de|a|que)\b", " ", texto)
	texto = re.sub(r"\b\d[\d.,]*\s*o\s+mas\b", " ", texto)
	return texto


def direccion_orden(texto):
	"""Dirección en lenguaje natural: asc/desc/None."""
	plano = sin_acentos(texto or "")
	if re.search(r"\b(?:de\s+)?menor\s+a\s+mayor\b", plano):
		return "asc"
	if re.search(r"\b(?:de\s+)?mayor\s+a\s+menor\b", plano):
		return "desc"
	texto_sin = _texto_sin_umbral(plano)
	if re.search(r"\bde\s+mayor\s+a\s+menor\b", texto_sin):
		return "desc"
	if re.search(r"\bde\s+menor\s+a\s+mayor\b", texto_sin):
		return "asc"
	if re.search(
		r"\b(?:menor|menores|menos|peor|peores|bajas?|bajos?|ascendente|asc|bottom)\b",
		texto_sin,
	):
		return "asc"
	if re.search(
		r"\b(?:mayor|mayores|mas|mejor|mejores|altas?|altos?|top|descendente|desc)\b",
		texto_sin,
	):
		return "desc"
	return None


def direccion_orden_mezcla(texto):
	"""Dirección pedida; las frases “de menor a mayor” van antes del umbral."""
	if re.search(r"\b(?:de\s+)?menor\s+a\s+mayor\b|\bascendente\b", texto or ""):
		return "asc"
	if re.search(r"\b(?:de\s+)?mayor\s+a\s+menor\b|\bdescendente\b", texto or ""):
		return "desc"
	return direccion_orden(texto) or "desc"


def medidas_mezcla_para_mostrar(pregunta):
	"""Medidas pedidas, más la medida que se pidió ordenar explícitamente."""
	medidas = list(medidas_mezcla(pregunta))
	campo = orden_explicito_mezcla(pregunta)
	if campo and campo not in medidas:
		medidas.append(campo)
	return medidas


def orden_mezcla(pregunta, medidas=None):
	"""Criterio de orden de la tabla mixta (una sola fuente de verdad).

	El orden explícito manda. Sin orden explícito se usa una medida que la
	persona pidió: `total` si está; si no, la primera medida aditiva pedida; y
	solo si únicamente pidió efectividad se ordena por efectividad. Nunca se
	elige una medida auxiliar (como `recolectadas`, que solo existe para
	calcular la efectividad) si no se pidió.
	"""
	texto = sin_acentos(pregunta or "").lower()
	medidas = list(medidas if medidas is not None else medidas_mezcla(pregunta))
	direccion = direccion_orden_mezcla(texto)
	campo = orden_explicito_mezcla(pregunta)
	if campo:
		return {"campo": campo, "dir": direccion, "explicito": True}
	if "total" in medidas:
		campo = "total"
	else:
		campo = next(
			(
				m for m in ("siniestros", "recolectadas", "no_recolectadas", "pendientes")
				if m in medidas
			),
			None,
		)
		if not campo:
			campo = "efectividad" if "efectividad" in medidas else (medidas[0] if medidas else "total")
	return {"campo": campo, "dir": direccion, "explicito": False}


# --- Detección de pregunta de datos para el enrutador de ayuda -------------

_RE_DIMENSION_DATO = re.compile(
	r"(?<![a-z0-9])("
	+ "|".join(
		re.escape(texto)
		for texto, _ in sorted(DIMENSIONES_TEXTO, key=lambda par: len(par[0]), reverse=True)
	)
	+ r")(?![a-z0-9])"
)
_RE_MEDIDA_DATO = re.compile(
	r"\b(?:piezas?|ingresad\w*|recolect\w*|recuperad\w*|no\s+recolectad\w*"
	r"|pendientes?|no\s+localizad\w*|siniestros?|total|volumen|efectividad"
	r"|rendimiento|tasa|porcentaje|precios?|costos?|valor(?:es)?|promedio\w*"
	r"|suma|conteo|cuant\w*|resumen|desglose|listado|top\s*\d*|ranking"
	r"|compar\w*|crecimiento|evoluci\w*|tendencia|anomal\w*|recoleccion\w*)\b"
)
_RE_PERIODO_DATO = re.compile(
	r"\b(?:enero|febrero|marzo|abril|mayo|junio|julio|agosto|septiembre|setiembre"
	r"|octubre|noviembre|diciembre|20\d{2}|este\s+mes|mes\s+actual|mes\s+pasado"
	r"|ultimo\s+mes|mes(?:es)?\s+con\s+datos|hoy|ayer|semana|trimestre"
	r"|cuatrimestre|bimestre|historico|acumulado|ultimos?\s+\d+\s+dias?)\b"
	r"|\b\d{4}-\d{2}-\d{2}\b"
)
_RE_ACCION_DATO = re.compile(
	r"\b(?:dame|dime|muestrame|muestra|ensename|lista|listar|detalla"
	r"|cuant[oa]s?|cual(?:es)?|top)\b"
)


def parece_consulta_datos(pregunta):
	"""True si la pregunta pide datos del negocio y no explicar la arquitectura."""
	texto = sin_acentos(pregunta or "").strip()
	if not texto:
		return False
	dimension = bool(_RE_DIMENSION_DATO.search(texto))
	medida = bool(_RE_MEDIDA_DATO.search(texto))
	periodo = bool(_RE_PERIODO_DATO.search(texto))
	accion = bool(_RE_ACCION_DATO.search(texto))
	if dimension and (medida or periodo or accion):
		return True
	if medida and periodo:
		return True
	if accion and medida:
		return True
	return False
