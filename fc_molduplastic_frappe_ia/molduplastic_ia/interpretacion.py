"""Interpretación estructurada de una pregunta (experimental, 2026-12-15).

El agente devuelve, junto con la Query Spec, un objeto `interpretacion` con lo
que entendió: intención, medida, dimensiones, filtros, período, agrupación,
comparación, alternativas razonables y supuestos. Este módulo lo **valida y
normaliza** antes de que el servidor lo use; no consulta la base, no construye
SQL y no genera ninguna cifra.

Reglas:

- Solo se aceptan los conceptos que la app ya conoce. Un concepto inventado se
  descarta; si el resto de la interpretación no sirve, se devuelve None y el
  llamador conserva el comportamiento actual.
- La pregunta interpretada es texto plano, corto y de una línea. No puede traer
  bloques de código, instrucciones de sistema ni cifras nuevas.
- Las alternativas son lecturas candidatas completas; se normalizan con las
  mismas reglas que la principal, se descartan las repetidas y se limitan a 4.
- Los supuestos son frases cortas de lo que el agente asumió; se limpian y se
  limitan a 6.
- Las opciones de aclaración son preguntas-prefijo que el chat reenvía; el
  servidor las vuelve a pasar por el flujo normal, así que no pueden saltarse
  la validación ni el alcance.
"""

import re

INTENCIONES = {
	"conteo",
	"conteo_agrupado",
	"ranking",
	"efectividad",
	"listado",
	"comparacion",
	"resumen",
	"catalogo",
	"aclaracion",
	"fuera_de_alcance",
	"otra",
}

MEDIDAS = {
	"piezas",
	"ingresadas",
	"recolectadas",
	"no_recolectadas",
	"pendientes",
	"no_localizadas",
	"siniestros",
	"efectividad",
	"precio_total",
	"precio_promedio",
	"otra",
}

# Conceptos (no campos): el servidor los traduce a la whitelist. Los valores
# siempre se resuelven contra los catálogos reales.
CONCEPTOS = {
	"marca",
	"submarca",
	"modelo",
	"taller",
	"plaza",
	"region",
	"estado",
	"parte",
	"tipo_carga",
	"estatus",
	"pais",
	"siniestro",
}

DIMENSIONES = CONCEPTOS | {"mes", "semana", "anio"}

TIPOS_PERIODO = {
	"seleccion",
	"mes_actual",
	"mes_pasado",
	"anio_actual",
	"anio",
	"mes",
	"rango",
	"semana",
	"trimestre",
	"cuatrimestre",
	"historico",
	"desconocido",
}

TIPOS_COMPARACION = {"grupos", "periodos", "medidas"}

ORDENES = {"asc", "desc"}
OPERADORES_FILTRO = {"incluir", "excluir"}
MAX_TEXTO = 600
MAX_OPCIONES = 4
MAX_FILTROS = 12
MAX_VALORES_FILTRO = 10
MAX_ALTERNATIVAS = 4
MAX_SUPUESTOS = 6
MAX_TEXTO_ALTERNATIVA = 300
MAX_MOTIVO = 240
MAX_ETIQUETA = 80

ALIAS_CONCEPTOS = {
	"cdr": "taller",
	"cdrs": "taller",
	"talleres": "taller",
	"plazas": "plaza",
	"sucursal": "plaza",
	"sucursales": "plaza",
	"marcas": "marca",
	"fabricante": "marca",
	"fabricantes": "marca",
	"armadora": "marca",
	"armadoras": "marca",
	"submarcas": "submarca",
	"tipo": "submarca",
	"modelos": "modelo",
	"regiones": "region",
	"región": "region",
	"estados": "estado",
	"partes": "parte",
	"parte_pieza": "parte",
	"tipo_de_pieza": "parte",
	"tipo_pieza": "parte",
	"refaccion": "parte",
	"refacciones": "parte",
	"autoparte": "parte",
	"autopartes": "parte",
	"tipo_de_carga": "tipo_carga",
	"tipo_cdr": "tipo_carga",
	"estatus": "estatus",
	"status": "estatus",
	"pais_de_origen": "pais",
	"país": "pais",
	"país_de_origen": "pais",
	"paises": "pais",
	"siniestros": "siniestro",
}

