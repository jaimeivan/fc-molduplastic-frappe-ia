"""IR cerrado del Query Spec (estructura formal y validación estricta).

El LLM solo puede producir este objeto; el ejecutor SQL se construye después.
La validación de este módulo es pura y estructural: no consulta la base. La
validación de campos contra la whitelist real la hace `validate_spec.py`.
"""

import re

from fc_molduplastic_frappe_ia.molduplastic_ia.modelo_semantico import (
	DOCTYPES,
	FUNCIONES_AGREGACION,
	MAX_AGGS,
	MAX_COND_POR_CAMPO,
	MAX_FIELDS,
	MAX_GROUP_BY,
	MAX_VALORES_IN,
	OPERADORES_COMPARACION,
	OPERADORES_FILTRO,
	TIPOS_GRAFICO,
)


class IrInvalida(ValueError):
	pass


ALIAS_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]{0,30}$")

SPEC_KEYS = {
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
}
AGG_KEYS = {"func", "field", "alias", "filtros"}
ORDER_KEYS = {"field", "dir"}
CHART_KEYS = {"type", "x", "y", "title"}


def _es_scalar(valor):
	return valor is None or isinstance(valor, (str, int, float, bool))


def _validar_valor(campo, valor):
	if isinstance(valor, (dict, list)):
		raise IrInvalida(f"Valor inválido en {campo}: el filtro solo admite escalares.")


def _es_referencia(valor):
	if not isinstance(valor, dict) or len(valor) != 1:
		return False
	clave = next(iter(valor))
	return (
		isinstance(clave, str)
		and clave.strip().lower().startswith("campo")
		and isinstance(valor[clave], str)
		and bool(valor[clave].strip())
	)


def _validar_condicion_simple(campo, cond):
	if not isinstance(cond, list) or len(cond) not in (2, 3):
		raise IrInvalida(f"Condición inválida en {campo}.")
	op = cond[0]
	if op not in OPERADORES_FILTRO:
		raise IrInvalida(f"Operador no permitido en {campo}: {op}")
	if op in ("mes_distinto", "mes_igual"):
		if len(cond) != 2 or not _es_referencia(cond[1]):
			raise IrInvalida(f"{op} necesita una referencia de campo en {campo}.")
		return
	if op in OPERADORES_COMPARACION and len(cond) == 2 and _es_referencia(cond[1]):
		return
	if op == "between":
		if len(cond) == 2 and isinstance(cond[1], list):
			valores = cond[1]
			if len(valores) != 2:
				raise IrInvalida(f"between necesita dos valores en {campo}.")
		elif len(cond) == 3:
			valores = cond[1:]
		else:
			raise IrInvalida(f"between necesita dos valores en {campo}.")
		for valor in valores:
			_validar_valor(campo, valor)
		return
	if op in ("in", "not_in", "in_like"):
		if len(cond) != 2 or not isinstance(cond[1], list) or not cond[1]:
			raise IrInvalida(f"{op} necesita una lista no vacía en {campo}.")
		if len(cond[1]) > MAX_VALORES_IN:
			raise IrInvalida(
				f"{op} admite máximo {MAX_VALORES_IN} valores en {campo}."
			)
		for valor in cond[1]:
			_validar_valor(campo, valor)
		return
	if op == "is":
		if len(cond) != 2 or cond[1] not in ("null", "not null", "empty"):
			raise IrInvalida(f"is solo admite null/not null/empty en {campo}.")
		return
	for valor in cond[1:]:
		_validar_valor(campo, valor)


def validar_condicion(campo, cond):
	"""Valida sintácticamente una condición de filtro del IR."""
	if _es_scalar(cond):
		return
	if not isinstance(cond, list) or not cond:
		raise IrInvalida(f"Condición inválida en {campo}.")
	if isinstance(cond[0], list):
		if len(cond) > MAX_COND_POR_CAMPO:
			raise IrInvalida(
				f"Máximo {MAX_COND_POR_CAMPO} condiciones por campo en {campo}."
			)
		for item in cond:
			if not isinstance(item, list):
				raise IrInvalida(f"Condición inválida en {campo}.")
			_validar_condicion_simple(campo, item)
		return
	_validar_condicion_simple(campo, cond)


def _validar_filtros(filtros, contexto="filters"):
	if not isinstance(filtros, dict):
		raise IrInvalida(f"{contexto} debe ser un objeto.")
	for campo, cond in filtros.items():
		if not isinstance(campo, str) or not campo.strip():
			raise IrInvalida(f"{contexto} contiene un campo vacío o inválido.")
		validar_condicion(campo, cond)


