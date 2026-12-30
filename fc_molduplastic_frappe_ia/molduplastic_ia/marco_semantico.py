"""Marco semántico único por turno (puro, sin Frappe).

Consolida en una sola lectura tipada lo que antes cada familia `_pide_*` /
`_completar_*` volvía a inferir por separado:

- medida principal y medidas mencionadas;
- dimensiones en concepto y en campo real;
- filtros, período, orden, límite e intención;
- grano de la medida y de cada dimensión;
- conflictos de coherencia semántica;
- menciones normalizadas con sus spans (trazabilidad);
- roles semánticos y evidencias.

Los consumidores (aclaraciones, constructor de Query Spec, contrato,
observabilidad y pruebas) deben leer este marco en lugar de repetir regex.
"""

import re

from fc_molduplastic_frappe_ia.molduplastic_ia import coherencia_semantica as _coherencia
from fc_molduplastic_frappe_ia.molduplastic_ia import descomposicion as _descomposicion
from fc_molduplastic_frappe_ia.molduplastic_ia import filtros_semanticos as _filtros_semanticos
from fc_molduplastic_frappe_ia.molduplastic_ia import medidas as _medidas
from fc_molduplastic_frappe_ia.molduplastic_ia import modelo_semantico as _modelo
from fc_molduplastic_frappe_ia.molduplastic_ia import roles_semanticos as _roles
from fc_molduplastic_frappe_ia.molduplastic_ia import vocabulario as _vocabulario

VERSION_MARCO = "2026-12-26.2"


def _dimensiones_con_frecuencia(texto, medida, dimensiones, conceptos):
	"""Frecuencia explícita ("efectividad mensual", "por semana") = dimensión temporal.

	Solo aplica a efectividad (donde la frecuencia describe el eje de la serie);
	no convierte "promedio mensual por taller" en un desglose por mes.
	"""
	if str(medida or "").lower() != "efectividad":
		return dimensiones, conceptos
	if any(_modelo.rol_dimension(c) == "tiempo" for c in dimensiones):
		return dimensiones, conceptos
	campo = _modelo.dimension_por_frecuencia(texto)
	if campo and campo not in dimensiones:
		dimensiones = list(dimensiones) + [campo]
		conceptos = list(conceptos) + [campo]
	return dimensiones, conceptos


def _campos_de_agrupacion(datos):
	campos = []
	for concepto in (datos or {}).get("agrupacion") or []:
		campo = _modelo.CONCEPTO_A_CAMPO.get(concepto, concepto)
		campo = str(campo or "").strip()
		if campo and campo not in campos:
			campos.append(campo)
	return campos