_RE_PROHIBIDO = re.compile(r"```|<\s*/?\s*(?:script|system)|ignora\s+(?:tus|las)\s+instrucciones")


def _texto(valor, limite=MAX_TEXTO):
	if not isinstance(valor, str):
		return ""
	texto = " ".join(valor.replace("\u00a0", " ").split())
	return texto[:limite].strip()


def _lista(valor, permitidos, maximo):
	if not isinstance(valor, list):
		return []
	salida = []
	for item in valor:
		if not isinstance(item, str):
			continue
		clave = _texto(item, 40).lower().replace(" ", "_")
		if clave in permitidos and clave not in salida:
			salida.append(clave)
		if len(salida) >= maximo:
			break
	return salida


def _operador_filtro(valor):
	texto = _texto(valor, 20).lower()
	if texto in ("excluir", "excluye", "exclusion", "excluyente", "negar", "negado", "fuera"):
		return "excluir"
	return "incluir"


def _valores_filtro(fila):
	"""Valores de un filtro: `valor`, `valores` (lista) o ambos, sin repetir."""
	crudos = []
	if isinstance(fila.get("valor"), str):
		crudos.append(fila["valor"])
	if isinstance(fila.get("valores"), list):
		crudos.extend(v for v in fila["valores"] if isinstance(v, str))
	valores = []
	for crudo in crudos:
		valor = _texto(crudo, 120)
		if not valor or valor.lower() in ("todas", "todos", "null"):
			continue
		if valor not in valores:
			valores.append(valor)
		if len(valores) >= MAX_VALORES_FILTRO:
			break
	return valores


def _normalizar_filtros(filas):
	"""Filtros aplanados: una entrada por (concepto, valor, operador)."""
	filtros = []
	for fila in filas or []:
		if not isinstance(fila, dict):
			continue
		concepto = _texto(fila.get("concepto"), 40).lower().replace(" ", "_")
		concepto = ALIAS_CONCEPTOS.get(concepto, concepto)
		if concepto not in CONCEPTOS:
			continue
		operador = _operador_filtro(fila.get("operador"))
		for valor in _valores_filtro(fila):
			filtros.append({"concepto": concepto, "valor": valor, "operador": operador})
			if len(filtros) >= MAX_FILTROS:
				return filtros
	return filtros


def _entero(valor, minimo, maximo):
	"""Entero positivo válido o None (acepta "10" y 10; bool no cuenta)."""
	if isinstance(valor, bool):
		return None
	try:
		numero = int(str(valor).strip()) if not isinstance(valor, int) else valor
	except (TypeError, ValueError):
		return None
	return numero if minimo <= numero <= maximo else None


def _orden(valor):
	texto = _texto(valor, 20).lower()
	if texto in ("asc", "ascendente", "ascendiente", "menor", "inferior", "sube"):
		return "asc"
	if texto in ("desc", "descendente", "mayor", "superior", "baja", "top"):
		return "desc"
	return None


def _normalizar_intencion(valor):
	intencion = _texto(valor, 40).lower().replace(" ", "_")
	return intencion if intencion in INTENCIONES else "otra"


def _normalizar_medida(valor):
	medida = _texto(valor, 40).lower().replace(" ", "_")
	medida = {
		"ingresada": "ingresadas",
		"recolectada": "recolectadas",
		"recolectado": "recolectadas",
		"no_recolectada": "no_recolectadas",
		"no_recolectado": "no_recolectadas",
		"no_entregadas": "no_recolectadas",
		"no_recuperadas": "no_recolectadas",
		"no_localizada": "no_localizadas",
		"pendiente": "pendientes",
		"siniestro": "siniestros",
	}.get(medida, medida)
	return medida if medida in MEDIDAS else "otra"


def _normalizar_periodo(valor):
	if isinstance(valor, dict):
		tipo = _texto(valor.get("tipo"), 40).lower().replace(" ", "_")
		return {
			"tipo": tipo if tipo in TIPOS_PERIODO else "desconocido",
			"texto": _texto(valor.get("texto"), 120),
		}
	return {"tipo": "seleccion", "texto": ""}


def _normalizar_comparacion(valor):
	if not isinstance(valor, dict):
		return None
	tipo = _texto(valor.get("tipo"), 30).lower()
	if tipo not in TIPOS_COMPARACION:
		return None
	return {
		"tipo": tipo,
		"a": _texto(valor.get("a"), 120),
		"b": _texto(valor.get("b"), 120),
	}