def _validar_plan_calculo(spec):
	from fc_molduplastic_frappe_ia.molduplastic_ia import vm_calculo as _vm

	if "plan_calculo" not in spec:
		return
	plan = spec.get("plan_calculo")
	if plan is None:
		return
	try:
		_vm.validar_plan(plan)
	except _vm.ErrorCalculo as exc:
		raise IrInvalida(str(exc))
	for consulta in plan.get("consultas") or []:
		extra = consulta.get("spec")
		if not isinstance(extra, dict):
			raise IrInvalida("Cada consulta del plan necesita un spec objeto.")
		if "plan_calculo" in extra:
			raise IrInvalida("Una consulta del plan no puede contener otro plan_calculo.")
		if extra.get("out_of_scope") or "respuesta_directa" in extra:
			raise IrInvalida("Las consultas del plan deben ser consultas de datos válidas.")
		validar_ir(extra, _permitir_plan=False)


def validar_ir(spec, _permitir_plan=True):
	"""Valida que el Query Spec pertenezca al IR cerrado y sea estructuralmente válido."""
	if not isinstance(spec, dict):
		raise IrInvalida("El Query Spec debe ser un objeto JSON.")
	if spec.get("out_of_scope") is True and set(spec) <= {"out_of_scope"}:
		return spec
	if "respuesta_directa" in spec:
		return spec
	if not _permitir_plan and "plan_calculo" in spec:
		raise IrInvalida("Una consulta anidada no puede contener plan_calculo.")
	extra = set(spec) - SPEC_KEYS
	if extra:
		raise IrInvalida(
			"El Query Spec contiene claves no permitidas: "
			+ ", ".join(sorted(str(k) for k in extra))
		)
	if _permitir_plan:
		_validar_plan_calculo(spec)
	doctype = spec.get("doctype")
	if doctype not in DOCTYPES:
		raise IrInvalida(f"DocType no permitido en el IR: {doctype}")

	fields = spec.get("fields") or []
	if not isinstance(fields, list) or len(fields) > MAX_FIELDS:
		raise IrInvalida(f"fields debe ser una lista de máximo {MAX_FIELDS} campos.")
	for campo in fields:
		if not isinstance(campo, str) or not campo.strip():
			raise IrInvalida("fields solo admite nombres de campo no vacíos.")

	if "filters" in spec:
		_validar_filtros(spec.get("filters") or {}, "filters")

	aggs = spec.get("aggregations") or []
	if not isinstance(aggs, list) or len(aggs) > MAX_AGGS:
		raise IrInvalida(
			f"aggregations debe ser una lista de máximo {MAX_AGGS} agregaciones."
		)
	aliases = set()
	for agg in aggs:
		if not isinstance(agg, dict):
			raise IrInvalida("Cada agregación debe ser un objeto.")
		extra_agg = set(agg) - AGG_KEYS
		if extra_agg:
			raise IrInvalida(
				"Cada agregación solo admite func, field, alias y filtros."
			)
		func = agg.get("func")
		if func not in FUNCIONES_AGREGACION:
			raise IrInvalida(f"Función no permitida en el IR: {func}")
		campo = agg.get("field")
		if not isinstance(campo, str) or not campo.strip():
			raise IrInvalida("La agregación necesita field no vacío.")
		alias = agg.get("alias")
		if not isinstance(alias, str) or not ALIAS_RE.match(alias):
			raise IrInvalida(f"Alias inválido en agregación: {alias}")
		if alias.lower() in aliases:
			raise IrInvalida(f"Alias duplicado en el IR: {alias}")
		aliases.add(alias.lower())
		if "filtros" in agg:
			_validar_filtros(agg.get("filtros") or {}, "filtros de la agregación")

	group_by = spec.get("group_by") or []
	if not isinstance(group_by, list) or len(group_by) > MAX_GROUP_BY:
		raise IrInvalida(
			f"group_by debe ser una lista de máximo {MAX_GROUP_BY} campos."
		)
	for campo in group_by:
		if not isinstance(campo, str) or not campo.strip():
			raise IrInvalida("group_by solo admite nombres de campo no vacíos.")

	order_by = spec.get("order_by") or []
	if not isinstance(order_by, list) or len(order_by) > MAX_GROUP_BY:
		raise IrInvalida(
			f"order_by debe ser una lista de máximo {MAX_GROUP_BY} criterios."
		)
	for item in order_by:
		if not isinstance(item, dict) or set(item) - ORDER_KEYS:
			raise IrInvalida("Cada order_by necesita field y dir.")
		if not isinstance(item.get("field"), str) or not item["field"].strip():
			raise IrInvalida("order_by.field debe ser texto no vacío.")
		if str(item.get("dir") or "").lower() not in ("asc", "desc"):
			raise IrInvalida("order_by.dir debe ser asc o desc.")

	limit = spec.get("limit")
	if limit is not None:
		if (
			not isinstance(limit, int)
			or isinstance(limit, bool)
			or limit < 1
		):
			raise IrInvalida("limit debe ser un entero mayor o igual a 1.")

	min_ingresadas = spec.get("min_ingresadas")
	if min_ingresadas is not None and (
		not isinstance(min_ingresadas, int)
		or isinstance(min_ingresadas, bool)
		or min_ingresadas < 1
	):
		raise IrInvalida("min_ingresadas debe ser un entero mayor o igual a 1.")

	chart = spec.get("render_chart")
	if chart is not None:
		if not isinstance(chart, dict) or set(chart) - CHART_KEYS:
			raise IrInvalida(
				"render_chart necesita type, x, y y title opcional."
			)
		if chart.get("type") not in TIPOS_GRAFICO:
			raise IrInvalida(f"Tipo de gráfico no permitido: {chart.get('type')}")
		for eje in ("x", "y"):
			if not isinstance(chart.get(eje), str) or not chart[eje].strip():
				raise IrInvalida(f"render_chart.{eje} debe ser una columna.")

	if "out_of_scope" in spec and not isinstance(spec.get("out_of_scope"), bool):
		raise IrInvalida("out_of_scope debe ser booleano.")
	return spec


