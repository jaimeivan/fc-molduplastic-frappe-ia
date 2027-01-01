"""Descomposición semántica determinista de una pregunta.

Convierte una pregunta en español en una lectura estructurada (medida,
dimensiones, agrupación, período, orden, límite, comparación y seguimiento)
sin llamar al modelo ni consultar la base de datos. Es una capa de apoyo:
el vocabulario se normaliza con `vocabulario.normalizar`, y las detecciones
de negocio siguen viviendo en `api.py` y `interpretacion.py`.

Se usa en el modo experimental de interpretación (2026-12-15) para:

1. darle al agente una pista estructurada de la pregunta, y
2. completar los campos que el agente dejó vacíos, sin pisar lo que sí entendió.

Las funciones son puras a propósito: permiten probar la descomposición sin
base de datos ni proveedor.
"""

import re
import unicodedata

from fc_molduplastic_frappe_ia.molduplastic_ia import vocabulario as _vocabulario
from fc_molduplastic_frappe_ia.molduplastic_ia import medidas as _medidas
from fc_molduplastic_frappe_ia.molduplastic_ia import reglas as _reglas
from fc_molduplastic_frappe_ia.molduplastic_ia import morfologia as _morfologia
from fc_molduplastic_frappe_ia.molduplastic_ia import periodo as _periodo_temporal
from fc_molduplastic_frappe_ia.molduplastic_ia import estatus_semantico as _estatus_semantico
from fc_molduplastic_frappe_ia.molduplastic_ia import filtros_semanticos as _filtros_semanticos
from fc_molduplastic_frappe_ia.molduplastic_ia.modelo_semantico import (
	DIMENSIONES_POR_CONTEXTO,
)

# (frases que se pueden escribir, concepto semántico): fuente única en reglas.
DIMENSIONES_TEXTO = _reglas.DIMENSIONES_TEXTO
_DIMENSIONES_POR_TEXTO = _reglas.DIMENSIONES_POR_TEXTO
_DIMENSIONES_ORDENADAS = tuple(
	texto
	for texto, _ in sorted(
		DIMENSIONES_TEXTO, key=lambda par: len(par[0]), reverse=True
	)
)
_NOMBRES_AGRUPACION = tuple(
	sorted(
		set(_DIMENSIONES_ORDENADAS) | set(DIMENSIONES_POR_CONTEXTO),
		key=len,
		reverse=True,
	)
)
_RE_DIMENSION = _reglas._RE_DIMENSION

MESES = (
	"enero", "febrero", "marzo", "abril", "mayo", "junio",
	"julio", "agosto", "septiembre", "octubre", "noviembre", "diciembre",
)
_RE_MES = re.compile(r"\b(" + "|".join(MESES) + r")\b")

MEDIDAS = (
	"piezas", "ingresadas", "recolectadas", "no_recolectadas", "pendientes",
	"no_localizadas", "siniestros", "efectividad", "precio_total", "precio_promedio",
	"otra",
)
INTENCIONES = (
	"conteo", "conteo_agrupado", "ranking", "efectividad", "listado",
	"comparacion", "resumen", "catalogo", "aclaracion", "fuera_de_alcance", "otra",
)
TIPOS_PERIODO = (
	"seleccion", "mes_actual", "mes_pasado", "anio_actual", "anio", "mes",
	"rango", "semana", "trimestre", "cuatrimestre", "historico", "desconocido",
)
ORDENES = ("asc", "desc")

CONTRA_SIN_COMPARAR = (
	"contra la meta",
	"contra el objetivo",
	"contra lo ingresado",
	"contra ingresadas",
	"contra ingresos",
	"contra lo que ingreso",
)
_RE_LISTAR = re.compile(
	r"\b(?:lista|listar|listado|enumera|dame|dime|muestra|muestrame|ensename|detalle|ver|cuales)\b"
)
_RE_RANKING = re.compile(
	r"\b(?:top|primeros?|mas|menos|mejor|mejores|peor|peores|mayor|mayores|menor|menores"
	r"|mayor\s+recoleccion|mas\s+recoleccion)\b"
)
_RE_SEGUIMIENTO = re.compile(
	r"^\s*(?:y|e)\b|\besos\s+mismos?\b|\blo\s+mismo\b|\blos\s+dos\s+datos\b"
	r"|\bque\s+solicite\b|\bigual\s+que\b|\bahora\s+por\b"
)


def _sin_acentos(texto):
	return "".join(
		c for c in unicodedata.normalize("NFD", texto or "") if unicodedata.category(c) != "Mn"
	).lower()


def _limpiar(texto):
	texto = " ".join(str(texto or "").replace("\u00a0", " ").split())
	# "marca i por estado" es "y": la "i" suelta es conjunción en español.
	texto = re.sub(r"(?<=\s)i(?=\s)", "y", texto)
	return texto


def _cada_a_por(texto):
	"""“por cada marca” / “cada taller” → “por marca” / “por taller”."""
	original = str(texto or "")
	plano = _sin_acentos(original)
	if len(plano) != len(original):
		return original
	patron = re.compile(
		r"\b(?:por\s+)?cada\s+(los\s+|las\s+|el\s+|la\s+)?("
		+ "|".join(re.escape(t) for t in _NOMBRES_AGRUPACION)
		+ r")\b"
	)
	trozos, ultimo = [], 0
	for m in patron.finditer(plano):
		inicio = m.start(1) if m.group(1) else m.start(2)
		trozos.append(original[ultimo : m.start()])
		trozos.append("por " + original[inicio : m.end(2)])
		ultimo = m.end()
	trozos.append(original[ultimo:])
	return "".join(trozos)


