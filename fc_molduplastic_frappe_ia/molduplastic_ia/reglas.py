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


def sin_acentos(texto):
	"""Minúsculas sin acentos (mismo formato de búsqueda en todos los módulos)."""
	return "".join(
		c for c in unicodedata.normalize("NFD", str(texto or ""))
		if unicodedata.category(c) != "Mn"
	).lower()


def norm_mayus(texto):
	"""Mayúsculas sin acentos, para comparar valores de catálogo."""
	return sin_acentos(texto).upper()


# (frases que se pueden escribir, concepto semántico). Incluye alias de todas
# las dimensiones; de aquí se derivan tanto la descomposición como la API.
DIMENSIONES_TEXTO = (
	("tipos de refacciones", "parte"),
	("tipos de refaccion", "parte"),
	("tipos de autopartes", "parte"),
	("tipos de autoparte", "parte"),
	("tipos de piezas", "parte"),
	("tipos de pieza", "parte"),
	("misma pieza", "parte"),
	("tipo de refacciones", "parte"),
	("tipo de refaccion", "parte"),
	("tipo de autopartes", "parte"),
	("tipo de autoparte", "parte"),
	("tipo de piezas", "parte"),
	("tipo de pieza", "parte"),
	("centros de reparacion", "taller"),
	("centro de reparacion", "taller"),
	("tipos de cdr", "tipo_carga"),
	("tipo de cdr", "tipo_carga"),
	("tipos de carga", "tipo_carga"),
	("tipo de carga", "tipo_carga"),
	("tipo cdr", "tipo_carga"),
	("tipo carga", "tipo_carga"),
	("paises de origen", "pais"),
	("pais de origen", "pais"),
	("autopartes", "parte"),
	("autoparte", "parte"),
	("refacciones", "parte"),
	("refaccion", "parte"),
	("sucursales", "plaza"),
	("sucursal", "plaza"),
	("fabricantes", "marca"),
	("fabricante", "marca"),
	("armadoras", "marca"),
	("armadora", "marca"),
	("submarcas", "submarca"),
	("submarca", "submarca"),
	("talleres", "taller"),
	("taller", "taller"),
	("cdrs", "taller"),
	("cdr", "taller"),
	("plazas", "plaza"),
	("plaza", "plaza"),
	("regiones", "region"),
	("region", "region"),
	("estados", "estado"),
	("estado", "estado"),
	("marcas", "marca"),
	("marca", "marca"),
	("modelos", "modelo"),
	("modelo", "modelo"),
	("paises", "pais"),
	("pais", "pais"),
	("partes", "parte"),
	("parte", "parte"),
	("agencias", "tipo_carga"),
	("agencia", "tipo_carga"),
	("estatus", "estatus"),
	("status", "estatus"),
	("siniestros", "siniestro"),
	("siniestro", "siniestro"),
	("semanas", "semana"),
	("semanal", "semana"),
	("semana", "semana"),
	("meses", "mes"),
	("mes", "mes"),
	("anios", "anio"),
	("anos", "anio"),
	("anio", "anio"),
	("ano", "anio"),
)

DIMENSIONES_POR_TEXTO = dict(DIMENSIONES_TEXTO)
_RE_DIMENSION = re.compile(
	r"(?<![a-z0-9])("
	+ "|".join(
		re.escape(texto)
		for texto, _ in sorted(DIMENSIONES_TEXTO, key=lambda par: len(par[0]), reverse=True)
	)
	+ r")(?![a-z0-9])"
)

# Campo real de cada concepto por DocType. Recoleccion y Taller tienen campos
# propios; traducir `region` a `region_pais` en esos doctypes vuelve inválido
# el spec.
CONCEPTO_A_CAMPO = {
	"taller": "taller_asignado",
	"plaza": "id_plaza",
	"region": "region_pais",
	"estado": "estadolocalidad",
	"marca": "marca",
	"submarca": "tipo",
	"modelo": "modelo",
	"parte": "parte_pieza",
	"tipo_carga": "tipo_carga",
	"estatus": "id_estatus",
	"pais": "pais_origen",
	"siniestro": "siniestro",
	"mes": "mes",
	"semana": "semana",
	"anio": "modelo",
}

CONCEPTO_A_CAMPO_POR_DOCTYPE = {
	"Pieza": CONCEPTO_A_CAMPO,
	"Recoleccion": {
		"taller": "id_taller",
		"plaza": "plaza",
		"region": "region",
		"estado": "estado",
		"estatus": "id_estatus",
	},
	"Taller": {
		"taller": "nombre",
		"estado": "estado",
		"region": "region_molduplastic",
	},
}

# Dimensiones que en Pieza se pueden agrupar. `mes` y `anio` no son
# dimensiones de agrupación de la API (las series tienen su propio camino).
_CONCEPTOS_SIN_CAMPO_PIEZA = {"mes", "anio"}
DIMENSIONES_POR_FRASE = {
	frase: CONCEPTO_A_CAMPO[concepto]
	for frase, concepto in DIMENSIONES_TEXTO
	if concepto in CONCEPTO_A_CAMPO and concepto not in _CONCEPTOS_SIN_CAMPO_PIEZA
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
	("efectividad", r"\b(?:efectividad|rendimiento)\b"),
	("no_recolectadas", r"\bno\s+(?:recolectad|entregad|recuperad)"),
	("recolectadas", r"(?<!no )\b(?:recolectad|recuperad)"),
	("pendientes", r"\bpendientes?\b"),
	("siniestros", r"\bsiniestros?\b"),
	("total", r"\b(?:total|ingresad|piezas?|volumen)\b"),
)

RE_MEDIDA_EN_TEXTO = (
	r"(?:efectividad|rendimiento|"
	r"(?:no\s+)?(?:recolectad|recuperad|entregad)\w*|"
	r"siniestros?|total|ingresad\w*|piezas?|volumen)"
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


def medidas_mezcla(pregunta):
	"""Medidas nombradas, en el orden en que aparecen en la pregunta."""
	texto = sin_acentos(pregunta or "").lower()
	halladas = []
	for clave, patron in MEDIDAS_MEZCLA:
		m = re.search(patron, texto)
		if m:
			halladas.append((m.start(), clave))
	return [clave for _, clave in sorted(halladas)]


def medida_en_texto_orden(segmento):
	"""Primera medida de la mezcla mencionada en un fragmento."""
	texto = sin_acentos(segmento or "").lower()
	halladas = []
	for clave, patron in MEDIDAS_MEZCLA:
		m = re.search(patron, texto)
		if m:
			halladas.append((m.start(), clave))
	if not halladas:
		return None
	return sorted(halladas)[0][1]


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
