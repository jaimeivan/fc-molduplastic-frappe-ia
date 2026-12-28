"""Recuperador semántico de metadatos para el prompt (Fase 3).

Dado el texto de una pregunta, devuelve solo el contexto del modelo semántico
que resulta relevante:

- métricas canónicas y su definición,
- dimensiones y campos reales,
- valores de catálogo probables (si el llamador entrega el catálogo),
- sinónimos y variantes morfológicas que coincidieron,
- ejemplos aprobados parecidos.

La búsqueda es léxica y determinista: alias declarados en
`modelo_semantico.py`, patrones de `morfologia.py` y coincidencia de frases
normalizadas (sin acentos, minúsculas). No consulta la base ni ejecuta SQL.
La validación final siempre se hace contra el catálogo completo en
`validate_spec.py`; este módulo solo reduce el ruido del prompt.

Módulo puro: no importa Frappe.
"""

import re
import unicodedata
from difflib import SequenceMatcher
from functools import lru_cache

from fc_molduplastic_frappe_ia.molduplastic_ia import modelo_semantico as _modelo
from fc_molduplastic_frappe_ia.molduplastic_ia import reglas as _reglas

VERSION_RECUPERADOR = "2026-12-24.1"

MAX_METRICAS = 6
MAX_DIMENSIONES = 6
MAX_VALORES = 10
MAX_EJEMPLOS = 5
MAX_SINONIMOS = 16

_STOPWORDS = {
	"a", "al", "algo", "algun", "alguna", "algunas", "algunos", "ante", "bajo",
	"cada", "como", "con", "contra", "cual", "cuales", "cuando", "de", "del",
	"desde", "donde", "dos", "e", "el", "ella", "ellas", "ellos", "en", "entre",
	"era", "es", "esa", "esas", "ese", "eso", "esos", "esta", "estan", "estas",
	"este", "esto", "estos", "fue", "ha", "hasta", "hay", "la", "las", "le",
	"les", "lo", "los", "mas", "me", "mi", "mis", "mucho", "muy", "no", "nos",
	"o", "para", "pero", "por", "que", "quien", "se", "sin", "sobre", "son",
	"su", "sus", "tambien", "te", "tiene", "tienen", "todo", "todos", "tu",
	"un", "una", "unas", "unos", "y", "ya", "yo",
}

_MAPEO_PATRON_METRICA = {
	"piezas": "ingresadas",
	"total": "ingresadas",
}


def normalizar(texto):
	"""Minúsculas, sin acentos y con espacios colapsados."""
	plano = "".join(
		c for c in unicodedata.normalize("NFD", str(texto or ""))
		if unicodedata.category(c) != "Mn"
	).lower()
	return " ".join(plano.split())


def _tokens(texto):
	return [
		t for t in re.findall(r"[a-z0-9]+", normalizar(texto))
		if len(t) >= 2 and t not in _STOPWORDS
	]


@lru_cache(maxsize=512)
def _compilar_patron(patron):
	try:
		return re.compile(patron, re.IGNORECASE)
	except re.error:
		return None


@lru_cache(maxsize=256)
def _indice_morfologico():
	"""Patrones compilados por métrica canónica del modelo semántico."""
	indice = {}
	for nombre, patron in _modelo.PATRON_POR_MEDIDA.items():
		compilado = _compilar_patron(patron)
		if compilado is None:
			continue
		destino = _MAPEO_PATRON_METRICA.get(nombre, nombre)
		indice.setdefault(destino, []).append(compilado)
	return indice


@lru_cache(maxsize=256)
def _alias_metricas():
	"""[(alias_normalizado, métrica)] ordenado de frase más larga a más corta."""
	pares = []
	for nombre, datos in _modelo.MEDIDAS.items():
		etiqueta = normalizar(datos.get("etiqueta") or "")
		if etiqueta:
			pares.append((etiqueta, nombre, "etiqueta"))
		for alias in datos.get("alias") or ():
			clave = normalizar(alias)
			if len(clave) >= 3:
				pares.append((clave, nombre, "alias"))
	for nombre in _modelo.PATRON_POR_MEDIDA:
		destino = _MAPEO_PATRON_METRICA.get(nombre, nombre)
		clave = normalizar(nombre.replace("_", " "))
		if len(clave) >= 3:
			pares.append((clave, destino, "clave"))
	vistos, salida = set(), []
	for clave, nombre, origen in sorted(
		pares, key=lambda p: (len(p[0]), p[0]), reverse=True
	):
		if (clave, nombre) in vistos:
			continue
		vistos.add((clave, nombre))
		salida.append((clave, nombre, origen))
	return tuple(salida)


