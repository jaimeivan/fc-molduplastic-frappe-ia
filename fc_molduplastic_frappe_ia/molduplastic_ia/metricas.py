"""Catálogo gobernado de métricas: expresiones declarativas (puro, sin Frappe).

Una métrica gobernada declara su significado una vez:

- clave (`clave`): identificador estable en minúsculas (`porcentaje_pendientes`).
- etiqueta y sinónimos: cómo se le pregunta en el chat.
- expresión: operación declarativa sobre medidas del catálogo (`medidas.py`) o
  sobre otras métricas gobernadas, por ejemplo:
  `porcentaje(no_localizadas, pendientes)` o
  `razon(siniestros, ingresadas)`.
- unidad, dirección, definición, meta por defecto, dimensiones permitidas,
  granularidad mínima y versión.

El módulo no consulta SQL ni llama al modelo: parsea la expresión, valida que
no haya ciclos ni referencias inventadas, calcula el resultado sobre las filas
que el ejecutor ya devolvió y da formato a la tabla. La persistencia (DocType
`IA Metrica`) vive en `catalogo_metricas.py`.
"""

import re
import unicodedata

from fc_molduplastic_frappe_ia.molduplastic_ia import medidas as _medidas
from fc_molduplastic_frappe_ia.molduplastic_ia import motor_semantico as _motor

OPERACIONES = dict(_motor.OPERACIONES)

UNIDADES = ("Número", "Porcentaje", "Moneda", "Texto")
DIRECCIONES = ("Mayor es mejor", "Menor es mejor", "Neutral")
GRANULARIDADES = ("Día", "Semana", "Mes", "Trimestre", "Año")
DIMENSIONES_PERMITIDAS = (
	"marca", "submarca", "modelo", "taller", "plaza", "region", "estado",
	"parte", "tipo_carga", "estatus", "pais", "siniestro", "mes", "semana", "anio",
)
TIPOS = ("Medida base", "Fórmula")

RE_CLAVE = re.compile(r"^[a-z][a-z0-9_]{1,40}$")
MAX_EXPRESION = 300
MAX_SINONIMOS = 20
MAX_LONGITUD_SINONIMO = 80

# Unidad sugerida para las medidas base del catálogo.
UNIDAD_POR_MEDIDA = {
	"efectividad": "Porcentaje",
	"efectividad_madura": "Porcentaje",
	"precio_total": "Moneda",
	"precio_promedio": "Moneda",
}
# Dirección de negocio sugerida: sirve para leer hallazgos y semáforos.
DIRECCION_POR_MEDIDA = {
	"efectividad": "Mayor es mejor",
	"no_recolectadas": "Menor es mejor",
	"pendientes": "Menor es mejor",
	"no_localizadas": "Menor es mejor",
	"inconsistentes_recolectadas": "Menor es mejor",
	"inconsistentes_no_recolectadas": "Menor es mejor",
	"rezagadas_recolectadas": "Neutral",
	"rezagadas_no_recolectadas": "Menor es mejor",
	"inconsistentes": "Menor es mejor",
	"rezagadas": "Neutral",
	"cohorte_ingresadas": "Neutral",
	"cohorte_recolectadas_en_periodo": "Mayor es mejor",
	"cohorte_recolectadas_acumuladas": "Mayor es mejor",
	"cohorte_pendientes": "Menor es mejor",
	"cohorte_no_recolectadas": "Menor es mejor",
	"cohorte_no_recolectadas_posteriores": "Menor es mejor",
	"recuperadas_posteriores": "Mayor es mejor",
	"faltante_inicial": "Menor es mejor",
	"faltante_restante": "Menor es mejor",
	"efectividad_madura": "Mayor es mejor",
	"rezago_neto": "Menor es mejor",
}

_CAMPO_A_CONCEPTO = {
	"marca": "marca",
	"tipo": "submarca",
	"modelo": "modelo",
	"taller_asignado": "taller",
	"id_plaza": "plaza",
	"region_pais": "region",
	"estadolocalidad": "estado",
	"parte_pieza": "parte",
	"tipo_carga": "tipo_carga",
	"id_estatus": "estatus",
	"pais_origen": "pais",
	"siniestro": "siniestro",
	"mes": "mes",
	"semana": "semana",
	"anio": "anio",
}