def _lectura_util(lectura):
	"""True si la lectura trae al menos un componente semántico utilizable.

	Una alternativa que solo repite la pregunta o trae etiqueta/motivo sin
	medida, dimensión, filtro, período ni agrupación no sirve para el servidor.
	"""
	periodo = lectura.get("periodo") or {}
	return bool(
		lectura.get("medida") != "otra"
		or lectura.get("intencion") != "otra"
		or lectura.get("dimensiones")
		or lectura.get("filtros")
		or lectura.get("agrupacion")
		or lectura.get("comparacion")
		or lectura.get("orden")
		or lectura.get("limite")
		or lectura.get("min_ingresadas")
		or periodo.get("tipo") not in (None, "", "seleccion", "desconocido")
	)


def _firma_lectura(lectura):
	"""Firma estructural para deduplicar lecturas equivalentes."""
	comparacion = lectura.get("comparacion") or {}
	return (
		lectura.get("intencion"),
		lectura.get("medida"),
		tuple(lectura.get("dimensiones") or []),
		tuple(
			(f.get("concepto"), f.get("valor"), f.get("operador"))
			for f in lectura.get("filtros") or []
		),
		(lectura.get("periodo") or {}).get("tipo"),
		(lectura.get("periodo") or {}).get("texto"),
		tuple(lectura.get("agrupacion") or []),
		(comparacion.get("tipo"), comparacion.get("a"), comparacion.get("b")),
		lectura.get("orden"),
		lectura.get("limite"),
		lectura.get("min_ingresadas"),
	)


def _normalizar_alternativa(fila):
	"""Normaliza una alternativa con las mismas reglas que la principal."""
	if not isinstance(fila, dict):
		return None
	pregunta = _texto(fila.get("pregunta_interpretada"), MAX_TEXTO_ALTERNATIVA)
	if pregunta and _RE_PROHIBIDO.search(pregunta):
		return None
	lectura = {
		"etiqueta": _texto(fila.get("etiqueta"), MAX_ETIQUETA),
		"motivo": _texto(fila.get("motivo"), MAX_MOTIVO),
		"pregunta_interpretada": pregunta,
		"intencion": _normalizar_intencion(fila.get("intencion")),
		"medida": _normalizar_medida(fila.get("medida")),
		"dimensiones": _lista(fila.get("dimensiones"), DIMENSIONES, 3),
		"filtros": _normalizar_filtros(fila.get("filtros")),
		"periodo": _normalizar_periodo(fila.get("periodo")),
		"agrupacion": _lista(fila.get("agrupacion"), DIMENSIONES, 3),
		"comparacion": _normalizar_comparacion(fila.get("comparacion")),
		"orden": _orden(fila.get("orden")),
		"limite": _entero(fila.get("limite"), 1, 500),
		"min_ingresadas": _entero(fila.get("min_ingresadas"), 1, 1_000_000),
	}
	return lectura if _lectura_util(lectura) else None


def _normalizar_alternativas(filas, principal):
	"""Alternativas limpias: sin repetir la principal, únicas y máximo 4."""
	if not isinstance(filas, list):
		return []
	vistas = {_firma_lectura(principal)}
	alternativas = []
	for fila in filas:
		lectura = _normalizar_alternativa(fila)
		if not lectura:
			continue
		firma = _firma_lectura(lectura)
		if firma in vistas:
			continue
		vistas.add(firma)
		alternativas.append(lectura)
		if len(alternativas) >= MAX_ALTERNATIVAS:
			break
	return alternativas


def _normalizar_supuestos(valor):
	"""Supuestos cortos: sin repetir, sin texto prohibido y máximo 6."""
	if isinstance(valor, str):
		valor = [valor]
	if not isinstance(valor, list):
		return []
	supuestos = []
	for item in valor:
		texto = _texto(item, 200)
		if not texto or _RE_PROHIBIDO.search(texto):
			continue
		if texto not in supuestos:
			supuestos.append(texto)
		if len(supuestos) >= MAX_SUPUESTOS:
			break
	return supuestos


