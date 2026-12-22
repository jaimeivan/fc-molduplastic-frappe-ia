"""Motor de alertas proactivas y ejecución de presupuestos (Frappe).

Orquesta las piezas puras de `alertas.py` y `presupuestos.py`:
- evalúa las reglas activas (`IA Regla Alerta`) con el mismo alcance de
  aseguradora que el asistente (`ejecutar` + `validar_spec`);
- registra, actualiza o cierra los hechos en `IA Alerta` sin duplicar;
- enlaza cada alerta con un `IA Indicador` o una conversación que explique el
  hallazgo (se crea una conversación cuando la regla no trae una);
- arma el digest diario o semanal (`IA Resumen Alertas`) y, si el
  administrador configuró destinatarios y correo, lo envía con `frappe.sendmail`;
- expone la ejecución de presupuestos real vs forecast.

Las tareas programadas de `hooks.py` llaman a `tarea_diaria` y
`tarea_semanal`. Nada de esto se ejecuta en la consulta normal del chat.
"""

import datetime
import json
import re

import frappe
from frappe.utils import getdate, now_datetime

from fc_molduplastic_frappe_ia.molduplastic_ia import (
	alertas,
	catalogo_metas,
	catalogo_metricas,
	catalogo_presupuestos,
	medidas,
	metas,
	metricas,
	presupuestos,
	sincronizacion,
)
from fc_molduplastic_frappe_ia.molduplastic_ia.query_executor import ejecutar
from fc_molduplastic_frappe_ia.molduplastic_ia.validate_spec import SpecInvalida, validar_spec

CAMPOS_REGLA = (
	"name", "etiqueta", "tipo_regla", "severidad", "activa", "aseguradora",
	"periodo_alerta", "umbral", "dimension", "valor", "metrica", "meta_objetivo",
	"presupuesto", "indicador", "conversacion", "notas",
)
CAMPOS_ALERTA = (
	"name", "titulo", "estado", "severidad", "regla", "regla_etiqueta",
	"tipo_regla", "fecha_hora", "ultima_vez", "veces", "clave", "metrica",
	"metrica_clave", "aseguradora", "periodo_desde", "periodo_hasta", "valor",
	"valor_meta", "umbral", "diferencia", "indicador", "conversacion",
	"pregunta_sugerida", "cerrada_en", "notificada", "notificada_en", "mensaje",
	"contexto_json",
)
ETIQUETAS_DIMENSION = {
	"region": "región",
	"taller": "taller",
	"plaza": "plaza",
	"marca": "marca",
	"submarca": "submarca",
	"modelo": "modelo",
	"estado": "estado",
	"parte": "tipo de pieza",
	"tipo_carga": "tipo CDR",
	"estatus": "estatus",
	"pais": "país de origen",
	"siniestro": "siniestro",
	"mes": "mes",
	"semana": "semana",
	"anio": "año",
}


# --- configuración y utilidades ---------------------------------------------

def _api():
	from fc_molduplastic_frappe_ia.molduplastic_ia import api as _modulo

	return _modulo


def _lf():
	from fc_molduplastic_frappe_ia.molduplastic_ia import llm_factory as _modulo

	return _modulo


def _bool(valor, defecto=False):
	if valor in (None, ""):
		return defecto
	if isinstance(valor, str):
		return valor.strip().lower() not in ("0", "false", "no", "off", "")
	return bool(int(valor))


def config_alertas():
	"""Configuración efectiva de alertas desde `Molduplastic IA Settings`."""
	try:
		s = frappe.get_cached_doc("Molduplastic IA Settings")
	except Exception:
		return {
			"alertas_activas": True,
			"alertas_frecuencia": "Diario",
			"alertas_frescura_horas": 36.0,
			"alertas_enviar_correo": False,
			"alertas_destinatarios": "",
			"alertas_crear_conversacion": True,
			"umbral_caida_pp": 5.0,
			"umbral_concentracion_pct": 60.0,
			"min_piezas_porcentaje": 50,
		}
	return {
		"alertas_activas": _bool(getattr(s, "alertas_activas", None), True),
		"alertas_frecuencia": (
			getattr(s, "alertas_frecuencia", None) or "Diario"
		),
		"alertas_frescura_horas": float(getattr(s, "alertas_frescura_horas", None) or 36),
		"alertas_enviar_correo": _bool(
			getattr(s, "alertas_enviar_correo", None), False
		),
		"alertas_destinatarios": getattr(s, "alertas_destinatarios", None) or "",
		"alertas_crear_conversacion": _bool(
			getattr(s, "alertas_crear_conversacion", None), True
		),
		"umbral_caida_pp": float(getattr(s, "umbral_caida_pp", None) or 5),
		"umbral_concentracion_pct": float(
			getattr(s, "umbral_concentracion_pct", None) or 60
		),
		"min_piezas_porcentaje": int(
			getattr(s, "min_piezas_porcentaje", None) or 50
		),
	}


def _ahora():
	return now_datetime()


def _hoy():
	try:
		return getdate(frappe.utils.nowdate())
	except Exception:
		return datetime.date.today()


def _como_dt(valor):
	if isinstance(valor, datetime.datetime):
		return valor
	if isinstance(valor, datetime.date):
		return datetime.datetime(valor.year, valor.month, valor.day)
	from fc_molduplastic_frappe_ia.molduplastic_ia import alertas as _alertas

	return _alertas._como_datetime(valor) or _ahora()


def _rango_texto(rango):
	desde, hasta = alertas.rango_a_texto(rango)
	if not desde or not hasta:
		return None
	return desde, hasta


def _json_texto(valor):
	try:
		return json.dumps(valor, ensure_ascii=False, default=str)
	except Exception:
		return "{}"


def _json_lectura(texto, defecto=None):
	if isinstance(texto, (dict, list)):
		return texto
	if not texto:
		return defecto
	try:
		return json.loads(texto)
	except Exception:
		return defecto


# --- alcance y medición -----------------------------------------------------

def _filtro_de_dimension(dimension, valor):
	"""(campo, condición) para acotar por una dimensión semántica."""
	dimension = metas.limpiar_dimension(dimension)
	if not dimension or valor in (None, ""):
		return None, None
	campo = metas._CAMPO_POR_CONCEPTO.get(dimension)
	if not campo:
		return None, None
	texto = str(valor).strip()
	if dimension == "estado":
		return campo, _api()._condicion_de_estado(texto)
	if dimension == "submarca":
		return campo, ["like", f"{texto}%"]
	if dimension in ("plaza", "pais"):
		return campo, ["=", texto.upper()]
	if dimension in ("modelo", "tipo_carga", "estatus"):
		return campo, ["=", int(texto) if texto.isdigit() else texto]
	return campo, ["=", texto]


def _filtros_de_alcance(regla):
	regla = regla if isinstance(regla, dict) else {}
	campo, cond = _filtro_de_dimension(regla.get("dimension"), regla.get("valor"))
	if not campo:
		return {}
	return {campo: cond}


def _filtros_de_alcance_lista(alcance):
	filtros = {}
	for fila in alcance or []:
		if not isinstance(fila, dict):
			continue
		campo, cond = _filtro_de_dimension(fila.get("dimension"), fila.get("valor"))
		if campo:
			filtros[campo] = cond
	return filtros