class MetricaInvalida(ValueError):
	pass


def _sin_acentos(texto):
	return "".join(
		c for c in unicodedata.normalize("NFD", str(texto or ""))
		if unicodedata.category(c) != "Mn"
	).lower()


def normalizar_clave(texto):
	plano = _sin_acentos(str(texto or "").strip())
	plano = re.sub(r"[^a-z0-9_]+", "_", plano)
	plano = re.sub(r"_+", "_", plano).strip("_")
	return plano


def limpiar_sinonimos(valor):
	"""Normaliza la lista de sinónimos (texto separado por coma, | o ;)."""
	if isinstance(valor, (list, tuple)):
		partes = valor
	else:
		partes = re.split(r"[,|;\n]", str(valor or ""))
	salida = []
	for parte in partes:
		texto = " ".join(str(parte or "").split())[:MAX_LONGITUD_SINONIMO]
		clave = _sin_acentos(texto).strip()
		if not clave or len(clave) < 2 or clave in salida:
			continue
		salida.append(clave)
		if len(salida) >= MAX_SINONIMOS:
			break
	return ", ".join(salida)


def limpiar_dimensiones(valor):
	if isinstance(valor, (list, tuple)):
		partes = valor
	else:
		partes = re.split(r"[,|;\s]+", str(valor or ""))
	salida = []
	for parte in partes:
		clave = normalizar_clave(parte)
		if not clave:
			continue
		if clave not in DIMENSIONES_PERMITIDAS:
			raise MetricaInvalida(
				f"Dimensión no permitida: {parte}. Usa: {', '.join(DIMENSIONES_PERMITIDAS)}."
			)
		if clave not in salida:
			salida.append(clave)
	return salida


# --- Parser de expresiones -------------------------------------------------

_TOKEN = re.compile(r"\s*(?:(?P<ident>[A-Za-z_][A-Za-z0-9_]*)|(?P<sig>[(),]))")


def _tokens(texto):
	pos = 0
	salida = []
	while pos < len(texto):
		m = _TOKEN.match(texto, pos)
		if not m:
			if texto[pos:].strip():
				raise MetricaInvalida(
					f"Carácter no permitido en la expresión: «{texto[pos:pos + 12]}»."
				)
			break
		pos = m.end()
		if m.group("ident"):
			salida.append(("ident", m.group("ident")))
		else:
			salida.append(("sig", m.group("sig")))
	return salida


def _parsear_tokens(tokens, indice=0, profundidad=0):
	if profundidad > 20:
		raise MetricaInvalida("La expresión está demasiado anidada.")
	if indice >= len(tokens):
		raise MetricaInvalida("La expresión está incompleta.")
	tipo, valor = tokens[indice]
	if tipo != "ident":
		raise MetricaInvalida(f"Se esperaba una medida u operación, no «{valor}».")
	clave = normalizar_clave(valor)
	indice += 1
	if indice < len(tokens) and tokens[indice] == ("sig", "("):
		operacion = clave
		if operacion not in OPERACIONES:
			raise MetricaInvalida(
				f"Operación desconocida: {valor}. Usa: {', '.join(OPERACIONES)}."
			)
		indice += 1
		a, indice = _parsear_tokens(tokens, indice, profundidad + 1)
		if indice >= len(tokens) or tokens[indice] != ("sig", ","):
			raise MetricaInvalida(
				f"La operación {operacion} necesita dos operandos separados por coma."
			)
		indice += 1
		b, indice = _parsear_tokens(tokens, indice, profundidad + 1)
		if indice >= len(tokens) or tokens[indice] != ("sig", ")"):
			raise MetricaInvalida(f"Falta cerrar el paréntesis de {operacion}.")
		indice += 1
		return {"tipo": "formula", "operacion": operacion, "a": a, "b": b}, indice
	return {"tipo": "medida", "id": clave}, indice


def parsear_expresion(expresion):
	"""AST de una expresión declarativa o lanza `MetricaInvalida`."""
	texto = " ".join(str(expresion or "").split())[:MAX_EXPRESION]
	if not texto:
		raise MetricaInvalida("Escribe una expresión, por ejemplo porcentaje(pendientes, ingresadas).")
	ast, indice = _parsear_tokens(_tokens(texto))
	tokens = _tokens(texto)
	if indice != len(tokens):
		raise MetricaInvalida("Sobra texto al final de la expresión.")
	return ast


