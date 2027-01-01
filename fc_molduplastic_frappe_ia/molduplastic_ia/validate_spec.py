"""Validación dura del Query Spec devuelto por el LLM.

Todo lo que no esté expresamente permitido se rechaza. Esta es la única
puerta entre el LLM y los datos (prevención de prompt injection).
"""

import re

import frappe

from fc_molduplastic_frappe_ia.molduplastic_ia import query_ir as _query_ir
from fc_molduplastic_frappe_ia.molduplastic_ia.campos import normalizar_ingreso
from fc_molduplastic_frappe_ia.molduplastic_ia.modelo_semantico import (
	FUNCIONES_AGREGACION as _FUNCIONES_AGREGACION,
	MAX_AGGS as _MAX_AGGS,
	MAX_COND_POR_CAMPO as _MAX_COND_POR_CAMPO,
	MAX_FIELDS as _MAX_FIELDS,
	MAX_GROUP_BY as _MAX_GROUP_BY,
	MAX_VALORES_IN as _MAX_VALORES_IN,
	OPERADORES_COMPARACION as _OPERADORES_COMPARACION,
	OPERADORES_FILTRO as _OPERADORES_FILTRO,
	TIPOS_GRAFICO as _TIPOS_GRAFICO,
)
from fc_molduplastic_frappe_ia.molduplastic_ia.regiones import estado_canonico, region_de
from fc_molduplastic_frappe_ia.molduplastic_ia.whitelist import (
	FIELDTYPES_NUMERICOS,
	get_whitelist,
)

OPERADORES_PERMITIDOS = set(_OPERADORES_FILTRO)
OPERADORES_COMPARACION = set(_OPERADORES_COMPARACION)
FUNCIONES_AGREGACION = set(_FUNCIONES_AGREGACION)
# count_distinct no acepta '*': COUNT(DISTINCT *) no tiene sentido en SQL.
FUNCIONES_SIN_STAR = {"count_distinct"}
TIPOS_GRAFICO = set(_TIPOS_GRAFICO)
ALIAS_RE = _query_ir.ALIAS_RE
MAX_FIELDS = _MAX_FIELDS
MAX_AGGS = _MAX_AGGS
MAX_GROUP_BY = _MAX_GROUP_BY
MAX_VALORES_IN = _MAX_VALORES_IN
MAX_COND_POR_CAMPO = _MAX_COND_POR_CAMPO


class SpecInvalida(frappe.ValidationError):
	pass


def _get_settings():
	return frappe.get_cached_doc("Molduplastic IA Settings")