def _dimensiones_en(texto_plano):
	"""Conceptos de dimensión mencionados, en orden, sin repetir."""
	hallados = []
	for m in _RE_DIMENSION.finditer(texto_plano):
		concepto = _DIMENSIONES_POR_TEXTO.get(m.group(1))
		if concepto and concepto not in hallados:
			hallados.append(concepto)
	return hallados


# Palabras que cortan la cláusula de agrupación: después de “por estado,
# efectividad, … y siniestros” lo que sigue es una enumeración de medidas, no
# más dimensiones. “siniestro” queda fuera a propósito porque también es una
# dimensión válida (“por siniestro”); se resuelve por su posición (solo cuenta
# si no hubo antes otra medida explícita).
_RE_MEDIDA_NO_DIM = re.compile(
	r"^(?:efectividad|rendimiento|eficiencia|recolect\w*|recuper\w*|entreg\w*"
	r"|pendientes?|total|ingresad\w*|ingresos?|volumen|piezas?|"
	r"numero|numeros|cantidad|cantidades|conteo|promedio|porcentaje|tasa"
	r"|nivel|indice|monto|montos|suma|valor|precio|costo|"
	r"agrega|agregar|agregale|anade|anadir|incluye|incluir|sumale|no"
	r"|todas?|todos?|cada|cualquier|cualesquiera|ambos?|ambas?)$"
)


def _por_de_orden(plano, inicio):
	"""True si el “por” es de una ordenación (“ordenado por siniestros”)."""
	prefijo = (plano or "")[max(0, inicio - 40):inicio]
	return bool(re.search(
		r"(?:\borden\w*|\btop\s+\d+|"
		r"\b(?:de\s+)?(?:mayor|menor)\s+a\s+(?:menor|mayor)|"
		r"\bascendente|\bdescendente)\b[^.,;?]{0,30}$",
		prefijo,
	))


# «... y al menos 500 piezas» no es «por pieza»: la pieza es la unidad de un
# umbral, no una dimensión de agrupación.
_RE_PIEZA_EN_UMBRAL = re.compile(
	r"(?:\d[\d.,]*\s*(?:o\s+(?:mas|menos)\s*)?|"
	r"\b(?:al|por\s+lo)\s+menos\s+|\b(?:mas|menos)\s+de\s+|\bminimo\s+|\bmaximo\s+)$"
)


def _spans_dimensiones_agrupadas(plano):
	"""Tramos de la pregunta que nombran una dimensión tras «por …».

	Devuelve `(inicio, fin, concepto)` para que tanto `_agrupacion` como
	`_medida` usen la misma lectura de roles: una mención en la cláusula de
	agrupación es dimensión («por pieza», «por siniestro»), no medida.
	"""
	spans = []
	menciones = list(re.finditer(r"\bpor\b", plano or ""))
	for indice, mencion in enumerate(menciones):
		if _por_de_orden(plano, mencion.start()):
			continue
		fin = menciones[indice + 1].start() if indice + 1 < len(menciones) else len(plano)
		clausula = plano[mencion.end():fin]
		corte = re.split(
			r"\b(?:en|con|que|para|entre|durante)\b|\bde\s+(?:la|el)\s+|\bdel\s+",
			clausula,
		)[0]
		base = mencion.end()
		saltar_hasta = -1
		for token in re.finditer(r"[a-z0-9]+", corte):
			if token.start() < saltar_hasta:
				continue
			dimension = _RE_DIMENSION.match(corte, token.start())
			if dimension:
				concepto = _DIMENSIONES_POR_TEXTO.get(dimension.group(1))
				if concepto:
					spans.append(
						(base + dimension.start(), base + dimension.end(), concepto)
					)
				saltar_hasta = dimension.end()
				continue
			concepto_contexto = DIMENSIONES_POR_CONTEXTO.get(token.group(0))
			if concepto_contexto:
				if _RE_PIEZA_EN_UMBRAL.search(corte[: token.start()]):
					break
				spans.append(
					(base + token.start(), base + token.end(), concepto_contexto)
				)
				saltar_hasta = token.end()
				continue
			if _RE_MEDIDA_NO_DIM.match(token.group(0)):
				break
	return spans


def _agrupacion(plano, dimensiones):
	"""Dimensiones después de “por …”, con o sin “por” repetido.

	Solo se recorren las dimensiones que aparecen antes de que la cláusula pase
	a enumerar medidas. Así “por estado, efectividad, no entregado, recolectado,
	pendiente, total de piezas y siniestros” agrupa por estado y no confunde
	“siniestros” (medida) con una segunda dimensión. Tampoco cuenta el “por” de
	una ordenación explícita (“ordenado por siniestros”). Además reconoce
	“de todas las plazas”, “todos los talleres”, “cada estado” y equivalentes
	para cualquier dimensión.
	"""
	plano = _reglas.quitar_alcance_nacional(plano)
	if re.search(r"recolectables?\s+y\s+no\s+recolecta\w*", plano or ""):
		# «por piezas recolectables y no recolectables»: la dimensión es el
		# indicador recolectable, no el tipo de pieza (fila 85, 31Dic26).
		return ["recolectable"]
	agrupacion = []
	for _, _, concepto in _spans_dimensiones_agrupadas(plano):
		if concepto not in agrupacion:
			agrupacion.append(concepto)
	# “de todas las plazas”, “todos los talleres”: solo fijan la dimensión
	# cuando no hay un “por …” explícito y no es un “resumen de …” global.
	if (
		not agrupacion
		and not re.search(r"\bresumen\b", plano or "")
		and not _reglas.es_consulta_total(plano)
	):
		for cuantificador in _reglas.RE_CUANTIFICADOR_DIMENSION.finditer(plano or ""):
			dimension = _RE_DIMENSION.match(plano, cuantificador.end())
			if not dimension:
				continue
			concepto = _DIMENSIONES_POR_TEXTO.get(dimension.group(1))
			if concepto and concepto not in agrupacion:
				agrupacion.append(concepto)
	if not agrupacion and re.search(r"\bmisma\s+pieza\b", plano):
		agrupacion.append("parte")
	return agrupacion[:3]


