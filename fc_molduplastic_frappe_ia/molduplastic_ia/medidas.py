"""Catálogo de medidas y proyección de salida (puro, sin Frappe).

Cada medida de negocio tiene una definición única: etiqueta, tipo
(`atomica`, `paraguas`), sinónimos, alias del resultado SQL, componentes y cómo
se compone un valor de salida. Los términos paraguas como "inconsistentes" o
"rezagadas" declaran sus submedidas y su resolución por defecto; nunca se
resuelven por ocurrencia del modelo.

`extraer_proyeccion(texto)` lee las listas explícitas entre paréntesis
(`(ingresadas, recolectadas, ...)`) y las convierte en una proyección ordenada:
cada posición conserva la etiqueta original y su expresión canónica.
"""

import re
import unicodedata

VERSION_METODOLOGIA = "2026-12-16.1"

MEDIDAS = {
	"ingresadas": {
		"etiqueta": "Ingresadas",
		"tipo": "atomica",
		"alias": (
			"ingresadas", "ingresada", "ingresados", "ingresado",
			"piezas", "pieza", "total", "volumen", "ingresos", "ingreso",
		),
		"requisitos_sql": (("total", "ingresadas", "piezas"),),
		"aliases_salida": ("total", "ingresadas", "piezas"),
		"operacion_salida": "alias",
		"aditiva": True,
		"definicion": "Piezas ingresadas en el período (fecha de carga).",
	},
	"recolectadas": {
		"etiqueta": "Recolectadas",
		"tipo": "atomica",
		"alias": (
			"recolectadas", "recolectada", "recolectados", "recolectado",
			"recuperadas", "recuperada", "recuperados", "recuperado",
			"entregadas", "entregada", "entregados", "entregado",
		),
		"requisitos_sql": (("recolectadas", "recuperadas"),),
		"aliases_salida": ("recolectadas", "recolectadas_inconsistentes"),
		"operacion_salida": "suma_alias",
		"aditiva": True,
		"definicion": "Recolectadas en periodo + inconsistentes recolectadas.",
	},
	"no_recolectadas": {
		"etiqueta": "No recolectadas",
		"tipo": "atomica",
		"alias": (
			"no recolectadas", "no recolectada", "no recolectados", "no recolectado",
			"no recuperadas", "no recuperada", "no recuperados", "no recuperado",
			"no entregadas", "no entregada", "no entregados", "no entregado",
		),
		"requisitos_sql": (("no_recolectadas", "no_recuperadas"),),
		"aliases_salida": ("no_recolectadas", "no_recuperadas"),
		"operacion_salida": "alias",
		"aditiva": True,
		"definicion": "No recolectadas en periodo (estatus 200-206 dentro del período).",
	},
	"pendientes": {
		"etiqueta": "Pendientes",
		"tipo": "atomica",
		"alias": ("pendientes", "pendiente", "por recolectar", "sin recolectar"),
		"requisitos_sql": (("pendientes",),),
		"aliases_salida": ("pendientes",),
		"operacion_salida": "alias",
		"aditiva": True,
		"definicion": "Piezas sin estatus y sin fecha de recolección.",
	},
	"no_localizadas": {
		"etiqueta": "No localizadas",
		"tipo": "atomica",
		"alias": ("no localizadas", "no localizada", "no localizados", "no localizado"),
		"requisitos_sql": (("no_localizadas",),),
		"aliases_salida": ("no_localizadas",),
		"operacion_salida": "alias",
		"aditiva": True,
		"definicion": "Piezas con estatus Pieza no localizada (206).",
	},
	"siniestros": {
		"etiqueta": "Siniestros",
		"tipo": "atomica",
		"alias": ("siniestros", "siniestro", "accidentes", "accidente", "reclamos", "reclamo"),
		"requisitos_sql": (("siniestros",),),
		"aliases_salida": ("siniestros",),
		"operacion_salida": "alias",
		"aditiva": False,
		"definicion": "Siniestros únicos (COUNT DISTINCT).",
	},
	"inconsistentes_recolectadas": {
		"etiqueta": "Inconsistentes recolectadas",
		"tipo": "atomica",
		"alias": (
			"inconsistentes recolectadas", "inconsistente recolectada",
			"inconsistencias recolectadas", "inconsistencia recolectada",
		),
		"requisitos_sql": (("inconsistentes_recolectadas",),),
		"aliases_salida": ("inconsistentes_recolectadas",),
		"operacion_salida": "alias",
		"aditiva": True,
		"definicion": "Piezas estatus 100 con recolección anterior a la carga.",
	},
	"inconsistentes_no_recolectadas": {
		"etiqueta": "Inconsistentes no recolectadas",
		"tipo": "atomica",
		"alias": (
			"inconsistentes no recolectadas", "inconsistente no recolectada",
			"inconsistencias no recolectadas", "inconsistencia no recolectada",
		),
		"requisitos_sql": (("inconsistentes_no_recolectadas",),),
		"aliases_salida": ("inconsistentes_no_recolectadas",),
		"operacion_salida": "alias",
		"aditiva": True,
		"definicion": "Piezas estatus 200-206 con recolección anterior a la carga.",
	},
	"rezagadas_recolectadas": {
		"etiqueta": "Rezagadas recolectadas",
		"tipo": "atomica",
		"alias": (
			"rezagadas recolectadas", "rezagada recolectada",
			"rezagos recolectados", "rezago recolectado",
		),
		"requisitos_sql": (("rezagadas_recolectadas",),),
		"aliases_salida": ("rezagadas_recolectadas",),
		"operacion_salida": "alias",
		"aditiva": True,
		"definicion": "Piezas estatus 100 recolectadas en el período y cargadas antes.",
	},
	"rezagadas_no_recolectadas": {
		"etiqueta": "Rezagadas no recolectadas",
		"tipo": "atomica",
		"alias": (
			"rezagadas no recolectadas", "rezagada no recolectada",
			"rezagos no recolectados", "rezago no recolectado",
		),
		"requisitos_sql": (("rezagadas_no_recolectadas",),),
		"aliases_salida": ("rezagadas_no_recolectadas",),
		"operacion_salida": "alias",
		"aditiva": True,
		"definicion": "Piezas estatus 200-206 recolectadas en el período y cargadas antes.",
	},
	"inconsistentes": {
		"etiqueta": "Inconsistentes",
		"tipo": "paraguas",
		"alias": ("inconsistentes", "inconsistente", "inconsistencias", "inconsistencia"),
		"componentes": (
			"inconsistentes_recolectadas",
			"inconsistentes_no_recolectadas",
		),
		"resolucion_por_defecto": "suma",
		"definicion": (
			"Suma de inconsistentes recolectadas e inconsistentes no recolectadas."
		),
		"aditiva": True,
	},
	"rezagadas": {
		"etiqueta": "Rezagadas",
		"tipo": "paraguas",
		"alias": ("rezagadas", "rezagada", "rezago", "rezagos"),
		"componentes": (
			"rezagadas_recolectadas",
			"rezagadas_no_recolectadas",
		),
		"resolucion_por_defecto": "suma",
		"definicion": (
			"Suma de rezagadas recolectadas y rezagadas no recolectadas."
		),
		"aditiva": True,
	},
	"efectividad": {
		"etiqueta": "Efectividad",
		"tipo": "atomica",
		"alias": (
			"efectividad", "rendimiento", "eficiencia",
			"tasa de recoleccion", "nivel de recoleccion",
		),
		"requisitos_sql": (("total",), ("recolectadas", "recuperadas")),
		"aliases_salida": (),
		"operacion_salida": "ratio",
		"numerador_salida": ("recolectadas", "recolectadas_inconsistentes"),
		"denominador_salida": ("total", "ingresadas", "piezas"),
		"aditiva": False,
		"definicion": "Recolectadas (A1+A2) sobre ingresadas; porcentaje.",
	},
	"precio_total": {
		"etiqueta": "Precio total",
		"tipo": "atomica",
		"alias": (
			"precio total", "valor total", "monto total", "precios", "valor",
			"valen", "cuanto valen", "cuanto cuesta", "cuanto cuestan",
			"monto", "importe", "suma",
		),
		"requisitos_sql": (("precios", "valor", "valor_pendientes"),),
		"aliases_salida": ("precios", "valor", "valor_pendientes"),
		"operacion_salida": "alias",
		"aditiva": True,
		"definicion": "Suma de preciovale.",
	},
	"precio_promedio": {
		"etiqueta": "Precio promedio",
		"tipo": "atomica",
		"alias": (
			"precio promedio", "costo promedio", "valor promedio",
			"precio medio", "promedio de precio",
		),
		"requisitos_sql": (("precio_promedio", "promedio"),),
		"aliases_salida": ("precio_promedio", "promedio"),
		"operacion_salida": "alias",
		"aditiva": False,
		"definicion": "Promedio de preciovale.",
	},
	"cohorte_ingresadas": {
		"etiqueta": "Cohorte ingresadas",
		"tipo": "atomica",
		"alias": ("cohorte ingresadas", "ingresadas de la cohorte"),
		"requisitos_sql": (("cohorte_ingresadas",),),
		"aliases_salida": ("cohorte_ingresadas",),
		"operacion_salida": "alias",
		"aditiva": True,
		"definicion": "Piezas ingresadas en la cohorte del período.",
	},
	"cohorte_recolectadas_en_periodo": {
		"etiqueta": "Cohorte recolectadas en periodo",
		"tipo": "atomica",
		"alias": (
			"cohorte recolectadas en periodo",
			"recolectadas en periodo de la cohorte",
		),
		"requisitos_sql": ((
			"cohorte_recolectadas_en_periodo",
			"cohorte_recolectadas_en_periodo_inconsistentes",
		),),
		"aliases_salida": (
			"cohorte_recolectadas_en_periodo",
			"cohorte_recolectadas_en_periodo_inconsistentes",
		),
		"operacion_salida": "suma_alias",
		"aditiva": True,
		"definicion": "Piezas de la cohorte recolectadas dentro del período (A1 + A2).",
	},
	"cohorte_recolectadas_acumuladas": {
		"etiqueta": "Cohorte recolectadas acumuladas",
		"tipo": "atomica",
		"alias": (
			"cohorte recolectadas acumuladas",
			"recolectadas acumuladas de la cohorte",
		),
		"requisitos_sql": (("cohorte_recolectadas_acumuladas",),),
		"aliases_salida": ("cohorte_recolectadas_acumuladas",),
		"operacion_salida": "alias",
		"aditiva": True,
		"definicion": "Piezas de la cohorte con estatus 100 recolectadas hasta la fecha de corte.",
	},
	"cohorte_pendientes": {
		"etiqueta": "Cohorte pendientes",
		"tipo": "atomica",
		"alias": ("cohorte pendientes", "pendientes de la cohorte"),
		"requisitos_sql": (("cohorte_pendientes",),),
		"aliases_salida": ("cohorte_pendientes",),
		"operacion_salida": "alias",
		"aditiva": True,
		"definicion": "Piezas de la cohorte sin estatus y sin fecha de recolección.",
	},
	"cohorte_no_recolectadas": {
		"etiqueta": "Cohorte no recolectadas",
		"tipo": "atomica",
		"alias": ("cohorte no recolectadas", "no recolectadas de la cohorte"),
		"requisitos_sql": (("cohorte_no_recolectadas",),),
		"aliases_salida": ("cohorte_no_recolectadas",),
		"operacion_salida": "alias",
		"aditiva": True,
		"definicion": "Piezas de la cohorte en estatus 200-206 al corte.",
	},
	"cohorte_no_recolectadas_posteriores": {
		"etiqueta": "Cohorte no recolectadas posteriores",
		"tipo": "atomica",
		"alias": (
			"cohorte no recolectadas posteriores",
			"no recolectadas posteriores de la cohorte",
		),
		"requisitos_sql": (("cohorte_no_recolectadas_posteriores",),),
		"aliases_salida": ("cohorte_no_recolectadas_posteriores",),
		"operacion_salida": "alias",
		"aditiva": True,
		"definicion": "Piezas de la cohorte en estatus 200-206 gestionadas después del período.",
	},
	"recuperadas_posteriores": {
		"etiqueta": "Recuperadas posteriores",
		"tipo": "atomica",
		"alias": (
			"recuperadas posteriores", "recolectadas posteriores",
			"rezagadas posteriores", "recolectadas despues",
			"recuperadas despues", "recoleccion posterior",
		),
		"requisitos_sql": (("recuperadas_posteriores",),),
		"aliases_salida": ("recuperadas_posteriores",),
		"operacion_salida": "alias",
		"aditiva": True,
		"definicion": "Piezas de la cohorte del período recolectadas después del período, hasta el corte.",
	},
	"faltante_inicial": {
		"etiqueta": "Faltante inicial",
		"tipo": "atomica",
		"alias": ("faltante inicial", "faltante del periodo", "piezas faltantes"),
		"requisitos_sql": (("faltante_inicial",),),
		"aliases_salida": ("faltante_inicial",),
		"operacion_salida": "alias",
		"aditiva": True,
		"definicion": "Piezas de la cohorte no recolectadas al cierre del período: ingresadas menos recolectadas.",
	},
	"faltante_restante": {
		"etiqueta": "Faltante restante",
		"tipo": "atomica",
		"alias": ("faltante restante", "faltante pendiente", "faltante al corte"),
		"requisitos_sql": (("faltante_restante",),),
		"aliases_salida": ("faltante_restante",),
		"operacion_salida": "alias",
		"aditiva": True,
		"definicion": "Faltante inicial menos piezas recuperadas después del período hasta el corte.",
	},
	"efectividad_madura": {
		"etiqueta": "Efectividad madura",
		"tipo": "atomica",
		"alias": (
			"efectividad madura", "tasa madura", "rendimiento maduro",
			"efectividad con rezago", "efectividad incluyendo recuperadas posteriores",
		),
		"requisitos_sql": (("efectividad_madura",),),
		"aliases_salida": ("efectividad_madura",),
		"operacion_salida": "alias",
		"aditiva": False,
		"definicion": "Porcentaje de la cohorte recolectada en el período más la recuperada después hasta el corte.",
	},
	"rezago_neto": {
		"etiqueta": "Rezago neto",
		"tipo": "atomica",
		"alias": ("rezago neto", "rezagadas netas", "rezago al corte"),
		"requisitos_sql": (("rezago_neto",),),
		"aliases_salida": ("rezago_neto",),
		"operacion_salida": "alias",
		"aditiva": True,
		"definicion": "Piezas de la cohorte que siguen pendientes o no recolectadas al corte.",
	},
}