@lru_cache(maxsize=64)
def _frases_dimension():
	"""[(frase_normalizada, concepto, campo)] ordenado por longitud."""
	vistos, salida = set(), []
	for frase, concepto in _modelo.DIMENSIONES_TEXTO:
		clave = normalizar(frase)
		campo = _modelo.CONCEPTO_A_CAMPO.get(concepto) or concepto
		if not clave or (clave, concepto) in vistos:
			continue
		vistos.add((clave, concepto))
		salida.append((clave, concepto, campo))
	salida.sort(key=lambda item: (len(item[0]), item[0]), reverse=True)
	return tuple(salida)


def _coincide_frase(texto_espaciado, clave):
	if not clave:
		return False
	patron = r"(?<![a-z0-9])" + re.escape(clave) + r"(?![a-z0-9])"
	return bool(re.search(patron, texto_espaciado))


def _coincide_patron(patron, texto):
	try:
		return bool(patron.search(texto))
	except Exception:
		return False


def _valores_catalogo_normalizados(valores_catalogo):
	if not isinstance(valores_catalogo, dict):
		return ()
	salida = []
	for campo, valores in valores_catalogo.items():
		if not campo:
			continue
		nombre_campo = str(campo).strip()
		if isinstance(valores, dict):
			iterables = list(valores.keys())
		elif isinstance(valores, (list, tuple, set)):
			iterables = list(valores)
		else:
			iterables = []
		for valor in iterables:
			if valor is None:
				continue
			texto = str(valor).strip()
			if not texto:
				continue
			salida.append((nombre_campo, texto, normalizar(texto)))
	return tuple(salida)


def _valores_probables(texto, valores_catalogo, max_valores=MAX_VALORES):
	"""Valores de catálogo que aparecen en la pregunta (coincidencia léxica)."""
	normalizados = _valores_catalogo_normalizados(valores_catalogo)
	if not normalizados:
		return []
	espaciado = f" {texto} "
	tokens_texto = set(_tokens(texto))
	encontrados = []
	genericos = _reglas.palabras_genericas_valor()
	for campo, valor, clave in normalizados:
		if len(clave) < 2:
			continue
		partes = clave.split()
		if len(partes) == 1:
			if partes[0] not in tokens_texto:
				continue
		elif f" {clave} " not in espaciado:
			continue
		palabras = [p for p in clave.split() if len(p) >= 3]
		if palabras and all(p in _STOPWORDS for p in palabras):
			continue
		if clave.upper() in genericos:
			continue
		score = 10 + min(len(partes), 4)
		if campo in ("id_plaza", "estadolocalidad", "taller_asignado"):
			score += 1
		# Un valor que coincide con una palabra suelta no debe competir por
		# delante de una frase completa.
		if len(partes) > 1:
			score += 3
		encontrados.append(
			{
				"campo": campo,
				"valor": valor,
				"score": score,
				"motivo": "coincidencia léxica en el catálogo",
			}
		)
	encontrados.sort(
		key=lambda item: (-item["score"], -len(item["valor"]), item["campo"], item["valor"])
	)
	vistos, salida = set(), []
	for item in encontrados:
		clave = (item["campo"], normalizar(item["valor"]))
		if clave in vistos:
			continue
		vistos.add(clave)
		salida.append(item)
		if len(salida) >= max_valores:
			break
	return salida


