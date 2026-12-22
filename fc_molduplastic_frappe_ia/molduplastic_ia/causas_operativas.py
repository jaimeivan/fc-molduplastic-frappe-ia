"""Evidencia operativa para causas del ciclo Pieza -> Recoleccion -> Recolector.

Consulta la misma base de la app operativa (`tabPieza`, `tabRecoleccion`,
`tabRecolector`, `tabRecolector-Talleres`) con SQL agregado, parametrizado y
acotado al período y alcance del asistente. Las piezas se miden dentro del
mismo universo de BI (`recolectable = 1`, `rutas_validas = '1'`), salvo la
regla de piezas liberadas sin ruta, que precisamente detecta piezas fuera de
ese universo. No devuelve piezas individuales ni textos: entrega conteos que
`causas.py` convierte en causas gobernadas con confianza y acción.
"""

import hashlib
import json
import datetime

import frappe

from fc_molduplastic_frappe_ia.molduplastic_ia.permissions import get_tenant_scope

REGLA_PIEZA = "pieza_sin_recoleccion"
REGLA_ESTADO = "pieza_estado_inconsistente"
REGLA_ALINEACION = "desalineacion_recolector_taller"
REGLA_RUTA_PIEZA = "pieza_sin_ruta"
REGLA_REC_SIN_PIEZAS = "recoleccion_sin_piezas"
REGLA_REC_ESTANCADA = "recoleccion_estancada"
REGLA_REC_INACTIVO = "recolector_inactivo_con_carga"
REGLA_REC_SIN_RUTA = "recolector_sin_ruta_en_taller"
REGLA_TALLER_SIN_COBERTURA = "taller_sin_cobertura"

REGLAS_OPERATIVAS = (
	REGLA_PIEZA,
	REGLA_ESTADO,
	REGLA_ALINEACION,
	REGLA_RUTA_PIEZA,
	REGLA_REC_SIN_PIEZAS,
	REGLA_REC_ESTANCADA,
	REGLA_REC_INACTIVO,
	REGLA_REC_SIN_RUTA,
	REGLA_TALLER_SIN_COBERTURA,
)

CAMPOS_FECHA = ("fecha_hora_carga", "fecha_hora_recoleccion", "fechaingreso")
# Mismo universo que las vistas de BI y el ejecutor del asistente.
UNIVERSO_PIEZA = "`tabPieza`.`recolectable` = 1 AND `tabPieza`.`rutas_validas` = '1'"
UMBRAL_RECOLECCION_HORAS = 24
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


def _rango_de_spec(spec):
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
					return campo, desde, hasta
	return None


def _entero(valor):
	try:
		return int(valor or 0)
	except (TypeError, ValueError):
		return 0


def _where_scope(doctype, user, alcance):
	try:
		where, params = get_tenant_scope(doctype, user=user, alcance=alcance)
	except Exception:
		return "1 = 0", []
	return where or "", list(params or [])


def _sql_dict(sql, params=None):
	return frappe.db.sql(sql, tuple(params or ()), as_dict=True)


def _where(parts, params, condicion, cond_params):
	if condicion:
		parts.append(f"({condicion})")
		params.extend(list(cond_params or ()))


def _catalogo_reglas(reglas):
	if reglas is None:
		return set(REGLAS_OPERATIVAS)
	if isinstance(reglas, dict):
		return {str(k) for k in reglas.keys()} & set(REGLAS_OPERATIVAS)
	return {str(r) for r in reglas} & set(REGLAS_OPERATIVAS)


def _cache_key(spec, universo, user, alcance, reglas):
	try:
		payload = json.dumps(
			{
				"rango": _rango_de_spec(spec),
				"universo": str(universo or ""),
				"user": str(user or ""),
				"alcance": str(alcance or ""),
				"reglas": sorted(reglas),
				"hoy": str(frappe.utils.nowdate()),
			},
			sort_keys=True,
			default=str,
		)
		return "molduplastic_ia:causas_operativas:" + hashlib.sha1(
			payload.encode("utf-8")
		).hexdigest()
	except Exception:
		return ""