def _sin_acentos(texto):
	return "".join(
		c for c in unicodedata.normalize("NFD", str(texto or ""))
		if unicodedata.category(c) != "Mn"
	).lower()


def _normalizar_etiqueta(texto):
	return " ".join(_sin_acentos(texto).split())


_ALIAS_A_ID = {}
for _id, _definicion in MEDIDAS.items():
	for _alias in _definicion.get("alias", ()):
		_ALIAS_A_ID.setdefault(_normalizar_etiqueta(_alias), _id)
_ALIASES_ORDENADOS = sorted(_ALIAS_A_ID, key=len, reverse=True)


def resolver_expresion(texto):
	"""Id canónico de una expresión de medida, o None si no se reconoce."""
	clave = _normalizar_etiqueta(texto)
	if not clave:
		return None
	clave = re.sub(
		r"^(?:(?:y|e|el|la|los|las|un|una)\s+)+", "", clave
	).strip(" .,;:()")
	if clave in _ALIAS_A_ID:
		return _ALIAS_A_ID[clave]
	for alias in _ALIASES_ORDENADOS:
		if clave == alias:
			return _ALIAS_A_ID[alias]
	return None


def definicion(expresion):
	"""Definición del catálogo o None."""
	return MEDIDAS.get(expresion)


def _limpiar_item(item):
	texto = " ".join(str(item or "").replace("\u00a0", " ").split())
	texto = texto.strip(" .,;:¿?¡!()")
	texto = re.sub(
		r"^(?:(?:y|e|el|la|los|las|un|una)\s+)+", "", texto, flags=re.IGNORECASE
	)
	return texto.strip()