def expresion_canonica(ast):
	if not isinstance(ast, dict):
		return ""
	if ast.get("tipo") == "medida":
		return str(ast.get("id") or "")
	if ast.get("tipo") == "formula":
		return (
			f"{ast.get('operacion')}({expresion_canonica(ast.get('a'))}, "
			f"{expresion_canonica(ast.get('b'))})"
		)
	return ""


def identificadores(ast):
	"""Identificadores hoja de un AST, en orden y sin repetir."""
	salida = []

	def recorrer(nodo):
		if not isinstance(nodo, dict):
			return
		if nodo.get("tipo") == "medida":
			ident = str(nodo.get("id") or "")
			if ident and ident not in salida:
				salida.append(ident)
			return
		if nodo.get("tipo") == "formula":
			recorrer(nodo.get("a"))
			recorrer(nodo.get("b"))

	recorrer(ast)
	return salida


def _custom_ast_map(custom_defs):
	"""clave → AST de las métricas gobernadas que se usarán como operandos."""
	mapa = {}
	for clave, definicion in (custom_defs or {}).items():
		clave_norm = normalizar_clave(clave)
		if not clave_norm or clave_norm in _medidas.MEDIDAS:
			continue
		try:
			if isinstance(definicion, dict) and definicion.get("tipo") in ("medida", "formula"):
				mapa[clave_norm] = definicion
				continue
			if isinstance(definicion, dict) and definicion.get("expresion"):
				mapa[clave_norm] = parsear_expresion(definicion["expresion"])
			elif isinstance(definicion, str):
				mapa[clave_norm] = parsear_expresion(definicion)
		except MetricaInvalida:
			# Una fila corrupta no tumba a las demás métricas; las que la usen
			# fallarán al resolver y se omitirán en `planes_activos`.
			continue
	return mapa


def _resolver_arbol(ast, custom_asts, pila=None):
	"""Valida referencias/ciclos y devuelve (dependencias_base, custom_usados)."""
	pila = list(pila or [])
	if not isinstance(ast, dict):
		raise MetricaInvalida("La expresión no es válida.")
	if ast.get("tipo") == "medida":
		ident = str(ast.get("id") or "")
		if not ident:
			raise MetricaInvalida("La expresión tiene una medida vacía.")
		if ident in _medidas.MEDIDAS:
			return {ident}, {}
		if ident in custom_asts:
			if ident in pila:
				raise MetricaInvalida(
					"La métrica tiene un ciclo: " + " → ".join(pila + [ident]) + "."
				)
			sub = custom_asts[ident]
			base, usados = _resolver_arbol(sub, custom_asts, pila + [ident])
			usados = dict(usados)
			usados[ident] = sub
			return base, usados
		raise MetricaInvalida(
			f"«{ident}» no está en el catálogo de medidas ni en las métricas validadas."
		)
	if ast.get("tipo") == "formula":
		if ast.get("operacion") not in OPERACIONES:
			raise MetricaInvalida(f"Operación desconocida: {ast.get('operacion')}.")
		base_a, usados_a = _resolver_arbol(ast.get("a"), custom_asts, pila)
		base_b, usados_b = _resolver_arbol(ast.get("b"), custom_asts, pila)
		usados = dict(usados_a)
		usados.update(usados_b)
		return base_a | base_b, usados
	raise MetricaInvalida("Nodo de expresión desconocido.")


def dependencias_base(ast, custom_defs=None):
	base, _ = _resolver_arbol(ast, _custom_ast_map(custom_defs))
	return sorted(base)


def unidad_sugerida(ast, custom_defs=None):
	"""Unidad inferida de la expresión (Porcentaje/Moneda/Número)."""
	custom_asts = _custom_ast_map(custom_defs)

	def _unidad(nodo, pila=None):
		pila = list(pila or [])
		if not isinstance(nodo, dict):
			return "Número"
		if nodo.get("tipo") == "medida":
			ident = str(nodo.get("id") or "")
			if ident in _medidas.MEDIDAS:
				return UNIDAD_POR_MEDIDA.get(ident, "Número")
			if ident in custom_asts and ident not in pila:
				return _unidad(custom_asts[ident], pila + [ident])
			return "Número"
		operacion = nodo.get("operacion")
		if operacion == "porcentaje":
			return "Porcentaje"
		if operacion in ("suma", "diferencia", "promedio"):
			if "Moneda" in {_unidad(nodo.get("a"), pila), _unidad(nodo.get("b"), pila)}:
				return "Moneda"
		return "Número"

	return _unidad(ast)