def _sin_dimensiones_agrupadas(plano):
	"""Borra las menciones que la sintaxis ya asignó como dimensión de grupo."""
	spans = _spans_dimensiones_agrupadas(plano)
	if not spans:
		return plano
	caracteres = list(plano)
	for inicio, fin, _ in spans:
		for indice in range(max(0, inicio), min(len(caracteres), fin)):
			caracteres[indice] = " "
	return "".join(caracteres)


_RE_UMBRAL_PIEZAS = re.compile(
	r"\b\d[\d.,]*\s*\+?\s*(?:piezas?|ingresadas?)"
	r"(?:\s+o\s+(?:mas|menos))?\b"
	r"|\b\d[\d.,]*\s+o\s+(?:mas|menos)\s+(?:piezas?|ingresadas?)\b"
)


def _sin_umbrales_de_piezas(plano):
	"""Un umbral («al menos 500 piezas») no convierte la medida en piezas."""
	return _RE_UMBRAL_PIEZAS.sub(" ", plano or "")


def _medida(plano):
	"""Medida principal de la pregunta (canónica de `interpretacion`)."""
	# «con estatus <valor>» es un filtro de estatus, no una medida de negocio:
	# el mismo término («pendientes», «recolectado», etc.) no debe convertir la
	# pregunta en la medida canónica homónima.
	plano_medida = _estatus_semantico.enmascarar_mencion_estatus(plano)
	# Las dimensiones de la cláusula «por …» y los umbrales numéricos no son
	# medidas: «siniestros por pieza» mide siniestros aunque diga «pieza», y
	# «cuántas piezas por siniestro» mide piezas aunque diga «siniestro».
	plano_medida = _sin_umbrales_de_piezas(
		_sin_dimensiones_agrupadas(plano_medida)
	)
	if _morfologia.contiene(plano_medida, "precio_promedio"):
		return "precio_promedio"
	# El dinero manda sobre el conteo de piezas: “suma total en pesos de piezas
	# ingresadas” es un monto, no un número de piezas.
	if _morfologia.contiene(plano_medida, "precio_total") and not (
		_RE_LISTAR.search(plano_medida) and re.search(r"\bpiezas?\b", plano_medida)
	):
		return "precio_total"
	if _morfologia.contiene(plano_medida, "no_recolectadas"):
		return "no_recolectadas"
	if _morfologia.contiene(plano_medida, "no_localizadas"):
		return "no_localizadas"
	if _morfologia.contiene(plano_medida, "pendientes"):
		return "pendientes"
	if _morfologia.contiene(plano_medida, "efectividad"):
		return "efectividad"
	if re.search(r"\b(?:entrega|entregas)\b", plano_medida):
		# "entrega" a secas es ambigua (efectividad vs conteo de recolectadas):
		# la descomposición la deja como "otra" y la lista en `ambiguedades`.
		return "otra"
	if re.search(r"\b(?:promedio|media)\b", plano_medida):
		m = re.search(
			r"\b(?:promedio|media)\s+de\s+(piezas?|refacciones?|autopartes?|motores?"
			r"|recolectadas?|recolectados?|siniestros?|pendientes?)\b",
			plano_medida,
		)
		if m:
			sustantivo = m.group(1)
			if sustantivo.startswith(("pieza", "refaccion", "autoparte", "motor")):
				return "piezas"
			if sustantivo.startswith("recolect"):
				return "recolectadas"
			if sustantivo.startswith("siniestro"):
				return "siniestros"
			if sustantivo.startswith("pendiente"):
				return "pendientes"
	if _morfologia.contiene(plano_medida, "recolectadas"):
		return "recolectadas"
	if _morfologia.contiene(plano_medida, "ingresadas"):
		return "ingresadas"
	m_siniestros = re.search(
		_morfologia.patron("siniestros"), plano_medida, re.IGNORECASE
	)
	m_piezas = re.search(
		_morfologia.patron("piezas"), plano_medida, re.IGNORECASE
	)
	if m_siniestros and m_piezas:
		# Sin cláusula de agrupación que desambigüe, la medida es la que se
		# enuncia primero («siniestros de las piezas» → siniestros).
		return "siniestros" if m_siniestros.start() <= m_piezas.start() else "piezas"
	if m_siniestros:
		return "siniestros"
	if m_piezas:
		return "piezas"
	return "otra"


def _limite(plano):
	m = re.search(r"\b(?:las|los|top|primeros?|primeras?)\s+(\d{1,3})\b", plano)
	if not m:
		return None
	try:
		valor = int(m.group(1))
	except ValueError:
		return None
	return valor if 1 <= valor <= 500 else None


