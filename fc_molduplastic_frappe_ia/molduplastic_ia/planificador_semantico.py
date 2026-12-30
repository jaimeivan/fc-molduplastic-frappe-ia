"""Planificador semántico: selecciona lectura y decide la siguiente acción (Fase 19).

Los proveedores proponen lecturas; este módulo convierte la selección del
núcleo en una acción de flujo:
- `responder_conteo_entidad`: conteo de entidades del catálogo (Taller/Plaza);
- `responder_catalogo`: listado/existencia/ubicación de catálogo;
- `responder_listado_entidad`: listado de una entidad con atributos y medidas
  (p. ej. talleres con plaza y pendientes);
- `aplicar_periodo`: seguimiento cuyo único cambio es el período;
- `aclarar`: lecturas materiales similares o lectura marcada ambigua;
- `responder_medida_unica`: una sola medida reconocida, sin agrupación ni
  comparación; el servidor arma el Query Spec y la tarjeta en código;
- `continuar_flujo`: familias Pieza/Recolección que siguen por el motor
  existente mientras se migran como proveedores en la siguiente pasada.

Módulo puro: no importa Frappe ni consulta la base.
"""

from fc_molduplastic_frappe_ia.molduplastic_ia import medidas as _medidas
from fc_molduplastic_frappe_ia.molduplastic_ia import modelo_semantico as _modelo
from fc_molduplastic_frappe_ia.molduplastic_ia import nucleo_semantico as _nucleo
from fc_molduplastic_frappe_ia.molduplastic_ia import proveedores_lectura as _proveedores

VERSION_PLANIFICADOR = "2026-12-30.1"


def _es_medida_unica(lectura):
	"""True si la lectura es una medida suelta (sin agrupación ni aclaración)."""
	if not isinstance(lectura, dict):
		return False
	if lectura.get("entidad") != "Pieza" or lectura.get("entidad_conteo"):
		return False
	if lectura.get("agrupacion") or lectura.get("dimensiones"):
		return False
	if lectura.get("requiere_aclaracion") or lectura.get("conflictos"):
		return False
	if str(lectura.get("operacion") or "").lower() not in ("conteo", "efectividad"):
		return False
	medida = str(lectura.get("medida") or "").strip().lower()
	clave = _medidas.resolver_expresion(medida)
	if not clave:
		clave = _medidas.resolver_en_texto(lectura.get("texto") or "")
	if not clave or clave == "otra":
		return False
	return clave in _modelo.MEDIDAS or clave in ("piezas", "total")


def planificar(
	pregunta, contexto_previo=None, catalog_resolver=None, proveedores_extra=None,
	filtros=None,
):
	candidatos, seleccion = _proveedores.generar_candidatos(
		pregunta,
		contexto_previo=contexto_previo,
		catalog_resolver=catalog_resolver,
		proveedores_extra=proveedores_extra,
		filtros=filtros,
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
	elif fuente == "listado_entidad":
		accion = "responder_listado_entidad"
	elif fuente == "periodo" and isinstance(contexto_previo, dict) and contexto_previo:
		accion = "aplicar_periodo"
	elif fuente == "seguimiento_delta":
		accion = "aplicar_delta_seguimiento"
	elif fuente == "pieza" and _es_medida_unica(elegida):
		accion = "responder_medida_unica"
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
	if isinstance(elegida, dict) and elegida.get("delta"):
		plan["delta"] = list(elegida.get("delta") or [])
		plan["estado_consulta"] = dict(elegida.get("estado_consulta") or {})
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
		"delta": [
			{"tipo": str(op.get("tipo") or "")}
			for op in (plan.get("delta") or [])
			if isinstance(op, dict) and op.get("tipo")
		][:8],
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
