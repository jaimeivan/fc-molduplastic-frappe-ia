"""Acceso a datos para consultas de rezago, cohortes e historial de cortes.

Usa las tablas reales (`tabPieza`, `IA Corte Metrica`, `IA Corte Dimension`) con
el alcance de aseguradora del usuario. Las cifras se devuelven ya agregadas;
el cálculo de negocio vive en `rezago.py`.
"""

import datetime

import frappe
from frappe.utils import getdate, now_datetime

from fc_molduplastic_frappe_ia.molduplastic_ia import calidad_datos
from fc_molduplastic_frappe_ia.molduplastic_ia.permissions import get_user_aseguradoras

CAMPOS_RAW = (
	"total", "a1", "a2", "no_rec", "pend", "inc_no_rec", "no_loc", "precio",
	"siniestros", "rez_rec", "rez_no_rec", "coh_rec_acum", "coh_no_rec",
	"coh_no_rec_post",
)

CAMPO_A_DIMENSION_CORTE = {
	v: k for k, v in calidad_datos.DIMENSION_A_CAMPO.items()
}


def aseguradoras_consulta(user=None, alcance=None):
	"""Aseguradoras a consultar: [None] = todas, lista de ids, o [] sin acceso."""
	user = user or frappe.session.user
	propias = get_user_aseguradoras(user)
	if propias is None:
		if alcance in (None, "", "TODAS"):
			return [None]
		return [str(alcance)]
	if not propias:
		return []
	if alcance not in (None, "", "TODAS"):
		if str(alcance) in {str(a) for a in propias}:
			return [str(alcance)]
		return []
	return [str(a) for a in propias]


def _fecha_corte_texto(fecha_corte=None):
	valor = fecha_corte or now_datetime()
	if isinstance(valor, str):
		return valor[:19]
	if isinstance(valor, datetime.datetime):
		return valor.strftime("%Y-%m-%d %H:%M:%S")
	if isinstance(valor, datetime.date):
		return f"{valor.isoformat()} 23:59:59"
	return str(valor)[:19]


def _normalizar_dimension(dimension):
	if not dimension:
		return None
	dim = str(dimension).strip()
	if dim in calidad_datos.DIMENSION_A_CAMPO:
		return dim
	return CAMPO_A_DIMENSION_CORTE.get(dim)


def _sumar_raw(destino, fila):
	for campo in CAMPOS_RAW:
		destino[campo] = float(destino.get(campo) or 0) + float(
			(fila or {}).get(campo) or 0
		)
	return destino


def medir_periodo(
	desde, hasta, fecha_corte=None, user=None, alcance=None, dimension=None,
):
	"""Mide el período desde `tabPieza` con alcance de aseguradora.

	Devuelve `{fecha_corte, dimension, valores, filas}`. `valores` trae las 18
	métricas agregadas; `filas` trae el desglose por dimensión si se pidió.
	"""
	aseguradoras = aseguradoras_consulta(user=user, alcance=alcance)
	fecha_txt = _fecha_corte_texto(fecha_corte)
	dim = _normalizar_dimension(dimension)
	if dim and dim not in calidad_datos.DIMENSION_A_CAMPO:
		return {"fecha_corte": fecha_txt, "dimension": None, "valores": {}, "filas": []}
	if not aseguradoras:
		return {
			"fecha_corte": fecha_txt,
			"dimension": dim,
			"valores": calidad_datos._valores_metricas_desde_raw({}),
			"filas": [],
		}
	campo_dim = calidad_datos.DIMENSION_A_CAMPO.get(dim) if dim else None
	total_raw = {}
	mapa = {}
	for aseguradora in aseguradoras:
		etiqueta_aseg = aseguradora or "TODAS"
		filas_ing = calidad_datos._raw_ingreso_corte(
			desde, hasta, etiqueta_aseg, fecha_txt, campo_dim=campo_dim
		)
		filas_rec = calidad_datos._raw_recoleccion_corte(
			desde, hasta, etiqueta_aseg, campo_dim=campo_dim
		)
		if dim:
			for fila in filas_ing:
				clave = "" if fila.get("valor_dimension") is None else str(fila.get("valor_dimension"))
				acum = mapa.setdefault(clave, {})
				_sumar_raw(acum, fila)
				_sumar_raw(total_raw, fila)
			for fila in filas_rec:
				clave = "" if fila.get("valor_dimension") is None else str(fila.get("valor_dimension"))
				acum = mapa.setdefault(clave, {})
				_sumar_raw(acum, fila)
				_sumar_raw(total_raw, fila)
		else:
			for fila in filas_ing:
				_sumar_raw(total_raw, fila)
			for fila in filas_rec:
				_sumar_raw(total_raw, fila)
	valores = calidad_datos._valores_metricas_desde_raw(total_raw)
	filas_dim = []
	for clave, raw in mapa.items():
		vals = calidad_datos._valores_metricas_desde_raw(raw)
		filas_dim.append(
			{
				"valor_dimension": clave,
				"valor_legible": calidad_datos.valor_legible_dimension(dim, clave),
				"valores": vals,
			}
		)
	filas_dim.sort(
		key=lambda f: (
			-float(f["valores"].get("cohorte_ingresadas") or 0),
			-(
				float(f["valores"].get("rezagadas_recolectadas") or 0)
				+ float(f["valores"].get("rezagadas_no_recolectadas") or 0)
			),
			f["valor_legible"],
		)
	)
	return {
		"fecha_corte": fecha_txt,
		"dimension": dim,
		"valores": valores,
		"filas": filas_dim,
	}


