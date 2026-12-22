"""Linaje semántico de una respuesta (puro, sin Frappe).

Encadena, en pasos ordenados y verificables:

1. pregunta original (y posible pregunta interpretada);
2. interpretación (si hubo capa semántica del agente o lectura determinista);
3. métrica gobernada / fórmula / medidas base;
4. campos fuente y tablas del Query Spec;
5. consulta estructurada;
6. SQL (reservado en la metodología; la trazabilidad del administrador lo
   completa con la vista previa enmascarada de `query_executor`);
7. resultado (columnas, mostradas, total de filas y universo);
8. verificación (estado de cifras, contrato, confianza y corte).

El SQL nunca se guarda en la metodología pública; `con_sql()` lo agrega solo
cuando el llamador ya verificó que el usuario es administrador.
"""

import copy

TABLAS_POR_DOCTYPE = {
	"Pieza": "tabPieza",
	"Recoleccion": "tabRecoleccion",
	"Taller": "tabTaller",
}


def campos_fuente(spec):
	"""Campos referenciados por el Query Spec (filtros, aggs, grupo, orden)."""
	spec = spec if isinstance(spec, dict) else {}
	campos = []

	def agregar(campo):
		if not campo or not isinstance(campo, str):
			return
		texto = campo.strip()
		if not texto or texto == "*" or texto.lower() in campos:
			return
		campos.append(texto)

	for campo in (spec.get("filters") or {}).keys():
		agregar(campo)
	for agg in spec.get("aggregations") or []:
		if not isinstance(agg, dict):
			continue
		agregar(agg.get("field"))
		for campo in (agg.get("filtros") or {}).keys():
			agregar(campo)
	for campo in spec.get("fields") or []:
		agregar(campo)
	for campo in spec.get("group_by") or []:
		agregar(campo)
	for item in spec.get("order_by") or []:
		if isinstance(item, dict):
			agregar(item.get("field"))
		else:
			agregar(item)
	return campos


def _detalle_interpretacion(interpretacion, pregunta_interpretada, intencion):
	if not isinstance(interpretacion, dict) or not interpretacion:
		return {
			"origen": "reglas deterministas",
			"intencion": intencion or "",
			"pregunta_interpretada": pregunta_interpretada or "",
		}
	claves = (
		"pregunta_interpretada", "intencion", "medida", "dimensiones", "filtros",
		"periodo", "agrupacion", "comparacion", "orden", "limite", "supuestos",
	)
	salida = {
		"origen": interpretacion.get("origen") or "interpretacion estructurada",
		"intencion": interpretacion.get("intencion") or intencion or "",
		"pregunta_interpretada": (
			interpretacion.get("pregunta_interpretada") or pregunta_interpretada or ""
		),
	}
	for clave in claves:
		if clave in interpretacion and interpretacion.get(clave) not in (None, "", [], {}):
			salida[clave] = copy.deepcopy(interpretacion.get(clave))
	if interpretacion.get("alternativas"):
		salida["alternativas"] = len(interpretacion.get("alternativas") or [])
	if interpretacion.get("seleccion"):
		salida["seleccion"] = copy.deepcopy(interpretacion.get("seleccion"))
	return salida


def _detalle_metrica_formula(spec, metrica, formula, medidas_info):
	spec = spec if isinstance(spec, dict) else {}
	if isinstance(metrica, dict) and metrica:
		return {
			"tipo": "metrica_gobernada",
			"clave": metrica.get("clave"),
			"etiqueta": metrica.get("etiqueta"),
			"expresion": metrica.get("expresion"),
			"unidad": metrica.get("unidad"),
			"direccion": metrica.get("direccion"),
			"version": metrica.get("version"),
			"dependencias": list(metrica.get("dependencias") or []),
			"definicion": metrica.get("definicion") or "",
			"fecha_corte": copy.deepcopy(metrica.get("fecha_corte") or {}),
		}
	if isinstance(formula, dict) and formula:
		return {
			"tipo": "formula",
			"operacion": formula.get("operacion"),
			"etiqueta": formula.get("etiqueta"),
			"operandos": list(formula.get("operandos") or []),
			"etiquetas_operandos": list(formula.get("etiquetas_operandos") or []),
			"definicion": formula.get("definicion") or "",
		}
	aggs = []
	for agg in spec.get("aggregations") or []:
		if not isinstance(agg, dict):
			continue
		aggs.append(
			{
				"func": agg.get("func"),
				"field": agg.get("field"),
				"alias": agg.get("alias"),
			}
		)
	return {
		"tipo": "medida_base",
		"medidas": copy.deepcopy(medidas_info or []),
		"agregaciones": aggs,
	}