def _evidencia_piezas(campo, desde, hasta, where_scope, scope_params, reglas):
	if not any(
		r in reglas
		for r in (
			REGLA_PIEZA, REGLA_ESTADO, REGLA_ALINEACION, REGLA_RUTA_PIEZA,
		)
	):
		return {}
	if campo not in CAMPOS_FECHA:
		return {}
	partes = [
		f"`tabPieza`.`{campo}` BETWEEN %s AND %s",
	]
	params = [desde, hasta]
	_where(partes, params, where_scope, scope_params)
	u = UNIVERSO_PIEZA
	sql = f"""
		SELECT
			COALESCE(SUM(CASE WHEN {u} THEN 1 ELSE 0 END), 0) AS total_piezas,
			COALESCE(SUM(CASE
				WHEN {u}
				 AND `tabPieza`.`id_estatus` = '100'
				 AND (`tabPieza`.`id_recoleccion` IS NULL
				      OR `tabPieza`.`id_recoleccion` = '')
				THEN 1 ELSE 0 END), 0) AS estado_100_sin_recoleccion,
			COALESCE(SUM(CASE
				WHEN {u}
				 AND `tabPieza`.`id_estatus` = '100'
				 AND `tabPieza`.`id_recoleccion` IS NOT NULL
				 AND `tabPieza`.`id_recoleccion` <> ''
				 AND `tabRecoleccion`.`name` IS NULL
				THEN 1 ELSE 0 END), 0) AS recoleccion_inexistente,
			COALESCE(SUM(CASE
				WHEN {u}
				 AND `tabPieza`.`id_estatus` = '100'
				 AND `tabPieza`.`fecha_hora_recoleccion` IS NULL
				THEN 1 ELSE 0 END), 0) AS estado_100_sin_hora,
			COALESCE(SUM(CASE
				WHEN `tabPieza`.`liberado` = 1
				 AND `tabPieza`.`recolectable` = 1
				 AND `tabPieza`.`taller_asignado` IS NOT NULL
				 AND `tabPieza`.`taller_asignado` <> ''
				 AND (`tabPieza`.`recolector` IS NULL
				      OR `tabPieza`.`recolector` = ''
				      OR `tabPieza`.`rutas_validas` IS NULL
				      OR `tabPieza`.`rutas_validas` = ''
				      OR `tabPieza`.`rutas_validas` = 0
				      OR `tabPieza`.`rutas_validas` = '0')
				THEN 1 ELSE 0 END), 0) AS liberada_sin_asignacion,
			COALESCE(SUM(CASE
				WHEN {u}
				 AND `tabRecoleccion`.`name` IS NOT NULL
				 AND `tabPieza`.`recolector` IS NOT NULL
				 AND `tabPieza`.`recolector` <> ''
				 AND `tabRecoleccion`.`id_recolector` IS NOT NULL
				 AND `tabRecoleccion`.`id_recolector` <> ''
				 AND `tabPieza`.`recolector` <> `tabRecoleccion`.`id_recolector`
				THEN 1 ELSE 0 END), 0) AS recolector_no_coincide,
			COALESCE(SUM(CASE
				WHEN {u}
				 AND `tabRecoleccion`.`name` IS NOT NULL
				 AND `tabPieza`.`taller_asignado` IS NOT NULL
				 AND `tabPieza`.`taller_asignado` <> ''
				 AND `tabRecoleccion`.`id_taller` IS NOT NULL
				 AND `tabRecoleccion`.`id_taller` <> ''
				 AND `tabPieza`.`taller_asignado` <> `tabRecoleccion`.`id_taller`
				THEN 1 ELSE 0 END), 0) AS taller_no_coincide,
			COALESCE(SUM(CASE
				WHEN {u}
				 AND `tabRecoleccion`.`id_estatus` = '302'
				 AND (`tabPieza`.`id_estatus` IS NULL
				      OR `tabPieza`.`id_estatus` <> '100'
				      OR `tabPieza`.`fecha_hora_recoleccion` IS NULL)
				THEN 1 ELSE 0 END), 0) AS recoleccion_cerrada_pieza_incompleta
		FROM `tabPieza`
		LEFT JOIN `tabRecoleccion`
			ON `tabRecoleccion`.`name` = `tabPieza`.`id_recoleccion`
		WHERE {" AND ".join(partes)}
	"""
	try:
		filas = _sql_dict(sql, params)
	except Exception:
		frappe.log_error(title="IA: causas operativas de piezas", message=frappe.get_traceback())
		return {}
	fila = filas[0] if filas else {}
	total = _entero(fila.get("total_piezas"))
	return {
		REGLA_PIEZA: {
			"piezas": (
				_entero(fila.get("estado_100_sin_recoleccion"))
				+ _entero(fila.get("recoleccion_inexistente"))
			),
			"sin_enlace": _entero(fila.get("estado_100_sin_recoleccion")),
			"enlace_inexistente": _entero(fila.get("recoleccion_inexistente")),
			"total_piezas": total,
		},
		REGLA_ESTADO: {
			"piezas": (
				_entero(fila.get("estado_100_sin_hora"))
				+ _entero(fila.get("recoleccion_cerrada_pieza_incompleta"))
			),
			"sin_hora": _entero(fila.get("estado_100_sin_hora")),
			"en_recoleccion_cerrada_incompleta": _entero(
				fila.get("recoleccion_cerrada_pieza_incompleta")
			),
			"total_piezas": total,
		},
		REGLA_ALINEACION: {
			"piezas": (
				_entero(fila.get("recolector_no_coincide"))
				+ _entero(fila.get("taller_no_coincide"))
			),
			"recolector_no_coincide": _entero(fila.get("recolector_no_coincide")),
			"taller_no_coincide": _entero(fila.get("taller_no_coincide")),
			"total_piezas": total,
		},
		REGLA_RUTA_PIEZA: {
			"piezas": _entero(fila.get("liberada_sin_asignacion")),
			"total_piezas": total,
		},
	}