def _min_ingresadas(plano):
	patrones = (
		r"\b(?:al\s+menos|por\s+lo\s+menos|minimo|mas\s+de|mas\s+que|con)\s+(\d{1,6})"
		r"(?:\s+o\s+mas)?\s+(?:piezas?|ingresadas?)\b",
		r"\b(\d{1,6})\s*(?:piezas?|ingresadas?)\s+o\s+mas\b",
		r"\b(\d{1,6})\s*\+\s*(?:piezas?|ingresadas?)\b",
		r"\b(?:pasan|pasen|superan)\s+(?:de\s+)?(\d{1,6})\b",
	)
	for patron in patrones:
		m = re.search(patron, plano)
		if m:
			return int(m.group(1))
	return None


def _texto_sin_umbral(plano):
	"""Quita las frases de umbral para que "al menos" no parezca un ranking."""
	texto = re.sub(r"\b(?:al|por\s+lo)\s+menos\b", " ", plano)
	texto = re.sub(r"\b(?:mas|menos|mayor|menor)\s+(?:de|a|que)\b", " ", texto)
	texto = re.sub(r"\b\d[\d.,]*\s*o\s+mas\b", " ", texto)
	return texto


def _orden(plano):
	"""Dirección de orden en lenguaje natural (fuente única: reglas)."""
	return _reglas.direccion_orden(plano)


def _periodo(plano):
	"""Tipo y texto del período mencionado (o seleccion)."""
	def _texto(m):
		return " ".join(m.group(0).split())

	rango_meses = _reglas.rango_entre_meses(plano)
	if rango_meses:
		return {
			"tipo": "rango",
			"texto": " ".join(_reglas.texto_rango_entre_meses(plano).split()),
		}
	# El parser temporal canónico cubre meses, años, bloques, rangos y
	# relativos. La semana numerada ("semana 3 de septiembre") sigue en las
	# reglas históricas para no confundirla con el mes.
	if not re.search(r"\bsemana\s+\d+\b", plano):
		analizado = _periodo_temporal.parsear(plano)
		if analizado:
			return _periodo_temporal.para_descomposicion(analizado)

	for patron, tipo in (
		(r"\b(?:esta|la\s+actual)\s+semana\b|\bsemana\s+(?:actual|en\s+curso|pasada|anterior)\b"
		 r"|\bsemana\s+\d+\b|\bultima\s+semana\b", "semana"),
		(r"\b(?:este|el\s+presente|el\s+actual)\s+mes\b|\bmes\s+(?:actual|en\s+curso|corriente)\b",
		 "mes_actual"),
		(r"\b(?:el\s+)?mes\s+(?:pasado|anterior)\b", "mes_pasado"),
		(r"\b(?:este\s+ano|ano\s+actual|ano\s+en\s+curso|lo\s+que\s+va\s+del\s+ano"
		 r"|en\s+lo\s+que\s+va\s+del\s+ano|en\s+el\s+ano)\b", "anio_actual"),
		(r"\bano\s+(?:pasado|anterior)\b", "anio"),
		(r"\b(?:hoy|ayer)\b", "rango"),
		(r"\b(?:ultimos?|ultimas?)\s+\d{1,3}\s+dias?\b", "rango"),
		(r"\btrimestre\b", "trimestre"),
		(r"\bcuatrimestre\b", "cuatrimestre"),
		(r"\b(?:historico|acumulado|toda\s+la\s+base|todo\s+el\s+historial)\b", "historico"),
		(r"\b(?:entre\s+el\s+\d{1,2}.*?\by\b|del\s+\d{1,2}\b.*?\bal\b"
		 r"|(?:19|20)\d{2}-\d{2}-\d{2})", "rango"),
	):
		m = re.search(patron, plano)
		if m:
			return {"tipo": tipo, "texto": _texto(m)}
	m = re.search(r"\b(?:19|20)\d{2}\b", plano)
	if m:
		return {"tipo": "anio", "texto": _texto(m)}
	m = _RE_MES.search(plano)
	if m:
		texto = m.group(0)
		anio = re.search(r"\b(?:19|20)\d{2}\b", plano)
		if anio:
			texto += " " + anio.group(0)
		return {"tipo": "mes", "texto": texto}
	return {"tipo": "seleccion", "texto": ""}


def _parece_periodo(texto):
	plano = _sin_acentos(texto or "")
	return bool(
		_RE_MES.search(plano)
		or re.search(r"\b(?:19|20)\d{2}\b|\b(?:este|el)\s+mes\b|\bmes\s+(?:pasado|actual)\b", plano)
	)


def _comparacion(plano):
	if not re.search(r"\bcontra\b", plano):
		return None
	if any(frase in plano for frase in CONTRA_SIN_COMPARAR):
		return None
	partes = re.split(r"\s+contra\s+", plano, maxsplit=1)
	if len(partes) != 2 or not partes[0].strip() or not partes[1].strip():
		return None
	a, b = partes[0].strip()[:120], partes[1].strip()[:120]
	if _parece_periodo(a) and _parece_periodo(b):
		tipo = "periodos"
	elif re.search(r"\b(?:recolectad|pendiente|ingresad|siniestro|piezas?|no\s+localizad)\w*\b", plano):
		tipo = "medidas" if not re.search(r"\b(?:marca|taller|plaza|estado|region|submarca)\b", plano) else "grupos"
	else:
		tipo = "grupos"
	return {"tipo": tipo, "a": a, "b": b}


DIM_CONCEPTO_AMBIGUO = {
	"plaza": "plaza",
	"taller": "taller",
	"cdr": "taller",
	"estado": "estado",
	"region": "region",
	"marca": "marca",
	"submarca": "submarca",
}

_PALABRAS_CONECTORAS = {
	"en", "con", "que", "para", "entre", "durante", "por", "el", "la",
	"los", "las", "del", "de", "y", "e", "o", "a", "al", "segun", "desde",
	"hasta", "sobre",
}