def _schema_condicion():
	return {
		"oneOf": [
			{"type": ["string", "number", "boolean", "null"]},
			{
				"type": "array",
				"minItems": 2,
				"maxItems": 3,
				"items": {"type": ["string", "number", "boolean", "null"]},
			},
			{
				"type": "array",
				"minItems": 1,
				"maxItems": MAX_COND_POR_CAMPO,
				"items": {"type": "array", "minItems": 2, "maxItems": 3},
			},
		]
	}


def esquema_json():
	"""JSON Schema del IR cerrado (usable en structured outputs/function calling)."""
	return {
		"$schema": "https://json-schema.org/draft/2020-12/schema",
		"title": "QueryIR",
		"type": "object",
		"additionalProperties": False,
		"properties": {
			"doctype": {"type": "string", "enum": list(DOCTYPES)},
			"fields": {
				"type": "array",
				"maxItems": MAX_FIELDS,
				"items": {"type": "string"},
			},
			"filters": {
				"type": "object",
				"additionalProperties": _schema_condicion(),
			},
			"aggregations": {
				"type": "array",
				"maxItems": MAX_AGGS,
				"items": {
					"type": "object",
					"additionalProperties": False,
					"required": ["func", "field", "alias"],
					"properties": {
						"func": {
							"type": "string",
							"enum": list(FUNCIONES_AGREGACION),
						},
						"field": {"type": "string"},
						"alias": {"type": "string", "pattern": ALIAS_RE.pattern},
						"filtros": {
							"type": "object",
							"additionalProperties": _schema_condicion(),
						},
					},
				},
			},
			"group_by": {
				"type": "array",
				"maxItems": MAX_GROUP_BY,
				"items": {"type": "string"},
			},
			"order_by": {
				"type": "array",
				"maxItems": MAX_GROUP_BY,
				"items": {
					"type": "object",
					"additionalProperties": False,
					"required": ["field", "dir"],
					"properties": {
						"field": {"type": "string"},
						"dir": {"type": "string", "enum": ["asc", "desc"]},
					},
				},
			},
			"limit": {"type": "integer", "minimum": 1},
			"min_ingresadas": {"type": "integer", "minimum": 1},
			"render_chart": {
				"oneOf": [
					{"type": "null"},
					{
						"type": "object",
						"additionalProperties": False,
						"required": ["type", "x", "y"],
						"properties": {
							"type": {"type": "string", "enum": list(TIPOS_GRAFICO)},
							"x": {"type": "string"},
							"y": {"type": "string"},
							"title": {"type": "string"},
						},
					},
				]
			},
			"out_of_scope": {"type": "boolean"},
			"plan_calculo": {"type": "object"},
		},
		"required": ["doctype"],
	}


def resumen_prompt():
	"""Contrato textual del IR para el prompt del modelo."""
	return (
		"IR CERRADO (Query Spec): objeto JSON con claves permitidas "
		+ ", ".join(sorted(SPEC_KEYS))
		+ ". "
		+ "doctype obligatorio y permitido: "
		+ ", ".join(DOCTYPES)
		+ ". "
		+ "Cada filtro es un valor escalar o una condición con operador de: "
		+ ", ".join(OPERADORES_FILTRO)
		+ ". "
		+ "Cada agregación tiene func ("
		+ ", ".join(FUNCIONES_AGREGACION)
		+ "), field, alias y filtros opcionales. "
		+ "Plan de cálculo opcional en plan_calculo "
		"(version, consultas, pasos, salida, supuestos) para fórmulas u "
		"operaciones compuestas; ver el bloque de capacidades de cálculo. "
		+ "No inventes claves, operadores, columnas, alias ni valores; "
		+ "si falta un dato o hay ambigüedad, pide aclaración. "
		+ "Devuelve únicamente el objeto JSON."
	)