def construir(
	pregunta, descomposicion=None, reglas=None, texto_original=None, filtros=None,
):
	"""Construye el marco semántico único de una pregunta.

	`descomposicion` permite reutilizar una descomposición ya calculada por la
	API (con filtros de catálogo). Si no se pasa, se usa el descomponedor puro.
	`texto_original` conserva los spans de normalización de la pregunta tal
	como la escribió la persona (cuando `pregunta` ya viene normalizada).
	`filtros` son los filtros de valor tipados resueltos contra el catálogo; se
	conservan en el marco para que todas las rutas los apliquen y presenten.
	"""
	texto = str(pregunta or "").strip()
	filtros = _filtros_semanticos.normalizar(filtros)
	if not texto:
		return {
			"version": VERSION_MARCO,
			"texto": "",
			"medida": "",
			"medidas": [],
			"medidas_solicitadas": [],
			"dimensiones": [],
			"conceptos_dimension": [],
			"filtros": filtros,
			"periodo": {"tipo": "seleccion", "texto": ""},
			"orden": None,
			"limite": None,
			"intencion": "",
			"grano": {"medida": "", "dimensiones": {}},
			"roles_dimension": {},
			"dimensiones_temporales": [],
			"dimensiones_categoricas": [],
			"dimensiones_entidad": [],
			"tipo_analisis_dimension": "ninguno",
			"conflictos": [],
			"menciones": [],
			"roles": {},
			"evidencias": [],
		}
	if isinstance(descomposicion, dict):
		datos = descomposicion
		if filtros and not _filtros_semanticos.normalizar(datos.get("filtros")):
			datos = {**datos, "filtros": filtros}
	else:
		datos = _descomposicion.descomponer(texto, reglas=reglas, filtros=filtros)
	if not filtros:
		filtros = _filtros_semanticos.normalizar(datos.get("filtros"))
	roles = {}
	try:
		roles = _roles.analizar(texto, descomposicion=datos)
	except Exception:
		roles = {}
	menciones = []
	try:
		menciones = _vocabulario.resolver_menciones(
			texto_original or texto,
			reglas if reglas is not None else _vocabulario.REGLAS,
		)
	except Exception:
		menciones = []
	medida = str(datos.get("medida") or "otra").strip().lower()
	if medida in ("", "otra"):
		medida = _medidas.resolver_en_texto(texto_original or texto) or medida
	conceptos_dimension = [
		str(c) for c in (datos.get("agrupacion") or []) if str(c).strip()
	]
	dimensiones = _campos_de_agrupacion(datos)
	dimensiones_frec, conceptos_dimension = _dimensiones_con_frecuencia(
		texto_original or texto, medida, dimensiones, conceptos_dimension
	)
	dimensiones = list(dimensiones_frec)
	clasificacion_dimensiones = _modelo.clasificar_dimensiones(dimensiones)
	roles_dimension = dict(clasificacion_dimensiones.get("roles") or {})
	conflictos = []
	try:
		conflictos.extend(_coherencia.evaluar_descomposicion(datos))
	except Exception:
		pass
	for conflicto in roles.get("conflictos") or []:
		if isinstance(conflicto, dict) and conflicto not in conflictos:
			conflictos.append(conflicto)
	medidas = [medida] if medida and medida not in ("otra", "resumen") else []
	medidas_mezcla = [
		str(m) for m in (roles.get("medidas_mezcla") or []) if str(m).strip()
	]
	if not medidas and medidas_mezcla:
		medidas = list(medidas_mezcla)
	medidas_solicitadas = [
		str(m).strip().lower()
		for m in (datos.get("medidas_solicitadas") or [])
		if str(m).strip()
	]
	if len(medidas_solicitadas) >= 2:
		medidas = list(medidas_solicitadas)
	return {
		"version": VERSION_MARCO,
		"texto": texto,
		"texto_normalizado": str(datos.get("texto") or texto),
		"entidad": "Pieza",
		"medida": medida,
		"medidas": medidas,
		"medidas_solicitadas": medidas_solicitadas,
		"medidas_mezcla": medidas_mezcla,
		"dimensiones": dimensiones,
		"conceptos_dimension": conceptos_dimension,
		"filtros": filtros,
		"periodo": dict(datos.get("periodo") or {"tipo": "seleccion", "texto": ""}),
		"orden": datos.get("orden"),
		"limite": datos.get("limite"),
		"min_ingresadas": datos.get("min_ingresadas"),
		"comparacion": datos.get("comparacion"),
		"seguimiento": bool(datos.get("seguimiento")),
		"intencion": str(datos.get("intencion") or ""),
		"proyeccion": list(datos.get("proyeccion") or []),
		"submedidas": list(datos.get("submedidas") or []),
		"grano": {
			"medida": _modelo.grano_medida(medida) if medida not in ("otra", "") else "",
			"dimensiones": {
				campo: _modelo.grano_dimension(campo) for campo in dimensiones
			},
		},
		"roles_dimension": roles_dimension,
		"dimensiones_temporales": list(clasificacion_dimensiones.get("temporales") or []),
		"dimensiones_categoricas": list(clasificacion_dimensiones.get("categoricas") or []),
		"dimensiones_entidad": list(clasificacion_dimensiones.get("entidades") or []),
		"tipo_analisis_dimension": clasificacion_dimensiones.get("tipo") or "ninguno",
		"conflictos": conflictos,
		"menciones": menciones,
		"roles": roles,
		"evidencias": list(datos.get("evidencia") or []),
		"datos_descomposicion": datos,
	}


def es_coherente(marco):
	return isinstance(marco, dict) and not (marco.get("conflictos") or [])


def campos_dimension(marco):
	return list((marco or {}).get("dimensiones") or [])


def roles_dimension(marco):
	return dict((marco or {}).get("roles_dimension") or {})


def tipo_analisis_dimension(marco):
	return str((marco or {}).get("tipo_analisis_dimension") or "ninguno")


def resumen(marco):
	"""Resumen compacto y serializable del marco para trazas/observabilidad."""
	if not isinstance(marco, dict):
		return {}
	return {
		"version": marco.get("version") or VERSION_MARCO,
		"medida": marco.get("medida") or "",
		"medidas_solicitadas": list(marco.get("medidas_solicitadas") or [])[:8],
		"dimensiones": list(marco.get("dimensiones") or [])[:3],
		"grano": dict(marco.get("grano") or {}),
		"roles_dimension": dict(marco.get("roles_dimension") or {}),
		"tipo_analisis_dimension": marco.get("tipo_analisis_dimension") or "ninguno",
		"filtros": len(marco.get("filtros") or []),
		"conflictos": [
			c.get("tipo") for c in (marco.get("conflictos") or []) if isinstance(c, dict)
		][:5],
		"menciones": [
			{
				"texto": m.get("texto") or "",
				"canonico": m.get("canonico") or "",
			}
			for m in (marco.get("menciones") or [])[:8]
			if isinstance(m, dict)
		],
	}
