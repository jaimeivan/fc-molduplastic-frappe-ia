"""Motor semántico declarativo: fórmulas entre medidas del catálogo (puro).

El motor no conoce preguntas concretas. Detecta una operación entre dos
medidas canónicas del catálogo (`medidas.MEDIDAS`) y la evalúa sobre los
valores ya calculados por el SQL.

Operaciones soportadas:
- porcentaje(A, B): 100 × A / B
- razon(A, B): A / B
- diferencia(A, B): A - B
- suma(A, B): A + B
- promedio(A, B): (A + B) / 2

Los operandos pueden ser cualquier medida del catálogo (agregados, paraguas,
efectividad, precios...). El constructor de la consulta y la salida de tabla
viven en `api.py`; este módulo solo interpreta la fórmula y formatea.
"""

import re
import unicodedata

from fc_molduplastic_frappe_ia.molduplastic_ia import medidas as _medidas

OPERACIONES = {
	"porcentaje": {
		"etiqueta": "Porcentaje de {a} sobre {b}",
		"definicion": "100 × {a} / {b}.",
		"formato": "porcentaje",
		"reversible": True,
	},
	"razon": {
		"etiqueta": "Razón de {a} a {b}",
		"definicion": "Cociente {a} / {b}.",
		"formato": "numero",
		"reversible": True,
	},
	"diferencia": {
		"etiqueta": "Diferencia entre {a} y {b}",
		"definicion": "{a} − {b}.",
		"formato": "numero",
		"reversible": False,
	},
	"suma": {
		"etiqueta": "Suma de {a} y {b}",
		"definicion": "{a} + {b}.",
		"formato": "numero",
		"reversible": False,
	},
	"promedio": {
		"etiqueta": "Promedio de {a} y {b}",
		"definicion": "({a} + {b}) / 2.",
		"formato": "numero",
		"reversible": False,
	},
}

MEDIDAS_DINERO = {"precio_total", "precio_promedio"}


def _sin_acentos(texto):
	return "".join(
		c for c in unicodedata.normalize("NFD", str(texto or ""))
		if unicodedata.category(c) != "Mn"
	).lower()


def _normalizar_etiqueta(texto):
	return " ".join(_sin_acentos(texto).split())


# Índice de alias de medidas (más largo primero), sin alias de una letra.
_ALIAS_MEDIDA = []
for _expresion, _definicion in _medidas.MEDIDAS.items():
	for _alias in _definicion.get("alias") or ():
		clave = _normalizar_etiqueta(_alias)
		if len(clave) >= 2:
			_ALIAS_MEDIDA.append((clave, _expresion))
_ALIAS_MEDIDA.sort(key=lambda par: len(par[0]), reverse=True)
_ALIAS_A_MEDIDA = dict(_ALIAS_MEDIDA)
if _ALIAS_MEDIDA:
	_RE_MEDIDA = re.compile(
		r"(?<![a-z0-9])("
		+ "|".join(re.escape(alias) for alias, _ in _ALIAS_MEDIDA)
		+ r")(?![a-z0-9])"
	)
else:
	_RE_MEDIDA = None


def menciones_medidas(texto):
	"""Menciones de medidas del catálogo en el texto, en orden y no solapadas."""
	plano = _sin_acentos(texto)
	if not plano or _RE_MEDIDA is None:
		return []
	salida = []
	for m in _RE_MEDIDA.finditer(plano):
		expresion = _ALIAS_A_MEDIDA.get(m.group(1))
		if not expresion:
			continue
		base = _medidas.definicion(expresion) or {}
		salida.append(
			{
				"inicio": m.start(),
				"fin": m.end(),
				"expresion": expresion,
				"etiqueta": base.get("etiqueta") or expresion,
				"texto": m.group(0),
			}
		)
	return salida


def _ultima_medida(texto):
	menciones = menciones_medidas(texto)
	if not menciones:
		return None
	# En una frase como “las piezas pendientes” la medida es “pendientes”
	# (la última mención), no “piezas” (ingresadas).
	return menciones[-1]


