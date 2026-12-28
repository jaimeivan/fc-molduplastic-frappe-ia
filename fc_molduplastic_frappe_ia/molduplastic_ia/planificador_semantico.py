"""Planificador semántico: selecciona lectura y decide la siguiente acción (Fase 19).

Los proveedores proponen lecturas; este módulo convierte la selección del
núcleo en una acción de flujo:
- `responder_conteo_entidad`: conteo de entidades del catálogo (Taller/Plaza);
- `responder_catalogo`: listado/existencia/ubicación de catálogo;
- `aplicar_periodo`: seguimiento cuyo único cambio es el período;
- `aclarar`: lecturas materiales similares o lectura marcada ambigua;
- `continuar_flujo`: familias Pieza/Recolección que siguen por el motor
  existente mientras se migran como proveedores en la siguiente pasada.

Módulo puro: no importa Frappe ni consulta la base.
"""

from fc_molduplastic_frappe_ia.molduplastic_ia import nucleo_semantico as _nucleo
from fc_molduplastic_frappe_ia.molduplastic_ia import proveedores_lectura as _proveedores

VERSION_PLANIFICADOR = "2026-12-25.1"


def planificar(
	pregunta, contexto_previo=None, catalog_resolver=None, proveedores_extra=None,
):
	candidatos, seleccion = _proveedores.generar_candidatos(
		pregunta,
		contexto_previo=contexto_previo,
		catalog_resolver=catalog_resolver,
		proveedores_extra=proveedores_extra,
	)
	elegida = seleccion.get("elegida") if isinstance(seleccion.get("elegida"), dict) else None
	meta = seleccion.get("elegida_meta") if isinstance(seleccion.get("elegida_meta"), dict) else {}
	fuente = str(meta.get("fuente") or "")
	if seleccion.get("requiere_aclaracion"):
		accion = "aclarar"
	elif fuente == "conteo_entidad":
		accion = "responder_conteo_entidad"
	elif fuente == "catalogo":
		accion = "responder_catalogo"
	elif fuente == "periodo" and isinstance(contexto_previo, dict) and contexto_previo:
		accion = "aplicar_periodo"
	else:
		accion = "continuar_flujo"
	plan = {
		"version": VERSION_PLANIFICADOR,
		"accion": accion,
		"fuente": fuente,
		"lectura": elegida,
		"seleccion": seleccion,
		"requiere_aclaracion": bool(seleccion.get("requiere_aclaracion")),
		"proveedores": list(seleccion.get("proveedores") or []),
		"candidatos": list(candidatos or []),
	}
	if not elegida and accion != "aclarar":
		plan["accion"] = "continuar_flujo"
	return plan


def resumen_plan(plan):
	"""Resumen serializable del plan para trazas."""
	if not isinstance(plan, dict):
		return {}
	lectura = plan.get("lectura") if isinstance(plan.get("lectura"), dict) else {}
	return {
		"version": plan.get("version") or VERSION_PLANIFICADOR,
		"accion": plan.get("accion") or "",
		"fuente": plan.get("fuente") or "",
		"requiere_aclaracion": bool(plan.get("requiere_aclaracion")),
		"lectura": _nucleo.resumen_lectura(lectura),
		"proveedores": list(plan.get("proveedores") or [])[:8],
	}


def lecturas_validas(candidatos):
	"""Candidatos con lectura tipada mínima; útil para pruebas/auditoría."""
	salida = []
	for item in candidatos or []:
		if not isinstance(item, dict):
			continue
		lectura = item.get("lectura") if isinstance(item.get("lectura"), dict) else item
		if lectura.get("entidad") or lectura.get("operacion"):
			salida.append(lectura)
	return salida