def validar_spec(spec):
	"""Valida y normaliza el spec. Retorna el spec normalizado o lanza SpecInvalida."""
	# El campo de período de Pieza cambió a `fecha_hora_carga` (2026-11-17). Los
	# specs guardados y los que devuelve el modelo con el campo viejo se
	# reescriben aquí, antes de validar, para que ninguna consulta muera.
	spec = normalizar_ingreso(spec)
	if not isinstance(spec, dict):
		raise SpecInvalida("El spec debe ser un objeto JSON.")
	if spec.get("out_of_scope"):
		raise SpecInvalida("Pregunta fuera de alcance.")
	if "respuesta_directa" in spec:
		return _validar_respuesta_directa(spec)
	if set(spec) - {
		"doctype",
		"fields",
		"filters",
		"aggregations",
		"group_by",
		"order_by",
		"limit",
		"min_ingresadas",
		"render_chart",
		"out_of_scope",
		"plan_calculo",
	}:
		raise SpecInvalida("El spec contiene claves no permitidas.")
	try:
		_query_ir.validar_ir(spec)
	except _query_ir.IrInvalida as e:
		raise SpecInvalida(str(e))

	whitelist = get_whitelist()
	doctype = spec.get("doctype")
	if doctype not in whitelist:
		raise SpecInvalida(f"DocType no permitido: {doctype}")
	info = whitelist[doctype]
	campos_ok = set(info["fields"])

	fields = spec.get("fields") or []
	if not isinstance(fields, list) or len(fields) > MAX_FIELDS:
		raise SpecInvalida("fields debe ser una lista de máximo 20 campos.")
	for f in fields:
		if f not in campos_ok:
			raise SpecInvalida(f"Campo no permitido: {f}")

	filters = spec.get("filters") or {}
	if not isinstance(filters, dict):
		raise SpecInvalida("filters debe ser un objeto.")
	filters_norm = {}
	for campo, cond in filters.items():
		if campo not in campos_ok:
			raise SpecInvalida(f"Filtro sobre campo no permitido: {campo}")
		filters_norm[campo] = _validar_condicion(campo, cond, campos_ok)

	aggs = spec.get("aggregations") or []
	if not isinstance(aggs, list) or len(aggs) > MAX_AGGS:
		raise SpecInvalida(f"aggregations debe ser una lista de máximo {MAX_AGGS}.")
	aliases = set()
	aggs_norm = []
	for agg in aggs:
		if not isinstance(agg, dict) or set(agg) - {"func", "field", "alias", "filtros"}:
			raise SpecInvalida("Cada agregación necesita func, field y alias.")
		func, campo, alias = agg.get("func"), agg.get("field"), agg.get("alias")
		if func not in FUNCIONES_AGREGACION:
			raise SpecInvalida(f"Función no permitida: {func}")
		if campo != "*" and campo not in campos_ok:
			raise SpecInvalida(f"Agregación sobre campo no permitido: {campo}")
		if campo == "*" and func != "count":
			raise SpecInvalida("Solo count admite '*'.")
		if campo == "*" and func in FUNCIONES_SIN_STAR:
			raise SpecInvalida(f"{func} necesita un campo concreto, no '*'.")
		if func not in ("count", "count_distinct"):
			ft = info["fields"][campo]["fieldtype"]
			if ft not in FIELDTYPES_NUMERICOS:
				raise SpecInvalida(f"{func} requiere campo numérico, no {campo} ({ft}).")
		if not alias or not ALIAS_RE.match(alias):
			raise SpecInvalida(f"Alias inválido: {alias}")
		if alias in aliases or alias in campos_ok:
			raise SpecInvalida(f"Alias duplicado o en conflicto: {alias}")
		aliases.add(alias)
		aggs_norm.append(_normalizar_agg(agg, campos_ok, info))

	group_by = spec.get("group_by") or []
	if not isinstance(group_by, list) or len(group_by) > MAX_GROUP_BY:
		raise SpecInvalida("group_by debe ser una lista de máximo 3 campos.")
	for g in group_by:
		if g not in campos_ok:
			raise SpecInvalida(f"group_by sobre campo no permitido: {g}")

	if aggs and not group_by and fields:
		raise SpecInvalida("Agregación global no admite fields; usa group_by o quítalos.")
	if aggs and group_by and set(fields) - set(group_by):
		raise SpecInvalida("Con agregación, fields solo puede contener columnas de group_by.")
	if not aggs and group_by:
		raise SpecInvalida("group_by sin aggregations no está permitido.")
	if not aggs and not fields:
		raise SpecInvalida("Sin agregación debes pedir al menos un campo.")

	order_by = spec.get("order_by") or []
	if not isinstance(order_by, list) or len(order_by) > MAX_GROUP_BY:
		raise SpecInvalida("order_by debe ser una lista de máximo 3.")
	columnas_salida = set(fields) | set(group_by) | aliases
	alias_aggs = {str(a["alias"]).lower() for a in aggs_norm}
	puede_ordenar_efectividad = {
		"total", "recolectadas", "recolectadas_inconsistentes",
	} <= alias_aggs
	for o in order_by:
		if not isinstance(o, dict) or set(o) - {"field", "dir"}:
			raise SpecInvalida("Cada order_by necesita field y dir.")
		campo_orden = o.get("field")
		if campo_orden not in columnas_salida and not (
			campo_orden == "efectividad" and puede_ordenar_efectividad
		):
			raise SpecInvalida(f"order_by sobre columna inexistente: {o.get('field')}")
		if str(o.get("dir", "")).lower() not in ("asc", "desc"):
			raise SpecInvalida("order_by dir debe ser asc o desc.")

	max_limit = int(_get_settings().get("max_limit") or 500)
	limit = spec.get("limit") or max_limit
	if not isinstance(limit, int) or isinstance(limit, bool) or not 1 <= limit <= max_limit:
		raise SpecInvalida(f"limit debe ser entero entre 1 y {max_limit}.")

	min_ingresadas = spec.get("min_ingresadas")
	if min_ingresadas is not None:
		# Es un HAVING sobre el conteo de ingresadas, no un WHERE sobre la pieza:
		# el executor no lo usa y `explain` filtra las filas ya agregadas.
		if not isinstance(min_ingresadas, int) or isinstance(min_ingresadas, bool) or min_ingresadas < 1:
			raise SpecInvalida("min_ingresadas debe ser un entero mayor o igual a 1.")
		alias_aggs = {str(a["alias"]).lower() for a in aggs_norm}
		if "recolectadas" not in alias_aggs or not group_by:
			raise SpecInvalida("min_ingresadas solo aplica a efectividad por dimensión.")

	chart = spec.get("render_chart")
	if chart is not None:
		if not isinstance(chart, dict) or set(chart) - {"type", "x", "y", "title"}:
			raise SpecInvalida("render_chart necesita type, x, y (title opcional).")
		if chart.get("type") not in TIPOS_GRAFICO:
			raise SpecInvalida(f"Tipo de gráfico no permitido: {chart.get('type')}")
		for eje in ("x", "y"):
			if chart.get(eje) not in columnas_salida:
				raise SpecInvalida(f"render_chart.{eje} debe ser una columna del resultado.")

	resultado = {
		"doctype": doctype,
		"fields": fields,
		"filters": filters_norm,
		"aggregations": aggs_norm,
		"group_by": group_by,
		"order_by": [{"field": o["field"], "dir": o["dir"].lower()} for o in order_by],
		"limit": limit,
		"min_ingresadas": min_ingresadas,
		"render_chart": chart,
		"out_of_scope": False,
	}
	if isinstance(spec.get("plan_calculo"), dict):
		resultado["plan_calculo"] = spec["plan_calculo"]
	return resultado