def _ejecutar_complementaria(spec, alcance):
	spec = validar_spec(spec)
	return ejecutar(spec, user="Administrator", alcance=alcance or "TODAS")


def _plan_de_metrica(clave_o_nombre):
	"""Plan evaluable de una métrica validada (medida base o fórmula)."""
	if not clave_o_nombre:
		return None
	try:
		filas = catalogo_metricas.filas_validadas(usa_cache=False)
	except TypeError:
		filas = catalogo_metricas.filas_validadas()
	definiciones = catalogo_metricas.definiciones_custom()
	for fila in filas:
		if fila.get("name") == clave_o_nombre or fila.get("clave") == clave_o_nombre:
			try:
				plan = metricas.preparar_metrica(fila, definiciones)
				plan["name"] = fila.get("name") or ""
				return plan
			except Exception:
				return None
	return None


def _medir_efectividad_rango(filtros, rango, alcance):
	"""Efectividad (A1 + A2 / ingresadas) del rango, con filtros de valor."""
	desde, hasta = _rango_texto(rango)
	if not desde:
		return {"pct": None, "ingresadas": 0, "recolectadas": 0}
	api = _api()
	lf = _lf()
	spec = {
		"doctype": "Pieza",
		"fields": [],
		"filters": dict(filtros or {}),
		"aggregations": api._aggs_efectividad(desde, hasta),
		"group_by": [],
		"order_by": [],
		"limit": 1,
		"render_chart": None,
		"out_of_scope": False,
	}
	spec = validar_spec(spec)
	resultado = ejecutar(spec, user="Administrator", alcance=alcance or "TODAS")
	filas = lf._porcentajes(spec, resultado)
	if not filas:
		return {"pct": None, "ingresadas": 0, "recolectadas": 0}
	fila = filas[0]
	return {
		"pct": fila.get("pct"),
		"ingresadas": fila.get("total") or 0,
		"recolectadas": fila.get("recuperadas") or 0,
		"no_recolectadas": max(
			0, (fila.get("total") or 0) - (fila.get("recuperadas") or 0)
		),
	}


def _aliases_necesarios(dependencia):
	"""Alias SQL que la medida realmente usa al evaluar `valor_en_fila`."""
	base = medidas.definicion(dependencia) or {}
	if not base:
		return set()
	if base.get("tipo") == "paraguas":
		salida = set()
		for componente in base.get("componentes") or []:
			salida |= _aliases_necesarios(componente)
		return salida
	if (base.get("operacion_salida") or "alias") == "ratio":
		return set(base.get("numerador_salida") or ()) | set(
			base.get("denominador_salida") or ()
		)
	return set(base.get("aliases_salida") or ())


def _condicion_es_between_carga(cond, desde, hasta):
	if isinstance(cond, list) and len(cond) >= 3 and str(cond[0]).lower() == "between":
		return str(cond[1]) == str(desde) and str(cond[2]) == str(hasta)
	if isinstance(cond, list) and cond and isinstance(cond[0], list):
		return any(_condicion_es_between_carga(c, desde, hasta) for c in cond)
	return False


def _medir_metrica(plan, filtros, rango, alcance):
	"""Valor de una métrica gobernada/no agrupada en un rango y alcance.

	Solo pide las agregaciones que la expresión usa (por ejemplo, una medida
	publicada que internamente trae tres categorías no calcula las que no lee) y
	agrega el `fecha_hora_carga between` al WHERE global cuando todas las
	agregaciones usadas se anclan a la carga del período. Así los presupuestos y
	alertas sobre métricas de período no recorren toda la tabla.
	"""
	if not isinstance(plan, dict) or not plan.get("dependencias"):
		return None
	desde, hasta = _rango_texto(rango)
	if not desde:
		return None
	api = _api()
	requeridos = set()
	for dependencia in plan.get("dependencias") or []:
		requeridos |= _aliases_necesarios(dependencia)
	aggs = []
	vistos = set()
	for dependencia in plan.get("dependencias") or []:
		for agg in api._aggs_genericas_de_medida(dependencia, desde, hasta):
			if not isinstance(agg, dict):
				continue
			alias = str(agg.get("alias") or "").lower()
			if requeridos and alias not in requeridos:
				continue
			if alias and alias in vistos:
				continue
			if alias:
				vistos.add(alias)
			aggs.append(agg)
	if not aggs:
		return None
	filtros_globales = dict(filtros or {})
	solo_carga = all(
		_condicion_es_between_carga((agg.get("filtros") or {}).get("fecha_hora_carga"), desde, hasta)
		for agg in aggs
	)
	if solo_carga and "fecha_hora_carga" not in filtros_globales:
		filtros_globales["fecha_hora_carga"] = ["between", desde, hasta]
	spec = {
		"doctype": "Pieza",
		"fields": [],
		"filters": filtros_globales,
		"aggregations": aggs,
		"group_by": [],
		"order_by": [],
		"limit": 1,
		"render_chart": None,
		"out_of_scope": False,
	}
	spec = validar_spec(spec)
	resultado = ejecutar(spec, user="Administrator", alcance=alcance or "TODAS")
	columnas = [str(c).lower() for c in (resultado.get("columnas") or [])]
	for fila in resultado.get("filas") or []:
		valores = {
			columna: fila[i] if i < len(fila) else None
			for i, columna in enumerate(columnas)
		}
		valor = metricas.evaluar_metrica(plan, valores)
		if valor is None:
			continue
		try:
			return float(valor)
		except (TypeError, ValueError):
			return None
	return None


def _valor_de_grupo(valor, dimension):
	if valor not in (None, ""):
		try:
			lf = _lf()
			campo = metas._CAMPO_POR_CONCEPTO.get(dimension) or dimension
			if campo == "id_estatus":
				return lf._estatus_legible(valor)
			return lf._valor_legible(valor, campo)
		except Exception:
			return str(valor)
	return f"Sin {ETIQUETAS_DIMENSION.get(dimension, dimension)}"


def _grupos_pendientes(dimension, filtros, rango, alcance):
	"""Grupos con piezas pendientes del período (para concentración)."""
	campo = metas._CAMPO_POR_CONCEPTO.get(dimension)
	if not campo:
		return []
	desde, hasta = _rango_texto(rango)
	if not desde:
		return []
	condiciones = {
		**dict(filtros or {}),
		"fecha_hora_carga": ["between", desde, hasta],
		"recolectable": ["=", 1],
		"id_estatus": ["is", "empty"],
		"fecha_hora_recoleccion": ["is", "empty"],
	}
	spec = {
		"doctype": "Pieza",
		"fields": [],
		"filters": condiciones,
		"aggregations": [
			{"func": "count", "field": "*", "alias": "pendientes"}
		],
		"group_by": [campo],
		"order_by": [{"field": "pendientes", "dir": "desc"}],
		"limit": 500,
		"render_chart": None,
		"out_of_scope": False,
	}
	spec = validar_spec(spec)
	resultado = ejecutar(spec, user="Administrator", alcance=alcance or "TODAS")
	columnas = [str(c).lower() for c in (resultado.get("columnas") or [])]
	indice_dim = columnas.index(campo.lower()) if campo.lower() in columnas else 0
	indice_val = (
		columnas.index("pendientes") if "pendientes" in columnas
		else (1 if len(columnas) > 1 else 0)
	)
	grupos = []
	for fila in resultado.get("filas") or []:
		if not fila:
			continue
		valor = fila[indice_val] if indice_val < len(fila) else 0
		grupos.append(
			{
				"grupo": _valor_de_grupo(
					fila[indice_dim] if indice_dim < len(fila) else None, dimension
				),
				"valor": valor or 0,
			}
		)
	return grupos


