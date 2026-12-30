"""Núcleo semántico único: lectura tipada, candidatos y selección (Fase 17).

Objetivo de la migración: dejar de responder con reglas `_pide_*` aisladas y
pasar a un flujo común:

    texto normalizado
      -> hechos tipados (entidad, operación, medida, filtros, dimensiones,
         período, orden, límite, supuestos)
      -> candidatos de lectura
      -> selección validada / aclaración
      -> Query IR / contrato / ejecución

Esta fase implementa el contrato de lectura y la selección de candidatos. Los
proveedores (familias deterministas actuales, catálogo de entidades, agente)
siguen siendo adaptadores; la diferencia es que ya no devuelven una respuesta
final cada uno por su cuenta.

Módulo puro: no importa Frappe ni consulta la base.
"""

import re
import unicodedata

from fc_molduplastic_frappe_ia.molduplastic_ia import descomposicion as _descomposicion
from fc_molduplastic_frappe_ia.molduplastic_ia import medidas as _medidas
from fc_molduplastic_frappe_ia.molduplastic_ia import modelo_semantico as _modelo
from fc_molduplastic_frappe_ia.molduplastic_ia import periodo as _periodo
from fc_molduplastic_frappe_ia.molduplastic_ia import proyecciones as _proyecciones
from fc_molduplastic_frappe_ia.molduplastic_ia import referencias as _referencias
from fc_molduplastic_frappe_ia.molduplastic_ia import roles_semanticos as _roles

VERSION_NUCLEO = "2026-12-30.2"

# Operaciones canónicas de la lectura.
OPERACIONES = (
	"conteo",
	"conteo_agrupado",
	"ranking",
	"efectividad",
	"listado",
	"listado_entidad",
	"comparacion",
	"resumen",
	"catalogo",
	"existe",
	"aclaracion",
	"fuera_de_alcance",
	"otra",
)

# Entidades del negocio que el núcleo sabe reconocer. Las que aún no tienen
# analítica completa se marcan para migrarlas en las siguientes fases.
ENTIDADES = {
	"Pieza": {"etiqueta": "Pieza", "analitica": True},
	"Recoleccion": {"etiqueta": "Recolección", "analitica": False},
	"Taller": {"etiqueta": "Centros de reparación", "analitica": True},
	"Plaza": {"etiqueta": "Plaza", "analitica": True},
}


def _plano(texto):
	return "".join(
		c for c in unicodedata.normalize("NFD", str(texto or ""))
		if unicodedata.category(c) != "Mn"
	).lower()


