"""Evidencia de rezago, cohortes y restatements por dimensión para causas.

Trabaja con el historial de `IA Corte Metrica` / `IA Corte Dimension` y, si no
existe todavía, reconstruye desde `tabPieza` con el alcance del usuario. El
resultado se adjunta a `analisis["rezago"]` y `causas.py` evalúa las reglas
gobernadas sobre él.
"""

import hashlib
import json
import datetime

import frappe
from frappe.utils import getdate, now_datetime

from fc_molduplastic_frappe_ia.molduplastic_ia import calidad_datos
from fc_molduplastic_frappe_ia.molduplastic_ia import rezago
from fc_molduplastic_frappe_ia.molduplastic_ia import rezago_datos

REGLA_COHORTE = "rezago_cohorte_explica_faltante"
REGLA_INMADURA = "cohorte_inmadura"
REGLA_ARRASTRE = "rezago_arrastre_alto"
REGLA_NO_RECOLECTADO = "rezago_no_recolectado_alto"
REGLA_CONCENTRACION = "rezago_cohorte_concentrado_en_dimension"
REGLA_RESTATEMENT = "restatement_concentrado_en_dimension"

REGLAS_REZAGO = (
	REGLA_COHORTE,
	REGLA_INMADURA,
	REGLA_ARRASTRE,
	REGLA_NO_RECOLECTADO,
	REGLA_CONCENTRACION,
	REGLA_RESTATEMENT,
)

CAMPOS_FECHA = ("fecha_hora_carga", "fecha_hora_recoleccion", "fechaingreso")
TTL_CACHE = 300


def _fecha(valor):
	if isinstance(valor, datetime.datetime):
		return valor.date()
	if isinstance(valor, datetime.date):
		return valor
	texto = str(valor or "").strip()
	if len(texto) < 10:
		return None
	try:
		return datetime.date.fromisoformat(texto[:10])
	except ValueError:
		return None


def _rango_spec(spec):
	if not isinstance(spec, dict):
		return None
	fuentes = [spec.get("filters")]
	fuentes += [
		a.get("filtros") for a in (spec.get("aggregations") or [])
		if isinstance(a, dict)
	]
	for filtros in fuentes:
		if not isinstance(filtros, dict):
			continue
		for campo in CAMPOS_FECHA:
			cond = filtros.get(campo)
			if (
				isinstance(cond, (list, tuple)) and len(cond) >= 3
				and str(cond[0]).lower() == "between"
			):
				desde = str(cond[1] or "")[:19]
				hasta = str(cond[2] or "")[:19]
				if desde and hasta:
					return desde, hasta
	return None


def _reglas_activas(reglas):
	if reglas is None:
		return set(REGLAS_REZAGO)
	if isinstance(reglas, dict):
		return {str(k) for k in reglas.keys()} & set(REGLAS_REZAGO)
	return {str(r) for r in reglas} & set(REGLAS_REZAGO)


def _cache_key(spec, user, alcance, reglas, dimension=""):
	try:
		payload = json.dumps(
			{
				"rango": _rango_spec(spec),
				"user": str(user or ""),
				"alcance": str(alcance or ""),
				"reglas": sorted(reglas),
				"dimension": str(dimension or ""),
				"hoy": str(frappe.utils.nowdate()),
			},
			sort_keys=True,
			default=str,
		)
		return "molduplastic_ia:causas_rezago:" + hashlib.sha1(
			payload.encode("utf-8")
		).hexdigest()
	except Exception:
		return ""


def _dimension_preferida():
	try:
		for cfg in calidad_datos._config_dimensiones_corte(activas=True):
			metricas = set(calidad_datos._metricas_de_config(cfg))
			if metricas & set(calidad_datos.METRICAS_COHORTE):
				dim = cfg.get("dimension")
				if dim in calidad_datos.DIMENSION_A_CAMPO:
					return dim
	except Exception:
		pass
	return "plaza"


def _datos_cohorte_y_flujo(rango, user, alcance, fecha_corte):
	"""Devuelve (valores, fecha_corte_usada, fuente, origen)."""
	periodo_clave = rezago_datos.clave_periodo(rango[0], rango[1])
	if periodo_clave:
		try:
			hist = rezago_datos.historial_cohorte_snapshots(
				periodo_clave, user=user, alcance=alcance
			)
		except Exception:
			hist = []
		if hist:
			ultimo = hist[-1]
			vals = ultimo.get("valores") or {}
			requeridas = set(calidad_datos.METRICAS_COHORTE)
			if requeridas <= set(vals):
				corte = str(ultimo.get("fecha_corte") or fecha_corte)
				return dict(vals), corte, "IA Corte Metrica", {
					"tipo": "corte", "periodo": periodo_clave,
				}
	med = rezago_datos.medir_periodo(
		rango[0], rango[1], fecha_corte=fecha_corte, user=user, alcance=alcance
	)
	return (
		dict(med.get("valores") or {}),
		str(med.get("fecha_corte") or fecha_corte),
		"Reconstruido a corte",
		{"tipo": "reconstruccion", "periodo": periodo_clave or ""},
	)


