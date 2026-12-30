"""Solicitudes de completitud de grupos de catálogo con valor 0 (puro).

Detecta estructuralmente dos intenciones conversacionales:

- pedir que se incluyan (o se excluyan) los grupos sin datos con valor 0:
  «muestra también los valores en 0», «incluye los grupos en cero»,
  «todos los tipos aunque den 0», «quita los valores en 0»;
- preguntar si los grupos que no aparecen equivalen a 0:
  «¿los otros grupos dan 0?».

También completa filas de resultado con el producto de dominios de catálogo,
dejando las medidas en 0 para los grupos ausentes. Módulo puro: no importa
Frappe ni consulta la base.
"""

import re
import unicodedata

from fc_molduplastic_frappe_ia.molduplastic_ia import modelo_semantico as _modelo

VERSION_COMPLETITUD = "2026-12-30.1"

_CONFIG = getattr(_modelo, "COMPLETITUD_GRUPOS", {}) or {}
_DIMENSIONES = dict(_CONFIG.get("dimensiones") or {})
_VERBOS_INCLUSION = frozenset(_CONFIG.get("verbos_inclusion") or ())
_VERBOS_EXCLUSION = frozenset(_CONFIG.get("verbos_exclusion") or ())
_TERMINOS_CERO = tuple(_CONFIG.get("terminos_cero") or ())
_TERMINOS_EXCLUSION = tuple(_CONFIG.get("terminos_exclusion") or ())
_PALABRAS_GRUPO = frozenset(_CONFIG.get("palabras_grupo") or ())
_PALABRAS_RELLENO = frozenset(_CONFIG.get("palabras_relleno") or ())
_MARCADORES_COLA = tuple(_CONFIG.get("marcadores_cola") or ())
_PREGUNTAS = frozenset({
	"que", "cual", "cuales", "cuanto", "cuanta", "cuantos", "cuantas",
	"como", "porque", "acaso", "sera", "seran", "dan", "da", "son",
})


def _plano(texto):
	return " ".join(
		"".join(
			c for c in unicodedata.normalize("NFD", str(texto or ""))
			if unicodedata.category(c) != "Mn"
		).lower().split()
	)


def _palabras(texto):
	return re.findall(r"[a-z0-9]+", _plano(texto))


def _contiene_termino(texto, termino):
	termino = _plano(termino)
	if not termino:
		return False
	if re.fullmatch(r"[a-z0-9]+", termino):
		return bool(re.search(r"(?<![a-z0-9])" + re.escape(termino) + r"(?![a-z0-9])", texto))
	return bool(re.search(r"(?<![a-z0-9])" + re.escape(termino) + r"(?![a-z0-9])", texto))


def vocabulario_completitud():
	"""Palabras propias del pedido de completitud (no son términos desconocidos)."""
	palabras = set()
	for grupo in (
		_VERBOS_INCLUSION, _VERBOS_EXCLUSION, _PALABRAS_GRUPO, _PALABRAS_RELLENO,
	):
		palabras.update(str(p) for p in grupo)
	for termino in (*_TERMINOS_CERO, *_TERMINOS_EXCLUSION):
		palabras.update(_palabras(termino))
	for cfg in _DIMENSIONES.values():
		pass
	return palabras


def dimensiones_completables():
	return dict(_DIMENSIONES)


def _es_interrogativa(pregunta, texto, palabras):
	if "?" in str(pregunta or ""):
		return True
	return bool(palabras and palabras[0] in _PREGUNTAS)