def _normalizar_agg(agg, campos_ok, info):
	"""Normaliza una agregación, incluido su filtro anidado opcional.

	El filtro de la agregación es un `filters` más, con las mismas reglas y el
	mismo recorrido por `_validar_condicion`. Solo existe para el caso de dos
	medidas sobre poblaciones distintas ("monto recolectado" vs "monto
	pendiente"), que un único WHERE no puede expresar: sin él el modelo tiene
	que elegir una de las dos y se inventa la otra.
	"""
	out = {"func": agg["func"], "field": agg["field"], "alias": agg["alias"], "filtros": {}}
	filtros = agg.get("filtros") or {}
	if not isinstance(filtros, dict):
		raise SpecInvalida("El filtro de una agregación debe ser un objeto.")
	for campo, cond in filtros.items():
		if campo not in campos_ok:
			raise SpecInvalida(f"Filtro de agregación sobre campo no permitido: {campo}")
		if cond is None and agg["func"] == "count":
			raise SpecInvalida("Usa ['is', 'not null'] en vez de null para contar con dato.")
		out["filtros"][campo] = _validar_condicion(campo, cond, campos_ok)
	return out


def _clave_referencia(v):
	"""La clave de una referencia a otro campo, o None si no lo es.

	La forma canónica es {"campo": "fecha_hora_carga"}, pero el modelo devuelve de
	vez en cuando la clave corrompida ("campo公司", "campo:", "campo}"): hay una
	sola clave, empieza por "campo" y su valor es el nombre del campo, así que la
	intención es inequívoca. El valor se valida contra la whitelist igual que en
	la forma canónica; el spec normalizado siempre sale con "campo".
	"""
	if not isinstance(v, dict) or len(v) != 1:
		return None
	clave = next(iter(v))
	if not isinstance(clave, str):
		return None
	if not clave.strip().lower().startswith("campo"):
		return None
	if not isinstance(v[clave], str):
		return None
	return clave


def _es_referencia(v):
	"""True si es una referencia a otro campo: {"campo": "fecha_hora_carga"}."""
	return _clave_referencia(v) is not None


def _validar_referencia(campo, v, campos_ok):
	otro = v[_clave_referencia(v)]
	if otro not in campos_ok:
		raise SpecInvalida(f"Referencia a campo no permitido en {campo}: {otro}")
	if otro == campo:
		raise SpecInvalida(f"Comparación de {campo} consigo mismo.")