# --- evaluación de una regla ------------------------------------------------

def _regla_dict(regla):
	if isinstance(regla, dict):
		return dict(regla)
	if hasattr(regla, "as_dict"):
		return dict(regla.as_dict())
	return dict(getattr(regla, "__dict__", {}) or {})


def _base_outcome(regla, tipo, clave_contexto):
	return {
		"regla": regla.get("name") or regla.get("etiqueta") or "",
		"regla_etiqueta": regla.get("etiqueta") or "",
		"tipo": tipo,
		"clave_contexto": str(clave_contexto or ""),
		"dispara": False,
		"severidad": regla.get("severidad") or "Media",
		"titulo": alertas.etiqueta_tipo(tipo),
		"mensaje": "",
		"valor": None,
		"valor_meta": None,
		"umbral": None,
		"diferencia": None,
		"metrica": regla.get("metrica") or "",
		"metrica_clave": "",
		"aseguradora": regla.get("aseguradora") or "",
		"periodo_desde": None,
		"periodo_hasta": None,
		"pregunta_sugerida": "",
		"contexto": {},
	}


def _evaluar_caida(regla, ahora, hoy):
	tipo = "caida_efectividad"
	outcome = _base_outcome(regla, tipo, "")
	cfg = config_alertas()
	periodo = regla.get("periodo_alerta") or "Mes actual"
	rangos = alertas.rango_de_regla(periodo, hoy)
	filtros = _filtros_de_alcance(regla)
	alcance = regla.get("aseguradora") or "TODAS"
	actual = _medir_efectividad_rango(filtros, rangos["actual"], alcance)
	previo = _medir_efectividad_rango(filtros, rangos["previo"], alcance)
	umbral = float(regla.get("umbral") or cfg.get("umbral_caida_pp") or 5)
	min_base = int(cfg.get("min_piezas_porcentaje") or 50)
	eval_result = alertas.evaluar_caida_efectividad(
		actual.get("pct"), previo.get("pct"), umbral,
		actual.get("ingresadas"), previo.get("ingresadas"),
		min_base=min_base, etiqueta_periodo=alertas.periodo_legible(rangos["actual"]),
	)
	clave_ctx = "|".join(
		[
			periodo,
			str(regla.get("dimension") or ""),
			str(regla.get("valor") or ""),
			str(regla.get("aseguradora") or "TODAS"),
		]
	)
	outcome.update(
		{
			"clave_contexto": clave_ctx,
			"dispara": bool(eval_result.get("dispara")),
			"severidad": alertas.severidad_maxima(
				eval_result.get("severidad"), regla.get("severidad")
			),
			"titulo": eval_result.get("titulo") or outcome["titulo"],
			"mensaje": eval_result.get("mensaje") or (
				"No hay datos suficientes para evaluar la caída de efectividad."
			),
			"valor": eval_result.get("valor"),
			"valor_meta": eval_result.get("valor_previo"),
			"umbral": umbral,
			"diferencia": (
				round(
					float(eval_result.get("valor") or 0)
					- float(eval_result.get("valor_previo") or 0), 1
				)
				if eval_result.get("valor") is not None
				and eval_result.get("valor_previo") is not None
				else None
			),
			"periodo_desde": rangos["actual"][0].isoformat(),
			"periodo_hasta": rangos["actual"][1].isoformat(),
			"pregunta_sugerida": alertas.pregunta_sugerida(tipo),
			"contexto": {
				"periodo_regla": periodo,
				"actual": {
					"desde": rangos["actual"][0].isoformat(),
					"hasta": rangos["actual"][1].isoformat(),
					**actual,
				},
				"previo": {
					"desde": rangos["previo"][0].isoformat(),
					"hasta": rangos["previo"][1].isoformat(),
					**previo,
				},
				"filtros": filtros,
				"umbral": umbral,
				"min_base": min_base,
				"motivo": eval_result.get("motivo") or "",
			},
		}
	)
	return [outcome]


def _evaluar_concentracion(regla, ahora, hoy):
	tipo = "concentracion_pendientes"
	dimension = metas.limpiar_dimension(regla.get("dimension")) or "region"
	outcome = _base_outcome(regla, tipo, "")
	if dimension not in metas.DIMENSIONES:
		outcome["error"] = f"Dimensión no válida para concentración: {dimension}."
		return [outcome]
	cfg = config_alertas()
	periodo = regla.get("periodo_alerta") or "Mes actual"
	rango = alertas.rango_de_regla(periodo, hoy)["actual"]
	filtros = _filtros_de_alcance(regla)
	alcance = regla.get("aseguradora") or "TODAS"
	grupos = _grupos_pendientes(dimension, filtros, rango, alcance)
	umbral = float(
		regla.get("umbral") or cfg.get("umbral_concentracion_pct") or 60
	)
	etiqueta_dim = ETIQUETAS_DIMENSION.get(dimension, dimension)
	eval_result = alertas.evaluar_concentracion_pendientes(
		grupos, umbral, 1, etiqueta_dim
	)
	clave_ctx = "|".join(
		[periodo, dimension, str(regla.get("aseguradora") or "TODAS")]
	)
	outcome.update(
		{
			"clave_contexto": clave_ctx,
			"dispara": bool(eval_result.get("dispara")),
			"severidad": alertas.severidad_maxima(
				eval_result.get("severidad"), regla.get("severidad")
			),
			"titulo": eval_result.get("titulo") or outcome["titulo"],
			"mensaje": eval_result.get("mensaje") or (
				f"No hay piezas pendientes suficientes por {etiqueta_dim}."
			),
			"valor": eval_result.get("porcentaje"),
			"valor_meta": eval_result.get("total"),
			"umbral": umbral,
			"diferencia": (
				round(
					float(eval_result.get("porcentaje") or 0) - float(umbral), 1
				)
				if eval_result.get("porcentaje") is not None
				else None
			),
			"periodo_desde": rango[0].isoformat(),
			"periodo_hasta": rango[1].isoformat(),
			"pregunta_sugerida": alertas.pregunta_sugerida(
				tipo, {"dimension": etiqueta_dim}
			),
			"contexto": {
				"periodo_regla": periodo,
				"dimension": dimension,
				"grupos": eval_result.get("grupos") or [],
				"top": eval_result.get("grupo"),
				"porcentaje": eval_result.get("porcentaje"),
				"top3_pct": eval_result.get("top3_pct"),
				"total": eval_result.get("total"),
				"filtros": filtros,
				"umbral": umbral,
				"motivo": eval_result.get("motivo") or "",
			},
		}
	)
	return [outcome]