def _evidencia_recolecciones(desde, hasta, where_scope, scope_params, reglas):
	if not any(
		r in reglas
		for r in (
			REGLA_REC_SIN_PIEZAS, REGLA_REC_ESTANCADA,
			REGLA_REC_INACTIVO, REGLA_REC_SIN_RUTA,
		)
	):
		return {}
	partes = ["`tabRecoleccion`.`fecha_inicio` BETWEEN %s AND %s"]
	params = [desde, hasta]
	_where(partes, params, where_scope, scope_params)
	sql = f"""
		SELECT
			`tabRecoleccion`.`name`,
			`tabRecoleccion`.`id_estatus`,
			`tabRecoleccion`.`fecha_completado`,
			TIMESTAMPDIFF(HOUR, `tabRecoleccion`.`fecha_inicio`, NOW()) AS horas,
			COALESCE(`tabRecolector`.`activo`, 0) AS recolector_activo,
			CASE
				WHEN `tabRecoleccion`.`id_recolector` IS NULL
				  OR `tabRecoleccion`.`id_recolector` = ''
				THEN 0
				WHEN NOT EXISTS (
					SELECT 1 FROM `tabRecolector-Talleres` `rt`
					WHERE `rt`.`id_taller` = `tabRecoleccion`.`id_taller`
					  AND `rt`.`id_recolector` = `tabRecoleccion`.`id_recolector`
				) THEN 1
				ELSE 0
			END AS recolector_sin_ruta
		FROM `tabRecoleccion`
		LEFT JOIN `tabRecolector`
			ON `tabRecolector`.`name` = `tabRecoleccion`.`id_recolector`
		WHERE {" AND ".join(partes)}
	"""
	try:
		filas = _sql_dict(sql, params)
	except Exception:
		frappe.log_error(title="IA: causas operativas de recolecciones", message=frappe.get_traceback())
		return {}
	filas = [f for f in (filas or []) if isinstance(f, dict)]
	total = len(filas)
	abiertas = 0
	estancadas = 0
	sin_recolector_activo = 0
	recolector_sin_ruta = 0
	for fila in filas:
		estatus = str(fila.get("id_estatus") or "")
		abierta = estatus == "301" and not fila.get("fecha_completado")
		if abierta:
			abiertas += 1
			if _entero(fila.get("horas")) >= UMBRAL_RECOLECCION_HORAS:
				estancadas += 1
		if _entero(fila.get("recolector_activo")) == 0:
			sin_recolector_activo += 1
		if _entero(fila.get("recolector_sin_ruta")) == 1:
			recolector_sin_ruta += 1

	finalizadas_sin_piezas = 0
	abiertas_sin_piezas = 0
	if REGLA_REC_SIN_PIEZAS in reglas and filas:
		nombres = [str(f.get("name")) for f in filas if f.get("name")]
		con_piezas = None
		if nombres:
			marcas = ", ".join(["%s"] * len(nombres))
			sql_piezas = (
				"SELECT DISTINCT `id_recoleccion` FROM `tabPieza` "
				f"WHERE `id_recoleccion` IN ({marcas})"
			)
			try:
				con_piezas = {
					str(r.get("id_recoleccion"))
					for r in _sql_dict(sql_piezas, nombres)
				}
			except Exception:
				frappe.log_error(
					title="IA: causas operativas piezas por recolección",
					message=frappe.get_traceback(),
				)
		if con_piezas is not None:
			for fila in filas:
				if str(fila.get("name")) in con_piezas:
					continue
				estatus = str(fila.get("id_estatus") or "")
				if estatus == "302":
					finalizadas_sin_piezas += 1
				elif estatus == "301":
					abiertas_sin_piezas += 1

	return {
		REGLA_REC_SIN_PIEZAS: {
			"recolecciones": finalizadas_sin_piezas + abiertas_sin_piezas,
			"finalizadas": finalizadas_sin_piezas,
			"abiertas": abiertas_sin_piezas,
			"total_recolecciones": total,
		},
		REGLA_REC_ESTANCADA: {
			"recolecciones": estancadas,
			"abiertas": abiertas,
			"umbral_horas": UMBRAL_RECOLECCION_HORAS,
			"total_recolecciones": total,
		},
		REGLA_REC_INACTIVO: {
			"recolecciones": sin_recolector_activo,
			"total_recolecciones": total,
		},
		REGLA_REC_SIN_RUTA: {
			"recolecciones": recolector_sin_ruta,
			"total_recolecciones": total,
		},
	}