def submedidas_de(expresion):
	"""Submedidas (entradas de proyección) de un término paraguas."""
	base = MEDIDAS.get(expresion) or {}
	if base.get("tipo") != "paraguas":
		return []
	salida = []
	for componente in base.get("componentes") or []:
		definicion_componente = MEDIDAS.get(componente)
		if not definicion_componente:
			continue
		salida.append(
			_entrada_proyeccion(definicion_componente.get("etiqueta") or componente, componente)
		)
	return salida


def _entrada_proyeccion(etiqueta, expresion):
	base = MEDIDAS.get(expresion) or {}
	entrada = {
		"etiqueta": etiqueta,
		"expresion": expresion,
		"tipo": base.get("tipo", "desconocida"),
		"resolucion": base.get("resolucion_por_defecto"),
		"componentes": list(base.get("componentes") or []),
		"definicion": base.get("definicion") or "",
		"aditiva": bool(base.get("aditiva")),
	}
	if base.get("tipo") == "paraguas":
		# Política explícita: un término paraguas se descompone en submedidas
		# detectables del catálogo; nunca se colapsa una variante en silencio.
		entrada["salida"] = "submedidas"
		entrada["submedidas"] = submedidas_de(expresion)
	else:
		entrada["salida"] = "columna"
		entrada["submedidas"] = []
	return entrada