def _resolver_kpi(regla, hoy):
	# La ventana de una regla KPI la decide `periodo_alerta` (Mes actual, Mes
	# anterior o Año actual). La `IA Meta` enlazada aporta el valor objetivo,
	# la tolerancia y su alcance; si el administrador quiere otro período fijo,
	# crea una meta con ese período y ajusta la regla.
	periodo = regla.get("periodo_alerta") or "Mes actual"
	if periodo not in alertas.PERIODOS_REGLA:
		periodo = "Mes actual"
	if regla.get("meta_objetivo"):
		meta = None
		try:
			meta = next(
				(
					m for m in catalogo_metas.metas_activas(usa_cache=False)
					if m.get("name") == regla.get("meta_objetivo")
				),
				None,
			)
		except TypeError:
			meta = next(
				(
					m for m in catalogo_metas.metas_activas()
					if m.get("name") == regla.get("meta_objetivo")
				),
				None,
			)
		if not meta:
			return None, None, None, None, "La meta enlazada no existe o está Inactiva."
		plan = _plan_de_metrica(meta.get("metrica") or meta.get("metrica_clave"))
		if not plan:
			return None, None, None, None, "La métrica de la meta no está Validada."
		rango = alertas.rango_de_regla(periodo, hoy)["actual"]
		if not rango:
			return None, None, None, None, "El período de la regla no es válido."
		meta_eval = dict(meta)
		meta_eval["etiqueta"] = meta.get("etiqueta") or plan.get("etiqueta")
		filtros = {
			**_filtros_de_alcance(regla),
			**_filtros_de_alcance_lista(meta.get("alcance")),
		}
		return plan, meta_eval, rango, filtros, ""
	plan = _plan_de_metrica(regla.get("metrica"))
	if not plan:
		return None, None, None, None, "La métrica enlazada no existe o no está Validada."
	meta_valor = plan.get("meta_por_defecto")
	if meta_valor in (None, ""):
		return None, None, None, None, "La métrica no tiene meta por defecto; enlaza una Meta."
	rango = alertas.rango_de_regla(periodo, hoy)["actual"]
	meta_eval = {
		"name": "",
		"metrica": plan.get("clave"),
		"metrica_clave": plan.get("clave"),
		"etiqueta": plan.get("etiqueta"),
		"meta_valor": float(meta_valor),
		"tolerancia": 0,
		"direccion": plan.get("direccion") or "Neutral",
		"alcance": [],
	}
	return plan, meta_eval, rango, _filtros_de_alcance(regla), ""


def _evaluar_kpi(regla, ahora, hoy):
	tipo = "kpi_bajo_meta"
	plan, meta_eval, rango, filtros, error = _resolver_kpi(regla, hoy)
	outcome = _base_outcome(regla, tipo, "")
	if error:
		outcome["error"] = error
		return [outcome]
	alcance = regla.get("aseguradora") or "TODAS"
	valor = _medir_metrica(plan, filtros, rango, alcance)
	eval_result = alertas.evaluar_kpi_bajo_meta(
		valor, meta_eval, plan, etiqueta=plan.get("etiqueta") or meta_eval.get("etiqueta")
	)
	# Solo el inicio del período identifica el hecho: en "Mes actual" el fin es
	# hoy y cambia cada día; si se usara el fin se crearía una alerta nueva
	# cada día en vez de actualizar la misma.
	clave_ctx = "|".join(
		[
			str(meta_eval.get("name") or ""),
			str(plan.get("clave") or ""),
			regla.get("periodo_alerta") or "Mes actual",
			rango[0].isoformat() if hasattr(rango[0], "isoformat") else str(rango[0]),
			str(regla.get("aseguradora") or "TODAS"),
		]
	)
	outcome.update(
		{
			"clave_contexto": clave_ctx,
			"dispara": bool(eval_result.get("dispara")),
			"severidad": alertas.severidad_maxima(
				eval_result.get("severidad"), regla.get("severidad")
			),
			"titulo": eval_result.get("titulo") or outcome["titulo"],
			"mensaje": eval_result.get("mensaje") or (
				"No hay datos para evaluar el KPI contra su meta."
			),
			"valor": eval_result.get("valor"),
			"valor_meta": eval_result.get("valor_meta"),
			"umbral": eval_result.get("umbral"),
			"diferencia": eval_result.get("diferencia"),
			"metrica": plan.get("name") or regla.get("metrica") or "",
			"metrica_clave": plan.get("clave") or "",
			"periodo_desde": (
				rango[0].isoformat() if hasattr(rango[0], "isoformat") else str(rango[0])
			),
			"periodo_hasta": (
				rango[1].isoformat() if hasattr(rango[1], "isoformat") else str(rango[1])
			),
			"pregunta_sugerida": alertas.pregunta_sugerida(
				tipo, {"etiqueta": plan.get("etiqueta") or meta_eval.get("etiqueta")}
			),
			"contexto": {
				"meta": meta_eval.get("name") or "",
				"periodo_regla": regla.get("periodo_alerta") or "Mes actual",
				"metrica_clave": plan.get("clave"),
				"unidad": plan.get("unidad"),
				"cumplimiento": eval_result.get("cumplimiento"),
				"filtros": filtros,
				"umbral": eval_result.get("umbral"),
				"motivo": eval_result.get("motivo") or "",
			},
		}
	)
	return [outcome]


def _evaluar_frescura(regla, ahora, hoy):
	tipo = "frescura_datos"
	outcome = _base_outcome(regla, tipo, "")
	cfg = config_alertas()
	try:
		resumen = sincronizacion.resumen_actualizacion() or {}
	except Exception as e:
		outcome["error"] = f"No se pudo leer la sincronización: {e}"
		return [outcome]
	ultima = resumen.get("ultima") or {}
	ultimo_intento = resumen.get("ultimo_intento") or {}
	ultima_fecha = ultima.get("fin")
	limite = float(
		regla.get("umbral") or cfg.get("alertas_frescura_horas") or 36
	)
	eval_result = alertas.evaluar_frescura(ultima_fecha, ahora, limite)
	clave_ctx = str(regla.get("aseguradora") or "TODAS")
	outcome.update(
		{
			"clave_contexto": clave_ctx,
			"dispara": bool(eval_result.get("dispara")),
			"severidad": alertas.severidad_maxima(
				eval_result.get("severidad"), regla.get("severidad")
			),
			"titulo": eval_result.get("titulo") or outcome["titulo"],
			"mensaje": eval_result.get("mensaje") or "",
			"valor": eval_result.get("horas"),
			"umbral": eval_result.get("limite_horas"),
			"diferencia": (
				round(float(eval_result.get("horas")) - float(eval_result.get("limite_horas")), 1)
				if eval_result.get("horas") is not None
				else None
			),
			"pregunta_sugerida": alertas.pregunta_sugerida(tipo),
			"contexto": {
				"ultima": ultima or None,
				"ultimo_intento": ultimo_intento or None,
				"limite_horas": limite,
				"horas": eval_result.get("horas"),
				"motivo": eval_result.get("motivo") or "",
			},
		}
	)
	return [outcome]