def _ambiguedad_medida(plano):
	"""Palabras de medida que admiten dos lecturas de negocio."""
	hallazgos = []
	if re.search(r"\b(?:entrega|entregas)\b", plano) and not re.search(
		r"\b(?:tasa|nivel|porcentaje|cumplimiento|indice|avance)\s+"
		r"(?:de\s+)?(?:la\s+)?entrega\b",
		plano,
	):
		hallazgos.append(
			{
				"tipo": "medida",
				"mencion": "entrega",
				"mensaje": (
					"«entrega» puede referirse a la efectividad de recolección o al "
					"conteo de piezas recolectadas"
				),
				"opciones": [
					{
						"etiqueta": "Efectividad de recolección",
						"motivo": "«entrega» como tasa: recolectadas sobre ingresadas",
						"lectura": {"medida": "efectividad"},
					},
					{
						"etiqueta": "Piezas recolectadas",
						"motivo": "«entrega» como conteo de piezas recolectadas",
						"lectura": {"medida": "recolectadas"},
					},
				],
			}
		)
	m = re.search(r"\b(?:cambiaron|cambiados?|cambio|cambios)\b", plano)
	if m:
		hallazgos.append(
			{
				"tipo": "medida",
				"mencion": m.group(0),
				"mensaje": (
					"«cambiar» una pieza puede referirse a que ingresó o a que se "
					"recolectó"
				),
				"opciones": [
					{
						"etiqueta": "Piezas ingresadas",
						"motivo": "cambio como ingreso de la pieza",
						"lectura": {"medida": "ingresadas"},
					},
					{
						"etiqueta": "Piezas recolectadas",
						"motivo": "cambio como recolección de la pieza",
						"lectura": {"medida": "recolectadas"},
					},
				],
			}
		)
	m = re.search(r"\b(?:movimiento|movimientos)\b", plano)
	if m:
		hallazgos.append(
			{
				"tipo": "medida",
				"mencion": m.group(0),
				"mensaje": "«movimiento» puede ser piezas ingresadas o recolectadas",
				"opciones": [
					{
						"etiqueta": "Piezas ingresadas",
						"motivo": "movimiento como ingreso",
						"lectura": {"medida": "ingresadas"},
					},
					{
						"etiqueta": "Piezas recolectadas",
						"motivo": "movimiento como recolección",
						"lectura": {"medida": "recolectadas"},
					},
				],
			}
		)
	m = re.search(r"\b(?:trabajo|trabajos)\b", plano)
	if m:
		hallazgos.append(
			{
				"tipo": "medida",
				"mencion": m.group(0),
				"mensaje": "«trabajo» puede ser piezas ingresadas o piezas recolectadas",
				"opciones": [
					{
						"etiqueta": "Piezas ingresadas",
						"motivo": "trabajo como piezas ingresadas",
						"lectura": {"medida": "ingresadas"},
					},
					{
						"etiqueta": "Piezas recolectadas",
						"motivo": "trabajo como piezas recolectadas",
						"lectura": {"medida": "recolectadas"},
					},
				],
			}
		)
	return hallazgos


def _ambiguedad_vehiculos(plano):
	"""“vehículos” sin marca/submarca/modelo explícita: ¿qué dimensión es?"""
	m = re.search(r"\b(?:vehiculos?|autos?|carros?)\b", plano)
	if not m or re.search(r"\b(?:marca|submarca|modelo|tipo)\b", plano):
		return []
	ranking = bool(_RE_RANKING.search(_texto_sin_umbral(plano)))
	opciones = []
	for concepto, etiqueta, motivo in (
		("submarca", "Submarca (tipo)", "el vehículo se identifica por su submarca"),
		("marca", "Marca", "el vehículo se identifica por su marca"),
		("modelo", "Año modelo", "el vehículo se identifica por su año modelo"),
	):
		lectura = {"dimensiones": [concepto]}
		if ranking:
			lectura["agrupacion"] = [concepto]
		opciones.append(
			{"etiqueta": etiqueta, "motivo": motivo, "lectura": lectura}
		)
	return [
		{
			"tipo": "dimension",
			"mencion": m.group(0),
			"mensaje": (
				"«vehículos» puede agruparse por submarca, marca o año modelo si no "
				"se dice cuál"
			),
			"opciones": opciones,
		}
	]


def _ambiguedad_dimension_articulo(plano):
	"""“por la/el <dimensión> <valor>”: ¿agrupación o filtro?"""
	m = re.search(
		r"\bpor\s+(?:la|el)\s+(plaza|taller|cdr|estado|region|marca|submarca)\b",
		plano,
	)
	if not m:
		return []
	dimension = m.group(1)
	concepto = DIM_CONCEPTO_AMBIGUO.get(dimension)
	if not concepto:
		return []
	resto = re.sub(r"^\s*(?:de|del)\s+", "", plano[m.end() :])
	valor, palabras = [], []
	for palabra in resto.split():
		limpio = palabra.strip(".,;:¿?¡!()")
		if not limpio or limpio in _PALABRAS_CONECTORAS:
			break
		palabras.append(limpio)
		if len(palabras) >= 3:
			break
	valor = " ".join(palabras)
	if not valor:
		return []
	return [
		{
			"tipo": "dimension",
			"mencion": m.group(0),
			"mensaje": (
				f"«{m.group(0)} {valor}» puede ser una agrupación por {dimension} "
				f"o un filtro de {dimension} con valor «{valor}»"
			),
			"opciones": [
				{
					"etiqueta": f"Agrupar por {dimension}",
					"motivo": "«por …» indica agrupación",
					"lectura": {
						"dimensiones": [concepto],
						"agrupacion": [concepto],
					},
				},
				{
					"etiqueta": f"Filtrar por {dimension} {valor}",
					"motivo": "«por la/el …» con un valor puede ser un filtro",
					"lectura": {
						"dimensiones": [concepto],
						"agrupacion": [],
						"filtros": [
							{"concepto": concepto, "valor": valor, "operador": "incluir"}
						],
					},
				},
			],
		}
	]


