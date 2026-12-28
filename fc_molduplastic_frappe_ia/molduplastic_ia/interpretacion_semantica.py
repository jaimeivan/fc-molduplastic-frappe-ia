"""Esqueleto semántico determinista y bloqueo de medidas de negocio.

La lectura determinista de la pregunta (medida, filtros, agrupación, período)
es la fuente de verdad para lo que la pregunta deja explícito. El Query Spec
del modelo puede aportar detalles, pero no puede cambiar silenciosamente una
medida canónica detectada por reglas: por ejemplo, convertir «no han sido
recolectados» en `recolectadas` o `piezas`.

Este módulo es puro: no importa Frappe, no consulta la base y no ejecuta SQL.
"""

from fc_molduplastic_frappe_ia.molduplastic_ia import reglas as _reglas
from fc_molduplastic_frappe_ia.molduplastic_ia.modelo_semantico import (
	ALIASES_CANONICOS,
	MEDIDAS_PROTEGIDAS,
)


# Medidas que tienen una definición de negocio canónica y una estructura de
# agregaciones propia en Pieza. Si la pregunta las deja explícitas, se bloquean
# contra el spec del modelo y contra la supervisión de la interpretación.


def aliases_de_spec(spec):
	"""Alias de agregación normalizados del spec (minúsculas, sin espacios)."""
	if not isinstance(spec, dict):
		return set()
	return {
		str(agg.get("alias") or "").strip().lower()
		for agg in spec.get("aggregations") or []
		if isinstance(agg, dict) and agg.get("alias")
	}


def es_spec_efectividad(spec):
	"""Misma definición mínima que `medidas.es_spec_efectividad`, sin Frappe."""
	alias = aliases_de_spec(spec)
	return (
		bool(alias)
		and len(alias) <= 4
		and {"total", "recolectadas"} <= alias
		and alias
		<= {
			"total",
			"recolectadas",
			"recuperadas",
			"recolectadas_inconsistentes",
			"recolectadas_periodo",
			"inconsistentes_recolectadas",
			"rezagadas_recolectadas",
		}
	)


def crear_esqueleto(descomposicion):
	"""Lectura semántica explícita que no admite ambigüedad de medida."""
	des = descomposicion if isinstance(descomposicion, dict) else {}
	medida = des.get("medida")
	medida = str(medida or "").strip().lower()
	ambiguedades = des.get("ambiguedades") or []
	hay_ambiguedad_medida = any(
		isinstance(a, dict) and a.get("tipo") == "medida" for a in ambiguedades
	)
	medidas_solicitadas = [
		str(m).strip().lower()
		for m in (des.get("medidas_solicitadas") or [])
		if str(m).strip()
	]
	multi_medida = len(medidas_solicitadas) >= 2
	bloqueada = (
		medida in MEDIDAS_PROTEGIDAS
		and bool(medida)
		and not des.get("proyeccion")
		and not multi_medida
		and not hay_ambiguedad_medida
	)
	return {
		"medida": medida if bloqueada else None,
		"medida_detectada": medida,
		"intencion": des.get("intencion") or "",
		"filtros": [
			dict(f) for f in (des.get("filtros") or []) if isinstance(f, dict)
		],
		"agrupacion": list(des.get("agrupacion") or []),
		"periodo": dict(des.get("periodo") or {})
		if isinstance(des.get("periodo"), dict)
		else {},
		"bloqueada": bloqueada,
		"motivo": "" if bloqueada else "medida no explícita o ambigua",
	}


def cumple_medida(spec, medida):
	"""True si el spec expresa la medida canónica pedida."""
	medida = str(medida or "").strip().lower()
	if not medida or not isinstance(spec, dict):
		return True
	if medida == "efectividad":
		return es_spec_efectividad(spec)
	alias = aliases_de_spec(spec)
	requeridos = ALIASES_CANONICOS.get(medida)
	if requeridos:
		return requeridos <= alias
	if medida == "recolectadas":
		return "recolectadas" in alias and "no_recolectadas" not in alias
	return True


def comparar(spec, esqueleto):
	"""Diferencia entre la medida esperada del esqueleto y el spec."""
	esqueleto = esqueleto if isinstance(esqueleto, dict) else {}
	esperada = esqueleto.get("medida")
	finales = sorted(aliases_de_spec(spec))
	cumple = True if not esperada else cumple_medida(spec, esperada)
	return {
		"medida_esperada": esperada,
		"medida_final": finales,
		"cumple": cumple,
		"diferencia": ""
		if cumple
		else f"se esperaba {esperada} y el spec tiene {', '.join(finales) or 'sin agregaciones'}",
	}