def clave_periodo(desde, hasta):
	"""`YYYY-MM` si el rango es un mes calendario completo; si no, None."""
	try:
		d1 = getdate(desde)
		d2 = getdate(hasta)
	except Exception:
		return None
	if d1.day != 1 or d1.year != d2.year or d1.month != d2.month:
		return None
	if d2.day != frappe.utils.get_last_day(d1).day:
		return None
	return f"{d1.year:04d}-{d1.month:02d}"


def _tabla_cortes():
	try:
		return frappe.db.table_exists("IA Corte Metrica")
	except Exception:
		return False


def _tabla_cortes_dimension():
	try:
		return frappe.db.table_exists("IA Corte Dimension")
	except Exception:
		return False


def _filtro_aseguradoras(filtros, asegs):
	if asegs and any(a is not None for a in asegs):
		filtros["aseguradora"] = ["in", [a for a in asegs if a]]
	return filtros


def historial_cohorte_snapshots(
	periodo, user=None, alcance=None, tipo_corte="Seguimiento",
):
	"""Serie de snapshots de métricas de cohorte por fecha de corte.

	Agrupa por `fecha_corte` y suma los conteos de las aseguradoras visibles.
	"""
	if not periodo or not _tabla_cortes():
		return []
	asegs = aseguradoras_consulta(user=user, alcance=alcance)
	if not asegs:
		return []
	filtros = {
		"metrica_clave": ["in", list(calidad_datos.METRICAS_COHORTE)],
		"periodo": str(periodo),
	}
	if tipo_corte:
		filtros["tipo_corte"] = calidad_datos._tipo_corte_valido(tipo_corte)
	_filtro_aseguradoras(filtros, asegs)
	filas = frappe.get_all(
		"IA Corte Metrica",
		filters=filtros,
		fields=[
			"name", "metrica_clave", "valor", "fecha_corte", "aseguradora",
			"origen", "restatement",
		],
		order_by="fecha_corte asc, creation asc, name asc",
		limit=2000,
	)
	grupos = {}
	for fila in filas or []:
		fecha = str(fila.get("fecha_corte") or "")
		grupo = grupos.setdefault(
			fecha,
			{
				"fecha_corte": fecha,
				"valores": {},
				"origen": fila.get("origen") or "",
				"restatement": bool(fila.get("restatement")),
			},
		)
		clave = str(fila.get("metrica_clave") or "")
		grupo["valores"][clave] = float(grupo["valores"].get(clave) or 0) + float(
			fila.get("valor") or 0
		)
	return [grupos[f] for f in sorted(grupos)]