def _evaluar_presupuesto_dict(presupuesto, hoy=None, alcance=None):
	"""Ejecución real/forecast/presupuesto de un documento o dict."""
	presupuesto = dict(presupuesto or {})
	hoy = hoy or _hoy()
	etiqueta = presupuesto.get("etiqueta") or presupuesto.get("name") or "Presupuesto"
	plan = _plan_de_metrica(presupuesto.get("metrica") or presupuesto.get("metrica_clave"))
	if not plan:
		return {
			"ok": False,
			"presupuesto": {"name": presupuesto.get("name"), "etiqueta": etiqueta},
			"error": "La métrica del presupuesto no existe o no está Validada.",
		}
	rango = presupuestos.rango_presupuesto(presupuesto, hoy=hoy)
	if not rango:
		return {
			"ok": False,
			"presupuesto": {"name": presupuesto.get("name"), "etiqueta": etiqueta},
			"error": "El período del presupuesto no es válido.",
		}
	filtros = _filtros_de_alcance_lista(presupuesto.get("alcance"))
	alcance_efectivo = (
		presupuesto.get("aseguradora") or alcance or "TODAS"
	)
	try:
		real = _medir_metrica(plan, filtros, rango, alcance_efectivo)
		previo = presupuestos.rango_anterior(rango)
		real_anterior = (
			_medir_metrica(plan, filtros, previo, alcance_efectivo)
			if previo
			else None
		)
	except (SpecInvalida, frappe.PermissionError) as e:
		return {
			"ok": False,
			"presupuesto": {"name": presupuesto.get("name"), "etiqueta": etiqueta},
			"error": str(e),
		}
	presupuesto_eval = {
		**presupuesto,
		"unidad": plan.get("unidad") or "Número",
		"direccion": plan.get("direccion") or "Mayor es mejor",
	}
	evaluacion = presupuestos.evaluar_presupuesto(
		presupuesto_eval, real, hoy=hoy, real_anterior=real_anterior
	)
	if evaluacion is None:
		return {
			"ok": False,
			"presupuesto": {"name": presupuesto.get("name"), "etiqueta": etiqueta},
			"error": "El presupuesto no tiene valor presupuestado válido.",
		}
	unidad = plan.get("unidad") or "Número"
	evaluacion["etiqueta"] = etiqueta
	evaluacion["unidad"] = unidad
	evaluacion["metrica_clave"] = plan.get("clave") or ""
	evaluacion["metrica"] = plan.get("name") or presupuesto.get("metrica") or ""
	formateado = {
		"real": metricas.formatear_valor(evaluacion.get("real"), unidad),
		"presupuestado": metricas.formatear_valor(
			evaluacion.get("presupuestado"), unidad
		),
		"forecast": metricas.formatear_valor(evaluacion.get("forecast"), unidad),
		"esperado": metricas.formatear_valor(evaluacion.get("esperado"), unidad),
	}
	return {
		"ok": True,
		"presupuesto": {
			"name": presupuesto.get("name"),
			"etiqueta": etiqueta,
			"metrica": plan.get("name") or presupuesto.get("metrica") or "",
			"metrica_clave": plan.get("clave") or "",
			"aseguradora": presupuesto.get("aseguradora") or "",
			"periodo": presupuesto.get("periodo") or "",
			"anio": presupuesto.get("anio"),
			"periodo_numero": presupuesto.get("periodo_numero"),
			"valor_presupuestado": evaluacion.get("presupuestado"),
			"tolerancia_pct": evaluacion.get("tolerancia_pct"),
			"estado": presupuesto.get("estado") or "",
			"alcance": presupuesto.get("alcance") or [],
		},
		"metrica": {
			"clave": plan.get("clave"),
			"etiqueta": plan.get("etiqueta"),
			"unidad": unidad,
			"direccion": plan.get("direccion"),
		},
		"periodo": evaluacion.get("periodo"),
		"real": evaluacion.get("real"),
		"forecast": evaluacion.get("forecast"),
		"forecast_metodo": evaluacion.get("forecast_metodo"),
		"evaluacion": evaluacion,
		"formateado": formateado,
	}


def _evaluar_desviacion(regla, ahora, hoy):
	tipo = "desviacion_presupuesto"
	outcomes = []
	config = config_alertas()
	presupuesto_id = regla.get("presupuesto")
	presupuestos_lista = []
	if presupuesto_id:
		presupuesto = None
		try:
			presupuesto = catalogo_presupuestos.presupuesto_por_nombre(
				presupuesto_id, usa_cache=False
			)
		except TypeError:
			presupuesto = catalogo_presupuestos.presupuesto_por_nombre(presupuesto_id)
		if not presupuesto:
			outcome = _base_outcome(regla, tipo, presupuesto_id)
			outcome["error"] = "El presupuesto enlazado no existe o está Inactivo."
			return [outcome]
		presupuestos_lista = [presupuesto]
	else:
		try:
			todos = catalogo_presupuestos.presupuestos_activos(usa_cache=False)
		except TypeError:
			todos = catalogo_presupuestos.presupuestos_activos()
		aseguradora_regla = str(regla.get("aseguradora") or "")
		presupuestos_lista = [
			p for p in todos
			if not aseguradora_regla
			or not p.get("aseguradora")
			or str(p.get("aseguradora")) == aseguradora_regla
		]
	if not presupuestos_lista:
		outcome = _base_outcome(regla, tipo, "")
		outcome["mensaje"] = "No hay presupuestos activos para evaluar."
		outcomes.append(outcome)
		return outcomes
	for presupuesto in presupuestos_lista:
		outcome = _base_outcome(regla, tipo, presupuesto.get("name") or "")
		alcance = regla.get("aseguradora") or presupuesto.get("aseguradora") or "TODAS"
		resultado = _evaluar_presupuesto_dict(
			presupuesto, hoy=hoy, alcance=alcance
		)
		if not resultado.get("ok"):
			outcome["error"] = resultado.get("error") or "No se pudo evaluar el presupuesto."
			outcomes.append(outcome)
			continue
		evaluacion = resultado.get("evaluacion") or {}
		umbral_regla = float(regla.get("umbral") or 0) or None
		eval_result = alertas.evaluar_desviacion_presupuesto(
			evaluacion, umbral_regla, etiqueta=presupuesto.get("etiqueta") or ""
		)
		outcome.update(
			{
				"aseguradora": presupuesto.get("aseguradora") or regla.get("aseguradora") or "",
				"metrica": resultado.get("presupuesto", {}).get("metrica") or "",
				"metrica_clave": resultado.get("metrica", {}).get("clave") or "",
				"dispara": bool(eval_result.get("dispara")),
				"severidad": alertas.severidad_maxima(
					eval_result.get("severidad"), regla.get("severidad")
				),
				"titulo": eval_result.get("titulo") or outcome["titulo"],
				"mensaje": eval_result.get("mensaje") or "",
				"valor": eval_result.get("valor"),
				"valor_meta": eval_result.get("valor_meta"),
				"umbral": eval_result.get("umbral"),
				"diferencia": eval_result.get("desviacion_pct"),
				"periodo_desde": (resultado.get("periodo") or {}).get("desde"),
				"periodo_hasta": (resultado.get("periodo") or {}).get("hasta"),
				"pregunta_sugerida": alertas.pregunta_sugerida(
					tipo, {"etiqueta": presupuesto.get("etiqueta") or ""}
				),
				"contexto": {
					"presupuesto": presupuesto.get("name"),
					"evaluacion": evaluacion,
					"formateado": resultado.get("formateado") or {},
					"motivo": eval_result.get("motivo") or "",
				},
			}
		)
		outcomes.append(outcome)
	return outcomes