def _plan(operacion, a, b, texto_a, texto_b):
	base_a = _medidas.definicion(a) or {}
	base_b = _medidas.definicion(b) or {}
	etiqueta_a = base_a.get("etiqueta") or a
	etiqueta_b = base_b.get("etiqueta") or b
	# En la frase los operandos van en minúscula; las etiquetas del catálogo
	# se conservan en `etiquetas_operandos` para la metodología.
	frase_a = etiqueta_a[:1].lower() + etiqueta_a[1:] if etiqueta_a else a
	frase_b = etiqueta_b[:1].lower() + etiqueta_b[1:] if etiqueta_b else b
	plantilla = OPERACIONES[operacion]
	return {
		"tipo": "formula",
		"operacion": operacion,
		"operandos": [a, b],
		"etiquetas_operandos": [etiqueta_a, etiqueta_b],
		"etiqueta": plantilla["etiqueta"].format(a=frase_a, b=frase_b),
		"definicion": plantilla["definicion"].format(a=frase_a, b=frase_b),
		"formato": plantilla["formato"],
		"reversible": bool(plantilla.get("reversible")),
		"texto_a": texto_a,
		"texto_b": texto_b,
	}


# Patrones de fórmula. El orden importa: primero porcentaje/razón y al final
# suma/diferencia. Los grupos 1 y 2 son los textos de los operandos. Las
# alternativas de operador llevan límite de palabra: sin él, "entre" se comía
# el "entre" de "entregadas" ("no entregadas" se partía en "no" y "gadas").
_OPERADOR_PORCENTAJE = (
	r"(?:(?:sobre|entre)\b|con\s+respecto\s+(?:a|al)\b"
	r"|respecto\s+(?:de|a|al)\b|(?:del?\s+)?total\s+de\b)"
)
_PATRONES_PORCENTAJE = (
	(
		r"\b(?:porcentaje|proporcion|tasa)\s+(?:de\s+)?(?:que\s+representa\s+)?"
		+ r"(.+?)\s+" + _OPERADOR_PORCENTAJE + r"\s*(.+)"
	),
	(
		r"\b(?:que\s+)?porcentaje\s+(?:representa(?:n)?|es)\s+(.+?)\s+"
		r"(?:(?:de|del|en|sobre|entre)\b|respecto\s+(?:a|al)\b)(.*)"
	),
	(
		r"(.+?)\s+(?:como|en)\s+(?:porcentaje|proporcion)\s+"
		r"(?:(?:de|del)\b|respecto\s+a\b)\s*(.+)"
	),
	(
		r"\bproporcion\s+(?:que\s+)?(?:representa\s+)?(.+?)\s+"
		r"(?:(?:en|de|sobre|entre)\b)\s*(.+)"
	),
	(r"\b(?:porcentaje|proporcion|tasa)\s+entre\s+(.+?)\s+(?:y|e)\s+(.+)",),
)
_PATRONES_RAZON = (
	(
		r"\b(?:razon|relacion|proporcion|cociente)\s+(?:de\s+)?(.+?)\s+"
		r"(?:(?:a|entre|sobre)\b)\s*(.+)"
	),
	(r"\b(?:razon|relacion|proporcion|cociente)\s+entre\s+(.+?)\s+(?:y|e)\s+(.+)"),
	(r"\b(?:cuanto\s+es|calcula)\s+(.+?)\s+\bentre\b\s*(.+)"),
)
_PATRONES_DIFERENCIA = (
	(r"\bdiferencia\s+entre\s+(.+?)\s+y\s+(.+)",),
	(r"\bdiferencia\s+de\s+(.+?)\s+menos\s+(.+)",),
	(r"\bresta\s+(?:entre\s+|de\s+)?(.+?)\s+(?:menos|-|a)\s+(.+)",),
)
_PATRONES_SUMA = (
	(r"\bsuma\s+de\s+(.+?)\s+y\s+(.+)",),
	(r"\btotal\s+combinado\s+de\s+(.+?)\s+y\s+(.+)",),
)
_PATRONES_PROMEDIO = (
	(r"\bpromedio\s+(?:de\s+|entre\s+)?(.+?)\s+y\s+(.+)",),
)