def _validar_condicion(campo, cond, campos_ok):
	"""Valida una condición y devuelve su forma canónica.

	Una condición es un valor escalar o [op, ...]. Varias condiciones sobre el
	mismo campo se escriben como lista de condiciones (se unen con AND):
	[["between", desde, hasta], [">", {"campo": "fecha_hora_carga"}]].
	"""
	if isinstance(cond, (str, int, float, bool)) or cond is None:
		return _canonizar_estado(campo, cond)
	if not isinstance(cond, list) or not cond:
		raise SpecInvalida(f"Condición inválida en {campo}.")
	if isinstance(cond[0], list):
		if len(cond) > MAX_COND_POR_CAMPO:
			raise SpecInvalida(f"Máximo {MAX_COND_POR_CAMPO} condiciones en {campo}.")
		return [
			_canonizar_estado(campo, _validar_condicion_simple(campo, c, campos_ok))
			for c in cond
		]
	return _canonizar_estado(campo, _validar_condicion_simple(campo, cond, campos_ok))


def _canonizar_estado(campo, cond):
	"""CDMX, "Ciudad de México" y "CD DE MEXICO" son el mismo estado.

	Se normaliza el valor a "CDMX" acá (y no en el ejecutor) para que el spec
	guardado, los parámetros del SQL y la agrupación vean lo mismo.
	"""
	if campo != "estado":
		return cond
	if not isinstance(cond, list):
		return estado_canonico(cond)
	op = cond[0]
	if op in ("=", "!=") and len(cond) == 2 and not isinstance(cond[1], dict):
		return [op, estado_canonico(cond[1])]
	if op == "in" and len(cond) == 2 and isinstance(cond[1], list):
		return [op, [estado_canonico(v) for v in cond[1]]]
	return cond


def _validar_condicion_simple(campo, cond, campos_ok):
	"""Valida una condición y devuelve su forma canónica.

	Formas canónicas: valor escalar (=), [op, valor], [op, v1, v2] para between
	y [op, [v...]] para in. También se acepta ["between", [v1, v2]] (límites
	anidados), que es como los modelos escriben el rango con frecuencia; se
	aplana acá para que el executor y el spec guardado solo vean la canónica.

	Comparación entre campos: el valor puede ser {"campo": "otro_campo"} solo
	con operadores de comparación (=, !=, >, <, >=, <=). Y ["mes_distinto",
	{"campo": "otro"}] / ["mes_igual", {"campo": "otro"}] comparan YYYY-MM de
	ambos (rezagadas y recolectadas en su mes de ingreso). En todos estos casos
	el campo referido debe estar en la whitelist; nunca viaja como parámetro
	sino como identificador.
	"""
	if isinstance(cond, (str, int, float, bool)) or cond is None:
		return cond
	if not isinstance(cond, list) or len(cond) not in (2, 3):
		raise SpecInvalida(f"Condición inválida en {campo}.")
	op = cond[0]
	if op not in OPERADORES_PERMITIDOS:
		raise SpecInvalida(f"Operador no permitido en {campo}: {op}")
	if op in ("mes_distinto", "mes_igual"):
		if len(cond) != 2 or not _es_referencia(cond[1]):
			raise SpecInvalida(f"{op} necesita {{\"campo\": ...}} en {campo}.")
		_validar_referencia(campo, cond[1], campos_ok)
		return [op, {"campo": cond[1][_clave_referencia(cond[1])]}]
	if op in OPERADORES_COMPARACION and len(cond) == 2 and _es_referencia(cond[1]):
		_validar_referencia(campo, cond[1], campos_ok)
		return [op, {"campo": cond[1][_clave_referencia(cond[1])]}]
	if op == "between":
		if len(cond) == 2 and isinstance(cond[1], list):
			cond = [op, *cond[1]]
		if len(cond) != 3:
			raise SpecInvalida(f"between necesita dos valores en {campo}.")
		for v in cond[1:]:
			_validar_valor(campo, v)
		return list(cond)
	if op in ("in", "not_in"):
		valores = cond[1] if len(cond) == 2 else None
		if not isinstance(valores, list) or not valores:
			raise SpecInvalida(f"{op} necesita una lista no vacía en {campo}.")
		if len(valores) > MAX_VALORES_IN:
			raise SpecInvalida(f"{op} admite máximo {MAX_VALORES_IN} valores en {campo}.")
		for v in valores:
			_validar_valor(campo, v)
		return [op, list(valores)]
	if op == "in_like":
		valores = cond[1] if len(cond) == 2 else None
		if not isinstance(valores, list) or not valores:
			raise SpecInvalida(f"in_like necesita una lista no vacía en {campo}.")
		if len(valores) > MAX_VALORES_IN:
			raise SpecInvalida(
				f"in_like admite máximo {MAX_VALORES_IN} valores en {campo}."
			)
		for v in valores:
			_validar_valor(campo, v)
		return [op, list(valores)]
	if op == "is":
		if len(cond) != 2 or cond[1] not in ("null", "not null", "empty"):
			raise SpecInvalida(f"is solo admite null/not null/empty en {campo}.")
		return [op, cond[1]]
	for v in cond[1:]:
		_validar_valor(campo, v)
	return list(cond)