def _ambiguedad_periodo(plano, periodo):
	"""Períodos relativos que admiten más de una lectura."""
	hallazgos = []
	meses = "|".join(MESES)
	if periodo.get("tipo") in (None, "", "seleccion", "desconocido") and re.search(
		rf"\bdel\s+mes\b(?!\s+(?:pasado|anterior|actual|en\s+curso|corriente|de\s+(?:{meses})\b))",
		plano,
	):
		hallazgos.append(
			{
				"tipo": "periodo",
				"mencion": "del mes",
				"mensaje": "«del mes» puede ser el mes en curso, el anterior o el período del selector",
				"opciones": [
					{
						"etiqueta": "Este mes (día 1 a hoy)",
						"motivo": "«del mes» como mes en curso",
						"lectura": {
							"periodo": {"tipo": "mes_actual", "texto": "este mes"}
						},
					},
					{
						"etiqueta": "El mes pasado completo",
						"motivo": "«del mes» como mes anterior completo",
						"lectura": {
							"periodo": {"tipo": "mes_pasado", "texto": "mes pasado"}
						},
					},
					{
						"etiqueta": "Según el selector de período",
						"motivo": "«del mes» sin fecha explícita usa el período seleccionado",
						"lectura": {
							"periodo": {"tipo": "seleccion", "texto": ""}
						},
					},
				],
			}
		)
	m = re.search(r"\b(?:el\s+)?ultimo\s+mes\b(?!\s+con\s+datos)", plano)
	if m:
		hallazgos.append(
			{
				"tipo": "periodo",
				"mencion": m.group(0),
				"mensaje": (
					"«último mes» puede ser el último mes con datos, el mes de "
					"calendario anterior o los últimos 30 días"
				),
				"opciones": [
					{
						"etiqueta": "Último mes con datos",
						"motivo": "último mes que tiene piezas cargadas",
						"lectura": {
							"periodo": {
								"tipo": "rango",
								"texto": "último mes con datos",
							}
						},
					},
					{
						"etiqueta": "Mes calendario anterior",
						"motivo": "mes completo anterior al actual",
						"lectura": {
							"periodo": {
								"tipo": "mes_pasado",
								"texto": "último mes calendario",
							}
						},
					},
					{
						"etiqueta": "Últimos 30 días",
						"motivo": "ventana móvil de 30 días",
						"lectura": {
							"periodo": {
								"tipo": "rango",
								"texto": "últimos 30 días",
							}
						},
					},
				],
			}
		)
	return hallazgos


def _ambiguedad_seguimiento(plano, seguimiento):
	if not seguimiento:
		return []
	m = _RE_SEGUIMIENTO.search(plano)
	mencion = (m.group(0) if m else "seguimiento").strip(" ¿?.,")
	return [
		{
			"tipo": "seguimiento",
			"mencion": mencion,
			"mensaje": (
				f"«{mencion}» depende del contexto de la conversación y no trae por "
				"sí solo medida, período o dimensión completos"
			),
			"opciones": [
				{
					"etiqueta": "Usar el turno anterior como referencia",
					"motivo": "la frase es un seguimiento de la conversación",
					"lectura": {"seguimiento": True},
				},
				{
					"etiqueta": "Tratarla como pregunta independiente",
					"motivo": "la frase no trae medida, período ni dimensión completos",
					"lectura": {"seguimiento": False},
				},
			],
		}
	]


def _ambiguedades(plano, agrupacion, periodo, seguimiento):
	hallazgos = []
	hallazgos.extend(_ambiguedad_medida(plano))
	hallazgos.extend(_ambiguedad_vehiculos(plano))
	hallazgos.extend(_ambiguedad_dimension_articulo(plano))
	hallazgos.extend(_ambiguedad_periodo(plano, periodo))
	hallazgos.extend(_ambiguedad_seguimiento(plano, seguimiento))
	return hallazgos


_REGLA_MEDIDA = {
	"efectividad": "palabras de efectividad/rendimiento/tasa de recolección",
	"no_recolectadas": "«no recolectadas / no entregadas / no recuperadas»",
	"no_localizadas": "«no localizadas»",
	"pendientes": "«pendientes / por recolectar»",
	"recolectadas": "formas de «recolectadas / recuperadas / entregadas»",
	"ingresadas": "«ingresaron / ingresadas / entraron»",
	"siniestros": "«siniestros / accidentes / reclamos»",
	"precio_total": "mención de precio/costo/valor",
	"precio_promedio": "precio/costo/valor + promedio/media",
	"piezas": "mención de piezas/partes/volumen",
}

_REGLA_INTENCION = {
	"comparacion": "dos lados separados por «contra»",
	"resumen": "palabra de resumen/informe/panorama",
	"catalogo": "pregunta de catálogo o ubicación",
	"ranking": "comparativo + dimensión o top N",
	"efectividad": "la medida reconocida es efectividad",
	"conteo_agrupado": "desglose con cláusula «por …»",
	"listado": "verbo de listado",
	"conteo": "pregunta de conteo o medida reconocida",
}