def _metricas_relevantes(texto, tokens_texto, max_metricas=MAX_METRICAS):
	espaciado = f" {texto} "
	conocidos = set(_modelo.MEDIDAS)
	coincidencias = {}
	sinonimos = []

	for alias, nombre, origen in _alias_metricas():
		if nombre not in conocidos:
			continue
		if not _coincide_frase(espaciado, alias):
			continue
		score = 10 if origen == "alias" else 8
		if " " in alias:
			score += 4
		registro = coincidencias.setdefault(
			nombre, {"score": 0, "terminos": [], "origenes": set()}
		)
		registro["score"] = max(registro["score"], score)
		if alias not in registro["terminos"]:
			registro["terminos"].append(alias)
		registro["origenes"].add(origen)
		if origen == "alias" and alias != normalizar(nombre):
			sinonimos.append(
				{
					"termino": alias,
					"destino": nombre,
					"tipo": "metrica",
					"origen": "modelo_semantico",
				}
			)

	for nombre, patrones in _indice_morfologico().items():
		if nombre not in conocidos:
			continue
		if any(_coincide_patron(p, texto) for p in patrones):
			registro = coincidencias.setdefault(
				nombre, {"score": 0, "terminos": [], "origenes": set()}
			)
			registro["score"] = max(registro["score"], 6)
			registro["origenes"].add("morfologia")

	# Coincidencia laxa con alias de una sola palabra (erratas o plurales no
	# listados): solo si no hubo coincidencia exacta para esa métrica.
	for alias, nombre, _origen in _alias_metricas():
		if nombre not in conocidos or nombre in coincidencias or " " in alias:
			continue
		if len(alias) < 5:
			continue
		for token in tokens_texto:
			if len(token) < 4:
				continue
			if SequenceMatcher(None, token, alias).ratio() >= 0.86:
				registro = coincidencias.setdefault(
					nombre, {"score": 0, "terminos": [], "origenes": set()}
				)
				registro["score"] = max(registro["score"], 4)
				registro["terminos"].append(alias)
				registro["origenes"].add("aproximado")
				sinonimos.append(
					{
						"termino": token,
						"destino": nombre,
						"tipo": "metrica",
						"origen": "aproximado",
					}
				)
				break

	# Términos de la definición: desempate suave entre métricas ya detectadas.
	for nombre, registro in coincidencias.items():
		definicion = _modelo.MEDIDAS.get(nombre, {}).get("definicion") or ""
		comunes = set(_tokens(definicion)) & tokens_texto
		registro["score"] += min(len(comunes), 3)
		registro["terminos"] = sorted(set(registro["terminos"]), key=lambda t: (-len(t), t))[:6]
		registro["origenes"] = sorted(registro["origenes"])

	salida = []
	for nombre, registro in sorted(
		coincidencias.items(),
		key=lambda item: (-item[1]["score"], -len(item[0]), item[0]),
	):
		datos = _modelo.MEDIDAS.get(nombre) or {}
		salida.append(
			{
				"nombre": nombre,
				"etiqueta": datos.get("etiqueta") or nombre,
				"definicion": datos.get("definicion") or "",
				"score": registro["score"],
				"coincidencias": registro["terminos"],
				"origenes": registro["origenes"],
			}
		)
		if len(salida) >= max_metricas:
			break
	return salida, sinonimos


def _dimensiones_relevantes(texto, max_dimensiones=MAX_DIMENSIONES):
	espaciado = f" {texto} "
	registro = {}
	sinonimos = []
	for frase, concepto, campo in _frases_dimension():
		if not _coincide_frase(espaciado, frase):
			continue
		clave = (concepto, campo)
		item = registro.setdefault(
			clave,
			{
				"concepto": concepto,
				"campo": campo,
				"etiqueta": frase,
				"score": 0,
				"coincidencias": [],
			},
		)
		score = 8 + min(len(frase.split()), 3) * 2
		item["score"] = max(item["score"], score)
		if frase not in item["coincidencias"]:
			item["coincidencias"].append(frase)
		if frase != concepto.replace("_", " "):
			sinonimos.append(
				{
					"termino": frase,
					"destino": campo,
					"concepto": concepto,
					"tipo": "dimension",
					"origen": "modelo_semantico",
				}
			)
	salida = sorted(
		registro.values(),
		key=lambda item: (-item["score"], -len(item["campo"]), item["campo"]),
	)
	for item in salida[:max_dimensiones]:
		item["coincidencias"] = sorted(
			set(item["coincidencias"]), key=lambda t: (-len(t), t)
		)[:5]
	return salida[:max_dimensiones], sinonimos