def _flujo_faltante(rango, user, alcance, valores_directos):
	"""Valores de flujo del período; prefiere snapshot si están todas las claves."""
	metricas = [
		"ingresadas", "recolectadas", "no_recolectadas",
		"rezagadas_recolectadas", "rezagadas_no_recolectadas",
	]
	if not any(k in (valores_directos or {}) for k in ("recolectadas", "ingresadas")):
		try:
			med = rezago_datos.medir_periodo(
				rango[0], rango[1], user=user, alcance=alcance
			)
			valores_directos = med.get("valores") or {}
		except Exception:
			valores_directos = {}
	periodo_clave = rezago_datos.clave_periodo(rango[0], rango[1])
	if periodo_clave:
		try:
			snap = rezago_datos.ultimos_valores_snapshots(
				metricas, periodo_clave, user=user, alcance=alcance
			)
		except Exception:
			snap = None
		if snap:
			vals = snap.get("valores") or {}
			if all(m in vals for m in metricas):
				return (
					{m: float(vals.get(m) or 0) for m in metricas},
					str(snap.get("fecha_corte") or ""),
					"IA Corte Metrica",
				)
	return (
		{m: float((valores_directos or {}).get(m) or 0) for m in metricas},
		"",
		"Reconstruido a corte",
	)


def _concentracion_recuperacion(
	rango, user, alcance, periodo_clave, fecha_corte, dimension,
):
	if dimension not in calidad_datos.DIMENSION_A_CAMPO:
		return {}
	filas = []
	fuente = ""
	corte = ""
	if periodo_clave:
		try:
			hist_acum = rezago_datos.historial_dimension_snapshots(
				"cohorte_recolectadas_acumuladas", periodo_clave, dimension,
				user=user, alcance=alcance,
			)
			hist_en = rezago_datos.historial_dimension_snapshots(
				"cohorte_recolectadas_en_periodo", periodo_clave, dimension,
				user=user, alcance=alcance,
			)
		except Exception:
			hist_acum, hist_en = [], []
		if hist_acum and hist_en:
			clave_acum = (
				str(hist_acum[-1].get("fecha_corte") or ""),
				str(hist_acum[-1].get("tipo_corte") or ""),
			)
			acum = {
				str(f.get("valor_dimension") or ""): f
				for f in hist_acum
				if (str(f.get("fecha_corte") or ""), str(f.get("tipo_corte") or "")) == clave_acum
			}
			en = {
				str(f.get("valor_dimension") or ""): f
				for f in hist_en
				if (str(f.get("fecha_corte") or ""), str(f.get("tipo_corte") or "")) == clave_acum
			}
			if acum and en:
				for clave in set(acum) & set(en):
					valor = max(
						0.0,
						float(acum[clave].get("valor") or 0)
						- float(en[clave].get("valor") or 0),
					)
					if valor <= 0:
						continue
					filas.append(
						{
							"valor_dimension": clave,
							"valor_legible": acum[clave].get("valor_legible")
							or calidad_datos.valor_legible_dimension(dimension, clave),
							"valor": valor,
						}
					)
				fuente = "IA Corte Dimension"
				corte = clave_acum[0]
	if not filas:
		try:
			med = rezago_datos.medir_periodo(
				rango[0], rango[1], fecha_corte=fecha_corte, user=user,
				alcance=alcance, dimension=dimension,
			)
		except Exception:
			return {}
		for fila in med.get("filas") or []:
			vals = fila.get("valores") or {}
			acum = float(vals.get("cohorte_recolectadas_acumuladas") or 0)
			en = float(vals.get("cohorte_recolectadas_en_periodo") or 0)
			valor = max(0.0, acum - en)
			if valor <= 0:
				continue
			filas.append(
				{
					"valor_dimension": str(fila.get("valor_dimension") or ""),
					"valor_legible": fila.get("valor_legible") or "",
					"valor": valor,
				}
			)
		fuente = "Reconstruido a corte por dimensión"
		corte = str(med.get("fecha_corte") or fecha_corte)
	if not filas:
		return {}
	filas.sort(key=lambda f: (-f["valor"], f["valor_legible"]))
	total = sum(f["valor"] for f in filas)
	top = filas[0]
	pct = round(100.0 * top["valor"] / total, 2) if total else 0.0
	return {
		"dimension": dimension,
		"etiqueta_dimension": calidad_datos.ETIQUETAS_DIMENSION_CORTE.get(
			dimension, dimension
		),
		"principal": top["valor_legible"] or top["valor_dimension"],
		"principal_valor": top["valor"],
		"total_recuperadas_posteriores": total,
		"participacion_pct": pct,
		"filas": filas[:10],
		"fuente": fuente,
		"fecha_corte": corte,
	}


