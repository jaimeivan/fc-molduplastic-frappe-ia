"""Proveedores de candidatos de lectura para el núcleo semántico (Fase 18).

Cada proveedor devuelve una `LecturaSemantica` candidata con un puntaje; ninguno
responde directamente. `generar_candidatos()` reúne los proveedores y
`nucleo_semantico.seleccionar_lectura()` decide la lectura única o pide
aclaración si hay conflicto material.

Esta fase cubre los proveedores de entidades de catálogo, período, catálogo
(resuelto por callback de la API) y Pieza (lectura existente). Las familias
restantes se irán conectando como proveedores en las siguientes fases sin
añadir nuevos atajos de prioridad.

Módulo puro: no importa Frappe ni consulta la base.
"""

from fc_molduplastic_frappe_ia.molduplastic_ia import consulta_semantica as _consulta
from fc_molduplastic_frappe_ia.molduplastic_ia import listados_entidad as _listados
from fc_molduplastic_frappe_ia.molduplastic_ia import nucleo_semantico as _nucleo
from fc_molduplastic_frappe_ia.molduplastic_ia import periodo as _periodo

VERSION_PROVEEDORES = "2026-12-30.1"


def proveedor_listado_entidad(pregunta, contexto_previo=None, filtros=None):
	info = _listados.detectar(pregunta)
	if not info:
		return None
	lectura = _nucleo.construir_lectura(pregunta, filtros=filtros)
	lectura["proveedor"] = "listado_entidad"
	lectura["entidad"] = info["entidad"]
	lectura["operacion"] = "listado_entidad"
	lectura["medida"] = info["medidas"][0] if info.get("medidas") else ""
	lectura["dimensiones"] = []
	lectura["agrupacion"] = []
	lectura["limite"] = info.get("limite")
	lectura["listado_entidad"] = info
	return {
		"lectura": lectura,
		"puntaje": 96.0,
		"fuente": "listado_entidad",
		"datos": info,
	}


def proveedor_conteo_entidad(pregunta, contexto_previo=None, filtros=None):
	info = _nucleo.detectar_consulta_entidad(pregunta)
	if not info:
		return None
	lectura = _nucleo.construir_lectura(pregunta, filtros=filtros)
	lectura["proveedor"] = "conteo_entidad"
	lectura["operacion"] = info.get("operacion") or lectura.get("operacion") or "conteo"
	lectura["medida"] = info.get("medida") or lectura.get("medida") or ""
	lectura["agrupacion"] = (
		[info["dimension"]] if info.get("dimension") else []
	)
	lectura["dimensiones"] = list(lectura["agrupacion"])
	return {
		"lectura": lectura,
		"puntaje": 100.0,
		"fuente": "conteo_entidad",
		"datos": dict(info),
	}


def proveedor_periodo(pregunta, contexto_previo=None, filtros=None):
	res = _periodo.parsear(pregunta)
	if not res:
		return None
	lectura = _nucleo.construir_lectura(
		pregunta, periodo_resuelto=res, filtros=filtros
	)
	lectura["proveedor"] = "periodo"
	sin_contenido = not (
		lectura.get("medida")
		or lectura.get("entidad_conteo")
		or lectura.get("filtros")
		or lectura.get("agrupacion")
		or lectura.get("operacion") not in ("", "otra")
	)
	lectura["operacion"] = "cambio_periodo" if sin_contenido else lectura.get("operacion")
	return {
		"lectura": lectura,
		"puntaje": 95.0 if sin_contenido else 45.0,
		"fuente": "periodo",
		"datos": {"periodo": res},
	}


def proveedor_delta_seguimiento(pregunta, contexto_previo=None, filtros=None):
	"""Proveedor de seguimiento: estado canónico + delta tipado."""
	if not isinstance(contexto_previo, dict) or not contexto_previo.get("spec"):
		return None
	if (contexto_previo.get("seguimiento") or {}).get("cambio_tema"):
		return None
	estado = _consulta.estado_desde_contexto(contexto_previo)
	revision = _consulta.analizar_delta(
		pregunta, estado, filtros_resueltos=filtros,
		doctype=estado.get("entidad") or "Pieza",
	)
	delta = list(revision.get("delta") or [])
	ambiguedades = list(revision.get("ambiguedades") or [])
	if not delta and not ambiguedades:
		return None
	tipos = {str(op.get("tipo") or "") for op in delta if isinstance(op, dict)}
	# El período puro conserva el proveedor temporal existente; el delta
	# provider se reserva para ajustes estructurales o ambigüedades.
	if tipos and tipos <= {"cambiar_periodo"} and not ambiguedades:
		return None
	lectura = _nucleo.lectura_desde_estado(estado, delta, pregunta)
	lectura["proveedor"] = "seguimiento_delta"
	lectura["delta"] = [dict(op) for op in delta if isinstance(op, dict)]
	lectura["ambiguedades_delta"] = list(ambiguedades)
	if ambiguedades:
		lectura["requiere_aclaracion"] = True
		lectura["conflictos"] = [
			{
				"tipo": a.get("tipo") or "seguimiento_ambiguo",
				"mensaje": a.get("mensaje") or "",
			}
			for a in ambiguedades
			if isinstance(a, dict)
		]
	return {
		"lectura": lectura,
		"puntaje": 99.0 if not ambiguedades else 100.0,
		"fuente": "seguimiento_delta",
		"datos": {
			"delta": lectura["delta"],
			"ambiguedades": lectura["ambiguedades_delta"],
		},
	}