def _regla_periodo(periodo):
	tipo = (periodo or {}).get("tipo")
	if tipo in ("mes", "mes_actual", "mes_pasado"):
		return "nombre de mes o período relativo mensual"
	if tipo in ("anio", "anio_actual"):
		return "año explícito o año actual"
	if tipo == "rango":
		return "rango de fechas, hoy/ayer o últimos N días"
	if tipo == "semana":
		return "mención de semana"
	if tipo in ("trimestre", "cuatrimestre"):
		return "bloque trimestral o cuatrimestral"
	if tipo == "historico":
		return "mención de histórico/acumulado"
	return "mención de período"


def _evidencia(
	medida, intencion, dimensiones, agrupacion, periodo, orden, limite,
	min_ingresadas, comparacion, seguimiento,
):
	"""Reglas deterministas que produjeron cada componente de la lectura."""
	evidencia = []
	if medida != "otra":
		evidencia.append(
			{
				"componente": "medida",
				"valor": medida,
				"regla": _REGLA_MEDIDA.get(medida, "patrón de medida"),
			}
		)
	if intencion != "otra":
		evidencia.append(
			{
				"componente": "intencion",
				"valor": intencion,
				"regla": _REGLA_INTENCION.get(intencion, "patrón de intención"),
			}
		)
	if agrupacion:
		evidencia.append(
			{
				"componente": "agrupacion",
				"valor": list(agrupacion),
				"regla": "cláusula después de «por»",
			}
		)
	if dimensiones:
		evidencia.append(
			{
				"componente": "dimensiones",
				"valor": list(dimensiones),
				"regla": "mención de una dimensión del negocio",
			}
		)
	if (periodo or {}).get("tipo") not in (None, "", "seleccion", "desconocido"):
		evidencia.append(
			{
				"componente": "periodo",
				"valor": dict(periodo),
				"regla": _regla_periodo(periodo),
			}
		)
	if orden:
		evidencia.append(
			{
				"componente": "orden",
				"valor": orden,
				"regla": "comparativo mayor/mejor/más vs menor/peor/menos",
			}
		)
	if limite:
		evidencia.append(
			{
				"componente": "limite",
				"valor": limite,
				"regla": "expresión las/los/top N",
			}
		)
	if min_ingresadas:
		evidencia.append(
			{
				"componente": "min_ingresadas",
				"valor": min_ingresadas,
				"regla": "umbral de piezas («al menos», «N o más»)",
			}
		)
	if comparacion:
		evidencia.append(
			{
				"componente": "comparacion",
				"valor": dict(comparacion),
				"regla": "dos lados separados por «contra»",
			}
		)
	if seguimiento:
		evidencia.append(
			{
				"componente": "seguimiento",
				"valor": True,
				"regla": "frase de seguimiento conversacional",
			}
		)
	return evidencia


def _medidas_solicitadas(texto, proyeccion, medida):
	"""Medidas canónicas enumeradas en la pregunta, en el orden pedido."""
	if proyeccion:
		cli = [
			p.get("expresion")
			for p in _medidas.expandir_proyeccion(proyeccion)
			if isinstance(p, dict)
		]
		canonicas = _medidas.canonizar_lista(cli)
		if canonicas:
			return canonicas
	claves = _reglas.medidas_mezcla(texto)
	canonicas = _medidas.canonizar_lista(claves)
	if len(canonicas) >= 2:
		plano = _sin_acentos(texto)
		coordinadas = (
			"," in plano
			or ";" in plano
			or "/" in plano
			or ":" in plano
			or bool(re.search(r"\b(?:y|e)\b", plano))
			or bool(re.search(_reglas.RE_VERBO_MEDIDA, plano))
		)
		if not coordinadas:
			canonicas = []
	if canonicas:
		return canonicas
	if medida and medida not in ("otra", "resumen"):
		return _medidas.canonizar_lista([medida])
	return []


def _intencion(plano, medida, agrupacion, comparacion, medidas_solicitadas=None):
	if comparacion:
		return "comparacion"
	if re.search(r"\b(?:resumen|informe|panorama|estado\s+de\s+la\s+recoleccion)\b", plano):
		return "resumen"
	if re.search(
		r"\b(?:cuantos?|cuantas?|numero|cantidad|conteo)\b.*"
		r"\b(?:talleres?|plazas?|cdrs?|centros?\s+de\s+reparacion)\b",
		plano,
	):
		return "conteo_agrupado" if re.search(r"\bpor\s+", plano) else "conteo"
	if re.search(r"\b(?:existe|existen|esta\s+ubicad[oa]|donde\s+esta|ubicacion\s+de)\b", plano):
		return "catalogo"
	texto_ranking = _texto_sin_umbral(plano)
	if _RE_RANKING.search(texto_ranking) and (
		agrupacion or re.search(r"\b(?:top|primeros?|las\s+\d+|los\s+\d+)\b", texto_ranking)
	):
		return "ranking"
	if len(medidas_solicitadas or []) >= 2:
		# Varias medidas enumeradas son una tabla de medidas, no un listado de
		# piezas ni la última medida suelta. Sin dimensión también es tabla.
		return "conteo_agrupado" if agrupacion else "conteo"
	if medida == "efectividad":
		return "efectividad"
	if agrupacion:
		return "conteo_agrupado"
	if _RE_LISTAR.search(plano) and not re.search(
		r"\bcuant|\bnumero\b|\btotal\b|\bconteo\b|\bcantidad\b", plano
	):
		return "listado"
	if re.search(r"\bcuant|\bnumero\b|\btotal\b|\bconteo\b|\bcantidad\b", plano) or medida != "otra":
		return "conteo"
	return "otra"