def expandir_proyeccion(proyeccion):
	"""Columnas de salida del contrato: los paraguas se descomponen."""
	salida = []
	for entrada in proyeccion or []:
		if not isinstance(entrada, dict):
			continue
		submedidas = entrada.get("submedidas") or []
		if entrada.get("tipo") == "paraguas" and submedidas:
			for submedida in submedidas:
				salida.append(dict(submedida))
		else:
			salida.append(dict(entrada))
	return salida


def proyeccion_canonica(expresiones):
	"""Proyección implícita de una presentación (sin lista en la pregunta).

	Cada expresión del catálogo se convierte en una columna con su etiqueta
	canónica y la marca `canonica=True` para distinguirla de una lista pedida
	explícitamente por la persona.
	"""
	salida = []
	for expresion in expresiones or []:
		base = MEDIDAS.get(expresion)
		if not base:
			continue
		entrada = _entrada_proyeccion(base.get("etiqueta") or expresion, expresion)
		entrada["canonica"] = True
		salida.append(entrada)
	return salida


ALIASES_SOLO_RECOLECTADAS = frozenset(
	{
		"recolectadas",
		"recolectadas_inconsistentes",
		"recolectadas_periodo",
		"inconsistentes_recolectadas",
	}
)
ALIASES_SOLO_NO_RECOLECTADAS = frozenset(
	{
		"no_recolectadas",
		"no_recuperadas",
		"inconsistentes_no_recolectadas",
		"rezagadas_no_recolectadas",
	}
)