def analizar_solicitud(pregunta):
	"""Analiza la frase y devuelve la solicitud de ceros o None."""
	original = str(pregunta or "")
	texto = _plano(original)
	palabras = _palabras(original)
	if not palabras:
		return None
	set_palabras = set(palabras)
	interrogativa = _es_interrogativa(original, texto, palabras)
	tiene_cero = "0" in set_palabras or any(
		_contiene_termino(texto, termino) for termino in _TERMINOS_CERO
	)
	tiene_grupo = bool(set_palabras & _PALABRAS_GRUPO)
	tiene_inclusion = bool(set_palabras & _VERBOS_INCLUSION)
	tiene_exclusion = bool(set_palabras & _VERBOS_EXCLUSION)
	exclusion_explicita = any(
		_contiene_termino(texto, termino) for termino in _TERMINOS_EXCLUSION
	)
	if exclusion_explicita or (tiene_exclusion and tiene_cero):
		return {"accion": False, "tipo": "excluir_grupos_sin_datos", "aislada": True}
	if not tiene_cero:
		return None
	if tiene_inclusion:
		return {
			"accion": True,
			"tipo": "incluir_grupos_sin_datos",
			"aislada": _instruccion_aislada(texto, palabras),
		}
	# Una frase nominal sin verbo («también los valores en 0») se acepta como
	# ajuste si no es una pregunta; una pregunta sin verbo («¿los otros grupos
	# dan 0?») es consulta, no una orden de cambio.
	aislada = _instruccion_aislada(texto, palabras)
	if (not interrogativa and tiene_grupo) or (interrogativa and not aislada):
		return {
			"accion": True,
			"tipo": "incluir_grupos_sin_datos",
			"aislada": aislada,
		}
	if not interrogativa and tiene_cero and len(palabras) <= 4:
		return {
			"accion": True,
			"tipo": "incluir_grupos_sin_datos",
			"aislada": True,
		}
	return None


def detectar_solicitud_ceros(pregunta):
	"""True=incluir grupos en 0, False=excluirlos, None=sin solicitud."""
	analisis = analizar_solicitud(pregunta)
	if not analisis:
		return None
	return bool(analisis.get("accion"))


def _instruccion_aislada(texto, palabras):
	"""True si la frase es solo una instrucción de completitud, sin consulta propia."""
	vocabulario_pedido = set()
	for termino in (*_TERMINOS_CERO, *_TERMINOS_EXCLUSION):
		vocabulario_pedido.update(_palabras(termino))
	contenido = [
		p for p in palabras
		if p not in _PALABRAS_RELLENO
		and p not in _VERBOS_INCLUSION
		and p not in _VERBOS_EXCLUSION
		and p not in _PALABRAS_GRUPO
		and p not in vocabulario_pedido
	]
	return not contenido


def es_instruccion_aislada(pregunta):
	analisis = analizar_solicitud(pregunta)
	return bool(analisis and analisis.get("aislada"))


def pregunta_sobre_grupos_faltantes(pregunta):
	"""True si pregunta si los grupos ausentes / «otros» valen 0 o faltan."""
	original = str(pregunta or "")
	texto = _plano(original)
	palabras = _palabras(original)
	if not palabras or not _es_interrogativa(original, texto, palabras):
		return False
	set_palabras = set(palabras)
	tiene_cero = "0" in set_palabras or any(
		_contiene_termino(texto, termino) for termino in _TERMINOS_CERO
	)
	senales_grupo = bool(set_palabras & _PALABRAS_GRUPO) or bool(
		set_palabras & {"otros", "otras", "otro", "otra", "demas", "restantes", "faltan"}
	)
	senales_ausencia = bool(
		set_palabras & {"otros", "otras", "otro", "otra", "demas", "restantes", "faltan"}
	) or any(
		_contiene_termino(texto, t)
		for t in ("no aparecen", "no salen", "faltantes", "faltante", "sin datos")
	)
	return bool(senales_grupo and (tiene_cero or senales_ausencia))


def _norm_clave(valor):
	return _plano(valor)


def _clave_grupo(fila, indices):
	return tuple(_norm_clave(fila[i]) if i < len(fila) else "" for i in indices)


def _producto_dominios(dominios):
	resultado = [()]
	for dominio in dominios:
		resultado = [base + (valor,) for base in resultado for valor in dominio]
	return resultado


def _indice_orden(columnas, group_by, order_by):
	if not isinstance(order_by, (list, tuple)):
		return None
	indices = {str(c).lower(): i for i, c in enumerate(columnas)}
	dimensiones = {str(g).lower() for g in group_by or []}
	for item in order_by:
		if not isinstance(item, dict):
			continue
		campo = str(item.get("field") or "").lower()
		if campo in indices:
			return (
				indices[campo],
				str(item.get("dir") or "desc").lower() != "asc",
				campo in dimensiones,
			)
	return None