def proveedor_pieza(pregunta, contexto_previo=None, filtros=None):
	lectura = _nucleo.construir_lectura(
		pregunta, filtros=filtros, contexto_previo=contexto_previo
	)
	lectura["proveedor"] = "pieza"
	medida = str(lectura.get("medida") or "").strip().lower()
	tiene_medida = bool(medida and medida != "otra")
	tiene_contenido = bool(
		tiene_medida
		or lectura.get("entidad_conteo")
		or lectura.get("filtros")
		or lectura.get("agrupacion")
	)
	# Sin medida, la lectura determinista es una pista débil: el proveedor
	# abierto (modelo) puede completarla. Con medida, manda la ruta determinista.
	puntaje = 80.0 if tiene_medida else (45.0 if tiene_contenido else 30.0)
	if lectura.get("requiere_aclaracion"):
		puntaje = 60.0 if tiene_medida else 45.0
	return {
		"lectura": lectura,
		"puntaje": puntaje,
		"fuente": "pieza",
	}


def proveedor_desde_resolver_catalogo(
	pregunta, contexto_previo=None, resolver=None, filtros=None,
):
	"""Proveedor de catálogo a partir de un callback de la API (`_pide_catalogo`)."""
	if not callable(resolver):
		return None
	try:
		info = resolver(pregunta)
	except Exception:
		info = None
	if not info:
		return None
	try:
		accion, campo, valor = info
	except Exception:
		return None
	lectura = {
		"version": _nucleo.VERSION_NUCLEO,
		"texto": str(pregunta or ""),
		"entidad": "Catalogo",
		"entidad_catalogo": "",
		"operacion": "catalogo",
		"medida": "",
		"dimensiones": [],
		"agrupacion": [],
		"filtros": [],
		"periodo": {"tipo": "seleccion", "texto": ""},
		"orden": None,
		"limite": None,
		"supuestos": [],
		"conflictos": [],
		"requiere_aclaracion": False,
		"catalogo": {"accion": accion, "campo": campo, "valor": valor},
		"proveedor": "catalogo",
	}
	return {
		"lectura": lectura,
		"puntaje": 90.0,
		"fuente": "catalogo",
		"datos": {"accion": accion, "campo": campo, "valor": valor},
	}


def generar_candidatos(
	pregunta, contexto_previo=None, catalog_resolver=None, proveedores_extra=None,
	filtros=None,
):
	"""Ejecuta todos los proveedores y devuelve `(candidatos, seleccion)`."""
	candidatos = []
	es_entidad = bool(_nucleo.detectar_consulta_entidad(pregunta))
	proveedores = [proveedor_listado_entidad, proveedor_conteo_entidad]
	if not es_entidad:
		proveedores.append(
			lambda p, ctx=None: proveedor_desde_resolver_catalogo(
				p, ctx, resolver=catalog_resolver, filtros=filtros
			)
		)
	if isinstance(contexto_previo, dict) and contexto_previo.get("spec"):
		proveedores.append(proveedor_delta_seguimiento)
	proveedores.extend([proveedor_periodo, proveedor_pieza])
	for proveedor in proveedores:
		try:
			cand = proveedor(pregunta, contexto_previo, filtros=filtros)
		except TypeError:
			try:
				cand = proveedor(pregunta, contexto_previo)
			except Exception:
				cand = None
		except Exception:
			cand = None
		if isinstance(cand, dict) and isinstance(cand.get("lectura"), dict):
			candidatos.append(cand)
	for proveedor in proveedores_extra or ():
		try:
			cand = proveedor(pregunta, contexto_previo)
		except Exception:
			cand = None
		if isinstance(cand, dict) and isinstance(cand.get("lectura"), dict):
			candidatos.append(cand)
	seleccion = _nucleo.seleccionar_lectura(candidatos)
	seleccion["proveedores"] = [
		{"fuente": c.get("fuente"), "puntaje": c.get("puntaje")} for c in candidatos
	]
	return candidatos, seleccion