def _aliases_de_spec(spec):
	if not isinstance(spec, dict):
		return set()
	return {
		str(a.get("alias") or "").strip().lower()
		for a in spec.get("aggregations") or []
		if isinstance(a, dict) and str(a.get("alias") or "").strip()
	}


def es_spec_solo_recolectadas(spec):
	"""True si el spec mide únicamente la unión de recolectadas."""
	alias = _aliases_de_spec(spec)
	return (
		bool(alias)
		and alias <= ALIASES_SOLO_RECOLECTADAS
		and "recolectadas" in alias
	)


def es_spec_solo_no_recolectadas(spec):
	"""True si el spec mide únicamente las categorías de no recolectadas."""
	alias = _aliases_de_spec(spec)
	return (
		bool(alias)
		and alias <= ALIASES_SOLO_NO_RECOLECTADAS
		and bool(alias & {"no_recolectadas", "no_recuperadas"})
	)


ALIASES_EFECTIVIDAD = frozenset(
	{
		"total",
		"recolectadas",
		"recuperadas",
		"recolectadas_inconsistentes",
		"recolectadas_periodo",
		"inconsistentes_recolectadas",
		"rezagadas_recolectadas",
	}
)


def es_spec_efectividad(spec):
	"""True si el spec mide la tasa de efectividad (total + recolectadas).

	Un resumen con 10 medidas también trae `total` y `recolectadas`: no es una
	efectividad. Solo cuentan los alias de la fórmula (máximo 4).
	"""
	alias = _aliases_de_spec(spec)
	return (
		bool(alias)
		and len(alias) <= 4
		and {"total", "recolectadas"} <= alias
		and alias <= ALIASES_EFECTIVIDAD
	)