@lru_cache(maxsize=512)
def _ejemplos_base():
	"""Lista aplanada de ejemplos aprobados del modelo."""
	ejemplos = []
	for medida, preguntas in _modelo.EJEMPLOS_SEMANTICOS.items():
		for pregunta in preguntas or ():
			ejemplos.append((medida, pregunta))
	return tuple(ejemplos)


def _ejemplos_similares(texto, metricas, tokens_texto, max_ejemplos=MAX_EJEMPLOS):
	metricas_nombres = {m["nombre"] for m in metricas or []}
	salida = []
	for medida, ejemplo in _ejemplos_base():
		tokens_ej = set(_tokens(ejemplo))
		if not tokens_ej:
			continue
		comunes = tokens_texto & tokens_ej
		if not comunes and medida not in metricas_nombres:
			continue
		jaccard = len(comunes) / max(1, len(tokens_texto | tokens_ej))
		score = int(round(jaccard * 100))
		if medida in metricas_nombres:
			score += 25
		# Secuencia general para captar paráfrasis cortas.
		score += int(SequenceMatcher(None, texto, normalizar(ejemplo)).ratio() * 15)
		salida.append(
			{
				"medida": medida,
				"pregunta": ejemplo,
				"score": score,
				"coincide_medida": medida in metricas_nombres,
				"terminos": sorted(comunes)[:5],
			}
		)
	salida.sort(
		key=lambda item: (-item["score"], -int(item["coincide_medida"]), item["medida"], item["pregunta"])
	)
	# Primero los ejemplos que coinciden con la medida detectada; después los
	# puramente léxicos, para no tapar la definición canónica con ruido.
	prioritarios = [e for e in salida if e["coincide_medida"]]
	resto = [e for e in salida if not e["coincide_medida"]]
	ordenados = prioritarios + resto
	vistos = set()
	res = []
	for item in ordenados:
		clave = normalizar(item["pregunta"])
		if clave in vistos:
			continue
		vistos.add(clave)
		res.append(item)
		if len(res) >= max_ejemplos:
			break
	return res


def _dimensiones_de_contexto(contexto_previo):
	if not isinstance(contexto_previo, dict):
		return []
	dimensiones = []
	for fuente in (
		contexto_previo.get("dimensiones"),
		(contexto_previo.get("spec") or {}).get("group_by")
		if isinstance(contexto_previo.get("spec"), dict)
		else [],
	):
		if isinstance(fuente, list):
			for item in fuente:
				texto = str(item or "").strip()
				if texto and texto not in dimensiones:
					dimensiones.append(texto)
	return dimensiones[:3]


def recuperar(
	pregunta,
	valores_catalogo=None,
	contexto_previo=None,
	max_metricas=MAX_METRICAS,
	max_dimensiones=MAX_DIMENSIONES,
	max_valores=MAX_VALORES,
	max_ejemplos=MAX_EJEMPLOS,
):
	"""Recupera el contexto semántico relevante para una pregunta.

	`valores_catalogo` es opcional: `{campo: [valores]}` (o `{campo: {valor:
	id}}`). Sin catálogo se recuperan métricas, dimensiones, sinónimos y
	ejemplos del modelo semántico; los valores de catálogo que ya viajan en la
	descomposición pueden pasarse en este argumento. La validación posterior no
	depende de este subconjunto: siempre se valida contra la whitelist y los
	catálogos completos.
	"""
	texto = normalizar(pregunta)
	tokens_texto = set(_tokens(texto))
	metricas, sinonimos_m = _metricas_relevantes(
		texto, tokens_texto, max_metricas=max_metricas
	)
	dimensiones, sinonimos_d = _dimensiones_relevantes(
		texto, max_dimensiones=max_dimensiones
	)
	# Si la pregunta es un seguimiento sin dimensión explícita, el contexto
	# aporta las dimensiones del turno anterior como candidatas probables.
	if not dimensiones:
		for campo in _dimensiones_de_contexto(contexto_previo):
			concepto = next(
				(
					c for c, f in _modelo.CONCEPTO_A_CAMPO.items()
					if f == campo
				),
				campo,
			)
			dimensiones.append(
				{
					"concepto": concepto,
					"campo": campo,
					"etiqueta": campo.replace("_", " "),
					"score": 2,
					"coincidencias": [],
					"origen": "contexto",
				}
			)
	valores = _valores_probables(texto, valores_catalogo, max_valores=max_valores)
	ejemplos = _ejemplos_similares(
		texto, metricas, tokens_texto, max_ejemplos=max_ejemplos
	)
	sinonimos = []
	vistos_sin = set()
	for item in sinonimos_m + sinonimos_d:
		clave = (item.get("termino"), item.get("destino"), item.get("tipo"))
		if clave in vistos_sin:
			continue
		vistos_sin.add(clave)
		sinonimos.append(item)
		if len(sinonimos) >= MAX_SINONIMOS:
			break
	return {
		"version": VERSION_RECUPERADOR,
		"pregunta": str(pregunta or ""),
		"metricas": metricas,
		"dimensiones": dimensiones,
		"valores": valores,
		"sinonimos": sinonimos,
		"ejemplos": ejemplos,
		"reglas": ["lexica", "alias", "morfologia", "catalogo"] if valores_catalogo else [
			"lexica", "alias", "morfologia"
		],
	}