def detectar_consulta_entidad(pregunta):
	"""Detecta conteos de entidades de catálogo (Taller/Plaza) de forma tipada.

	Devuelve un dict con `entidad`, `dimension`, `operacion`, `medida` y
	`etiqueta`, o None. Es el único lugar que decide si una frase como
	«cuántos centros de reparación existen por plaza» es conteo y no un
	listado de catálogo.
	"""
	texto = _plano(pregunta or "").strip()
	if not texto:
		return None
	if not re.search(
		r"\b(?:cuantos?|cuantas?|numero\s+de|cantidad\s+de|conteo\s+de)\b",
		texto,
	):
		return None
	# Si el turno pide una medida de negocio explícita (piezas, pendientes,
	# recolectadas, siniestros…), no es un conteo de entidades del catálogo:
	# «¿cuántas piezas pendientes hay en la plaza CDMX?» cuenta piezas, no plazas.
	if re.search(
		r"\b(?:piezas?|siniestros?|recolecciones?|pendientes?|recolectadas?|"
		r"recolectables?|ingresadas?|no\s+recolectadas?|no\s+localizadas?|"
		r"efectividad|precios?|costos?|valores?|entregas?)\b",
		texto,
	):
		return None
	es_taller = bool(
		re.search(r"\b(?:centros?\s+de\s+reparacion|talleres?|cdrs?)\b", texto)
	)
	es_plaza = bool(re.search(r"\bplazas?\b", texto))
	# Una mención locativa («en la plaza CDMX», «del taller X») describe dónde
	# ocurre la medida; no es la entidad que se está contando.
	locativo = (
		r"\b(?:en|del|desde|hacia|para)\s+(?:la\s+|el\s+|las\s+|los\s+)?"
		r"|\bde\s+(?:la\s+|el\s+|las\s+|los\s+)"
	)
	if es_taller and re.search(
		locativo + r"(?:talleres?|cdrs?|centros?\s+de\s+reparacion)\b",
		texto,
	):
		es_taller = False
	if es_plaza and re.search(locativo + r"plazas?\b", texto):
		es_plaza = False
	if es_taller:
		dimension = None
		etiqueta_dim = ""
		m = re.search(
			r"\bpor\s+(?:la\s+|el\s+|las\s+|los\s+)?"
			r"(plazas?|estados?|regiones?|tipo\s*(?:de\s+)?(?:cdr|carga))\b",
			texto,
		)
		if m:
			termino = m.group(1)
			if termino.startswith("plaza"):
				dimension, etiqueta_dim = "plaza", "Plaza"
			elif termino.startswith("estado"):
				dimension, etiqueta_dim = "estado", "Estado"
			elif termino.startswith("region"):
				dimension, etiqueta_dim = "region", "Región"
			else:
				dimension, etiqueta_dim = "tipo_carga", "Tipo CDR"
		titulo = "Centros de reparación"
		if etiqueta_dim:
			titulo += f" por {etiqueta_dim}"
		return {
			"entidad": "Taller",
			"entidad_catalogo": "talleres",
			"dimension": dimension,
			"etiqueta_dimension": etiqueta_dim,
			"operacion": "conteo_agrupado" if dimension else "conteo",
			"medida": "talleres_distintos",
			"titulo": titulo,
		}
	if es_plaza and not re.search(r"\bpor\s+", texto):
		return {
			"entidad": "Plaza",
			"entidad_catalogo": "plazas",
			"dimension": None,
			"etiqueta_dimension": "",
			"operacion": "conteo",
			"medida": "plazas_distintas",
			"titulo": "Plazas",
		}
	return None


def _operacion_desde_descomposicion(datos):
	intencion = str((datos or {}).get("intencion") or "").lower()
	mapa = {
		"conteo": "conteo",
		"conteo_agrupado": "conteo_agrupado",
		"ranking": "ranking",
		"efectividad": "efectividad",
		"listado": "listado",
		"comparacion": "comparacion",
		"resumen": "resumen",
		"catalogo": "catalogo",
		"aclaracion": "aclaracion",
		"fuera_de_alcance": "fuera_de_alcance",
	}
	return mapa.get(intencion, "otra")