def es_spec_resumen(spec):
	"""True si el spec trae las medidas base del resumen de piezas."""
	alias = _aliases_de_spec(spec)
	return {
		"total",
		"recolectadas",
		"no_recolectadas",
		"pendientes",
	} <= alias


def _menciones_medida_umbrella(texto, sin_parentesis=False):
	"""Menciones explícitas de paraguas/submedidas, en orden de aparición."""
	texto_analisis = texto or ""
	if sin_parentesis:
		texto_analisis = re.sub(r"\([^()]*\)", " ", texto_analisis)
	normalizado = _sin_acentos(texto_analisis)
	ids = [
		identificador
		for identificador, definicion in MEDIDAS.items()
		if definicion.get("tipo") == "paraguas"
		or any(
			identificador in (otra.get("componentes") or [])
			for otra in MEDIDAS.values()
			if otra.get("tipo") == "paraguas"
		)
	]
	aliases = []
	for identificador in ids:
		for alias in (MEDIDAS.get(identificador) or {}).get("alias") or ():
			clave = _normalizar_etiqueta(alias)
			if clave:
				aliases.append((clave, identificador))
	aliases.sort(key=lambda par: len(par[0]), reverse=True)
	if not aliases:
		return []
	patron = re.compile(
		r"(?<![a-z0-9])(" + "|".join(re.escape(a) for a, _ in aliases) + r")(?![a-z0-9])"
	)
	mapa = dict(aliases)
	por_expresion = {}
	encontrados = []
	for m in patron.finditer(normalizado):
		expresion = mapa.get(m.group(1))
		if not expresion or expresion in por_expresion:
			continue
		etiqueta = _limpiar_item(m.group(0))
		entrada = _entrada_proyeccion(etiqueta, expresion)
		por_expresion[expresion] = entrada
		encontrados.append(entrada)
	return encontrados


def extraer_proyeccion(texto):
	"""Lee una lista explícita de medidas entre paréntesis, en orden.

	Ejemplo: "resumen por marca (ingresadas, recolectadas, no recolectadas,
	pendientes, inconsistentes y rezagadas)" → seis entradas con etiqueta
	original y expresión canónica; cada término paraguas trae sus `submedidas`.
	Si no hay una lista entre paréntesis válida, detecta menciones explícitas
	de términos paraguas/submedidas (p. ej. "inconsistentes y rezagadas por
	marca") para poder descomponerlas.
	"""
	if not isinstance(texto, str) or not texto:
		return []
	for contenido in re.findall(r"\(([^()]*)\)", texto):
		partes = re.split(r",|\s+(?:y|e)\s+", contenido, flags=re.IGNORECASE)
		items = [_limpiar_item(parte) for parte in partes]
		items = [item for item in items if item]
		if len(items) < 2:
			continue
		entradas = []
		for item in items:
			expresion = resolver_expresion(item)
			if not expresion:
				entradas = []
				break
			entradas.append(_entrada_proyeccion(item, expresion))
		if len(entradas) == len(items) and len(entradas) >= 2:
			return entradas
	return _menciones_medida_umbrella(texto)