def _buscar_en(patrones, plano, operacion):
	for patron in patrones:
		if isinstance(patron, tuple):
			patron = patron[0]
		m = re.search(patron, plano)
		if not m:
			continue
		texto_a, texto_b = m.group(1), m.group(2)
		a = _ultima_medida(texto_a)
		b = _ultima_medida(texto_b)
		if not a or not b:
			continue
		return _plan(operacion, a["expresion"], b["expresion"], texto_a, texto_b)
	return None


def detectar_formula(pregunta):
	"""Devuelve el plan de fórmula o None si la pregunta no es una fórmula."""
	plano = _sin_acentos(pregunta or "")
	if not plano:
		return None
	# Porcentaje tiene prioridad sobre razón/proporción: “porcentaje de …”.
	if re.search(r"\b(?:porcentaje|proporcion|tasa)\b", plano):
		plan = _buscar_en(_PATRONES_PORCENTAJE, plano, "porcentaje")
		if plan:
			return plan
	if re.search(r"\b(?:razon|relacion|proporcion|cociente)\b", plano):
		plan = _buscar_en(_PATRONES_RAZON, plano, "razon")
		if plan:
			return plan
	if re.search(r"\b(?:diferencia|resta)\b", plano):
		plan = _buscar_en(_PATRONES_DIFERENCIA, plano, "diferencia")
		if plan:
			return plan
	if re.search(r"\bsuma\b|\btotal\s+combinado\b", plano):
		plan = _buscar_en(_PATRONES_SUMA, plano, "suma")
		if plan:
			return plan
	if re.search(r"\bpromedio\b", plano):
		plan = _buscar_en(_PATRONES_PROMEDIO, plano, "promedio")
		if plan:
			return plan
	return None


def valor_de_operando(expresion, valores):
	"""Valor numérico de una expresión del catálogo en la fila cruda."""
	base = _medidas.definicion(expresion) or {}
	if not base:
		return None
	valor = _medidas.valor_en_fila(expresion, valores or {})
	if isinstance(valor, str):
		limpio = (
			valor.replace(",", "").replace("$", "").replace("%", "").strip()
		)
		try:
			return float(limpio)
		except ValueError:
			return None
	if isinstance(valor, bool):
		return None
	if isinstance(valor, (int, float)):
		return float(valor)
	return None


def evaluar(operacion, a, b):
	"""Resultado numérico de la operación, o None si no hay base."""
	if a is None or b is None:
		if operacion in ("porcentaje", "razon"):
			return None
		return None
	if operacion == "porcentaje":
		return None if not b else 100.0 * a / b
	if operacion == "razon":
		return None if not b else a / b
	if operacion == "diferencia":
		return a - b
	if operacion == "suma":
		return a + b
	if operacion == "promedio":
		return (a + b) / 2.0
	return None


def es_dinero(plan):
	return any(op in MEDIDAS_DINERO for op in (plan or {}).get("operandos") or [])


def formatear_valor(plan, valor):
	"""Texto de salida de la fórmula (porcentaje, número o dinero)."""
	if valor is None:
		return "—"
	operacion = (plan or {}).get("operacion")
	if operacion == "porcentaje":
		return f"{valor:.1f}%"
	if operacion == "razon":
		return f"{valor:.2f}"
	if es_dinero(plan):
		return f"${valor:,.2f}"
	if abs(valor - round(valor)) < 1e-9:
		return f"{int(round(valor)):,}"
	return f"{valor:,.2f}"


ETIQUETA_COLUMNA = {
	"porcentaje": "Porcentaje",
	"razon": "Razón",
	"diferencia": "Diferencia",
	"suma": "Suma",
	"promedio": "Promedio",
}


def etiqueta_resultado(plan):
	return (plan or {}).get("etiqueta") or "Fórmula"


def definicion_resultado(plan):
	return (plan or {}).get("definicion") or ""


def etiqueta_columna(plan):
	"""Encabezado corto de la columna calculada de la fórmula."""
	operacion = (plan or {}).get("operacion")
	return ETIQUETA_COLUMNA.get(operacion, etiqueta_resultado(plan))