def lectura_desde_estado(estado, delta=None, pregunta="", contexto_previo=None):
	"""Lectura semántica derivada del estado previo + delta tipado.

	No vuelve a interpretar la frase de seguimiento como consulta nueva: hereda
	todo lo que el delta no cambia y aplica solo lo pedido.
	"""
	from fc_molduplastic_frappe_ia.molduplastic_ia import consulta_semantica as _consulta

	estado = estado if isinstance(estado, dict) else {}
	actual = _consulta.aplicar_delta_estado(estado, delta or [])
	medidas = [str(m) for m in (actual.get("medidas") or []) if str(m)]
	agrupacion = [str(c) for c in (actual.get("agrupacion") or []) if str(c)]
	proyeccion = [str(c) for c in (actual.get("proyeccion") or []) if str(c)]
	if agrupacion:
		operacion = "conteo_agrupado"
	elif medidas:
		operacion = "conteo"
	elif proyeccion:
		operacion = "listado"
	else:
		operacion = "otra"
	filtros = []
	for campo, cond in sorted((actual.get("filtros") or {}).items()):
		if not isinstance(cond, list):
			valores = [cond]
		elif cond and isinstance(cond[0], list):
			valores = cond
		elif len(cond) >= 2 and isinstance(cond[1], list):
			valores = cond[1]
		elif len(cond) >= 2:
			valores = [cond[1]]
		else:
			valores = []
		for valor in valores:
			if isinstance(valor, dict):
				continue
			filtros.append({
				"concepto": str(campo),
				"valor": valor,
				"operador": "incluir",
			})
	periodo = actual.get("periodo") if isinstance(actual.get("periodo"), dict) else {}
	periodo_publico = {
		"tipo": periodo.get("tipo") or "seleccion",
		"texto": periodo.get("texto") or "",
		"desde": periodo.get("desde") or "",
		"hasta": periodo.get("hasta") or "",
	}
	lectura = {
		"version": VERSION_NUCLEO,
		"texto": str(pregunta or ""),
		"entidad": actual.get("entidad") or actual.get("doctype") or "Pieza",
		"entidad_catalogo": "",
		"operacion": operacion,
		"medida": medidas[0] if medidas else "",
		"dimensiones": list(agrupacion),
		"agrupacion": list(agrupacion),
		"filtros": filtros,
		"periodo": periodo_publico,
		"orden": actual.get("orden") or None,
		"limite": actual.get("limite"),
		"supuestos": [],
		"conflictos": [],
		"requiere_aclaracion": False,
		"proyeccion_salida": list(proyeccion),
		"proyeccion_explicita": bool(proyeccion),
		"proyeccion_reemplaza": False,
		"proyeccion_origen": "estado_consulta",
		"estado_consulta": actual,
		"delta": [dict(op) for op in (delta or []) if isinstance(op, dict)],
		"roles": {},
		"evidencia": [
			{"componente": "seguimiento_delta", "valor": list(actual.get("medidas") or [])},
		],
	}
	lectura["datos_descomposicion"] = {
		"intencion": operacion,
		"medida": lectura.get("medida") or "",
		"dimensiones": list(agrupacion),
		"agrupacion": list(agrupacion),
	}
	return lectura