def preparar_metrica(metrica, custom_defs=None):
	"""Valida y prepara una métrica para evaluar sobre filas ya consultadas."""
	metrica = metrica if isinstance(metrica, dict) else {}
	clave = normalizar_clave(metrica.get("clave"))
	ast = parsear_expresion(metrica.get("expresion") or (clave if clave in _medidas.MEDIDAS else ""))
	custom_asts = _custom_ast_map(custom_defs or {})
	propio = clave if clave and clave not in _medidas.MEDIDAS else None
	if propio:
		custom_asts = {**custom_asts, propio: ast}
	base, usados = _resolver_arbol(ast, custom_asts, [] if propio else None)
	etiqueta = str(metrica.get("etiqueta") or clave).strip() or clave
	unidad = metrica.get("unidad") if metrica.get("unidad") in UNIDADES else None
	if not unidad:
		unidad = unidad_sugerida(ast, custom_defs)
	direccion = metrica.get("direccion") if metrica.get("direccion") in DIRECCIONES else "Neutral"
	sinonimos = limpiar_sinonimos(metrica.get("sinonimos"))
	dimensiones = limpiar_dimensiones(metrica.get("dimensiones_permitidas"))
	return {
		"clave": clave,
		"etiqueta": etiqueta,
		"expresion": expresion_canonica(ast),
		"expresion_original": str(metrica.get("expresion") or "").strip(),
		"ast": ast,
		"custom_asts": usados,
		"dependencias": sorted(base),
		"unidad": unidad,
		"direccion": direccion,
		"definicion": str(metrica.get("definicion") or metrica.get("descripcion") or etiqueta).strip(),
		"sinonimos": sinonimos,
		"dimensiones_permitidas": dimensiones,
		"granularidad_minima": (
			metrica.get("granularidad_minima")
			if metrica.get("granularidad_minima") in GRANULARIDADES
			else "Mes"
		),
		"minimo_base": metrica.get("minimo_base"),
		"meta_por_defecto": metrica.get("meta_por_defecto"),
		"version": metrica.get("version") or 1,
		"tipo": (
			"Medida base"
			if ast.get("tipo") == "medida"
			and ast.get("id") in _medidas.MEDIDAS
			and clave == ast.get("id")
			else "Fórmula"
		),
	}