def etiqueta_operandos(plan):
	"""Texto legible de los dos operandos de la fórmula."""
	plan = plan or {}
	etiquetas = plan.get("etiquetas_operandos") or plan.get("operandos") or []
	return [str(etiqueta) for etiqueta in etiquetas]


def _numero_de_fila(expresion, valores):
	return valor_de_operando(expresion, valores)


def tabla_de_formula(
	plan, resultado, dimensiones=None, etiquetas_dimension=None,
	limite=None, ascendente=False,
):
	"""Calcula la tabla de una fórmula sobre el resultado crudo del SQL.

	`resultado` trae las filas con las agregaciones de los dos operandos (una
	por grupo o una sola). Esta función es pura: no consulta la base ni llama
	al modelo. Devuelve las columnas (dimensión/dimensiones + fórmula), las
	filas ya formateadas, los valores numéricos para ordenar y un aviso de
	cuántas se muestran si se recorta.
	"""
	plan = plan or {}
	dimensiones = [str(d) for d in (dimensiones or [])]
	etiquetas_dimension = list(etiquetas_dimension or [
		d.replace("_", " ").title() for d in dimensiones
	])
	columnas_raw = [str(c) for c in (resultado.get("columnas") or [])]
	indice = {c.lower(): i for i, c in enumerate(columnas_raw)}
	indices_dim = [indice.get(d.lower()) for d in dimensiones]
	operandos = list(plan.get("operandos") or [])
	operacion = plan.get("operacion")
	if len(operandos) < 2:
		return {
			"columnas": etiquetas_dimension + [etiqueta_columna(plan)],
			"filas": [],
			"valores": [],
			"total": 0,
			"mostradas": 0,
			"sin_datos": True,
		}
	candidatas = []
	for fila in resultado.get("filas") or []:
		valores = {}
		for nombre, pos in indice.items():
			valores[nombre] = fila[pos] if pos < len(fila) else None
		a = _numero_de_fila(operandos[0], valores)
		b = _numero_de_fila(operandos[1], valores)
		if not a and not b:
			# Un grupo sin ninguno de los dos operandos no es un dato para la
			# fórmula (un porcentaje 0/0 no significa nada).
			continue
		resultado_num = evaluar(operacion, a, b)
		dims = [
			fila[pos] if pos is not None and pos < len(fila) else None
			for pos in indices_dim
		]
		candidatas.append(
			{
				"dimensiones": dims,
				"valor": resultado_num,
				"texto": formatear_valor(plan, resultado_num),
			}
		)
	total = len(candidatas)
	if dimensiones and total > 1:
		if ascendente:
			candidatas.sort(
				key=lambda x: (x["valor"] is None, x["valor"] if x["valor"] is not None else 0)
			)
		else:
			candidatas.sort(
				key=lambda x: (x["valor"] is not None, x["valor"] if x["valor"] is not None else 0),
				reverse=True,
			)
	mostradas = candidatas
	if limite and dimensiones and len(candidatas) > int(limite):
		mostradas = candidatas[: int(limite)]
	filas = [list(item["dimensiones"]) + [item["texto"]] for item in mostradas]
	return {
		"columnas": etiquetas_dimension + [etiqueta_columna(plan)],
		"filas": filas,
		"valores": [item["valor"] for item in mostradas],
		"total": total,
		"mostradas": len(mostradas),
		"sin_datos": total == 0,
	}


def conclusion(plan, filas, columnas, total=None, mostradas=None):
	"""Lectura breve y determinista del resultado de la fórmula."""
	plan = plan or {}
	if not filas:
		return "No hay datos en el período para calcular la fórmula."
	if len(columnas) <= 1:
		return f"{etiqueta_resultado(plan)}: {filas[0][-1]}."
	primera = filas[0]
	ultima = filas[-1]
	dim = ", ".join(str(x) for x in primera[:-1])
	texto = (
		f"{etiqueta_resultado(plan)}: la mayor es {dim} con {primera[-1]}; "
		f"la menor es {', '.join(str(x) for x in ultima[:-1])} con {ultima[-1]}."
	)
	if total and mostradas and int(total) > int(mostradas):
		texto += f" Se muestran {int(mostradas)} de {int(total)} grupos."
	return texto