def evaluar_regla(regla, ahora=None):
	"""Evalúa una regla y devuelve una lista de outcomes (una por presupuesto)."""
	regla = _regla_dict(regla)
	ahora = _como_dt(ahora) if ahora is not None else _ahora()
	hoy = ahora.date()
	tipo = alertas.tipo_canonico(regla.get("tipo_regla"))
	if not tipo:
		outcome = _base_outcome(regla, "", "")
		outcome["error"] = f"Tipo de regla desconocido: {regla.get('tipo_regla')}."
		return [outcome]
	try:
		if tipo == "caida_efectividad":
			return _evaluar_caida(regla, ahora, hoy)
		if tipo == "concentracion_pendientes":
			return _evaluar_concentracion(regla, ahora, hoy)
		if tipo == "kpi_bajo_meta":
			return _evaluar_kpi(regla, ahora, hoy)
		if tipo == "frescura_datos":
			return _evaluar_frescura(regla, ahora, hoy)
		if tipo == "desviacion_presupuesto":
			return _evaluar_desviacion(regla, ahora, hoy)
	except Exception as e:
		frappe.log_error(
			title="IA alertas: evaluar regla",
			message=f"{regla.get('name') or regla.get('etiqueta')}: {frappe.get_traceback()}",
		)
		outcome = _base_outcome(regla, tipo, "")
		outcome["error"] = str(e)
		return [outcome]
	outcome = _base_outcome(regla, tipo, "")
	outcome["error"] = f"Tipo de regla sin evaluador: {tipo}."
	return [outcome]


# --- registro de alertas, conversación enlazada y notificación -------------

def _resumen_error(exc):
	return str(exc or "")[:140]


def _clave_de_outcome(regla, outcome):
	return alertas.clave_alerta(
		regla.get("name") or regla.get("etiqueta") or outcome.get("regla") or "",
		outcome.get("tipo"),
		outcome.get("clave_contexto") or "",
		outcome.get("metrica_clave") or "",
	)


def _crear_conversacion_de_alerta(datos, regla, ahora):
	if not config_alertas().get("alertas_crear_conversacion", True):
		return None
	try:
		titulo = f"Alerta: {datos.get('titulo') or 'Hallazgo'}"[:140]
		partes = [
			f"**{datos.get('titulo') or 'Alerta'}**",
			datos.get("mensaje") or "",
		]
		if datos.get("periodo_desde") or datos.get("periodo_hasta"):
			partes.append(
				f"Período: {str(datos.get('periodo_desde') or '')[:10]} a "
				f"{str(datos.get('periodo_hasta') or '')[:10]}"
			)
		if regla.get("etiqueta"):
			partes.append(f"Regla: {regla.get('etiqueta')}")
		if datos.get("pregunta_sugerida"):
			partes.append(f"Pregunta sugerida: {datos.get('pregunta_sugerida')}")
		contenido = "\n\n".join([p for p in partes if p])
		aseguradora = regla.get("aseguradora") or None
		conv = frappe.get_doc(
			{
				"doctype": "IA Conversacion",
				"titulo": titulo,
				"estado": "Abierta",
				"usuario": "Administrator",
				"aseguradora": aseguradora,
				"universo": aseguradora or "TODAS",
				"ultima_actividad": ahora,
				"mensajes": [
					{
						"doctype": "IA Mensaje",
						"rol": "asistente",
						"fecha_hora": ahora,
						"contenido": contenido,
						"universo": "Todas las aseguradoras" if not aseguradora else aseguradora,
						"alcance_id": aseguradora or "TODAS",
						"datos_json": _json_texto(
							{
								"alerta": {
									"titulo": datos.get("titulo"),
									"severidad": datos.get("severidad"),
									"mensaje": datos.get("mensaje"),
									"pregunta_sugerida": datos.get("pregunta_sugerida"),
								}
							}
						),
					}
				],
			}
		)
		conv.insert(ignore_permissions=True)
		return conv.name
	except Exception:
		frappe.log_error(
			title="IA alertas: conversación",
			message=frappe.get_traceback(),
		)
		return None


def registrar_resultado(regla, outcome, ahora=None):
	"""Crea, actualiza o cierra la alerta del outcome sin duplicar hechos."""
	regla = _regla_dict(regla)
	ahora = _como_dt(ahora) if ahora is not None else _ahora()
	clave = _clave_de_outcome(regla, outcome)
	abiertas = frappe.get_all(
		"IA Alerta",
		filters={"clave": clave, "estado": ["in", ["Abierta", "Reconocida"]]},
		fields=["name", "veces", "estado", "conversacion"],
		order_by="fecha_hora desc",
		limit=20,
	)
	if not outcome.get("dispara"):
		cerradas = 0
		for fila in abiertas:
			doc = frappe.get_doc("IA Alerta", fila["name"])
			doc.estado = "Cerrada"
			doc.cerrada_en = ahora
			doc.ultima_vez = ahora
			doc.save(ignore_permissions=True)
			cerradas += 1
		return {"accion": "cerrada" if cerradas else "sin_cambio", "cerradas": cerradas}
	conexion = None
	if abiertas:
		existe = abiertas[0]
		doc = frappe.get_doc("IA Alerta", existe["name"])
		doc.ultima_vez = ahora
		doc.veces = int(existe.get("veces") or 1) + 1
		doc.severidad = outcome.get("severidad") or doc.severidad
		doc.titulo = outcome.get("titulo") or doc.titulo
		doc.mensaje = outcome.get("mensaje") or doc.mensaje
		doc.valor = outcome.get("valor")
		doc.valor_meta = outcome.get("valor_meta")
		doc.umbral = outcome.get("umbral")
		doc.diferencia = outcome.get("diferencia")
		doc.pregunta_sugerida = outcome.get("pregunta_sugerida") or doc.pregunta_sugerida
		doc.contexto_json = _json_texto(outcome.get("contexto") or {})
		if outcome.get("periodo_desde"):
			doc.periodo_desde = outcome.get("periodo_desde")
		if outcome.get("periodo_hasta"):
			doc.periodo_hasta = outcome.get("periodo_hasta")
		doc.save(ignore_permissions=True)
		return {
			"accion": "actualizada",
			"alerta": doc.name,
			"nueva": False,
			"conversacion": doc.conversacion,
		}
	datos = {
		"doctype": "IA Alerta",
		"titulo": outcome.get("titulo") or alertas.etiqueta_tipo(outcome.get("tipo")),
		"estado": "Abierta",
		"severidad": outcome.get("severidad") or "Media",
		"regla": regla.get("name") or None,
		"regla_etiqueta": regla.get("etiqueta") or "",
		"tipo_regla": outcome.get("tipo") or "",
		"fecha_hora": ahora,
		"ultima_vez": ahora,
		"veces": 1,
		"clave": clave,
		"metrica": outcome.get("metrica") or None,
		"metrica_clave": outcome.get("metrica_clave") or "",
		"aseguradora": outcome.get("aseguradora") or regla.get("aseguradora") or None,
		"periodo_desde": outcome.get("periodo_desde") or None,
		"periodo_hasta": outcome.get("periodo_hasta") or None,
		"valor": outcome.get("valor"),
		"valor_meta": outcome.get("valor_meta"),
		"umbral": outcome.get("umbral"),
		"diferencia": outcome.get("diferencia"),
		"indicador": regla.get("indicador") or None,
		"pregunta_sugerida": outcome.get("pregunta_sugerida") or "",
		"contexto_json": _json_texto(outcome.get("contexto") or {}),
		"mensaje": outcome.get("mensaje") or "",
		"notificada": 0,
	}
	conversacion = regla.get("conversacion") or _crear_conversacion_de_alerta(
		datos, regla, ahora
	)
	if conversacion:
		datos["conversacion"] = conversacion
	doc = frappe.get_doc(datos)
	doc.insert(ignore_permissions=True)
	return {
		"accion": "creada",
		"alerta": doc.name,
		"nueva": True,
		"conversacion": doc.conversacion,
	}