def ultimos_valores_snapshots(metricas, periodo, user=None, alcance=None):
	"""Último corte donde estén todas las métricas pedidas, sumando aseguradoras."""
	metricas = [str(m) for m in (metricas or []) if m]
	if not metricas or not periodo or not _tabla_cortes():
		return None
	asegs = aseguradoras_consulta(user=user, alcance=alcance)
	if not asegs:
		return None
	filtros = {
		"metrica_clave": ["in", metricas],
		"periodo": str(periodo),
	}
	_filtro_aseguradoras(filtros, asegs)
	filas = frappe.get_all(
		"IA Corte Metrica",
		filters=filtros,
		fields=["metrica_clave", "valor", "fecha_corte", "origen", "tipo_corte"],
		order_by="fecha_corte desc, creation desc",
		limit=1000,
	)
	grupos = {}
	for fila in filas or []:
		fecha = str(fila.get("fecha_corte") or "")
		grupo = grupos.setdefault(
			fecha,
			{"fecha_corte": fecha, "valores": {}, "origen": fila.get("origen") or "", "tipo_corte": fila.get("tipo_corte") or ""},
		)
		clave = str(fila.get("metrica_clave") or "")
		grupo["valores"][clave] = float(grupo["valores"].get(clave) or 0) + float(
			fila.get("valor") or 0
		)
	for fecha in sorted(grupos, reverse=True):
		grupo = grupos[fecha]
		if all(m in grupo["valores"] for m in metricas):
			return grupo
	return None


def historial_dimension_snapshots(
	metrica_clave, periodo, dimension, user=None, alcance=None, tipo_corte=None,
):
	"""Snapshots por dimensión de una métrica y período, ordenados por corte."""
	if not metrica_clave or not periodo or not _tabla_cortes_dimension():
		return []
	dim = _normalizar_dimension(dimension)
	if not dim:
		return []
	asegs = aseguradoras_consulta(user=user, alcance=alcance)
	if not asegs:
		return []
	filtros = {
		"metrica_clave": str(metrica_clave),
		"periodo": str(periodo),
		"dimension": dim,
	}
	if tipo_corte:
		filtros["tipo_corte"] = calidad_datos._tipo_corte_valido(tipo_corte)
	_filtro_aseguradoras(filtros, asegs)
	filas = frappe.get_all(
		"IA Corte Dimension",
		filters=filtros,
		fields=[
			"name", "fecha_corte", "tipo_corte", "valor_dimension",
			"valor_legible", "valor", "aseguradora", "creation",
		],
		order_by="fecha_corte asc, creation asc, name asc",
		limit=5000,
	)
	if not filas:
		return []
	no_aditiva = str(metrica_clave) in calidad_datos.METRICAS_NO_ADITIVAS
	aseguradoras_presentes = {
		str(f.get("aseguradora") or "") for f in filas if f.get("aseguradora")
	}
	if no_aditiva and len(aseguradoras_presentes) > 1:
		# No se pueden sumar porcentajes de aseguradoras distintas.
		return []
	grupos = {}
	for fila in filas or []:
		corte = (str(fila.get("fecha_corte") or ""), str(fila.get("tipo_corte") or ""))
		clave = "" if fila.get("valor_dimension") is None else str(fila.get("valor_dimension"))
		acum = grupos.setdefault(
			(corte, clave),
			{
				"fecha_corte": corte[0],
				"tipo_corte": corte[1],
				"valor_dimension": clave,
				"valor_legible": fila.get("valor_legible")
				or calidad_datos.valor_legible_dimension(dim, clave),
				"valor": 0.0,
			},
		)
		acum["valor"] += float(fila.get("valor") or 0)
	salida = list(grupos.values())
	salida.sort(
		key=lambda f: (
			f["fecha_corte"],
			f["tipo_corte"],
			-(float(f.get("valor") or 0)),
			f["valor_legible"],
		)
	)
	return salida


def medir_dimension_actual(
	desde, hasta, metrica_clave, dimension, fecha_corte=None, user=None,
	alcance=None,
):
	"""Reconstruye el valor actual por dimensión de una métrica de Pieza."""
	medicion = medir_periodo(
		desde, hasta, fecha_corte=fecha_corte, user=user, alcance=alcance,
		dimension=dimension,
	)
	salida = []
	for fila in medicion.get("filas") or []:
		valor = (fila.get("valores") or {}).get(metrica_clave)
		if valor is None:
			continue
		salida.append(
			{
				"fecha_corte": medicion.get("fecha_corte") or "",
				"tipo_corte": "Actual",
				"valor_dimension": fila.get("valor_dimension") or "",
				"valor_legible": fila.get("valor_legible") or "",
				"valor": float(valor),
			}
		)
	salida.sort(key=lambda f: (-float(f.get("valor") or 0), f["valor_legible"]))
	return salida