def normalizar(datos):
	"""Devuelve la interpretación limpia o None si no es utilizable.

	No lanza: el agente puede responder cualquier cosa y el flujo normal debe
	seguir funcionando.
	"""
	if not isinstance(datos, dict):
		return None
	pregunta = _texto(datos.get("pregunta_interpretada"))
	if not pregunta or _RE_PROHIBIDO.search(pregunta):
		return None
	alcance = _texto(datos.get("alcance"), 20).lower() or "consulta"
	if alcance not in ("consulta", "aclaracion", "fuera_de_alcance"):
		alcance = "consulta"

	lectura = {
		"alcance": alcance,
		"pregunta_interpretada": pregunta,
		"intencion": _normalizar_intencion(datos.get("intencion")),
		"medida": _normalizar_medida(datos.get("medida")),
		"dimensiones": _lista(datos.get("dimensiones"), DIMENSIONES, 3),
		"filtros": _normalizar_filtros(datos.get("filtros")),
		"periodo": _normalizar_periodo(datos.get("periodo")),
		"agrupacion": _lista(datos.get("agrupacion"), DIMENSIONES, 3),
		"comparacion": _normalizar_comparacion(datos.get("comparacion")),
		"orden": _orden(datos.get("orden")),
		"limite": _entero(datos.get("limite"), 1, 500),
		"min_ingresadas": _entero(datos.get("min_ingresadas"), 1, 1_000_000),
		"supuestos": _normalizar_supuestos(datos.get("supuestos")),
	}
	lectura["alternativas"] = _normalizar_alternativas(
		datos.get("alternativas"), lectura
	)

	aclaracion = _aclaracion(datos.get("aclaracion"))
	if aclaracion:
		lectura["alcance"] = "aclaracion"
	elif lectura["alcance"] == "aclaracion":
		# Sin opciones válidas no se puede preguntar: se trata como consulta.
		lectura["alcance"] = "consulta"
	lectura["aclaracion"] = aclaracion
	return lectura


def aclaracion(valor):
	"""Versión pública: el llamador decide si la usa como respuesta."""
	return _aclaracion(valor)


def _aclaracion(valor):
	"""Opciones de aclaración válidas: pregunta + 2-4 preguntas-prefijo."""
	if not isinstance(valor, dict):
		return None
	pregunta = _texto(valor.get("pregunta"), 180)
	opciones = []
	for item in valor.get("opciones") or []:
		texto = _texto(item, 240)
		if not texto or _RE_PROHIBIDO.search(texto):
			continue
		if texto not in opciones:
			opciones.append(texto)
		if len(opciones) >= MAX_OPCIONES:
			break
	if not pregunta or len(opciones) < 2:
		return None
	return {"pregunta": pregunta, "opciones": opciones}


def resumen(datos):
	"""Texto corto para la bitácora de evaluación (nunca se muestra al usuario)."""
	if not datos:
		return ""
	partes = [
		f"intención={datos.get('intencion')}",
		f"medida={datos.get('medida')}",
	]
	if datos.get("dimensiones"):
		partes.append("dimensiones=" + ",".join(datos["dimensiones"]))
	if datos.get("agrupacion"):
		partes.append("agrupación=" + ",".join(datos["agrupacion"]))
	if datos.get("filtros"):
		partes.append(
			"filtros="
			+ ",".join(
				f"{'!' if f.get('operador') == 'excluir' else ''}{f['concepto']}:{f['valor']}"
				for f in datos["filtros"]
			)
		)
	if datos.get("periodo"):
		partes.append(
			"período="
			+ f"{datos['periodo'].get('tipo')}"
			+ (f" ({datos['periodo'].get('texto')})" if datos["periodo"].get("texto") else "")
		)
	if datos.get("orden"):
		partes.append(f"orden={datos['orden']}")
	if datos.get("limite"):
		partes.append(f"límite={datos['limite']}")
	if datos.get("min_ingresadas"):
		partes.append(f"mínimo={datos['min_ingresadas']}")
	if datos.get("comparacion"):
		partes.append(f"comparación={datos['comparacion'].get('tipo')}")
	if datos.get("alternativas"):
		partes.append(f"alternativas={len(datos['alternativas'])}")
	if datos.get("supuestos"):
		partes.append(f"supuestos={len(datos['supuestos'])}")
	return "; ".join(partes)