def _evidencia_talleres(desde, hasta, where_scope, scope_params, reglas):
	if REGLA_TALLER_SIN_COBERTURA not in reglas:
		return {}
	partes = [
		"`tabRecoleccion`.`fecha_inicio` BETWEEN %s AND %s",
		"`tabRecoleccion`.`id_taller` IS NOT NULL",
		"`tabRecoleccion`.`id_taller` <> ''",
	]
	params = [desde, hasta]
	_where(partes, params, where_scope, scope_params)
	sql = f"""
		SELECT COUNT(DISTINCT `tabRecoleccion`.`id_taller`) AS talleres
		FROM `tabRecoleccion`
		WHERE {" AND ".join(partes)}
		  AND NOT EXISTS (
			SELECT 1
			FROM `tabRecolector-Talleres` `rt`
			JOIN `tabRecolector` `c` ON `c`.`name` = `rt`.`id_recolector`
			WHERE `rt`.`id_taller` = `tabRecoleccion`.`id_taller`
			  AND COALESCE(`c`.`activo`, 0) = 1
		  )
	"""
	try:
		filas = _sql_dict(sql, params)
	except Exception:
		frappe.log_error(title="IA: causas operativas de talleres", message=frappe.get_traceback())
		return {}
	fila = filas[0] if filas else {}
	return {
		REGLA_TALLER_SIN_COBERTURA: {
			"talleres": _entero(fila.get("talleres")),
		},
	}


def evidencias(spec, universo=None, user=None, alcance=None, reglas=None):
	"""Evidencia operativa agregada para las reglas activas, o {} si no aplica."""
	reglas = _catalogo_reglas(reglas)
	if not reglas or not isinstance(spec, dict):
		return {}
	if spec.get("doctype") not in (None, "Pieza"):
		return {}
	rango = _rango_de_spec(spec)
	if not rango:
		return {}
	campo, desde, hasta = rango
	if not _fecha(desde) or not _fecha(hasta):
		return {}
	usuario = user or frappe.session.user
	clave = _cache_key(spec, universo, usuario, alcance, reglas)
	usa_cache = not getattr(frappe.flags, "in_test", False)
	if usa_cache and clave:
		try:
			cacheado = frappe.cache().get_value(clave, expires=True)
			if isinstance(cacheado, dict):
				return cacheado
		except Exception:
			pass

	where_pieza, params_pieza = _where_scope("Pieza", usuario, alcance)
	if where_pieza == "1 = 0":
		return {}
	where_recol, params_recol = _where_scope("Recoleccion", usuario, alcance)
	if where_recol == "1 = 0":
		return {}
	salida = {}
	salida.update(
		_evidencia_piezas(
			campo, desde, hasta, where_pieza, params_pieza, reglas
		)
	)
	salida.update(
		_evidencia_recolecciones(
			desde, hasta, where_recol, params_recol, reglas
		)
	)
	salida.update(
		_evidencia_talleres(
			desde, hasta, where_recol, params_recol, reglas
		)
	)
	if usa_cache and clave:
		try:
			frappe.cache().set_value(clave, salida, expires_in_sec=TTL_CACHE)
		except Exception:
			pass
	return salida