def _clave_orden(fila, idx, es_dimension):
	valor = fila[idx] if idx < len(fila) else None
	if es_dimension:
		return (_norm_clave(valor),)
	if isinstance(valor, (int, float)) and not isinstance(valor, bool):
		return (0, float(valor))
	try:
		return (0, float(str(valor).replace(",", "").replace("%", "").replace("$", "")))
	except (TypeError, ValueError):
		return (1, _norm_clave(valor))


def _insertar_respetando_orden(existentes, nuevas, columnas, group_by, order_by):
	if not nuevas:
		return existentes
	info = _indice_orden(columnas, group_by, order_by)
	if not info:
		return existentes + nuevas
	idx, desc, es_dimension = info
	# Ordena entre sí las filas nuevas por el criterio pedido.
	nuevas = sorted(
		nuevas,
		key=lambda f: _clave_orden(f, idx, es_dimension),
		reverse=desc,
	)
	salida = list(existentes)
	for nueva in nuevas:
		clave_nueva = _clave_orden(nueva, idx, es_dimension)
		pos = len(salida)
		for i, fila in enumerate(salida):
			clave_fila = _clave_orden(fila, idx, es_dimension)
			antes = clave_nueva > clave_fila if desc else clave_nueva < clave_fila
			if antes:
				pos = i
				break
		salida.insert(pos, nueva)
	return salida


def completar_filas(filas, columnas, group_by, dominios, order_by=None, max_grupos=None):
	"""Agrega las combinaciones de catálogo ausentes con todas las medidas en 0."""
	columnas = list(columnas or [])
	group_by = [str(g) for g in (group_by or [])]
	if not group_by or not columnas:
		return list(filas or [])
	max_grupos = int(max_grupos or _CONFIG.get("max_grupos") or 200)
	dominios = [list(dominios.get(g) or []) for g in group_by]
	if any(not dominio for dominio in dominios):
		return list(filas or [])
	combinaciones = _producto_dominios(dominios)
	if len(combinaciones) > max_grupos:
		return list(filas or [])
	indices_dim = []
	lower_cols = [str(c).lower() for c in columnas]
	for g in group_by:
		if g.lower() not in lower_cols:
			return list(filas or [])
		indices_dim.append(lower_cols.index(g.lower()))
	existentes_filas = [list(fila) for fila in (filas or [])]
	existentes = {_clave_grupo(fila, indices_dim) for fila in existentes_filas}
	nuevas = []
	for combinacion in combinaciones:
		clave = tuple(_norm_clave(v) for v in combinacion)
		if clave in existentes:
			continue
		existentes.add(clave)
		nueva = [0] * len(columnas)
		for idx, valor in zip(indices_dim, combinacion):
			nueva[idx] = valor
		nuevas.append(nueva)
	return _insertar_respetando_orden(
		existentes_filas, nuevas, columnas, group_by, order_by
	)


def texto_sin_solicitud(pregunta):
	"""Devuelve la pregunta sin la cola de completitud, para descomponerla.

	No se usa para decidir si el turno es seguimiento (eso lo hace el análisis
	completo): solo evita que la instrucción «incluyendo los ceros» se confunda
	con un filtro o un término desconocido al construir el Query Spec.
	"""
	original = str(pregunta or "")
	if not analizar_solicitud(original):
		return original
	if es_instruccion_aislada(original):
		return ""
	texto = _plano(original)
	for marcador in _MARCADORES_COLA:
		patron = r"(?<![a-z0-9])" + re.escape(marcador) + r"(?![a-z0-9])"
		m = re.search(patron, texto)
		if m and m.start() > 0:
			return texto[: m.start()].strip()
	# Si la instrucción no está en una cola reconocible, se quitan solo los
	# términos de cero y sus verbos de inclusión del final.
	palabras = _palabras(texto)
	while palabras and (
		palabras[-1] in _VERBOS_INCLUSION
		or palabras[-1] in _VERBOS_EXCLUSION
		or palabras[-1] in _PALABRAS_RELLENO
		or palabras[-1] in ("cero", "ceros", "0", "vacio", "vacios", "vacia", "vacias")
	):
		palabras.pop()
	return " ".join(palabras)


def resumen(analisis):
	if not isinstance(analisis, dict):
		return {}
	return {
		"accion": analisis.get("accion"),
		"tipo": analisis.get("tipo") or "",
		"aislada": bool(analisis.get("aislada")),
	}