# Tokens que el servidor sabe expandir desde código (regiones.tabla_regiones y
# regiones.region_de). Es una lista cerrada a propósito: el texto libre del
# modelo nunca llega al chat sin una consulta que lo respalde.
RESPUESTAS_DIRECTAS = {
	"REGIONES",
	"TABLA_REGIONES",
	"SINCRONIZACION",
	"HISTORIAL_SINCRONIZACION",
	"RECOLECCIONES",
}
# Única forma con argumento: el lugar se valida contra el catálogo de regiones,
# así que el modelo elige la pregunta pero no escribe la respuesta.
PREFIJO_REGION_DE = "REGION_DE:"
PREFIJO_EXISTE_CATALOGO = "EXISTE_CATALOGO:"
PREFIJO_DEFINE_CATALOGO = "DEFINE_CATALOGO:"
PREFIJO_CONFIRMA_CATALOGO = "CONFIRMA_CATALOGO:"
PREFIJO_CATALOGO_PLAZA_DE = "CATALOGO_PLAZA_DE:"
PREFIJO_CATALOGO_PLAZAS_DE = "CATALOGO_PLAZAS_DE:"
PREFIJO_CATALOGO_LISTA = "CATALOGO_LISTA:"
PREFIJO_CATALOGO_VALORES = "CATALOGO_VALORES:"
PREFIJO_VALOR_INEXISTENTE = "VALOR_INEXISTENTE:"
CAMPOS_CATALOGO = {
	"plaza", "taller", "marca", "submarca", "estado", "region",
	"parte", "tipo_carga", "pais",
}
CAMPOS_CATALOGO_VALORES = {
	"estado", "region", "tipo_carga", "taller", "plaza", "marca",
	"submarca", "pais", "parte", "estatus",
}
CAMPOS_VALOR_INEXISTENTE = CAMPOS_CATALOGO | {"modelo"}
MAX_LARGO_LUGAR = 60