def _resultado_regla_texto(outcomes):
	partes = []
	for outcome in outcomes or []:
		if outcome.get("error"):
			partes.append(f"Error: {outcome.get('error')}")
		elif outcome.get("dispara"):
			partes.append(
				f"Alerta ({outcome.get('severidad') or 'Media'}): {outcome.get('titulo')}"
			)
		elif outcome.get("mensaje"):
			partes.append("Sin alerta")
	return "; ".join(partes)[:140] or "Sin alerta"


def _reglas_activas():
	try:
		return frappe.get_all(
			"IA Regla Alerta",
			filters={"activa": 1},
			fields=list(CAMPOS_REGLA),
			order_by="name asc",
		)
	except Exception:
		return []


def evaluar_todas(ahora=None, forzar=False, enviar_digest=False, frecuencia=None):
	"""Evalúa todas las reglas activas y (opcionalmente) envía el digest."""
	cfg = config_alertas()
	if not forzar and not cfg.get("alertas_activas"):
		return {
			"ok": True,
			"omitido": True,
			"motivo": "alertas inactivas",
			"reglas": 0,
			"resultados": [],
			"nuevas": 0,
			"actualizadas": 0,
			"cerradas": 0,
			"errores": 0,
		}
	ahora = _como_dt(ahora) if ahora is not None else _ahora()
	if not frappe.db.table_exists("IA Regla Alerta"):
		return {
			"ok": True,
			"omitido": True,
			"motivo": "tabla de reglas no disponible",
			"reglas": 0,
			"resultados": [],
			"nuevas": 0,
			"actualizadas": 0,
			"cerradas": 0,
			"errores": 0,
		}
	reglas = _reglas_activas()
	resultados = []
	nuevas = actualizadas = cerradas = errores = 0
	for regla in reglas:
		try:
			outcomes = evaluar_regla(regla, ahora=ahora)
		except Exception as e:
			frappe.log_error(
				title="IA alertas: regla",
				message=f"{regla.get('name')}: {frappe.get_traceback()}",
			)
			errores += 1
			resultados.append(
				{
					"regla": regla.get("name"),
					"etiqueta": regla.get("etiqueta"),
					"error": _resumen_error(e),
				}
			)
			continue
		por_regla = []
		for outcome in outcomes or []:
			if outcome.get("error"):
				errores += 1
				por_regla.append(
					{
						"regla": regla.get("name"),
						"etiqueta": regla.get("etiqueta"),
						"error": outcome.get("error"),
					}
				)
				continue
			try:
				res = registrar_resultado(regla, outcome, ahora=ahora)
			except Exception as e:
				frappe.log_error(
					title="IA alertas: registrar",
					message=f"{regla.get('name')}: {frappe.get_traceback()}",
				)
				errores += 1
				por_regla.append(
					{
						"regla": regla.get("name"),
						"etiqueta": regla.get("etiqueta"),
						"error": _resumen_error(e),
					}
				)
				continue
			if res.get("accion") == "creada":
				nuevas += 1
			elif res.get("accion") == "actualizada":
				actualizadas += 1
			elif res.get("accion") == "cerrada":
				cerradas += int(res.get("cerradas") or 0)
			por_regla.append(
				{
					"regla": regla.get("name"),
					"etiqueta": regla.get("etiqueta"),
					"tipo": outcome.get("tipo"),
					"dispara": outcome.get("dispara"),
					"severidad": outcome.get("severidad"),
					"titulo": outcome.get("titulo"),
					"accion": res.get("accion"),
					"alerta": res.get("alerta"),
					"nueva": res.get("nueva"),
					"conversacion": res.get("conversacion"),
				}
			)
		if regla.get("name"):
			frappe.db.set_value(
				"IA Regla Alerta",
				regla.get("name"),
				{
					"ultima_evaluacion": ahora,
					"ultimo_resultado": _resultado_regla_texto(outcomes),
				},
				update_modified=False,
			)
		resultados.append(
			{
				"regla": regla.get("name"),
				"etiqueta": regla.get("etiqueta"),
				"outcomes": por_regla,
			}
		)
	salida = {
		"ok": True,
		"reglas": len(reglas),
		"resultados": resultados,
		"nuevas": nuevas,
		"actualizadas": actualizadas,
		"cerradas": cerradas,
		"errores": errores,
	}
	if enviar_digest:
		frec = frecuencia or cfg.get("alertas_frecuencia") or "Diario"
		if cfg.get("alertas_frecuencia") == frec:
			salida["digest"] = construir_y_enviar_digest(
				frecuencia=frec, ahora=ahora, forzar=forzar
			)
		else:
			salida["digest"] = {
				"ok": True,
				"omitido": True,
				"motivo": f"la frecuencia configurada es {cfg.get('alertas_frecuencia')}",
			}
	return salida


def _alertas_abiertas_para_digest():
	filas = frappe.get_all(
		"IA Alerta",
		filters={"estado": ["in", ["Abierta", "Reconocida"]]},
		fields=[
			"name", "titulo", "estado", "severidad", "tipo_regla",
			"regla_etiqueta", "fecha_hora", "periodo_desde", "periodo_hasta",
			"mensaje", "pregunta_sugerida", "conversacion", "indicador",
		],
		order_by="fecha_hora desc",
	)
	salida = []
	for fila in filas:
		item = dict(fila)
		for campo in ("fecha_hora", "periodo_desde", "periodo_hasta"):
			if item.get(campo) is not None:
				item[campo] = str(item[campo])
		salida.append(item)
	return salida


def _lista_destinatarios(texto):
	salida = []
	for parte in re.split(r"[,;\n]+", str(texto or "")):
		valor = parte.strip()
		if not valor:
			continue
		if "@" in valor:
			destino = valor
		else:
			try:
				destino = frappe.db.get_value("User", valor, "email") or ""
			except Exception:
				destino = ""
		if destino and destino not in salida:
			salida.append(destino)
	return salida