def descomponer(pregunta, normalizar=True, reglas=None, filtros=None):
	"""Devuelve la descomposición semántica de una pregunta.

	No lanza por datos raros: una pregunta vacía devuelve una lectura vacía.
	Con `normalizar=False` se usa el texto tal cual (ya normalizado por el
	llamador); con `normalizar=True` se aplica `vocabulario.normalizar`.
	`filtros` son los filtros de valor tipados ya resueltos contra catálogo
	(la detección vive en el proveedor de catálogo de la API); se conservan
	como parte de la lectura semántica.
	"""
	filtros = _filtros_semanticos.normalizar(filtros)
	if not isinstance(pregunta, str) or not pregunta.strip():
		datos = _vacia("")
		datos["filtros"] = filtros
		return datos
	reglas = tuple(reglas) if reglas is not None else _vocabulario.REGLAS
	texto = _vocabulario.normalizar(pregunta, reglas) if normalizar else pregunta
	texto = _cada_a_por(_limpiar(texto))
	plano = _sin_acentos(texto)
	proyeccion = _medidas.extraer_proyeccion(texto)
	dimensiones = _dimensiones_en(plano)
	agrupacion = _agrupacion(plano, dimensiones)
	if not agrupacion and _reglas.es_consulta_total(plano):
		# “de todas las marcas/talleres…” acota el universo, no agrupa.
		cuantificadas = {
			_DIMENSIONES_POR_TEXTO.get(m.group(1))
			for m in _reglas.RE_DIMENSION_CUANTIFICADA.finditer(plano)
		}
		dimensiones = [d for d in dimensiones if d not in cuantificadas]
	if "siniestro" in dimensiones and "siniestro" not in agrupacion:
		# “siniestros” casi siempre es la medida (siniestros únicos), no una
		# dimensión de agrupación. Solo se conserva como dimensión cuando la
		# cláusula de agrupación lo pidió explícitamente.
		dimensiones = [d for d in dimensiones if d != "siniestro"]
	for concepto in agrupacion:
		if concepto not in dimensiones:
			dimensiones.append(concepto)
	medida = _medida(plano)
	if proyeccion:
		# Una lista explícita de medidas (o un paraguas detectado) sustituye a
		# la medida única; los paraguas se descomponen en submedidas.
		medida = "otra"
	medidas_solicitadas = _medidas_solicitadas(texto, proyeccion, medida)
	comparacion = _comparacion(plano)
	periodo = _periodo(plano)
	orden = _orden(plano)
	limite = _limite(plano)
	min_ingresadas = _min_ingresadas(plano)
	seguimiento = bool(_RE_SEGUIMIENTO.search(plano))
	intencion = _intencion(
		plano, medida, agrupacion, comparacion,
		medidas_solicitadas=medidas_solicitadas,
	)
	if proyeccion and intencion in (None, "", "otra"):
		intencion = "listado"
	return {
		"texto": texto,
		"intencion": intencion,
		"medida": medida,
		"medidas_solicitadas": medidas_solicitadas,
		"proyeccion": proyeccion,
		"submedidas": _medidas.expandir_proyeccion(proyeccion),
		"dimensiones": dimensiones[:3],
		"agrupacion": agrupacion,
		"periodo": periodo,
		"orden": orden,
		"limite": limite,
		"min_ingresadas": min_ingresadas,
		"comparacion": comparacion,
		"seguimiento": seguimiento,
		"filtros": filtros,
		"evidencia": _evidencia(
			medida, intencion, dimensiones[:3], agrupacion, periodo, orden,
			limite, min_ingresadas, comparacion, seguimiento,
		),
		"ambiguedades": _ambiguedades(plano, agrupacion, periodo, seguimiento),
	}


def _vacia(texto):
	return {
		"texto": texto,
		"intencion": "otra",
		"medida": "otra",
		"medidas_solicitadas": [],
		"proyeccion": [],
		"submedidas": [],
		"dimensiones": [],
		"agrupacion": [],
		"periodo": {"tipo": "seleccion", "texto": ""},
		"orden": None,
		"limite": None,
		"min_ingresadas": None,
		"comparacion": None,
		"seguimiento": False,
		"filtros": [],
		"evidencia": [],
		"ambiguedades": [],
	}


def resumen(datos):
	"""Texto corto de una descomposición (para bitácora o depuración)."""
	if not datos:
		return ""
	partes = [
		f"medida={datos.get('medida')}",
		f"intención={datos.get('intencion')}",
	]
	if datos.get("dimensiones"):
		partes.append("dimensiones=" + ",".join(datos["dimensiones"]))
	if datos.get("agrupacion"):
		partes.append("agrupación=" + ",".join(datos["agrupacion"]))
	if datos.get("periodo", {}).get("tipo") != "seleccion":
		partes.append(
			"período="
			+ str(datos["periodo"].get("tipo"))
			+ (
				f" ({datos['periodo'].get('texto')})"
				if datos["periodo"].get("texto")
				else ""
			)
		)
	if datos.get("orden"):
		partes.append(f"orden={datos['orden']}")
	if datos.get("limite"):
		partes.append(f"límite={datos['limite']}")
	if datos.get("comparacion"):
		partes.append(f"comparación={datos['comparacion'].get('tipo')}")
	if datos.get("ambiguedades"):
		partes.append(f"ambigüedades={len(datos['ambiguedades'])}")
	if datos.get("evidencia"):
		partes.append(f"evidencia={len(datos['evidencia'])}")
	return "; ".join(partes)