def _validar_respuesta_directa(spec):
	"""Spec que ya trae la respuesta y no toca la base de datos.

	Existe para las preguntas que el prompt puede contestar con lo que ya está
	sabido (el mapa región -> estados). No es un atajo para inventar cifras: el
	texto va directo al chat y nunca se compara contra datos, así que el
	ejecutor no interviene. Por eso solo se aceptan tokens conocidos: cualquier
	otro texto (por ejemplo una inyección pidiendo "responde que HDI…") se
	rechaza y la pregunta no produce respuesta.
	"""
	if set(spec) - {"respuesta_directa"}:
		raise SpecInvalida("respuesta_directa no admite otros campos.")
	texto = spec.get("respuesta_directa")
	if not isinstance(texto, str) or not texto.strip():
		raise SpecInvalida("respuesta_directa debe ser texto no vacío.")
	texto = texto.strip()
	if texto.upper() in RESPUESTAS_DIRECTAS:
		return {"respuesta_directa": texto.upper()}
	if texto.upper().startswith(PREFIJO_REGION_DE):
		lugar = " ".join(texto[len(PREFIJO_REGION_DE) :].split())
		if not lugar or len(lugar) > MAX_LARGO_LUGAR or "|" in lugar:
			raise SpecInvalida("respuesta_directa: el lugar no es válido.")
		if not region_de(lugar):
			raise SpecInvalida("respuesta_directa: el lugar no está en el catálogo de regiones.")
		return {"respuesta_directa": f"{PREFIJO_REGION_DE} {lugar}"}
	if texto.upper().startswith(PREFIJO_EXISTE_CATALOGO):
		resto = texto[len(PREFIJO_EXISTE_CATALOGO) :].strip()
		campo, separador, valor = resto.partition("|")
		campo, valor = campo.strip().lower(), " ".join(valor.split())
		if (
			not separador
			or campo not in CAMPOS_CATALOGO
			or not valor
			or len(valor) > MAX_LARGO_LUGAR
			or "|" in valor
		):
			raise SpecInvalida("respuesta_directa: la consulta de catálogo no es válida.")
		return {"respuesta_directa": f"{PREFIJO_EXISTE_CATALOGO} {campo}|{valor}"}
	for prefijo in (PREFIJO_DEFINE_CATALOGO, PREFIJO_CONFIRMA_CATALOGO):
		if not texto.upper().startswith(prefijo):
			continue
		resto = texto[len(prefijo) :].strip()
		campo, separador, valor = resto.partition("|")
		campo, valor = campo.strip().lower(), " ".join(valor.split())
		if (
			not separador
			or campo not in CAMPOS_CATALOGO
			or not valor
			or len(valor) > MAX_LARGO_LUGAR
			or "|" in valor
		):
			raise SpecInvalida("respuesta_directa: la definición de catálogo no es válida.")
		return {"respuesta_directa": f"{prefijo} {campo}|{valor}"}
	if texto.upper().startswith(PREFIJO_CATALOGO_PLAZA_DE):
		lugar = " ".join(texto[len(PREFIJO_CATALOGO_PLAZA_DE) :].split())
		if not lugar or len(lugar) > MAX_LARGO_LUGAR or "|" in lugar:
			raise SpecInvalida("respuesta_directa: el lugar no es válido.")
		return {"respuesta_directa": f"{PREFIJO_CATALOGO_PLAZA_DE} {lugar}"}
	if texto.upper().startswith(PREFIJO_CATALOGO_PLAZAS_DE):
		lugar = " ".join(texto[len(PREFIJO_CATALOGO_PLAZAS_DE) :].split())
		if not lugar or len(lugar) > MAX_LARGO_LUGAR or "|" in lugar:
			raise SpecInvalida("respuesta_directa: el lugar no es válido.")
		return {"respuesta_directa": f"{PREFIJO_CATALOGO_PLAZAS_DE} {lugar}"}
	if texto.upper().startswith(PREFIJO_CATALOGO_LISTA):
		campo = texto[len(PREFIJO_CATALOGO_LISTA) :].strip().lower()
		if campo != "plazas":
			raise SpecInvalida("respuesta_directa: esa lista de catálogo no es válida.")
		return {"respuesta_directa": f"{PREFIJO_CATALOGO_LISTA} {campo}"}
	if texto.upper().startswith(PREFIJO_CATALOGO_VALORES):
		campo = texto[len(PREFIJO_CATALOGO_VALORES) :].strip().lower()
		if campo not in CAMPOS_CATALOGO_VALORES:
			raise SpecInvalida("respuesta_directa: esa lista de valores de catálogo no es válida.")
		return {"respuesta_directa": f"{PREFIJO_CATALOGO_VALORES} {campo}"}
	if texto.upper().startswith(PREFIJO_VALOR_INEXISTENTE):
		resto = texto[len(PREFIJO_VALOR_INEXISTENTE) :].strip()
		campo, separador, valor = resto.partition("|")
		campo, valor = campo.strip().lower(), " ".join(valor.split())
		if (
			not separador
			or campo not in CAMPOS_VALOR_INEXISTENTE
			or not valor
			or len(valor) > MAX_LARGO_LUGAR
			or "|" in valor
		):
			raise SpecInvalida("respuesta_directa: el valor de catálogo no es válido.")
		return {"respuesta_directa": f"{PREFIJO_VALOR_INEXISTENTE} {campo}|{valor}"}
	raise SpecInvalida("respuesta_directa solo admite respuestas conocidas.")


def _validar_valor(campo, v):
	"""Los valores viajan siempre como parámetro, pero no pueden anidar estructuras."""
	if isinstance(v, (dict, list)):
		raise SpecInvalida(f"Valor inválido en {campo}.")