def cobertura(recuperacion, descomposicion=None):
	"""Cobertura del recuperador frente a la lectura determinista del turno.

	Mide si las métricas, dimensiones y valores de filtro detectados en código
	quedaron presentes en el contexto recuperado. Un `pct` bajo no cambia la
	validación real (siempre es contra catálogo/whitelist completos), pero se
	registra en observabilidad para alertar degradación del schema linking.
	"""
	rec = recuperacion if isinstance(recuperacion, dict) else {}
	des = descomposicion if isinstance(descomposicion, dict) else {}
	metricas_encontradas = {
		str(m.get("nombre") or "").strip().lower()
		for m in rec.get("metricas") or []
		if isinstance(m, dict) and m.get("nombre")
	}
	dimensiones_encontradas = {
		str(d.get("campo") or "").strip()
		for d in rec.get("dimensiones") or []
		if isinstance(d, dict) and d.get("campo")
	}
	valores_encontrados = {
		(str(v.get("campo") or "").strip(), normalizar(v.get("valor")))
		for v in rec.get("valores") or []
		if isinstance(v, dict) and v.get("campo")
	}
	metricas_esperadas = []
	medida = str(des.get("medida") or "").strip().lower()
	if medida not in ("", "otra", "piezas"):
		metricas_esperadas.append(medida)
	elif medida == "piezas":
		metricas_esperadas.append("ingresadas")
	dimensiones_esperadas = []
	for concepto in list(des.get("agrupacion") or []) + list(des.get("dimensiones") or []):
		campo = _modelo.CONCEPTO_A_CAMPO.get(str(concepto), str(concepto))
		if campo and campo not in dimensiones_esperadas:
			dimensiones_esperadas.append(campo)
	valores_esperados = []
	for filtro in des.get("filtros") or []:
		if not isinstance(filtro, dict):
			continue
		concepto = str(filtro.get("concepto") or "").strip()
		valor = str(filtro.get("valor") or "").strip()
		if not concepto or not valor:
			continue
		campo = _modelo.CONCEPTO_A_CAMPO.get(concepto, concepto)
		valores_esperados.append((campo, valor))
	faltantes = []
	for nombre in metricas_esperadas:
		if nombre not in metricas_encontradas:
			# Las equivalencias piezas/ingresadas se aceptan recíprocamente.
			if not ({nombre, "ingresadas", "piezas"} & metricas_encontradas):
				faltantes.append(f"medida:{nombre}")
	for campo in dimensiones_esperadas:
		if campo not in dimensiones_encontradas:
			faltantes.append(f"dimension:{campo}")
	for campo, valor in valores_esperados:
		if (campo, normalizar(valor)) not in valores_encontrados:
			faltantes.append(f"valor:{campo}={valor}")
	total = len(metricas_esperadas) + len(dimensiones_esperadas) + len(valores_esperados)
	encontrados = max(0, total - len(faltantes))
	return {
		"pct": round(encontrados * 100.0 / total, 1) if total else 100.0,
		"total_esperados": total,
		"encontrados": encontrados,
		"faltantes": faltantes[:12],
		"metricas_esperadas": metricas_esperadas,
		"metricas_encontradas": sorted(metricas_encontradas),
		"dimensiones_esperadas": dimensiones_esperadas,
		"dimensiones_encontradas": sorted(dimensiones_encontradas),
		"valores_esperados": [
			{"campo": c, "valor": v} for c, v in valores_esperados
		],
	}