def validar_definicion(campos, custom_defs=None, clave_propia=None):
	"""Valida los campos de una métrica antes de guardar; devuelve normalizados."""
	campos = campos if isinstance(campos, dict) else {}
	clave = normalizar_clave(campos.get("clave"))
	if not clave or not RE_CLAVE.match(clave):
		raise MetricaInvalida(
			"La clave debe empezar por letra, usar minúsculas, números y guion bajo (2 a 41)."
		)
	etiqueta = str(campos.get("etiqueta") or "").strip()
	if not etiqueta:
		raise MetricaInvalida("Escribe la etiqueta visible de la métrica.")
	expresion = str(campos.get("expresion") or "").strip()
	ast = parsear_expresion(expresion)
	custom_map = _custom_ast_map(custom_defs or {})
	if clave_propia:
		custom_map.pop(normalizar_clave(clave_propia), None)
	if clave not in _medidas.MEDIDAS:
		custom_map[clave] = ast
	else:
		# Las medidas base conservan su definición de código; una clave base no
		# puede redefinirse a otra fórmula desde el catálogo.
		esperado = _medidas.MEDIDAS[clave]
		if expresion_canonica(ast) != clave:
			raise MetricaInvalida(
				f"«{clave}» es una medida base: su expresión debe ser «{clave}» (no {esperado.get('etiqueta')})."
			)
	base, usados = _resolver_arbol(ast, custom_map, [] if clave not in _medidas.MEDIDAS else None)
	unidad = campos.get("unidad") if campos.get("unidad") in UNIDADES else None
	if campos.get("unidad") and campos.get("unidad") not in UNIDADES:
		raise MetricaInvalida("Unidad no válida.")
	if not unidad:
		unidad = unidad_sugerida(ast, custom_defs)
	direccion = campos.get("direccion") if campos.get("direccion") in DIRECCIONES else None
	if campos.get("direccion") and campos.get("direccion") not in DIRECCIONES:
		raise MetricaInvalida("Dirección no válida.")
	if not direccion:
		direccion = DIRECCION_POR_MEDIDA.get(
			ast.get("id") if ast.get("tipo") == "medida" else "", "Neutral"
		)
	granularidad = campos.get("granularidad_minima")
	if granularidad and granularidad not in GRANULARIDADES:
		raise MetricaInvalida("Granularidad mínima no válida.")
	try:
		meta = float(campos.get("meta_por_defecto")) if campos.get("meta_por_defecto") not in (None, "") else None
	except (TypeError, ValueError):
		raise MetricaInvalida("La meta por defecto debe ser un número.")
	minimo = campos.get("minimo_base")
	if minimo in (None, ""):
		minimo = None
	else:
		try:
			minimo = int(minimo)
		except (TypeError, ValueError):
			raise MetricaInvalida("El mínimo de base debe ser un entero.")
		if minimo < 0:
			raise MetricaInvalida("El mínimo de base no puede ser negativo.")
	dimensiones = limpiar_dimensiones(campos.get("dimensiones_permitidas"))
	sinonimos = limpiar_sinonimos(campos.get("sinonimos"))
	tipo = (
		"Medida base"
		if ast.get("tipo") == "medida"
		and ast.get("id") in _medidas.MEDIDAS
		and clave == ast.get("id")
		else "Fórmula"
	)
	return {
		"clave": clave,
		"etiqueta": etiqueta,
		"expresion": expresion_canonica(ast),
		"tipo": tipo,
		"unidad": unidad,
		"direccion": direccion,
		"definicion": str(campos.get("definicion") or etiqueta).strip(),
		"sinonimos": sinonimos,
		"dimensiones_permitidas": ", ".join(dimensiones),
		"granularidad_minima": granularidad or "Mes",
		"minimo_base": minimo,
		"meta_por_defecto": meta,
		"dependencias": ", ".join(sorted(base)),
	}


def _valor_dependencias(valores, dependencias):
	"""True si alguna medida base de la fila tiene un valor distinto de cero."""
	for dependencia in dependencias or []:
		valor = _motor.valor_de_operando(dependencia, valores)
		if valor:
			return True
	return False


def _evaluar_nodo(nodo, valores, custom_asts, pila=None):
	pila = list(pila or [])
	if not isinstance(nodo, dict):
		return None
	if nodo.get("tipo") == "medida":
		ident = str(nodo.get("id") or "")
		if ident in _medidas.MEDIDAS:
			return _motor.valor_de_operando(ident, valores)
		if ident in custom_asts and ident not in pila:
			return _evaluar_nodo(custom_asts[ident], valores, custom_asts, pila + [ident])
		return None
	if nodo.get("tipo") == "formula":
		a = _evaluar_nodo(nodo.get("a"), valores, custom_asts, pila)
		b = _evaluar_nodo(nodo.get("b"), valores, custom_asts, pila)
		return _motor.evaluar(nodo.get("operacion"), a, b)
	return None


def evaluar_metrica(plan, valores):
	"""Valor numérico de la métrica para una fila (alias → valor)."""
	return _evaluar_nodo(
		(plan or {}).get("ast"), valores or {}, (plan or {}).get("custom_asts") or {}
	)


def formatear_valor(valor, unidad):
	if valor is None:
		return "—"
	if unidad == "Porcentaje":
		return f"{float(valor):.1f}%"
	if unidad == "Moneda":
		return f"${float(valor):,.2f}"
	if isinstance(valor, bool):
		return str(valor)
	numero = float(valor)
	if abs(numero - round(numero)) < 1e-9:
		return f"{int(round(numero)):,}"
	return f"{numero:,.2f}"


def validar_salida(plan, columnas):
	"""Comprueba que la etiqueta de la métrica esté en la salida calculada."""
	plan = plan or {}
	etiqueta = str(plan.get("etiqueta") or plan.get("clave") or "").strip()
	normalizadas = [str(c).strip().lower() for c in (columnas or [])]
	cumple = bool(etiqueta) and etiqueta.lower() in normalizadas
	return {
		"cumple": cumple,
		"columna": etiqueta,
		"motivo": "" if cumple else "La columna calculada de la métrica no está en la tabla.",
	}