def construir_lectura(
	pregunta, descomposicion=None, filtros=None, periodo_resuelto=None,
	contexto_previo=None, estado_previo=None,
):
	"""Construye la lectura semántica tipada única de una pregunta.

	Integra las piezas existentes (período, roles, descomposición, entidad de
	catálogo) en un solo contrato. No decide todavía la respuesta final: eso lo
	hace `seleccionar_lectura` con uno o varios candidatos.
	"""
	texto = str(pregunta or "").strip()
	if contexto_previo or estado_previo:
		try:
			from fc_molduplastic_frappe_ia.molduplastic_ia import consulta_semantica as _consulta

			estado = (
				estado_previo if isinstance(estado_previo, dict)
				else _consulta.estado_desde_contexto(contexto_previo)
			)
			delta = _consulta.detectar_delta(
				texto, estado, filtros_resueltos=filtros
			)
		except Exception:
			estado, delta = {}, []
		if delta:
			return lectura_desde_estado(
				estado, delta, texto, contexto_previo=contexto_previo
			)
	datos = descomposicion if isinstance(descomposicion, dict) else None
	if datos is None:
		try:
			datos = _descomposicion.descomponer(texto, filtros=filtros)
		except Exception:
			datos = {}
	filtros_lectura = list(
		filtros if filtros is not None else (datos.get("filtros") or [])
	)
	periodo_detectado = (
		periodo_resuelto
		if isinstance(periodo_resuelto, dict)
		else _periodo.parsear(texto)
	)
	entidad_conteo = detectar_consulta_entidad(texto)
	roles = _roles.analizar(texto, descomposicion=datos, filtros=filtros_lectura)

	if entidad_conteo:
		entidad = entidad_conteo["entidad"]
		operacion = entidad_conteo["operacion"]
		medida = entidad_conteo["medida"]
		dimensiones = (
			[entidad_conteo["dimension"]] if entidad_conteo.get("dimension") else []
		)
		agrupacion = list(dimensiones)
	else:
		entidad = "Pieza"
		operacion = _operacion_desde_descomposicion(datos)
		medida = roles.get("medida_efectiva") or str(datos.get("medida") or "otra")
		if medida in ("otra", ""):
			medida = _medidas.resolver_en_texto(texto) or ""
		dimensiones = list(datos.get("dimensiones") or [])
		agrupacion = list(datos.get("agrupacion") or [])

	periodo_publico = {"tipo": "seleccion", "texto": ""}
	if isinstance(periodo_detectado, dict):
		periodo_publico = {
			"tipo": periodo_detectado.get("tipo") or "seleccion",
			"texto": periodo_detectado.get("texto") or "",
			"desde": periodo_detectado.get("desde") or "",
			"hasta": periodo_detectado.get("hasta") or "",
			"absoluto": bool(periodo_detectado.get("absoluto")),
			"granularidad": periodo_detectado.get("granularidad") or "",
		}

	proyeccion = _proyecciones.detectar_proyeccion(
		texto,
		doctype=("Taller" if entidad_conteo and entidad_conteo.get("entidad") == "Taller" else "Pieza"),
	)
	referencias = _referencias.analizar(texto, descomposicion=datos)
	conflictos = list(roles.get("conflictos") or [])
	if roles.get("requiere_aclaracion") and not conflictos:
		conflictos.append(
			{"tipo": "medida_multiple", "mensaje": "más de una lectura de medida"}
		)
	supuestos = []
	if entidad_conteo:
		if entidad_conteo.get("dimension"):
			supuestos.append(
				"Se cuentan entidades distintas por "
				+ str(entidad_conteo.get("etiqueta_dimension") or entidad_conteo["dimension"]).lower()
				+ " dentro del alcance del tenant."
			)
		else:
			supuestos.append("Se cuentan entidades del catálogo dentro del alcance del tenant.")

	return {
		"version": VERSION_NUCLEO,
		"texto": texto,
		"entidad": entidad,
		"entidad_catalogo": (entidad_conteo or {}).get("entidad_catalogo") or "",
		"operacion": operacion,
		"medida": medida,
		"dimensiones": dimensiones[:3],
		"agrupacion": agrupacion[:3],
		"filtros": filtros_lectura,
		"periodo": periodo_publico,
		"orden": datos.get("orden"),
		"limite": datos.get("limite"),
		"supuestos": supuestos,
		"conflictos": conflictos,
		"requiere_aclaracion": bool(conflictos),
		"proyeccion_salida": list(proyeccion.get("campos") or []),
		"proyeccion_explicita": bool(proyeccion.get("explicito")),
		"proyeccion_reemplaza": bool(proyeccion.get("reemplazar")),
		"proyeccion_origen": proyeccion.get("origen") or "",
		"roles": roles,
		"referencias": referencias,
		"referencia_anafórica": bool(referencias.get("referencia_anafórica")),
		"es_solicitud_salida": bool(referencias.get("es_solicitud_salida")),
		"presentacion_solicitada": referencias.get("presentacion_solicitada") or "",
		"tema_propio": bool(
			_referencias.tiene_tema_propio(datos, referencias)
		),
		"entidad_conteo": entidad_conteo,
		"datos_descomposicion": {
			"intencion": datos.get("intencion") or "",
			"medida": datos.get("medida") or "",
			"dimensiones": list(datos.get("dimensiones") or []),
			"agrupacion": list(datos.get("agrupacion") or []),
		},
		"evidencia": list(datos.get("evidencia") or []),
	}


def _firma_lectura(lectura):
	if not isinstance(lectura, dict):
		return None
	filtros = []
	for f in lectura.get("filtros") or []:
		if isinstance(f, dict):
			filtros.append(
				(
					str(f.get("concepto") or f.get("campo") or ""),
					str(f.get("valor") or ""),
					str(f.get("operador") or "incluir"),
				)
			)
	return (
		str(lectura.get("entidad") or ""),
		str(lectura.get("operacion") or ""),
		str(lectura.get("medida") or ""),
		tuple(str(d) for d in (lectura.get("agrupacion") or [])),
		tuple(sorted(filtros)),
		str((lectura.get("periodo") or {}).get("desde") or ""),
		str((lectura.get("periodo") or {}).get("hasta") or ""),
	)