def requisitos_spec(expresion):
	"""Grupos de alias SQL que deben existir para una expresión/proyección."""
	base = MEDIDAS.get(expresion)
	if not base:
		return []
	if base.get("tipo") == "paraguas":
		salida = []
		for componente in base.get("componentes") or []:
			for requisito in requisitos_spec(componente):
				if requisito not in salida:
					salida.append(requisito)
		return salida
	return [tuple(r) for r in base.get("requisitos_sql") or []]


def aliases_necesarios(expresion):
	"""Todos los alias SQL que la proyección necesita para esa expresión."""
	requisitos = requisitos_spec(expresion)
	if not requisitos:
		return []
	if MEDIDAS.get(expresion, {}).get("tipo") == "paraguas":
		salida = []
		for req in requisitos:
			for alias in req:
				if alias not in salida:
					salida.append(alias)
		return salida
	definicion_salida = MEDIDAS.get(expresion) or {}
	if definicion_salida.get("operacion_salida") == "suma_alias":
		return list(definicion_salida.get("aliases_salida") or [])
	return [req[0] if len(req) == 1 else req[0] for req in requisitos]


def valor_en_fila(entrada, valores):
	"""Valor de salida de una entrada de proyección para una fila del SQL.

	`valores` es un mapa alias_minúscula → valor de la fila cruda.
	"""
	expresion = entrada.get("expresion") if isinstance(entrada, dict) else entrada
	base = MEDIDAS.get(expresion)
	if not base:
		return None
	if base.get("tipo") == "paraguas":
		total = 0
		for componente in base.get("componentes") or []:
			valor = valor_en_fila(componente, valores)
			if isinstance(valor, (int, float)) and not isinstance(valor, bool):
				total += valor
			elif isinstance(valor, str):
				try:
					total += float(valor.replace(",", "").replace("%", "").replace("$", ""))
				except ValueError:
					pass
		return total
	operacion = base.get("operacion_salida") or "alias"
	if operacion == "suma_alias":
		total = 0
		for alias in base.get("aliases_salida") or []:
			valor = valores.get(alias)
			if isinstance(valor, (int, float)) and not isinstance(valor, bool):
				total += valor
		return total
	if operacion == "ratio":
		numerador = 0
		for alias in base.get("numerador_salida") or []:
			valor = valores.get(alias)
			if isinstance(valor, (int, float)) and not isinstance(valor, bool):
				numerador += valor
		denominador = 0
		for alias in base.get("denominador_salida") or []:
			valor = valores.get(alias)
			if isinstance(valor, (int, float)) and not isinstance(valor, bool) and valor:
				denominador = valor
				break
		if not denominador:
			return "0.0%"
		return f"{100.0 * numerador / denominador:.1f}%"
	for alias in base.get("aliases_salida") or []:
		if alias in valores:
			return valores[alias]
	return 0


def supuestos_de_proyeccion(proyeccion):
	"""Supuestos legibles de las resoluciones paraguas aplicadas."""
	supuestos = []
	for entrada in proyeccion or []:
		if not isinstance(entrada, dict):
			continue
		if entrada.get("tipo") == "paraguas":
			componentes = entrada.get("componentes") or []
			submedidas = entrada.get("submedidas") or []
			if componentes:
				etiquetas = [
					str(s.get("etiqueta") or s.get("expresion"))
					for s in submedidas
					if isinstance(s, dict)
				] or [str(c).replace("_", " ") for c in componentes]
				supuestos.append(
					f"«{entrada.get('etiqueta') or entrada.get('expresion')}» se "
					"descompone en "
					+ ", ".join(etiquetas)
					+ " (suma de sus submedidas)."
				)
	return supuestos
