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

from fc_molduplastic_frappe_ia.molduplastic_ia.modelo_semantico import (
	MEDIDAS,
	VERSION_METODOLOGIA,
	definicion_tecnica as _definicion_tecnica,
	definicion_usuario as _definicion_usuario,
)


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


def _construir_frases_medida():
	"""Frases del catálogo (clave, etiqueta y alias) para leer texto libre."""
	mapa = {}
	for clave, base in MEDIDAS.items():
		frases = [clave, base.get("etiqueta")]
		frases.extend(base.get("alias") or ())
		for frase in frases:
			norm = _normalizar_etiqueta(frase)
			if norm and norm not in mapa:
				mapa[norm] = clave
	return tuple(sorted(mapa.items(), key=lambda par: len(par[0]), reverse=True))


_FRASES_MEDIDA = _construir_frases_medida()
_MAPA_FRASE_MEDIDA = dict(_FRASES_MEDIDA)
_RE_FRASES_MEDIDA = re.compile(
	r"(?<![a-z0-9])("
	+ "|".join(re.escape(frase) for frase, _ in _FRASES_MEDIDA)
	+ r")(?![a-z0-9])"
)


def resolver_en_texto(texto):
	"""Clave canónica de la medida mencionada en texto libre, o None.

	Usa todas las claves, etiquetas y alias declarados en `MEDIDAS`; la frase
	más larga gana (p. ej. «no recolectadas» sobre «recolectadas», y la medida
	paraguas «rezagadas» aunque no tenga una regla morfológica propia). No
	depende de listas de frases paralelas ni de un orden de preguntas.
	"""
	norm = _normalizar_etiqueta(texto)
	if not norm:
		return None
	mejor = None
	mejor_largo = 0
	for coincidencia in _RE_FRASES_MEDIDA.finditer(norm):
		frase = coincidencia.group(1)
		clave = _MAPA_FRASE_MEDIDA.get(frase)
		if clave and len(frase) > mejor_largo:
			mejor, mejor_largo = clave, len(frase)
	return mejor


def resolver_expresion(texto):
	"""Id canónico de una expresión de medida, o None si no se reconoce."""
	clave = _normalizar_etiqueta(texto)
	if not clave:
		return None
	if clave in MEDIDAS:
		return clave
	clave = re.sub(
		r"^(?:(?:y|e|el|la|los|las|un|una)\s+)+", "", clave
	).strip(" .,;:()")
	if clave in _ALIAS_A_ID:
		return _ALIAS_A_ID[clave]
	for alias in _ALIASES_ORDENADOS:
		if clave == alias:
			return _ALIAS_A_ID[alias]
	return None


def canonizar_lista(expresiones):
	"""Lista ordenada y sin duplicados de medidas canónicas del catálogo.

	Es la representación tipada de una enumeración de medidas pedidas por la
	persona: conserva el orden de su enunciado y solo admite claves declaradas
	en `MEDIDAS` (los alias como «total» o «piezas» se resuelven a su medida).
	"""
	salida = []
	for expresion in expresiones or []:
		crudo = str(expresion or "").strip()
		if not crudo:
			continue
		canonica = resolver_expresion(crudo)
		if not canonica and crudo.lower() == "total":
			canonica = "ingresadas"
		if canonica and canonica not in salida:
			salida.append(canonica)
	return salida


def definicion(expresion):
	"""Definición del catálogo o None."""
	return MEDIDAS.get(expresion)


def _clave_medida(expresion):
	clave = str(expresion or "").strip().lower()
	if clave in MEDIDAS:
		return clave
	return resolver_expresion(expresion) or clave


def definicion_tecnica(expresion):
	"""Definición técnica de la medida (contrato, metodología, auditoría)."""
	return _definicion_tecnica(_clave_medida(expresion))


def definicion_usuario(expresion):
	"""Definición en lenguaje llano de la medida para respuestas al usuario."""
	return _definicion_usuario(_clave_medida(expresion))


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


_RE_COMANDO_ADITIVO = re.compile(
	r"^(?:y\s+)?(?:agrega(?:me|le|lo)?|anade(?:me|le|lo)?|suma(?:me|le|lo)?|"
	r"sumale|incluye(?:me)?|incorpora(?:me)?)\b"
)
_RE_COLUMNA_SALIDA = re.compile(r"\b(?:columna|columnas|campo|campos)\b")
_RE_DESCRIPTOR_MEDIDA = re.compile(
	r"\b(?:numero|numero de|cantidad|conteo|cuenta|total|suma|promedio|"
	r"porcentaje|promedio|tasa|indice|nivel|medida)\b"
)


def medidas_en_comando_aditivo(texto):
	"""Medidas canónicas que pide un ajuste aditivo («agrega el número de piezas»).

	Devuelve una lista vacía si el texto no empieza con un verbo aditivo, si
	pide una columna/campo de salida, o si la frase no contiene una medida
	reconocible (así «agrega el nombre de las piezas» no se confunde con una
	medida). Usa la metadata de `MEDIDAS` y conserva la variante `piezas` para
	los conteos de piezas.
	"""
	norm = _normalizar_etiqueta(texto)
	m = _RE_COMANDO_ADITIVO.match(norm)
	if not m:
		return []
	resto = norm[m.end():].strip()
	if not resto or _RE_COLUMNA_SALIDA.search(resto):
		return []
	segmentos = [
		re.sub(r"^(?:el|la|los|las|un|una|del|de)\s+", "", seg.strip())
		for seg in re.split(r"\s*(?:,|\by\b|\be\b)\s*", resto)
	]
	segmentos = [s for s in segmentos if s]
	if not segmentos:
		return []
	descriptor = bool(_RE_DESCRIPTOR_MEDIDA.search(resto))
	resueltos = []
	for seg in segmentos:
		if descriptor:
			clave = resolver_en_texto(seg)
		else:
			clave = resolver_expresion(seg)
		if clave:
			resueltos.append((seg, clave))
	if not resueltos:
		return []
	# Si no hay descriptor («agrega el nombre de las piezas»), exigir que el
	# segmento completo sea una expresión de medida, no una frase con un campo.
	if not descriptor and any(
		len(seg.split()) > 3 for seg in segmentos
	):
		return []
	salida = []
	for seg, clave in resueltos:
		if clave == "ingresadas" and re.search(r"\bpiezas?\b", seg):
			clave = "piezas"
		if clave not in salida:
			salida.append(clave)
	return salida
