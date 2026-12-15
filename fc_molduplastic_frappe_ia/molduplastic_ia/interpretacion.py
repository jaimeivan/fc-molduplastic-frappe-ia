"""Interpretación estructurada de una pregunta (experimental, 2026-12-15).

El agente devuelve, junto con la Query Spec, un objeto `interpretacion` con lo
que entendió: intención, medida, dimensiones, filtros, período, agrupación y
comparación. Este módulo lo **valida y normaliza** antes de que el servidor lo
use; no consulta la base, no construye SQL y no genera ninguna cifra.

Reglas:

- Solo se aceptan los conceptos que la app ya conoce. Un concepto inventado se
  descarta; si el resto de la interpretación no sirve, se devuelve None y el
  llamador conserva el comportamiento actual.
- La pregunta interpretada es texto plano, corto y de una línea. No puede traer
  bloques de código, instrucciones de sistema ni cifras nuevas.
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

MAX_TEXTO = 600
MAX_OPCIONES = 4
MAX_FILTROS = 8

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
	intencion = _texto(datos.get("intencion"), 40).lower()
	medida = _texto(datos.get("medida"), 40).lower()
	alcance = _texto(datos.get("alcance"), 20).lower() or "consulta"
	if alcance not in ("consulta", "aclaracion", "fuera_de_alcance"):
		alcance = "consulta"

	filtros = []
	for fila in datos.get("filtros") or []:
		if not isinstance(fila, dict):
			continue
		concepto = _texto(fila.get("concepto"), 40).lower()
		valor = _texto(fila.get("valor"), 120)
		if concepto in CONCEPTOS and valor and valor not in ("", "todas", "todos", "null"):
			filtros.append({"concepto": concepto, "valor": valor})
		if len(filtros) >= MAX_FILTROS:
			break

	periodo = datos.get("periodo")
	if isinstance(periodo, dict):
		tipo = _texto(periodo.get("tipo"), 40).lower().replace(" ", "_")
		periodo = {
			"tipo": tipo if tipo in TIPOS_PERIODO else "desconocido",
			"texto": _texto(periodo.get("texto"), 120),
		}
	else:
		periodo = {"tipo": "seleccion", "texto": ""}

	comparacion = datos.get("comparacion")
	if isinstance(comparacion, dict):
		tipo = _texto(comparacion.get("tipo"), 30).lower()
		comparacion = (
			{
				"tipo": tipo,
				"a": _texto(comparacion.get("a"), 120),
				"b": _texto(comparacion.get("b"), 120),
			}
			if tipo in TIPOS_COMPARACION
			else None
		)
	else:
		comparacion = None

	aclaracion = _aclaracion(datos.get("aclaracion"))
	if aclaracion:
		alcance = "aclaracion"
	elif alcance == "aclaracion":
		# Sin opciones válidas no se puede preguntar: se trata como consulta.
		alcance = "consulta"

	return {
		"alcance": alcance,
		"pregunta_interpretada": pregunta,
		"intencion": intencion if intencion in INTENCIONES else "otra",
		"medida": medida if medida in MEDIDAS else "otra",
		"dimensiones": _lista(datos.get("dimensiones"), DIMENSIONES, 3),
		"filtros": filtros,
		"periodo": periodo,
		"agrupacion": _lista(datos.get("agrupacion"), DIMENSIONES, 3),
		"comparacion": comparacion,
		"aclaracion": aclaracion,
	}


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
				f"{f['concepto']}:{f['valor']}" for f in datos["filtros"]
			)
		)
	if datos.get("periodo"):
		partes.append(
			"período="
			+ f"{datos['periodo'].get('tipo')}"
			+ (f" ({datos['periodo'].get('texto')})" if datos["periodo"].get("texto") else "")
		)
	if datos.get("comparacion"):
		partes.append(f"comparación={datos['comparacion'].get('tipo')}")
	return "; ".join(partes)