def tabla_de_metrica(
	plan, resultado, dimensiones=None, etiquetas_dimension=None,
	limite=None, ascendente=False,
):
	"""Tabla calculada de la métrica sobre el resultado crudo del SQL."""
	plan = plan or {}
	dimensiones = [str(d) for d in (dimensiones or [])]
	etiquetas_dimension = list(etiquetas_dimension or [
		d.replace("_", " ").title() for d in dimensiones
	])
	columnas_raw = [str(c) for c in (resultado.get("columnas") or [])]
	indice = {c.lower(): i for i, c in enumerate(columnas_raw)}
	indices_dim = [indice.get(d.lower()) for d in dimensiones]
	candidatas = []
	for fila in resultado.get("filas") or []:
		valores = {
			nombre: fila[pos] if pos < len(fila) else None
			for nombre, pos in indice.items()
		}
		if not _valor_dependencias(valores, plan.get("dependencias")):
			continue
		valor = evaluar_metrica(plan, valores)
		dims = [
			fila[pos] if pos is not None and pos < len(fila) else None
			for pos in indices_dim
		]
		candidatas.append(
			{
				"dimensiones": dims,
				"valor": valor,
				"texto": formatear_valor(valor, plan.get("unidad")),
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
	return {
		"columnas": etiquetas_dimension + [plan.get("etiqueta") or plan.get("clave") or "Valor"],
		"filas": [list(item["dimensiones"]) + [item["texto"]] for item in mostradas],
		"valores": [item["valor"] for item in mostradas],
		"total": total,
		"mostradas": len(mostradas),
		"sin_datos": total == 0,
	}


def conclusion(plan, filas, columnas, total=None, mostradas=None):
	plan = plan or {}
	etiqueta = plan.get("etiqueta") or plan.get("clave") or "Métrica"
	if not filas:
		return "No hay datos en el período para calcular la métrica."
	if len(columnas) <= 1:
		return f"{etiqueta}: {filas[0][-1]}."
	primera = filas[0]
	ultima = filas[-1]
	dim = ", ".join(str(x) for x in primera[:-1])
	texto = (
		f"{etiqueta}: la mayor es {dim} con {primera[-1]}; "
		f"la menor es {', '.join(str(x) for x in ultima[:-1])} con {ultima[-1]}."
	)
	if total and mostradas and int(total) > int(mostradas):
		texto += f" Se muestran {int(mostradas)} de {int(total)} grupos."
	return texto


def campos_de_busqueda(plan):
	"""Frases por las que se puede invocar una métrica en el chat."""
	plan = plan or {}
	candidatos = []
	etiqueta = _sin_acentos(plan.get("etiqueta") or "").strip()
	if etiqueta:
		candidatos.append(etiqueta)
	clave = str(plan.get("clave") or "")
	if clave:
		candidatos.append(clave.replace("_", " "))
	for sinonimo in re.split(r"[,|;]", plan.get("sinonimos") or ""):
		texto = _sin_acentos(sinonimo).strip()
		if texto:
			candidatos.append(texto)
	salida = []
	for candidato in candidatos:
		texto = " ".join(candidato.split())
		if len(texto) >= 3 and texto not in salida:
			salida.append(texto)
	salida.sort(key=len, reverse=True)
	return salida


def buscar_metrica(texto, planes):
	"""Métrica gobernada mencionada en el texto (frase más larga primero)."""
	plano = " ".join(_sin_acentos(texto or "").split())
	if not plano:
		return None
	mejor = None
	for plan in planes or []:
		if not isinstance(plan, dict):
			continue
		for frase in campos_de_busqueda(plan):
			m = re.search(
				r"(?<![a-z0-9])" + re.escape(frase) + r"(?![a-z0-9])", plano
			)
			if not m:
				continue
			candidato = (len(frase), -m.start(), plan)
			if mejor is None or candidato[:2] > mejor[:2]:
				mejor = candidato
	return mejor[2] if mejor else None


def concepto_de_dimension(campo):
	"""Concepto semántico de un campo de agrupación de Pieza."""
	return _CAMPO_A_CONCEPTO.get(str(campo or "").lower(), str(campo or ""))