def construir_y_enviar_digest(frecuencia="Diario", ahora=None, forzar=False):
	"""Arma el digest de alertas abiertas y lo envía si hay correo configurado."""
	cfg = config_alertas()
	if not forzar and not cfg.get("alertas_activas"):
		return {"ok": True, "omitido": True, "motivo": "alertas inactivas"}
	ahora = _como_dt(ahora) if ahora is not None else _ahora()
	frecuencia = frecuencia if frecuencia in ("Diario", "Semanal") else "Diario"
	alertas_abiertas = _alertas_abiertas_para_digest()
	digest = alertas.construir_digest(alertas_abiertas, frecuencia=frecuencia, fecha=ahora.date())
	if not alertas_abiertas:
		return {
			"ok": True,
			"enviado": False,
			"estado": "Sin alertas",
			"alertas": 0,
			"titulo": digest.get("titulo"),
			"destinatarios": [],
		}
	destinatarios = _lista_destinatarios(cfg.get("alertas_destinatarios"))
	estado = "Generado"
	error = ""
	enviado = False
	if cfg.get("alertas_enviar_correo") and destinatarios:
		try:
			frappe.sendmail(
				recipients=destinatarios,
				subject=digest.get("titulo") or "Resumen de alertas de IA",
				message=digest.get("html") or digest.get("markdown") or "",
				now=True,
			)
			enviado = True
			estado = "Enviado"
		except Exception as e:
			estado = "Error"
			error = _resumen_error(e)
			frappe.log_error(
				title="IA alertas: enviar digest",
				message=frappe.get_traceback(),
			)
	if enviado:
		for alerta in alertas_abiertas:
			try:
				frappe.db.set_value(
					"IA Alerta",
					alerta.get("name"),
					{"notificada": 1, "notificada_en": ahora},
					update_modified=False,
				)
			except Exception:
				pass
	resumen = frappe.get_doc(
		{
			"doctype": "IA Resumen Alertas",
			"titulo": digest.get("titulo") or f"Resumen de alertas ({frecuencia})",
			"frecuencia": frecuencia,
			"fecha_hora": ahora,
			"alertas_count": len(alertas_abiertas),
			"destinatarios": ", ".join(destinatarios),
			"estado": estado,
			"error": error,
			"contenido": digest.get("markdown") or "",
			"alertas_json": _json_texto(alertas_abiertas),
		}
	)
	resumen.insert(ignore_permissions=True)
	return {
		"ok": estado != "Error",
		"enviado": enviado,
		"estado": estado,
		"alertas": len(alertas_abiertas),
		"titulo": digest.get("titulo"),
		"resumen": resumen.name,
		"destinatarios": destinatarios,
		"error": error,
	}


# --- lectura, acciones y presupuestos para la interfaz ----------------------

def listar_alertas(estado=None, limite=50):
	try:
		limite = min(max(int(limite or 50), 1), 200)
	except (TypeError, ValueError):
		limite = 50
	filtros = {}
	if estado in ("Abierta", "Reconocida", "Cerrada"):
		filtros["estado"] = estado
	filas = frappe.get_all(
		"IA Alerta",
		filters=filtros,
		fields=list(CAMPOS_ALERTA),
		order_by="fecha_hora desc",
		limit=limite,
	)
	salida = []
	for fila in filas:
		item = dict(fila)
		item["contexto"] = _json_lectura(item.pop("contexto_json", ""), {}) or {}
		for campo in ("fecha_hora", "ultima_vez", "periodo_desde", "periodo_hasta", "cerrada_en", "notificada_en"):
			if item.get(campo) is not None:
				item[campo] = str(item[campo])
		salida.append(item)
	return {"ok": True, "alertas": salida, "total": len(salida)}


def listar_reglas_alerta():
	salida = frappe.get_all(
		"IA Regla Alerta",
		fields=list(CAMPOS_REGLA) + ["ultima_evaluacion", "ultimo_resultado"],
		order_by="etiqueta asc",
	)
	for fila in salida:
		for campo in ("ultima_evaluacion",):
			if fila.get(campo) is not None:
				fila[campo] = str(fila[campo])
	return {"ok": True, "reglas": salida}


def actualizar_estado_alerta(nombre, estado):
	if estado not in ("Abierta", "Reconocida", "Cerrada"):
		frappe.throw("Estado de alerta no válido.")
	doc = frappe.get_doc("IA Alerta", nombre)
	doc.estado = estado
	doc.cerrada_en = now_datetime() if estado == "Cerrada" else None
	doc.save(ignore_permissions=True)
	return {"ok": True, "alerta": doc.as_dict()}


def ejecutar_presupuestos(universo=None):
	todos = catalogo_presupuestos.presupuestos_activos(usa_cache=False)
	salida = []
	for presupuesto in todos:
		if universo and presupuesto.get("aseguradora") and str(presupuesto.get("aseguradora")) != str(universo):
			continue
		resultado = _evaluar_presupuesto_dict(
			presupuesto,
			hoy=_hoy(),
			alcance=universo if not presupuesto.get("aseguradora") else None,
		)
		salida.append(resultado)
	resumen = {"total": len(salida), "cumplen": 0, "alerta": 0, "no_cumplen": 0, "sin_datos": 0}
	for item in salida:
		evaluacion = item.get("evaluacion") or {}
		estado = evaluacion.get("cumplimiento") or "Sin datos"
		if estado == "Cumple":
			resumen["cumplen"] += 1
		elif estado == "Alerta":
			resumen["alerta"] += 1
		elif estado == "No cumple":
			resumen["no_cumplen"] += 1
		elif estado in ("Sin datos", None):
			resumen["sin_datos"] += 1
	return {"ok": True, "presupuestos": salida, "resumen": resumen}


def ejecutar_presupuesto_documento(nombre):
	doc = frappe.get_doc("IA Presupuesto", nombre)
	datos = doc.as_dict()
	datos["alcance"] = [
		{"dimension": fila.dimension, "valor": fila.valor}
		for fila in (doc.alcance or [])
	]
	resultado = _evaluar_presupuesto_dict(datos, hoy=_hoy())
	return {"ok": bool(resultado.get("ok")), **resultado}


# --- tareas programadas ------------------------------------------------------

def tarea_diaria():
	"""Evaluación diaria + digest diario si la configuración lo indica."""
	try:
		return evaluar_todas(forzar=False, enviar_digest=True, frecuencia="Diario")
	except Exception:
		frappe.log_error(
			title="IA alertas: tarea diaria", message=frappe.get_traceback()
		)
		return {"ok": False, "error": "Fallo la tarea diaria de alertas."}


def tarea_semanal():
	"""Evaluación semanal + digest semanal si la configuración lo indica."""
	try:
		return evaluar_todas(forzar=False, enviar_digest=True, frecuencia="Semanal")
	except Exception:
		frappe.log_error(
			title="IA alertas: tarea semanal", message=frappe.get_traceback()
		)
		return {"ok": False, "error": "Fallo la tarea semanal de alertas."}
