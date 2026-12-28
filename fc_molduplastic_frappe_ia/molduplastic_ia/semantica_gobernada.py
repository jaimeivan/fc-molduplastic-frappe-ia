"""Capa semántica gobernada: metadatos versionados para BI e IA (Fase 14).

Expone en un único contrato de lectura las métricas, dimensiones, jerarquías,
equivalencias de catálogo, entidades, relaciones y reglas temporales del modelo
semántico, con validación previa a la publicación. Los consumidores (prompt,
ejecutor, UI administrativa y auditoría) deben leer de aquí en lugar de
duplicar listas.

La fuente primaria sigue siendo `modelo_semantico.py`; este módulo es el punto
de publicación/validación y el lugar natural para superponer metadatos
administrados cuando se conecte el DocType correspondiente.

Módulo puro: no importa Frappe.
"""

from fc_molduplastic_frappe_ia.molduplastic_ia import equivalencias as _equivalencias
from fc_molduplastic_frappe_ia.molduplastic_ia import modelo_semantico as _modelo
from fc_molduplastic_frappe_ia.molduplastic_ia import periodo as _periodo

VERSION_CAPA_SEMANTICA = "2026-12-25.1"


def publicar_modelo(overrides=None):
	"""Devuelve el contrato publicado del modelo semántico (dict serializable)."""
	overrides = overrides if isinstance(overrides, dict) else {}
	modelo = {
		"version": _modelo.VERSION_MODELO_SEMANTICO,
		"version_capa": VERSION_CAPA_SEMANTICA,
		"version_periodo": _periodo.VERSION_PERIODO,
		"metricas": {
			clave: {
				"etiqueta": datos.get("etiqueta") or clave,
				"definicion": datos.get("definicion") or "",
				"alias": list(datos.get("alias") or ()),
				"tipo": datos.get("tipo") or "atomica",
				"protegida": clave in _modelo.MEDIDAS_PROTEGIDAS,
				"resultado": datos.get("tipo_resultado") or "",
			}
			for clave, datos in (_modelo.METRICAS or {}).items()
		},
		"dimensiones": {
			doctype: list(_modelo.DIMENSIONES_PIEZA)
			if doctype == "Pieza"
			else list(_modelo.dimensiones_por_doctype(doctype))
			for doctype in _modelo.DOCTYPES
		},
		"campos_por_doctype": {
			doctype: dict((_modelo.CONCEPTO_A_CAMPO_POR_DOCTYPE or {}).get(doctype) or {})
			for doctype in _modelo.DOCTYPES
		},
		"jerarquias": {
			nombre: {
				"descripcion": datos.get("descripcion") or "",
				"campos": list(datos.get("campos") or ()),
				"doctype": datos.get("doctype") or "Pieza",
			}
			for nombre, datos in (_modelo.JERARQUIAS or {}).items()
		},
		"equivalencias": {
			campo: [list(grupo) for grupo in grupos]
			for campo, grupos in (_modelo.EQUIVALENCIAS_CATALOGO or {}).items()
		},
		"reglas_periodo": dict(_modelo.REGLAS_PERIODO or {}),
		"catalogos": {
			campo: dict(datos)
			for campo, datos in (_modelo.CATALOGOS_SEMANTICOS or {}).items()
		},
		"entidades": {
			nombre: dict(datos)
			for nombre, datos in (_modelo.ENTIDADES or {}).items()
		},
		"relaciones": [dict(r) for r in (_modelo.RELACIONES or ())],
		"operadores_filtro": list(_modelo.OPERADORES_FILTRO),
	}
	for clave, valor in overrides.items():
		if clave in modelo:
			modelo[clave] = valor
	return modelo


def validar_publicacion(overrides=None):
	"""Valida el modelo antes de exponerlo; devuelve `{ok, errores}`."""
	errores = []
	try:
		errores.extend(_modelo.validar_modelo() or [])
	except Exception as exc:
		errores.append(f"validar_modelo falló: {exc}")
	publicado = publicar_modelo(overrides)
	for nombre, jerarquia in (publicado.get("jerarquias") or {}).items():
		for campo in jerarquia.get("campos") or ():
			if not str(campo or "").strip():
				errores.append(f"jerarquía {nombre} con campo vacío")
	for campo, grupos in (publicado.get("equivalencias") or {}).items():
		if campo not in (publicado.get("catalogos") or {}):
			errores.append(f"equivalencia sobre catálogo inexistente: {campo}")
		for grupo in grupos:
			if not isinstance(grupo, list) or len(grupo) < 2:
				errores.append(f"grupo de equivalencia inválido en {campo}: {grupo}")
	return {"ok": not errores, "errores": errores, "version": publicado["version"]}


def resolver_equivalencias(campo, valor, catalogo=None):
	"""Variantes equivalentes publicadas para un valor de catálogo."""
	return _equivalencias.variantes_campo(campo, valor, catalogo=catalogo)


def capacidades_periodo():
	"""Contrato visible de reglas temporales que entiende el asistente."""
	return {
		"version": _periodo.VERSION_PERIODO,
		"reglas": dict(_modelo.REGLAS_PERIODO or {}),
	}


def resumen_para_prompt():
	"""Bloque compacto de jerarquías/equivalencias para el prompt del LLM."""
	lineas = ["CAPA SEMÁNTICA GOBERNADA (v%s)" % VERSION_CAPA_SEMANTICA]
	for nombre, datos in (_modelo.JERARQUIAS or {}).items():
		lineas.append(f"- Jerarquía {nombre}: {' > '.join(datos.get('campos') or ())}")
	for campo, grupos in (_modelo.EQUIVALENCIAS_CATALOGO or {}).items():
		for grupo in grupos:
			lineas.append(f"- Equivalencia {campo}: {' = '.join(grupo)}")
	for regla in (_modelo.REGLAS_PERIODO or {}).get("reglas") or ():
		lineas.append(f"- Período: {regla}")
	return "\n".join(lineas)