def resumen(recuperacion):
	"""Resumen pequeño y serializable de lo recuperado (para logs/pruebas)."""
	if not isinstance(recuperacion, dict):
		return {}
	return {
		"version": recuperacion.get("version") or VERSION_RECUPERADOR,
		"metricas": [m.get("nombre") for m in recuperacion.get("metricas") or [] if isinstance(m, dict)],
		"dimensiones": [d.get("campo") for d in recuperacion.get("dimensiones") or [] if isinstance(d, dict)],
		"valores": [
			{"campo": v.get("campo"), "valor": v.get("valor")}
			for v in recuperacion.get("valores") or []
			if isinstance(v, dict)
		][:MAX_VALORES],
		"sinonimos": len(recuperacion.get("sinonimos") or []),
		"ejemplos": [
			{"medida": e.get("medida"), "pregunta": e.get("pregunta")}
			for e in recuperacion.get("ejemplos") or []
			if isinstance(e, dict)
		][:MAX_EJEMPLOS],
	}


def bloque_prompt(recuperacion):
	"""Bloque compacto `<catalogo_relevante>` para el prompt del Query Spec."""
	if not isinstance(recuperacion, dict):
		return ""
	lineas = [
		f"<catalogo_relevante version=\"{recuperacion.get('version') or VERSION_RECUPERADOR}\">",
		"Contexto recuperado SOLO para esta pregunta (la validación se hace igual "
		"contra el esquema y los catálogos completos):",
	]
	metricas = [
		m for m in recuperacion.get("metricas") or [] if isinstance(m, dict)
	]
	if metricas:
		lineas.append("Métricas relevantes:")
		for m in metricas[:MAX_METRICAS]:
			definicion = (m.get("definicion") or "").strip().replace("\n", " ")
			lineas.append(
				f"- {m.get('nombre')} ({m.get('etiqueta') or m.get('nombre')}): "
				f"{definicion[:240]}"
			)
	else:
		lineas.append(
			"Métricas relevantes: ninguna coincidencia léxica directa; usa solo "
			"las métricas declaradas del modelo semántico."
		)
	dimensiones = [
		d for d in recuperacion.get("dimensiones") or [] if isinstance(d, dict)
	]
	if dimensiones:
		lineas.append(
			"Dimensiones/campos relevantes: "
			+ "; ".join(
				f"{d.get('concepto')} -> {d.get('campo')}"
				 for d in dimensiones[:MAX_DIMENSIONES]
			)
			+ "."
		)
	valores = [v for v in recuperacion.get("valores") or [] if isinstance(v, dict)]
	if valores:
		lineas.append(
			"Valores de catálogo probables: "
			+ "; ".join(
				f"{v.get('campo')}={v.get('valor')}"
				for v in valores[:MAX_VALORES]
			)
			+ "."
		)
	sinonimos = [
		s for s in recuperacion.get("sinonimos") or [] if isinstance(s, dict)
	]
	if sinonimos:
		lineas.append(
			"Sinónimos/morfología reconocidos: "
			+ "; ".join(
				f"{s.get('termino')} -> {s.get('destino')}"
				for s in sinonimos[:MAX_SINONIMOS]
			)
			+ "."
		)
	ejemplos = [e for e in recuperacion.get("ejemplos") or [] if isinstance(e, dict)]
	if ejemplos:
		lineas.append("Ejemplos aprobados parecidos (referencia, no copies cifras):")
		for e in ejemplos[:MAX_EJEMPLOS]:
			lineas.append(f"- [{e.get('medida')}] {e.get('pregunta')}")
	lineas.append("</catalogo_relevante>")
	return "\n".join(lineas)


def limpiar_cache():
	"""Vacía las cachés internas (útil si el modelo semántico se recarga)."""
	for fn in (
		_compilar_patron,
		_indice_morfologico,
		_alias_metricas,
		_frases_dimension,
		_ejemplos_base,
	):
		try:
			fn.cache_clear()
		except Exception:
			pass