def _restatement_por_dimension(periodo_clave, user, alcance, dimension=None):
	if not periodo_clave:
		return {}
	try:
		if not frappe.db.table_exists("IA Corte Dimension"):
			return {}
	except Exception:
		return {}
	asegs = rezago_datos.aseguradoras_consulta(user=user, alcance=alcance)
	if not asegs:
		return {}
	filtros = {
		"periodo": str(periodo_clave),
		"restatement": 1,
		"tipo_corte": "Cierre",
	}
	dim_filtro = str(dimension or "").strip().lower()
	if dim_filtro in calidad_datos.DIMENSION_A_CAMPO:
		filtros["dimension"] = dim_filtro
	if any(a is not None for a in asegs):
		filtros["aseguradora"] = ["in", [a for a in asegs if a]]
	try:
		filas = frappe.get_all(
			"IA Corte Dimension",
			filters=filtros,
			fields=[
				"name", "dimension", "valor_dimension", "valor_legible",
				"valor", "valor_anterior", "variacion", "fecha_corte",
			],
			order_by="fecha_corte desc, creation desc",
			limit=2000,
		)
	except Exception:
		filas = []
	if not filas:
		return {}
	por_dim = {}
	for fila in filas:
		dim = str(fila.get("dimension") or "")
		clave = "" if fila.get("valor_dimension") is None else str(fila.get("valor_dimension"))
		variacion = fila.get("variacion")
		if variacion is None:
			try:
				variacion = float(fila.get("valor") or 0) - float(fila.get("valor_anterior") or 0)
			except (TypeError, ValueError):
				variacion = 0.0
		absoluta = abs(float(variacion or 0))
		grupo = por_dim.setdefault(
			dim,
			{
				"dimension": dim,
				"etiqueta_dimension": calidad_datos.ETIQUETAS_DIMENSION_CORTE.get(
					dim, dim
				),
				"valores": {},
				"total_cambio_abs": 0.0,
				"restatements": 0,
				"fecha_corte": str(fila.get("fecha_corte") or ""),
			},
		)
		valor = grupo["valores"].setdefault(
			clave,
			{
				"valor_legible": fila.get("valor_legible")
				or calidad_datos.valor_legible_dimension(dim, clave),
				"cambio_abs": 0.0,
				"cambio_neto": 0.0,
			},
		)
		valor["cambio_abs"] += absoluta
		valor["cambio_neto"] += float(variacion or 0)
		grupo["total_cambio_abs"] += absoluta
		grupo["restatements"] += 1
	if not por_dim:
		return {}
	grupo = max(por_dim.values(), key=lambda g: g["total_cambio_abs"])
	if not grupo["total_cambio_abs"]:
		return {}
	top = max(grupo["valores"].items(), key=lambda kv: kv[1]["cambio_abs"])
	total_abs = grupo["total_cambio_abs"]
	principal_valor = top[1]["cambio_abs"]
	return {
		"hay_restatement": True,
		"dimension": grupo["dimension"],
		"etiqueta_dimension": grupo["etiqueta_dimension"],
		"principal": top[1]["valor_legible"],
		"principal_cambio_abs": principal_valor,
		"principal_cambio_neto": top[1]["cambio_neto"],
		"total_cambio_abs": total_abs,
		"participacion_pct": round(100.0 * principal_valor / total_abs, 2),
		"restatements": grupo["restatements"],
		"fecha_corte": grupo["fecha_corte"],
		"fuente": "IA Corte Dimension",
	}