def seleccionar_lectura(candidatos, margen=15):
	"""Elige una lectura entre candidatos o marca aclaración si hay empate material.

	Cada candidato puede ser una lectura o `{lectura, puntaje, fuente}`. Si
	hay varias lecturas con firmas distintas y el puntaje no separa con claridad
	la mejor, devuelve `requiere_aclaracion=True` en lugar de escoger a ciegas.
	"""
	lista = []
	for item in candidatos or []:
		if not isinstance(item, dict):
			continue
		lectura = item.get("lectura") if isinstance(item.get("lectura"), dict) else item
		if not isinstance(lectura, dict):
			continue
		firma = _firma_lectura(lectura)
		if firma is None:
			continue
		lista.append(
			{
				"lectura": lectura,
				"firma": firma,
				"puntaje": float(item.get("puntaje", 100.0) or 0.0),
				"fuente": str(item.get("fuente") or ""),
			}
		)
	if not lista:
		return {
			"estado": "sin_lectura",
			"elegida": None,
			"candidatos": [],
			"requiere_aclaracion": False,
			"conflictos": [],
		}
	# Deduplica por firma, conservando el mayor puntaje.
	por_firma = {}
	for item in lista:
		actual = por_firma.get(item["firma"])
		if actual is None or item["puntaje"] > actual["puntaje"]:
			por_firma[item["firma"]] = item
	unicos = sorted(por_firma.values(), key=lambda x: -x["puntaje"])
	if len(unicos) == 1 or unicos[0]["puntaje"] - unicos[1]["puntaje"] >= margen:
		elegida = unicos[0]
		return {
			"estado": "elegida",
			"elegida": elegida["lectura"],
			"elegida_meta": {"puntaje": elegida["puntaje"], "fuente": elegida["fuente"]},
			"candidatos": [x["lectura"] for x in unicos],
			"requiere_aclaracion": bool(
				(elegida["lectura"] or {}).get("requiere_aclaracion")
			),
			"conflictos": list(
				(elegida["lectura"] or {}).get("conflictos") or []
			),
		}
	elegida = unicos[0]
	return {
		"estado": "aclaracion",
		"elegida": None,
		"elegida_meta": None,
		"candidatos": [x["lectura"] for x in unicos],
		"requiere_aclaracion": True,
		"conflictos": [
			{
				"tipo": "lecturas_multiples",
				"mensaje": "hay más de una lectura material con puntaje similar",
				"candidatos": [
					{
						"entidad": x["firma"][0],
						"operacion": x["firma"][1],
						"medida": x["firma"][2],
						"agrupacion": list(x["firma"][3]),
						"puntaje": x["puntaje"],
					}
					for x in unicos[:4]
				],
			}
		],
	}


def resumen_lectura(lectura):
	"""Resumen compacto y serializable de la lectura para trazas."""
	if not isinstance(lectura, dict):
		return {}
	return {
		"version": lectura.get("version") or VERSION_NUCLEO,
		"entidad": lectura.get("entidad") or "",
		"operacion": lectura.get("operacion") or "",
		"medida": lectura.get("medida") or "",
		"agrupacion": list(lectura.get("agrupacion") or []),
		"periodo": {
			"tipo": (lectura.get("periodo") or {}).get("tipo") or "",
			"desde": (lectura.get("periodo") or {}).get("desde") or "",
			"hasta": (lectura.get("periodo") or {}).get("hasta") or "",
		},
		"proyeccion_salida": list(lectura.get("proyeccion_salida") or []),
		"referencia_anafórica": bool(lectura.get("referencia_anafórica")),
		"presentacion_solicitada": lectura.get("presentacion_solicitada") or "",
		"requiere_aclaracion": bool(lectura.get("requiere_aclaracion")),
		"conflictos": list(lectura.get("conflictos") or []),
	}