def construir_linaje(
	pregunta, pregunta_interpretada="", intencion="", interpretacion=None,
	metrica=None, formula=None, medidas=None, spec=None, consulta=None,
	columnas=None, mostradas=0, total_filas=0, cobertura=None,
	verificacion=None, contrato=None, confianza=None, corte=None,
	sql_preview=None,
):
	"""Devuelve el linaje estructurado con `pasos` ordenados y campos clave."""
	spec = spec if isinstance(spec, dict) else {}
	doctype = spec.get("doctype") or "Pieza"
	campos = campos_fuente(spec)
	tablas = [TABLAS_POR_DOCTYPE.get(doctype, f"tab{doctype}")]
	consulta_info = (
		copy.deepcopy(consulta) if isinstance(consulta, dict) and consulta
		else {
			"doctype": doctype,
			"fields": list(spec.get("fields") or []),
			"filters": copy.deepcopy(spec.get("filters") or {}),
			"aggregations": copy.deepcopy(spec.get("aggregations") or []),
			"group_by": list(spec.get("group_by") or []),
			"order_by": copy.deepcopy(spec.get("order_by") or []),
			"limit": spec.get("limit"),
		}
	)
	if sql_preview is not None:
		sql_detalle = copy.deepcopy(sql_preview)
	else:
		sql_detalle = {
			"reservado": True,
			"nota": "El SQL enmascarado está disponible para administradores en la trazabilidad.",
		}
	verificacion_detalle = {
		"verificacion": copy.deepcopy(verificacion or {}),
		"contrato": copy.deepcopy(contrato or {}),
		"confianza": copy.deepcopy(confianza or {}),
		"fecha_corte": copy.deepcopy(corte or {}),
	}
	pasos = [
		{
			"orden": 1,
			"etapa": "pregunta",
			"titulo": "Pregunta",
			"detalle": {
				"original": pregunta or "",
				"interpretada": pregunta_interpretada or "",
				"intencion": intencion or "",
			},
		},
		{
			"orden": 2,
			"etapa": "interpretacion",
			"titulo": "Interpretación",
			"detalle": _detalle_interpretacion(
				interpretacion, pregunta_interpretada, intencion
			),
		},
		{
			"orden": 3,
			"etapa": "metrica_formula",
			"titulo": "Métrica o fórmula",
			"detalle": _detalle_metrica_formula(spec, metrica, formula, medidas),
		},
		{
			"orden": 4,
			"etapa": "campos_fuente",
			"titulo": "Campos fuente",
			"detalle": {"doctype": doctype, "tablas": tablas, "campos": campos},
		},
		{
			"orden": 5,
			"etapa": "consulta",
			"titulo": "Consulta estructurada",
			"detalle": consulta_info,
		},
		{
			"orden": 6,
			"etapa": "sql",
			"titulo": "SQL",
			"detalle": sql_detalle,
		},
		{
			"orden": 7,
			"etapa": "resultado",
			"titulo": "Resultado",
			"detalle": {
				"columnas": list(columnas or []),
				"mostradas": int(mostradas or 0),
				"total_filas": int(total_filas or 0),
				"universo": (cobertura or {}).get("universo") if isinstance(cobertura, dict) else None,
			},
		},
		{
			"orden": 8,
			"etapa": "verificacion",
			"titulo": "Verificación y confianza",
			"detalle": verificacion_detalle,
		},
	]
	return {
		"version": "2026-12-19.1",
		"pasos": pasos,
		"pregunta": {
			"original": pregunta or "",
			"interpretada": pregunta_interpretada or "",
			"intencion": intencion or "",
		},
		"interpretacion": pasos[1]["detalle"],
		"metrica_formula": pasos[2]["detalle"],
		"campos_fuente": pasos[3]["detalle"],
		"consulta": consulta_info,
		"sql": sql_detalle,
		"resultado": pasos[6]["detalle"],
		"verificacion": verificacion_detalle,
		"completo": True,
	}


def con_sql(linaje, sql_preview):
	"""Copia del linaje con la vista previa de SQL enmascarada (solo admin)."""
	if not isinstance(linaje, dict):
		return linaje
	nuevo = copy.deepcopy(linaje)
	nuevo["sql"] = copy.deepcopy(sql_preview)
	for paso in nuevo.get("pasos") or []:
		if isinstance(paso, dict) and paso.get("etapa") == "sql":
			paso["detalle"] = copy.deepcopy(sql_preview)
			break
	return nuevo