def evidencias(
	spec, user=None, alcance=None, reglas=None, usa_cache=True, dimension=None
):
	"""Evidencia agregada de rezago para las reglas activas, o {} si no aplica.

	`dimension` es la dimensión agrupada de la pregunta (plaza, marca, región…);
	cuando viene, la concentración de recuperación y los restatements se miden
	en esa dimensión y no en la preferida del catálogo.
	"""
	reglas = _reglas_activas(reglas)
	if not reglas or not isinstance(spec, dict):
		return {}
	rango = _rango_spec(spec)
	if not rango:
		return {}
	if _fecha(rango[0]) is None or _fecha(rango[1]) is None:
		return {}
	user = user or frappe.session.user
	dim_pedida = str(dimension or "").strip().lower()
	if dim_pedida not in calidad_datos.DIMENSION_A_CAMPO:
		dim_pedida = ""
	clave = _cache_key(spec, user, alcance, reglas, dim_pedida)
	if usa_cache and clave:
		try:
			cacheado = frappe.cache().get_value(clave, expires=True)
			if isinstance(cacheado, dict):
				return cacheado
		except Exception:
			pass
	fecha_corte = now_datetime()
	try:
		valores, corte_usado, fuente_corte, _origen = _datos_cohorte_y_flujo(
			rango, user, alcance, fecha_corte
		)
	except Exception:
		frappe.log_error(
			title="IA: evidencia de rezago",
			message=frappe.get_traceback(),
		)
		return {}
	periodo_clave = rezago_datos.clave_periodo(rango[0], rango[1])
	ingresadas = float(valores.get("cohorte_ingresadas") or valores.get("ingresadas") or 0)
	recolectadas = float(
		valores.get("cohorte_recolectadas_en_periodo") or valores.get("recolectadas") or 0
	)
	acumuladas = float(valores.get("cohorte_recolectadas_acumuladas") or 0)
	recuperadas_posteriores = max(0.0, acumuladas - recolectadas)
	puente = rezago.puente_cohorte(
		ingresadas=ingresadas,
		recolectadas=recolectadas,
		recuperadas_posteriores=recuperadas_posteriores,
		pendientes=float(valores.get("cohorte_pendientes") or 0),
		no_recolectadas=float(valores.get("cohorte_no_recolectadas") or 0),
		no_recolectadas_posteriores=float(
			valores.get("cohorte_no_recolectadas_posteriores") or 0
		),
		fecha_corte=corte_usado,
		fuente=fuente_corte,
	)
	corte_fecha = _fecha(corte_usado) or getdate(fecha_corte)
	hasta_fecha = _fecha(rango[1])
	periodo_cerrado = bool(hasta_fecha and corte_fecha and hasta_fecha < corte_fecha)
	madurez_dias = (
		max(0, (corte_fecha - hasta_fecha).days)
		if (hasta_fecha and periodo_cerrado)
		else 0
	)
	flujo_vals, flujo_corte, flujo_fuente = _flujo_faltante(
		rango, user, alcance, valores
	)
	rec = float(flujo_vals.get("recolectadas") or 0)
	rez_rec = float(flujo_vals.get("rezagadas_recolectadas") or 0)
	rez_no_rec = float(flujo_vals.get("rezagadas_no_recolectadas") or 0)
	total_rec_flow = rec + rez_rec
	share_arrastre = (
		round(100.0 * rez_rec / total_rec_flow, 2) if total_rec_flow else 0.0
	)
	total_rez = rez_rec + rez_no_rec
	share_no_rec = round(100.0 * rez_no_rec / total_rez, 2) if total_rez else 0.0
	dimension_medida = dim_pedida or _dimension_preferida()
	concentracion = _concentracion_recuperacion(
		rango, user, alcance, periodo_clave, str(corte_usado), dimension_medida
	)
	restatement = _restatement_por_dimension(
		periodo_clave, user, alcance, dimension=dim_pedida or None
	)
	salida = {
		"periodo": periodo_clave or "",
		"rango": {"desde": rango[0], "hasta": rango[1]},
		"fecha_corte": str(corte_usado or ""),
		"periodo_cerrado": periodo_cerrado,
		"madurez_dias": madurez_dias,
		"cohorte": {
			**puente,
			"fuente": fuente_corte,
		},
		"arrastre": {
			"ingresadas": float(flujo_vals.get("ingresadas") or 0),
			"recolectadas": rec,
			"rezagadas_recolectadas": rez_rec,
			"rezagadas_no_recolectadas": rez_no_rec,
			"no_recolectadas": float(flujo_vals.get("no_recolectadas") or 0),
			"total_recolecciones": total_rec_flow,
			"participacion_pct": share_arrastre,
			"fuente": flujo_fuente,
			"fecha_corte": flujo_corte or str(corte_usado or ""),
		},
		"no_recolectado": {
			"rezagadas_no_recolectadas": rez_no_rec,
			"rezagadas_recolectadas": rez_rec,
			"total_rezagadas": total_rez,
			"participacion_pct": share_no_rec,
			"cohorte_no_recolectadas_posteriores": float(
				valores.get("cohorte_no_recolectadas_posteriores") or 0
			),
			"fuente": flujo_fuente,
		},
		"dimension": concentracion,
		"restatement_dimension": restatement,
	}
	if usa_cache and clave:
		try:
			frappe.cache().set_value(clave, salida, expires_in_sec=TTL_CACHE)
		except Exception:
			pass
	return salida
