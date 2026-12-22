"""Calidad de datos y cortes de métricas (orquestación con Frappe).

- `perfil_calidad`: ejecuta una sola consulta agregada sobre `tabPieza` (con
  alcance de tenant y rango opcional), cachea 10 min y evalúa el perfil con
  `calidad.py`.
- `registrar_corte`, `ultimo_corte`, `cortes_metricas`: snapshots de métricas
  en `IA Corte Metrica`. Un corte `Cierre` (mes cerrado) detecta restatements
  cuando cambia el valor; un corte `Seguimiento` (mes en curso) guarda el avance
  quincenal sin marcar restatement.
- `registrar_cortes_quincenales` / `tarea_cortes_quincenales`: automatización
  de los días 1 y 16 para las 12 métricas definidas en `METRICAS_CORTE`, por
  aseguradora. `registrar_cortes_post_sincronizacion` registra cierres al
  terminar una sincronización.
- `fecha_corte_metrica`: último corte disponible para una métrica.
"""

import calendar
import datetime

import frappe
from frappe.utils import getdate, now_datetime

from fc_molduplastic_frappe_ia.molduplastic_ia import calidad
from fc_molduplastic_frappe_ia.molduplastic_ia.permissions import (
	_alcance_efectivo,
	get_tenant_scope,
	get_user_aseguradoras,
)

CAMPOS_PERFIL = tuple(calidad.CAMPOS_CALIDAD.keys())
CAMPOS_NUMERICOS = {"modelo", "preciovale"}
CACHE_TTL = 600
CLAVE_CACHE = "molduplastic_ia:calidad:perfil"

# Métricas con corte automático: 6 del núcleo + diagnóstico y siniestros.
METRICAS_CORTE = (
	"efectividad",
	"ingresadas",
	"recolectadas",
	"no_recolectadas",
	"pendientes",
	"precio_total",
	"no_localizadas",
	"inconsistentes_recolectadas",
	"inconsistentes_no_recolectadas",
	"rezagadas_recolectadas",
	"rezagadas_no_recolectadas",
	"siniestros",
)

# Métricas de cohorte para seguimiento de maduración (se registran como
# Seguimiento en una ventana móvil de períodos recientes).
METRICAS_COHORTE = (
	"cohorte_ingresadas",
	"cohorte_recolectadas_en_periodo",
	"cohorte_recolectadas_acumuladas",
	"cohorte_pendientes",
	"cohorte_no_recolectadas",
	"cohorte_no_recolectadas_posteriores",
)
METRICAS_CORTE_TOTAL = METRICAS_CORTE + METRICAS_COHORTE
METRICAS_NO_ADITIVAS = ("efectividad", "siniestros")
MESES_COHORTE_ABIERTOS = 6
VALOR_OTROS = "__OTROS__"

DIMENSION_A_CAMPO = {
	"plaza": "id_plaza",
	"region": "region_pais",
	"estado": "estadolocalidad",
	"taller": "taller_asignado",
	"marca": "marca",
	"submarca": "tipo",
	"modelo": "modelo",
	"tipo_carga": "tipo_carga",
	"estatus": "id_estatus",
	"parte": "parte_pieza",
	"pais": "pais_origen",
}
DIMENSIONES_CORTE = tuple(DIMENSION_A_CAMPO.keys())
ETIQUETAS_DIMENSION_CORTE = {
	"plaza": "Plaza",
	"region": "Región",
	"estado": "Estado",
	"taller": "Taller",
	"marca": "Marca",
	"submarca": "Submarca",
	"modelo": "Modelo",
	"tipo_carga": "Tipo CDR",
	"estatus": "Estatus",
	"parte": "Tipo de pieza",
	"pais": "País de origen",
}
ETIQUETAS_NULO_CORTE = {
	"plaza": "Sin plaza",
	"region": "Sin región",
	"estado": "Sin estado",
	"taller": "Sin taller asignado",
	"marca": "Sin marca",
	"submarca": "Sin submarca",
	"modelo": "Sin modelo",
	"tipo_carga": "Sin tipo CDR",
	"estatus": "Sin estatus",
	"parte": "Sin tipo de pieza",
	"pais": "Sin país de origen",
}
ESTATUS_PIEZA_NOMBRES = {
	100: "Recolectado",
	200: "No recolectado",
	201: "Vehículo en reparación",
	202: "El vehículo fué perdida total",
	203: "Pago de daños",
	204: "Incidencia",
	205: "Otros",
	206: "Pieza no localizada",
}
CAMPOS_CORTE_DIMENSION = [
	"name", "corte", "metrica", "metrica_clave", "etiqueta", "aseguradora",
	"periodo", "desde", "hasta", "tipo_corte", "fecha_corte", "dimension",
	"valor_dimension", "valor_legible", "es_otros", "orden", "valor",
	"valor_anterior", "variacion", "variacion_pct", "participacion_pct",
	"restatement", "origen", "notas",
]

CAMPOS_CORTE = [
	"name", "metrica", "metrica_clave", "etiqueta", "aseguradora",
	"periodo", "desde", "hasta", "valor", "valor_anterior", "variacion",
	"variacion_pct", "restatement", "fecha_corte", "tipo_corte", "origen",
	"notas",
]


def _api():
	from fc_molduplastic_frappe_ia.molduplastic_ia import api as _modulo

	return _modulo


def limpiar_cache():
	try:
		cache = frappe.cache()
		cache.delete_value(CLAVE_CACHE)
	except Exception:
		pass


def _nombre_aseguradora(valor):
	if not valor or valor == "TODAS":
		return "Todas las aseguradoras"
	return str(frappe.db.get_value("Aseguradora", valor, "nombre") or valor)


def _como_dt(valor):
	if isinstance(valor, datetime.datetime):
		return valor
	if isinstance(valor, datetime.date):
		return datetime.datetime(valor.year, valor.month, valor.day)
	if isinstance(valor, str) and valor.strip():
		try:
			return frappe.utils.get_datetime(valor)
		except Exception:
			return now_datetime()
	return now_datetime()


def _alcance_perfil(universo=None):
	user = frappe.session.user
	if user == "Guest":
		frappe.throw("Debes iniciar sesión.", frappe.PermissionError)
	propias = get_user_aseguradoras(user)
	if propias is None:
		alcance = universo if universo else "TODAS"
		if universo:
			try:
				_alcance_efectivo(user, universo)
			except frappe.PermissionError as e:
				return None, None, str(e)
		return alcance, _nombre_aseguradora(alcance), ""
	if not propias:
		return None, None, "Tu usuario no tiene una aseguradora asignada."
	alcance = None
	nombre = (
		_nombre_aseguradora(propias[0]) if len(propias) == 1 else "Tus aseguradoras"
	)
	return alcance, nombre, ""


def _rango_perfil(periodo, desde=None, hasta=None):
	periodo = (periodo or "ultimos_90").strip()
	if periodo.lower() in ("todo", "historico", "histórico", "all"):
		return None, None, "todo"
	if periodo == "personalizado":
		rango = _api()._rango_personalizado(desde, hasta)
		if not rango:
			return None, None, "personalizado_invalido"
		return rango[0], rango[1], "personalizado"
	rango = _api()._rango_de_periodo(periodo)
	if not rango:
		rango = _api()._rango_de_periodo("ultimos_90")
		periodo = "ultimos_90"
	return rango[0], rango[1], periodo


def _expresion_nulos(campo):
	col = f"`tabPieza`.`{campo}`"
	if campo == "aseguradora":
		# La aseguradora se filtra por alcance; no es un dato faltante del perfil.
		return "0"
	if campo in CAMPOS_NUMERICOS:
		return f"SUM(CASE WHEN {col} IS NULL THEN 1 ELSE 0 END)"
	return f"SUM(CASE WHEN {col} IS NULL OR {col} = '' THEN 1 ELSE 0 END)"


def _consulta_perfil(where, params):
	partes = ["COUNT(*) AS total"]
	for campo in CAMPOS_PERFIL:
		partes.append(f"{_expresion_nulos(campo)} AS nulos_{campo}")
		partes.append(f"COUNT(DISTINCT `tabPieza`.`{campo}`) AS distintos_{campo}")
	partes.extend(
		[
			"SUM(CASE WHEN `tabPieza`.`fecha_hora_recoleccion` IS NOT NULL "
			"AND `tabPieza`.`fecha_hora_recoleccion` <> '' "
			"AND `tabPieza`.`fecha_hora_recoleccion` < `tabPieza`.`fecha_hora_carga` "
			"THEN 1 ELSE 0 END) AS fechas_invalidas",
			"AVG(ABS(TIMESTAMPDIFF(HOUR, `tabPieza`.`fecha_hora_carga`, `tabPieza`.`creation`))) AS tardanza_promedio",
			"MAX(ABS(TIMESTAMPDIFF(HOUR, `tabPieza`.`fecha_hora_carga`, `tabPieza`.`creation`))) AS tardanza_max",
			"COUNT(DISTINCT CONCAT_WS('|', IFNULL(`tabPieza`.`aseguradora`, ''), "
			"IFNULL(`tabPieza`.`siniestro`, ''), IFNULL(`tabPieza`.`piezades`, ''), "
			"IFNULL(`tabPieza`.`tipo`, ''), IFNULL(`tabPieza`.`modelo`, ''))) AS claves_distintas",
		]
	)
	return (
		"SELECT " + ", ".join(partes) + " FROM `tabPieza` WHERE " + " AND ".join(where),
		params,
	)


def perfil_calidad(universo=None, periodo="ultimos_90", desde=None, hasta=None, usa_cache=True):
	"""Perfil de calidad por campo sobre la población de Pieza en el alcance."""
	alcance, nombre, error = _alcance_perfil(universo)
	if error:
		return {"ok": False, "mensaje": error, "perfil": None}
	desde_sql, hasta_sql, periodo_real = _rango_perfil(periodo, desde, hasta)
	if periodo_real in ("personalizado_invalido",):
		return {
			"ok": False,
			"mensaje": "El rango personalizado no es válido (revisa desde y hasta).",
			"perfil": None,
		}
	where, params = get_tenant_scope("Pieza", frappe.session.user, alcance)
	if where == "1 = 0":
		vacio = calidad.perfil_calidad(0, {}, generado_en=str(now_datetime()), origen="Pieza")
		return {
			"ok": True,
			"universo": nombre,
			"periodo": periodo_real,
			"rango": {"desde": desde_sql or "", "hasta": hasta_sql or ""},
			"perfil": vacio,
		}
	clave_cache = ":".join(
		[
			CLAVE_CACHE,
			",".join(sorted(str(p) for p in params)) or "TODAS",
			str(periodo_real),
			str(desde_sql or ""),
			str(hasta_sql or ""),
		]
	)
	if usa_cache:
		try:
			cacheado = frappe.cache().get_value(clave_cache)
			if isinstance(cacheado, dict):
				return cacheado
		except Exception:
			pass
	condiciones = [
		"`tabPieza`.`recolectable` = 1",
		"`tabPieza`.`rutas_validas` = '1'",
	]
	parametros = []
	if desde_sql and hasta_sql:
		condiciones.append("`tabPieza`.`fecha_hora_carga` BETWEEN %s AND %s")
		parametros.extend([desde_sql, hasta_sql])
	if where:
		condiciones.append(f"({where})")
		parametros.extend(params)
	sql, parametros = _consulta_perfil(condiciones, parametros)
	try:
		filas = frappe.db.sql(sql, parametros, as_dict=True)
	except Exception:
		frappe.log_error(
			title="IA: perfil de calidad de datos", message=frappe.get_traceback()
		)
		return {
			"ok": False,
			"mensaje": "No pude calcular el perfil de calidad de datos.",
			"perfil": None,
		}
	fila = dict(filas[0]) if filas else {}
	total = int(fila.get("total") or 0)
	campos = {}
	for campo in CAMPOS_PERFIL:
		campos[campo] = {
			"nulos": int(fila.get(f"nulos_{campo}") or 0),
			"distintos": int(fila.get(f"distintos_{campo}") or 0),
		}
	claves_distintas = int(fila.get("claves_distintas") or 0)
	duplicados = max(0, total - claves_distintas) if total else 0
	tardanza = {
		"promedio_horas": fila.get("tardanza_promedio"),
		"max_horas": fila.get("tardanza_max"),
		"umbral_horas": 24,
	}
	perfil = calidad.perfil_calidad(
		total,
		campos,
		duplicados=duplicados,
		fechas_invalidas=int(fila.get("fechas_invalidas") or 0),
		tardanza=tardanza,
		generado_en=str(now_datetime()),
		origen="Pieza",
	)
	salida = {
		"ok": True,
		"universo": nombre,
		"periodo": periodo_real,
		"rango": {"desde": desde_sql or "", "hasta": hasta_sql or ""},
		"perfil": perfil,
	}
	try:
		frappe.cache().set_value(clave_cache, salida, expires_in_sec=CACHE_TTL)
	except Exception:
		pass
	return salida


# --- Cortes de métricas y restatements --------------------------------------

def _tabla_cortes():
	try:
		return frappe.db.table_exists("IA Corte Metrica")
	except Exception:
		return False


def _tipo_corte_valido(tipo_corte):
	tipo = str(tipo_corte or "Cierre").strip().capitalize()
	if tipo not in ("Cierre", "Seguimiento"):
		frappe.throw("Tipo de corte no válido. Usa Cierre o Seguimiento.")
	return tipo


def cortes_metricas(
	metrica_clave=None, solo_restatements=False, tipo_corte=None, limite=100
):
	if not _tabla_cortes():
		return []
	try:
		limite = min(max(int(limite or 100), 1), 500)
	except (TypeError, ValueError):
		limite = 100
	filtros = {}
	if metrica_clave:
		filtros["metrica_clave"] = metrica_clave
	if solo_restatements:
		filtros["restatement"] = 1
	if tipo_corte:
		tipo = str(tipo_corte).strip().capitalize()
		if tipo not in ("Cierre", "Seguimiento"):
			frappe.throw("Tipo de corte no válido. Usa Cierre o Seguimiento.")
		filtros["tipo_corte"] = tipo
	filas = frappe.get_all(
		"IA Corte Metrica",
		filters=filtros,
		fields=list(CAMPOS_CORTE),
		order_by="fecha_corte desc, creation desc",
		limit=limite,
	)
	for fila in filas:
		for campo in ("fecha_corte", "desde", "hasta"):
			if fila.get(campo) is not None:
				fila[campo] = str(fila[campo])
	return filas


def ultimo_corte(metrica_clave, aseguradora=None, periodo=None, tipo_corte=None):
	if not metrica_clave or not _tabla_cortes():
		return None
	filtros = {"metrica_clave": metrica_clave}
	if aseguradora:
		filtros["aseguradora"] = aseguradora
	if periodo:
		filtros["periodo"] = periodo
	if tipo_corte:
		filtros["tipo_corte"] = _tipo_corte_valido(tipo_corte)
	filas = frappe.get_all(
		"IA Corte Metrica",
		filters=filtros,
		fields=list(CAMPOS_CORTE),
		order_by="fecha_corte desc, creation desc",
		limit=1,
	)
	if not filas:
		return None
	salida = dict(filas[0])
	for campo in ("fecha_corte", "desde", "hasta"):
		if salida.get(campo) is not None:
			salida[campo] = str(salida[campo])
	return salida


def fecha_corte_metrica(metrica_clave, aseguradora=None):
	"""Último corte registrado para la métrica (snapshot) o None."""
	corte = ultimo_corte(metrica_clave, aseguradora=aseguradora)
	if not corte:
		return None
	return {
		"fecha_corte": corte.get("fecha_corte") or "",
		"origen": "snapshot",
		"periodo": corte.get("periodo") or "",
		"tipo_corte": corte.get("tipo_corte") or "",
		"valor": corte.get("valor"),
		"restatement": bool(corte.get("restatement")),
		"snapshot": corte.get("name"),
	}


def _datos_doc(metrica_clave, metric, aseguradora, periodo, desde, hasta, origen, notas):
	return {
		"metrica": metric.get("name"),
		"metrica_clave": metrica_clave,
		"etiqueta": metric.get("etiqueta") or metrica_clave,
		"aseguradora": aseguradora or None,
		"periodo": periodo,
		"desde": getdate(desde) if desde else None,
		"hasta": getdate(hasta) if hasta else None,
		"origen": origen if origen in ("Manual", "Sincronizacion", "Automatico") else "Manual",
		"notas": (notas or "")[:500],
	}


def registrar_corte(
	metrica_clave, valor, periodo, desde=None, hasta=None, aseguradora=None,
	origen="Manual", notas=None, fecha_corte=None, tipo_corte="Cierre",
):
	"""Registra un snapshot de métrica.

	- `Cierre`: si no había corte previo crea la base; si el valor no cambió
	  actualiza `fecha_corte`; si cambió crea un registro `restatement=1`.
	- `Seguimiento`: siempre inserta una fila nueva para conservar el avance del
	  mes en curso y nunca marca `restatement` (la variación es solo informativa).
	"""
	if not _tabla_cortes():
		frappe.throw("No existe el DocType IA Corte Metrica. Ejecuta migrate.")
	tipo = _tipo_corte_valido(tipo_corte)
	metric = frappe.db.get_value(
		"IA Metrica",
		{"clave": metrica_clave},
		["name", "etiqueta", "unidad"],
		as_dict=True,
	)
	if not metric:
		frappe.throw(f"La métrica «{metrica_clave}» no existe en IA Metrica.")
	if aseguradora and not frappe.db.exists("Aseguradora", aseguradora):
		frappe.throw("La aseguradora indicada no existe.")
	try:
		valor_num = float(valor)
	except (TypeError, ValueError):
		frappe.throw("El valor del corte debe ser numérico.")
	periodo = str(periodo or "").strip()
	if not periodo:
		frappe.throw("Indica el período del corte (por ejemplo 2026-09).")
	ahora = fecha_corte or now_datetime()
	unidad = metric.get("unidad") or "Número"
	etiqueta = metric.get("etiqueta") or metrica_clave

	if tipo == "Seguimiento":
		previo = ultimo_corte(
			metrica_clave, aseguradora=aseguradora, periodo=periodo,
			tipo_corte="Seguimiento",
		)
		comparacion = calidad.comparar_seguimiento(
			previo.get("valor") if previo else None,
			valor_num, unidad=unidad, etiqueta=etiqueta,
		)
		datos = _datos_doc(
			metrica_clave, metric, aseguradora, periodo, desde, hasta, origen,
			notas or comparacion.get("mensaje") or "Corte de seguimiento del mes en curso.",
		)
		datos.update(
			{
				"doctype": "IA Corte Metrica",
				"tipo_corte": "Seguimiento",
				"valor": valor_num,
				"valor_anterior": comparacion.get("valor_anterior"),
				"variacion": comparacion.get("variacion"),
				"variacion_pct": comparacion.get("variacion_pct"),
				"restatement": 0,
				"fecha_corte": ahora,
			}
		)
		doc = frappe.get_doc(datos)
		doc.insert(ignore_permissions=True)
		return {
			"ok": True,
			"accion": "seguimiento",
			"restatement": False,
			"tipo_corte": "Seguimiento",
			"snapshot": doc.as_dict(),
			"comparacion": comparacion,
		}

	previo = ultimo_corte(
		metrica_clave, aseguradora=aseguradora, periodo=periodo, tipo_corte="Cierre"
	)
	comparacion = calidad.comparar_restatement(
		previo.get("valor") if previo else None,
		valor_num,
		unidad=unidad,
		etiqueta=etiqueta,
	)
	if previo and not comparacion.get("cambio"):
		doc = frappe.get_doc("IA Corte Metrica", previo["name"])
		doc.fecha_corte = ahora
		if notas:
			doc.notas = str(notas)[:500]
		doc.save(ignore_permissions=True)
		return {
			"ok": True,
			"accion": "actualizado",
			"restatement": False,
			"tipo_corte": "Cierre",
			"snapshot": doc.as_dict(),
			"comparacion": comparacion,
		}
	datos = _datos_doc(
		metrica_clave, metric, aseguradora, periodo, desde, hasta, origen,
		notas or comparacion.get("mensaje") or "",
	)
	datos.update(
		{
			"doctype": "IA Corte Metrica",
			"tipo_corte": "Cierre",
			"valor": valor_num,
			"valor_anterior": (
				comparacion.get("valor_anterior")
				if comparacion.get("cambio") or previo
				else None
			),
			"variacion": comparacion.get("variacion") if previo else None,
			"variacion_pct": comparacion.get("variacion_pct") if previo else None,
			"restatement": 1 if comparacion.get("cambio") else 0,
			"fecha_corte": ahora,
		}
	)
	doc = frappe.get_doc(datos)
	doc.insert(ignore_permissions=True)
	return {
		"ok": True,
		"accion": "restatement" if comparacion.get("cambio") else "creado",
		"restatement": bool(comparacion.get("cambio")),
		"tipo_corte": "Cierre",
		"snapshot": doc.as_dict(),
		"comparacion": comparacion,
	}


# --- Cortes por dimensión y métricas de cohorte -----------------------------

def _tabla_cortes_dimension():
	try:
		return frappe.db.table_exists("IA Corte Dimension")
	except Exception:
		return False


def _tabla_config_dimensiones():
	try:
		return frappe.db.table_exists("IA Corte Dimension Config")
	except Exception:
		return False


def _num(valor):
	try:
		return float(valor or 0)
	except (TypeError, ValueError):
		return 0.0


def normalizar_metricas_config(valor):
	"""Normaliza la lista de métricas de una configuración de dimensión."""
	if isinstance(valor, (list, tuple)):
		partes = [str(v).strip() for v in valor]
	else:
		texto = str(valor or "").replace(";", ",").replace("\n", ",")
		partes = texto.replace(",", " ").split()
	claves = []
	for parte in partes:
		clave = str(parte or "").strip().lower()
		if not clave:
			continue
		if clave not in METRICAS_CORTE_TOTAL:
			frappe.throw(f"Métrica no válida para corte por dimensión: {clave}.")
		if clave not in claves:
			claves.append(clave)
	return ", ".join(claves)


def valor_legible_dimension(dimension, valor):
	texto = "" if valor is None else str(valor).strip()
	if not texto:
		return ETIQUETAS_NULO_CORTE.get(dimension, "Sin dato")
	if dimension == "estatus":
		try:
			return ESTATUS_PIEZA_NOMBRES.get(int(float(texto)), texto)
		except (TypeError, ValueError):
			return texto
	return texto


def _fecha_sql(valor, fin=False):
	if isinstance(valor, datetime.datetime):
		return valor.strftime("%Y-%m-%d %H:%M:%S")
	if isinstance(valor, datetime.date):
		return f"{valor.isoformat()} {'23:59:59' if fin else '00:00:00'}"
	texto = str(valor or "").strip()
	if len(texto) == 10:
		return texto + (" 23:59:59" if fin else " 00:00:00")
	return texto[:19]


def _serializar_fechas(fila):
	for campo in ("fecha_corte", "desde", "hasta"):
		if fila.get(campo) is not None:
			fila[campo] = str(fila[campo])
	return fila


def _ultimo_corte_dimension(
	metrica_clave, dimension, valor_dimension, aseguradora=None,
	periodo=None, tipo_corte=None, corte=None,
):
	if not metrica_clave or not dimension or not _tabla_cortes_dimension():
		return None
	filtros = {
		"metrica_clave": metrica_clave,
		"dimension": dimension,
		"valor_dimension": "" if valor_dimension is None else str(valor_dimension),
	}
	if aseguradora:
		filtros["aseguradora"] = aseguradora
	else:
		filtros["aseguradora"] = ["is", "not set"]
	if periodo:
		filtros["periodo"] = periodo
	if corte:
		filtros["corte"] = corte
	if tipo_corte:
		filtros["tipo_corte"] = _tipo_corte_valido(tipo_corte)
	filas = frappe.get_all(
		"IA Corte Dimension",
		filters=filtros,
		fields=list(CAMPOS_CORTE_DIMENSION),
		order_by="fecha_corte desc, creation desc, name desc",
		limit=1,
	)
	if not filas:
		return None
	return _serializar_fechas(dict(filas[0]))


def ultimo_corte_dimension(
	metrica_clave, dimension, valor_dimension, aseguradora=None,
	periodo=None, tipo_corte=None, corte=None,
):
	"""Último snapshot de una combinación métrica/dimensión/valor."""
	return _ultimo_corte_dimension(
		metrica_clave, dimension, valor_dimension,
		aseguradora=aseguradora, periodo=periodo, tipo_corte=tipo_corte, corte=corte,
	)


def historial_corte(
	metrica_clave=None, aseguradora=None, periodo=None, tipo_corte=None,
	dimension=None, valor_dimension=None, limite=200,
):
	"""Historial cronológico de cortes agregados o por dimensión."""
	try:
		limite = min(max(int(limite or 200), 1), 500)
	except (TypeError, ValueError):
		limite = 200
	filtros = {}
	if metrica_clave:
		filtros["metrica_clave"] = metrica_clave
	if aseguradora:
		filtros["aseguradora"] = aseguradora
	if periodo:
		filtros["periodo"] = periodo
	if tipo_corte:
		filtros["tipo_corte"] = _tipo_corte_valido(tipo_corte)
	if dimension:
		if not _tabla_cortes_dimension():
			return []
		filtros["dimension"] = dimension
		if valor_dimension is not None:
			filtros["valor_dimension"] = "" if valor_dimension is None else str(valor_dimension)
		filas = frappe.get_all(
			"IA Corte Dimension",
			filters=filtros,
			fields=list(CAMPOS_CORTE_DIMENSION),
			order_by="fecha_corte asc, creation asc, name asc",
			limit=limite,
		)
	else:
		if not _tabla_cortes():
			return []
		filas = frappe.get_all(
			"IA Corte Metrica",
			filters=filtros,
			fields=list(CAMPOS_CORTE),
			order_by="fecha_corte asc, creation asc, name asc",
			limit=limite,
		)
	return [_serializar_fechas(dict(fila)) for fila in filas]


def historial_cohorte(
	periodo=None, aseguradora=None, metrica_clave=None, dimension=None,
	valor_dimension=None, limite=200,
):
	"""Historial de snapshots de métricas de cohorte (Seguimiento)."""
	metricas = [metrica_clave] if metrica_clave else list(METRICAS_COHORTE)
	salida = []
	for clave in metricas:
		if clave not in METRICAS_COHORTE:
			continue
		salida.extend(
			historial_corte(
				metrica_clave=clave,
				aseguradora=aseguradora,
				periodo=periodo,
				dimension=dimension,
				valor_dimension=valor_dimension,
				limite=limite,
			)
		)
	salida.sort(
		key=lambda f: (
			str(f.get("fecha_corte") or ""),
			str(f.get("metrica_clave") or ""),
			str(f.get("name") or ""),
		)
	)
	return salida


def _metricas_de_config(cfg):
	try:
		texto = normalizar_metricas_config((cfg or {}).get("metricas") or "")
	except Exception:
		texto = ""
	if not texto:
		return list(METRICAS_CORTE_TOTAL)
	return [m.strip() for m in texto.split(",") if m.strip()]


def _config_dimensiones_corte(activas=True, dimension=None):
	if not _tabla_config_dimensiones():
		return []
	filtros = {}
	if activas:
		filtros["activo"] = 1
	if dimension:
		filtros["dimension"] = dimension
	try:
		filas = frappe.get_all(
			"IA Corte Dimension Config",
			filters=filtros,
			fields=[
				"name", "dimension", "activo", "frecuencia", "incluir_todos",
				"top_n", "min_piezas", "incluir_resto", "metricas", "notas",
			],
			order_by="dimension asc",
		)
	except Exception:
		return []
	salida = []
	for fila in filas:
		datos = dict(fila)
		datos["activo"] = int(datos.get("activo") or 0)
		datos["incluir_todos"] = int(datos.get("incluir_todos") or 0)
		datos["incluir_resto"] = int(datos.get("incluir_resto") or 0)
		datos["top_n"] = int(datos.get("top_n") or 0)
		datos["min_piezas"] = int(datos.get("min_piezas") or 0)
		salida.append(datos)
	return salida


def _volumen_fila(valores):
	valores = valores or {}
	return max(
		_num(valores.get("cohorte_ingresadas")),
		_num(valores.get("rezagadas_recolectadas"))
		+ _num(valores.get("rezagadas_no_recolectadas")),
	)


def _valores_metricas_desde_raw(raw):
	raw = raw or {}
	total = _num(raw.get("total"))
	a1 = _num(raw.get("a1"))
	a2 = _num(raw.get("a2"))
	recolectadas = a1 + a2
	return {
		"efectividad": round(100.0 * recolectadas / total, 1) if total else 0.0,
		"ingresadas": total,
		"recolectadas": recolectadas,
		"no_recolectadas": _num(raw.get("no_rec")),
		"pendientes": _num(raw.get("pend")),
		"precio_total": _num(raw.get("precio")),
		"no_localizadas": _num(raw.get("no_loc")),
		"inconsistentes_recolectadas": a2,
		"inconsistentes_no_recolectadas": _num(raw.get("inc_no_rec")),
		"rezagadas_recolectadas": _num(raw.get("rez_rec")),
		"rezagadas_no_recolectadas": _num(raw.get("rez_no_rec")),
		"siniestros": _num(raw.get("siniestros")),
		"cohorte_ingresadas": total,
		"cohorte_recolectadas_en_periodo": recolectadas,
		"cohorte_recolectadas_acumuladas": _num(raw.get("coh_rec_acum")),
		"cohorte_pendientes": _num(raw.get("pend")),
		"cohorte_no_recolectadas": _num(raw.get("coh_no_rec")),
		"cohorte_no_recolectadas_posteriores": _num(raw.get("coh_no_rec_post")),
	}


def _indice_ingreso(dimension):
	campo = DIMENSION_A_CAMPO.get(dimension)
	if campo in ("marca", "estadolocalidad", "region_pais", "pais_origen"):
		return "idx_ia_an_marca"
	return "idx_ia_an_ing"


def _indice_recoleccion(dimension):
	campo = DIMENSION_A_CAMPO.get(dimension)
	if campo in ("marca", "estadolocalidad", "region_pais", "pais_origen"):
		return "idx_ia_an_rec_marca"
	return "idx_ia_an_rec"


def _where_aseguradora(aseguradora, condiciones, params):
	if aseguradora and str(aseguradora).upper() != "TODAS":
		condiciones.append("`tabPieza`.`aseguradora` = %(aseguradora)s")
		params["aseguradora"] = aseguradora


def _raw_ingreso_corte(desde, hasta, aseguradora, fecha_corte, campo_dim=None):
	params = {
		"desde": _fecha_sql(desde, False),
		"hasta": _fecha_sql(hasta, True),
		"corte": _fecha_sql(fecha_corte, True),
	}
	condiciones = [
		"`tabPieza`.`recolectable` = 1",
		"`tabPieza`.`rutas_validas` = '1'",
		"`tabPieza`.`fecha_hora_carga` BETWEEN %(desde)s AND %(hasta)s",
	]
	_where_aseguradora(aseguradora, condiciones, params)
	dimension = DIMENSION_A_CAMPO.get(campo_dim) if campo_dim else None
	dim_select = (
		f"COALESCE(CAST(`tabPieza`.`{dimension}` AS CHAR), '') AS valor_dimension, "
		if dimension else ""
	)
	group_by = " GROUP BY `valor_dimension`" if dimension else ""
	sql = f"""
		SELECT {dim_select}
			COUNT(*) AS total,
			COALESCE(SUM(CASE
				WHEN `tabPieza`.`id_estatus` = 100
				 AND `tabPieza`.`fecha_hora_recoleccion` BETWEEN %(desde)s AND %(hasta)s
				 AND `tabPieza`.`fecha_hora_recoleccion` >= `tabPieza`.`fecha_hora_carga`
				THEN 1 ELSE 0 END), 0) AS a1,
			COALESCE(SUM(CASE
				WHEN `tabPieza`.`id_estatus` = 100
				 AND `tabPieza`.`fecha_hora_recoleccion` < `tabPieza`.`fecha_hora_carga`
				THEN 1 ELSE 0 END), 0) AS a2,
			COALESCE(SUM(CASE
				WHEN `tabPieza`.`id_estatus` BETWEEN 200 AND 206
				 AND `tabPieza`.`fecha_hora_recoleccion` >= `tabPieza`.`fecha_hora_carga`
				THEN 1 ELSE 0 END), 0) AS no_rec,
			COALESCE(SUM(CASE
				WHEN `tabPieza`.`id_estatus` IS NULL
				 AND `tabPieza`.`fecha_hora_recoleccion` IS NULL
				THEN 1 ELSE 0 END), 0) AS pend,
			COALESCE(SUM(CASE
				WHEN `tabPieza`.`id_estatus` BETWEEN 200 AND 206
				 AND `tabPieza`.`fecha_hora_recoleccion` < `tabPieza`.`fecha_hora_carga`
				THEN 1 ELSE 0 END), 0) AS inc_no_rec,
			COALESCE(SUM(CASE
				WHEN `tabPieza`.`id_estatus` = 206
				THEN 1 ELSE 0 END), 0) AS no_loc,
			COALESCE(SUM(`tabPieza`.`preciovale`), 0) AS precio,
			COUNT(DISTINCT `tabPieza`.`siniestro`) AS siniestros,
			COALESCE(SUM(CASE
				WHEN `tabPieza`.`id_estatus` = 100
				 AND `tabPieza`.`fecha_hora_recoleccion` IS NOT NULL
				 AND `tabPieza`.`fecha_hora_recoleccion` <= %(corte)s
				THEN 1 ELSE 0 END), 0) AS coh_rec_acum,
			COALESCE(SUM(CASE
				WHEN `tabPieza`.`id_estatus` BETWEEN 200 AND 206
				 AND (`tabPieza`.`fecha_hora_recoleccion` IS NULL
				      OR `tabPieza`.`fecha_hora_recoleccion` <= %(corte)s)
				THEN 1 ELSE 0 END), 0) AS coh_no_rec,
			COALESCE(SUM(CASE
				WHEN `tabPieza`.`id_estatus` BETWEEN 200 AND 206
				 AND `tabPieza`.`fecha_hora_recoleccion` > %(hasta)s
				 AND `tabPieza`.`fecha_hora_recoleccion` <= %(corte)s
				THEN 1 ELSE 0 END), 0) AS coh_no_rec_post
		FROM `tabPieza` FORCE INDEX (`{_indice_ingreso(campo_dim)}`)
		WHERE {" AND ".join(condiciones)}{group_by}
	"""
	return [dict(f) for f in frappe.db.sql(sql, params, as_dict=True) or []]


def _raw_recoleccion_corte(desde, hasta, aseguradora, campo_dim=None):
	params = {
		"desde": _fecha_sql(desde, False),
		"hasta": _fecha_sql(hasta, True),
	}
	condiciones = [
		"`tabPieza`.`recolectable` = 1",
		"`tabPieza`.`rutas_validas` = '1'",
		"`tabPieza`.`fecha_hora_recoleccion` BETWEEN %(desde)s AND %(hasta)s",
		"`tabPieza`.`fecha_hora_carga` < %(desde)s",
	]
	_where_aseguradora(aseguradora, condiciones, params)
	dimension = DIMENSION_A_CAMPO.get(campo_dim) if campo_dim else None
	dim_select = (
		f"COALESCE(CAST(`tabPieza`.`{dimension}` AS CHAR), '') AS valor_dimension, "
		if dimension else ""
	)
	group_by = " GROUP BY `valor_dimension`" if dimension else ""
	sql = f"""
		SELECT {dim_select}
			COALESCE(SUM(CASE
				WHEN `tabPieza`.`id_estatus` = 100 THEN 1 ELSE 0 END), 0) AS rez_rec,
			COALESCE(SUM(CASE
				WHEN `tabPieza`.`id_estatus` BETWEEN 200 AND 206 THEN 1 ELSE 0 END), 0) AS rez_no_rec
		FROM `tabPieza` FORCE INDEX (`{_indice_recoleccion(campo_dim)}`)
		WHERE {" AND ".join(condiciones)}{group_by}
	"""
	return [dict(f) for f in frappe.db.sql(sql, params, as_dict=True) or []]


def _valor_cohorte_para_corte(metrica_clave, desde, hasta, aseguradora, fecha_corte=None):
	if metrica_clave not in METRICAS_COHORTE:
		return None
	try:
		filas = _raw_ingreso_corte(
			desde, hasta, aseguradora, fecha_corte or now_datetime()
		)
	except Exception:
		frappe.log_error(
			title="IA: valor de métrica de cohorte",
			message=f"{metrica_clave}: {frappe.get_traceback()}",
		)
		return None
	raw = filas[0] if filas else {}
	return _valores_metricas_desde_raw(raw).get(metrica_clave)


def _valores_dimension_corte(aseguradora, desde, hasta, dimension, fecha_corte):
	"""Valores por dimensión de todas las métricas de corte para un rango."""
	if dimension not in DIMENSION_A_CAMPO:
		return []
	campo = DIMENSION_A_CAMPO[dimension]
	raw_ingreso = _raw_ingreso_corte(
		aseguradora=aseguradora, desde=desde, hasta=hasta,
		fecha_corte=fecha_corte, campo_dim=campo,
	)
	raw_recoleccion = _raw_recoleccion_corte(
		aseguradora=aseguradora, desde=desde, hasta=hasta, campo_dim=campo,
	)
	mapa = {}
	for fila in raw_ingreso:
		clave = "" if fila.get("valor_dimension") is None else str(fila.get("valor_dimension"))
		mapa.setdefault(clave, {}).update(fila)
	for fila in raw_recoleccion:
		clave = "" if fila.get("valor_dimension") is None else str(fila.get("valor_dimension"))
		mapa.setdefault(clave, {}).update(fila)
	salida = []
	for clave, raw in mapa.items():
		valores = _valores_metricas_desde_raw(raw)
		salida.append(
			{
				"valor_dimension": clave,
				"valor_legible": valor_legible_dimension(dimension, clave),
				"valores": valores,
				"raw": raw,
			}
		)
	salida.sort(
		key=lambda f: (-_volumen_fila(f["valores"]), f["valor_legible"], f["valor_dimension"])
	)
	return salida


def _seleccionar_filas_dimension(filas, config):
	filas = list(filas or [])
	min_piezas = int((config or {}).get("min_piezas") or 0)
	top_n = int((config or {}).get("top_n") or 0)
	incluir_todos = bool(int((config or {}).get("incluir_todos") or 0))
	elegibles = [
		f for f in filas
		if _volumen_fila((f or {}).get("valores") or {}) >= min_piezas
	]
	if incluir_todos or top_n <= 0:
		incluidos = elegibles
	else:
		incluidos = elegibles[:top_n]
	ids = {id(f) for f in incluidos}
	excluidos = [f for f in filas if id(f) not in ids]
	return incluidos, excluidos


def _valor_otros_dimension(filas, metrica_clave):
	if not filas or metrica_clave == "siniestros":
		return None
	if metrica_clave == "efectividad":
		total = sum(_num((f.get("valores") or {}).get("ingresadas")) for f in filas)
		recolectadas = sum(_num((f.get("valores") or {}).get("recolectadas")) for f in filas)
		return round(100.0 * recolectadas / total, 1) if total else 0.0
	return sum(_num((f.get("valores") or {}).get(metrica_clave)) for f in filas)


def _participacion_dimension(valor, metrica_clave, filas):
	if metrica_clave in METRICAS_NO_ADITIVAS or valor is None:
		return None
	total = sum(_num((f.get("valores") or {}).get(metrica_clave)) for f in filas)
	if not total:
		return None
	return round(100.0 * _num(valor) / total, 2)


def _filas_dimension_para_metrica(filas, config, metrica_clave):
	incluidos, excluidos = _seleccionar_filas_dimension(filas, config)
	salida = []
	for orden, fila in enumerate(incluidos, start=1):
		valor = _num((fila.get("valores") or {}).get(metrica_clave))
		salida.append(
			{
				"valor_dimension": str(fila.get("valor_dimension") or ""),
				"valor_legible": fila.get("valor_legible") or valor_legible_dimension(
					(config or {}).get("dimension"), fila.get("valor_dimension")
				),
				"valor": valor,
				"es_otros": 0,
				"orden": orden,
				"participacion_pct": _participacion_dimension(valor, metrica_clave, filas),
			}
		)
	incluir_resto = bool(int((config or {}).get("incluir_resto") or 0))
	completo = not excluidos
	if excluidos and incluir_resto:
		valor = _valor_otros_dimension(excluidos, metrica_clave)
		if valor is not None:
			salida.append(
				{
					"valor_dimension": VALOR_OTROS,
					"valor_legible": "Otros",
					"valor": valor,
					"es_otros": 1,
					"orden": len(salida) + 1,
					"participacion_pct": _participacion_dimension(
						valor, metrica_clave, filas
					),
				}
			)
			completo = metrica_clave != "siniestros"
	return {"filas": salida, "completo": completo, "excluidos": len(excluidos)}


def registrar_corte_dimension(
	corte, dimension, valor_dimension, valor, valor_legible=None,
	es_otros=0, orden=0, participacion_pct=None, notas=None,
):
	"""Registra un corte por dimensión enlazado a su `IA Corte Metrica`.

	Sigue la misma lógica Cierre/Seguimiento que el corte total: Cierre
	actualiza si el valor no cambió dentro del mismo corte padre y marca
	restatement si cambió; Seguimiento siempre inserta una fila nueva.
	"""
	if not _tabla_cortes_dimension():
		frappe.throw("No existe el DocType IA Corte Dimension. Ejecuta migrate.")
	if dimension not in DIMENSIONES_CORTE:
		frappe.throw("La dimensión seleccionada no está permitida para cortes.")
	padre = frappe.db.get_value(
		"IA Corte Metrica",
		corte,
		["name", "metrica", "metrica_clave", "etiqueta", "aseguradora", "periodo", "desde", "hasta", "tipo_corte", "fecha_corte", "origen", "notas"],
		as_dict=True,
	)
	if not padre:
		frappe.throw("El corte padre no existe.")
	metric = frappe.db.get_value(
		"IA Metrica", padre.get("metrica"),
		["name", "etiqueta", "unidad"], as_dict=True,
	)
	if not metric:
		frappe.throw("La métrica del corte no existe.")
	try:
		valor_num = float(valor)
	except (TypeError, ValueError):
		frappe.throw("El valor del corte por dimensión debe ser numérico.")
	periodo = str(padre.get("periodo") or "").strip()
	if not periodo:
		frappe.throw("Indica el período del corte.")
	tipo = _tipo_corte_valido(padre.get("tipo_corte") or "Cierre")
	aseguradora = padre.get("aseguradora") or None
	valor_dim = "" if valor_dimension is None else str(valor_dimension)
	valor_leg = valor_legible if valor_legible else valor_legible_dimension(dimension, valor_dim)
	unidad = metric.get("unidad") or "Número"
	etiqueta = padre.get("etiqueta") or metric.get("etiqueta") or padre.get("metrica_clave") or ""
	fecha_snap = padre.get("fecha_corte") or now_datetime()
	origen = padre.get("origen") or "Manual"
	notas = (notas if notas is not None else padre.get("notas") or "")[:500]
	base = {
		"doctype": "IA Corte Dimension",
		"corte": padre.get("name"),
		"metrica": padre.get("metrica"),
		"metrica_clave": padre.get("metrica_clave"),
		"etiqueta": etiqueta,
		"tipo_corte": tipo,
		"aseguradora": aseguradora,
		"periodo": periodo,
		"desde": padre.get("desde"),
		"hasta": padre.get("hasta"),
		"dimension": dimension,
		"valor_dimension": valor_dim,
		"valor_legible": valor_leg,
		"es_otros": 1 if es_otros else 0,
		"orden": int(orden or 0),
		"valor": valor_num,
		"fecha_corte": fecha_snap,
		"origen": origen,
		"notas": notas,
	}
	if participacion_pct is not None:
		base["participacion_pct"] = float(participacion_pct)
	previo = _ultimo_corte_dimension(
		padre.get("metrica_clave"), dimension, valor_dim,
		aseguradora=aseguradora, periodo=periodo, tipo_corte=tipo,
	)
	if tipo == "Seguimiento":
		comparacion = calidad.comparar_seguimiento(
			previo.get("valor") if previo else None,
			valor_num, unidad=unidad, etiqueta=etiqueta,
		)
		base.update(
			{
				"tipo_corte": "Seguimiento",
				"valor_anterior": comparacion.get("valor_anterior"),
				"variacion": comparacion.get("variacion"),
				"variacion_pct": comparacion.get("variacion_pct"),
				"restatement": 0,
			}
		)
		doc = frappe.get_doc(base)
		doc.insert(ignore_permissions=True)
		return {
			"ok": True,
			"accion": "seguimiento",
			"restatement": False,
			"tipo_corte": "Seguimiento",
			"snapshot": doc.as_dict(),
			"comparacion": comparacion,
		}

	comparacion = calidad.comparar_restatement(
		previo.get("valor") if previo else None,
		valor_num, unidad=unidad, etiqueta=etiqueta,
	)
	if (
		previo
		and str(previo.get("corte") or "") == str(padre.get("name"))
		and not comparacion.get("cambio")
	):
		doc = frappe.get_doc("IA Corte Dimension", previo["name"])
		doc.fecha_corte = fecha_snap
		doc.valor_legible = valor_leg
		doc.es_otros = 1 if es_otros else 0
		doc.orden = int(orden or 0)
		if participacion_pct is not None:
			doc.participacion_pct = float(participacion_pct)
		if notas:
			doc.notas = notas
		doc.save(ignore_permissions=True)
		return {
			"ok": True,
			"accion": "actualizado",
			"restatement": False,
			"tipo_corte": "Cierre",
			"snapshot": doc.as_dict(),
			"comparacion": comparacion,
		}
	base.update(
		{
			"valor_anterior": (
				comparacion.get("valor_anterior")
				if previo and (comparacion.get("cambio") or str(previo.get("corte") or "") != str(padre.get("name")))
				else None
			),
			"variacion": comparacion.get("variacion") if previo else None,
			"variacion_pct": comparacion.get("variacion_pct") if previo else None,
			"restatement": 1 if previo and comparacion.get("cambio") else 0,
		}
	)
	doc = frappe.get_doc(base)
	doc.insert(ignore_permissions=True)
	return {
		"ok": True,
		"accion": "restatement" if base["restatement"] else "creado",
		"restatement": bool(base["restatement"]),
		"tipo_corte": "Cierre",
		"snapshot": doc.as_dict(),
		"comparacion": comparacion,
	}


def registrar_corte_dimensiones(corte, dimension, filas, notas=None):
	"""Registra en lote las filas por dimensión de un corte padre."""
	resultados = []
	for fila in filas or []:
		resultados.append(
			registrar_corte_dimension(
				corte=corte,
				dimension=dimension,
				valor_dimension=fila.get("valor_dimension"),
				valor=fila.get("valor"),
				valor_legible=fila.get("valor_legible"),
				es_otros=fila.get("es_otros", 0),
				orden=fila.get("orden", 0),
				participacion_pct=fila.get("participacion_pct"),
				notas=notas,
			)
		)
	return resultados


def reconciliar_dimension(corte, dimension, metrica_clave=None, tolerancia=None):
	"""Comprueba que las filas vigentes del corte sumen el valor del padre."""
	if not _tabla_cortes_dimension():
		return {"ok": False, "aplica": True, "motivo": "No existe IA Corte Dimension."}
	padre = frappe.db.get_value(
		"IA Corte Metrica",
		corte,
		["name", "metrica_clave", "valor"],
		as_dict=True,
	)
	if not padre:
		return {"ok": False, "aplica": True, "motivo": "El corte padre no existe."}
	metric = metrica_clave or padre.get("metrica_clave")
	if metric in METRICAS_NO_ADITIVAS:
		return {"ok": True, "aplica": False, "motivo": "La métrica no es aditiva."}
	filas = frappe.get_all(
		"IA Corte Dimension",
		filters={"corte": corte, "dimension": dimension, "metrica_clave": metric},
		fields=["name", "valor", "valor_dimension", "creation"],
		order_by="creation asc, name asc",
	)
	vigentes = {}
	for fila in filas:
		vigentes[str(fila.get("valor_dimension") or "")] = _num(fila.get("valor"))
	suma = sum(vigentes.values())
	esperado = _num(padre.get("valor"))
	diferencia = suma - esperado
	if tolerancia is None:
		tol = max(0.01, abs(esperado) * 1e-9)
	else:
		tol = abs(float(tolerancia))
	return {
		"ok": abs(diferencia) <= tol,
		"aplica": True,
		"corte": corte,
		"dimension": dimension,
		"metrica_clave": metric,
		"suma": suma,
		"esperado": esperado,
		"diferencia": diferencia,
		"filas_consideradas": len(vigentes),
		"total_filas": len(filas),
	}


def _periodos_cohorte(ahora, meses=MESES_COHORTE_ABIERTOS):
	hoy = ahora.date() if isinstance(ahora, datetime.datetime) else ahora
	anio, mes = hoy.year, hoy.month
	salida = []
	for indice in range(max(int(meses or 0), 0)):
		if indice == 0:
			desde = datetime.date(anio, mes, 1)
			hasta = hoy
		else:
			ultimo = calendar.monthrange(anio, mes)[1]
			desde = datetime.date(anio, mes, 1)
			hasta = datetime.date(anio, mes, ultimo)
		salida.append((f"{anio:04d}-{mes:02d}", (desde, hasta)))
		if mes == 1:
			anio -= 1
			mes = 12
		else:
			mes -= 1
	return salida


def _registrar_error_corte_dimension(resumen, tipo, metrica, aseguradora, error):
	resumen["errores"] += 1
	resumen["detalle_errores"].append(
		{
			"metrica": metrica,
			"aseguradora": aseguradora,
			"tipo": tipo,
			"error": str(error)[:200],
		}
	)
	frappe.log_error(
		title="IA: corte por dimensión",
		message=f"{metrica}/{aseguradora} ({tipo}): {error}",
	)


def _registrar_cortes_dimensiones(
	ahora, aseguradoras, origen, incluir_seguimiento, configs,
	cortes_del_run, resumen, periodos_cohorte,
):
	hoy = ahora.date()
	rango_actual, rango_anterior = _rangos_corte(ahora)
	periodo_actual = _periodo(rango_actual)
	periodo_anterior = _periodo(rango_anterior)
	for cfg in configs or []:
		dimension = str((cfg or {}).get("dimension") or "").strip()
		if dimension not in DIMENSIONES_CORTE or not int((cfg or {}).get("activo") or 0):
			continue
		metricas_cfg = _metricas_de_config(cfg)
		if not metricas_cfg:
			continue
		frecuencia = (cfg or {}).get("frecuencia") or "Ambos"
		consumos = []
		if frecuencia in ("Cierre", "Ambos"):
			consumos.append(("Cierre", periodo_anterior, rango_anterior, metricas_cfg))
		if incluir_seguimiento and frecuencia in ("Seguimiento", "Ambos"):
			consumos.append(("Seguimiento", periodo_actual, rango_actual, metricas_cfg))
			cohortes_cfg = [m for m in metricas_cfg if m in METRICAS_COHORTE]
			if cohortes_cfg:
				for periodo_p, rango_p in periodos_cohorte or []:
					if periodo_p == periodo_actual:
						continue
					consumos.append(("Seguimiento", periodo_p, rango_p, cohortes_cfg))
		for tipo, periodo, rango, metricas_cand in consumos:
			for aseguradora in aseguradoras or []:
				padres = {}
				for metrica_clave in metricas_cand:
					if (aseguradora, metrica_clave, periodo, tipo) not in cortes_del_run:
						continue
					padre = ultimo_corte(
						metrica_clave,
						aseguradora=aseguradora,
						periodo=periodo,
						tipo_corte=tipo,
					)
					if padre:
						padres[metrica_clave] = padre
				if not padres:
					continue
				try:
					filas = _valores_dimension_corte(
						aseguradora=aseguradora,
						desde=rango[0],
						hasta=rango[1],
						dimension=dimension,
						fecha_corte=ahora,
					)
				except Exception as e:
					_registrar_error_corte_dimension(
						resumen, f"Dimensión {dimension}/{tipo}",
						"todas", aseguradora, e,
					)
					continue
				if not filas:
					continue
				for metrica_clave, padre in padres.items():
					try:
						preparadas = _filas_dimension_para_metrica(
							filas, cfg, metrica_clave
						)
					except Exception as e:
						_registrar_error_corte_dimension(
							resumen, f"Dimensión {dimension}/{tipo}",
							metrica_clave, aseguradora, e,
						)
						continue
					filas_metric = preparadas.get("filas") or []
					if not filas_metric:
						continue
					aditiva = metrica_clave not in METRICAS_NO_ADITIVAS
					if aditiva and preparadas.get("completo"):
						suma = sum(_num(f.get("valor")) for f in filas_metric)
						esperado = _num(padre.get("valor"))
						tol = max(0.01, abs(esperado) * 1e-9)
						if abs(suma - esperado) > tol:
							resumen["reconciliaciones_fallidas"] += 1
							_registrar_error_corte_dimension(
								resumen, f"Reconciliación {dimension}/{tipo}",
								metrica_clave, aseguradora,
								f"suma={suma} esperado={esperado}",
							)
							continue
						resumen["reconciliaciones_ok"] += 1
					elif aditiva:
						resumen["reconciliaciones_omitidas"] += 1
					for fila in filas_metric:
						try:
							resultado = registrar_corte_dimension(
								corte=padre.get("name"),
								dimension=dimension,
								valor_dimension=fila.get("valor_dimension"),
								valor=fila.get("valor"),
								valor_legible=fila.get("valor_legible"),
								es_otros=fila.get("es_otros", 0),
								orden=fila.get("orden", 0),
								participacion_pct=fila.get("participacion_pct"),
								notas=f"Corte por {dimension} de {metrica_clave} ({tipo.lower()} {periodo}).",
							)
						except Exception as e:
							_registrar_error_corte_dimension(
								resumen, f"Dimensión {dimension}/{tipo}",
								metrica_clave, aseguradora, e,
							)
							continue
						resumen["dimensiones"] += 1
						if resultado.get("tipo_corte") == "Seguimiento":
							resumen["seguimientos_dimension"] += 1


# --- Automatización de cortes ------------------------------------------------

def _metricas_corte():
	return list(METRICAS_CORTE)


def _aseguradoras_corte():
	try:
		return frappe.get_all("Aseguradora", pluck="name", order_by="name asc")
	except Exception:
		return []


def _valor_metricas_para_corte(metrica_clave, desde, hasta, aseguradora, fecha_corte=None):
	"""Valor de la métrica en el rango y la aseguradora (None si no se puede)."""
	if metrica_clave in METRICAS_COHORTE:
		try:
			return _valor_cohorte_para_corte(
				metrica_clave, desde, hasta, aseguradora, fecha_corte=fecha_corte
			)
		except Exception:
			frappe.log_error(
				title="IA: corte de métrica de cohorte",
				message=(
					f"{metrica_clave} / {aseguradora}: " + frappe.get_traceback()
				),
			)
			return None
	from fc_molduplastic_frappe_ia.molduplastic_ia import motor_alertas

	plan = motor_alertas._plan_de_metrica(metrica_clave)
	if not plan:
		return None
	try:
		return motor_alertas._medir_metrica(
			plan, {}, (desde, hasta), aseguradora or "TODAS"
		)
	except Exception:
		frappe.log_error(
			title="IA: corte de métrica",
			message=(
				f"{metrica_clave} / {aseguradora}: " + frappe.get_traceback()
			),
		)
		return None


def _periodo(rango):
	return f"{rango[0].year:04d}-{rango[0].month:02d}"


def _mes_anterior(hoy):
	if hoy.month == 1:
		return hoy.year - 1, 12
	return hoy.year, hoy.month - 1


def _rangos_corte(ahora):
	hoy = ahora.date() if isinstance(ahora, datetime.datetime) else ahora
	anio_prev, mes_prev = _mes_anterior(hoy)
	ultimo_dia = calendar.monthrange(anio_prev, mes_prev)[1]
	anterior = (
		datetime.date(anio_prev, mes_prev, 1),
		datetime.date(anio_prev, mes_prev, ultimo_dia),
	)
	actual = (datetime.date(hoy.year, hoy.month, 1), hoy)
	return actual, anterior


def registrar_cortes_quincenales(
	ahora=None, forzar=False, origen="Automatico", incluir_seguimiento=True,
	metricas=None, aseguradoras=None, incluir_cohortes=True,
	incluir_dimensiones=True, meses_cohorte=MESES_COHORTE_ABIERTOS,
	dimensiones=None,
):
	"""Genera cortes de cierre, seguimiento, cohortes y dimensiones.

	Corre los días 1 y 16 (o al forzarlo). Registra:
	- las métricas base del mes anterior (`Cierre`) y del mes en curso
	  (`Seguimiento`);
	- métricas de cohorte en una ventana móvil de meses recientes como
	  `Seguimiento`, para reconstruir maduración y transiciones;
	- cortes por dimensión según `IA Corte Dimension Config`, enlazados a su
	  corte padre y con validación de reconciliación.
	"""
	ahora = _como_dt(ahora)
	hoy = ahora.date()
	if not forzar and hoy.day not in (1, 16):
		return {
			"ok": True,
			"omitido": True,
			"motivo": "Los cortes quincenales solo corren los días 1 y 16.",
			"fecha": str(ahora),
		}
	rango_actual, rango_anterior = _rangos_corte(ahora)
	periodo_actual = _periodo(rango_actual)
	periodo_anterior = _periodo(rango_anterior)
	metricas_lista = list(metricas or _metricas_corte())
	aseguradoras_lista = list(
		aseguradoras if aseguradoras is not None else _aseguradoras_corte()
	)
	cohortes_lista = (
		list(METRICAS_COHORTE)
		if (incluir_cohortes and incluir_seguimiento)
		else []
	)
	periodos_cohorte = (
		_periodos_cohorte(ahora, meses_cohorte) if cohortes_lista else []
	)
	resumen = {
		"ok": True,
		"fecha": str(ahora),
		"periodo_actual": periodo_actual,
		"periodo_anterior": periodo_anterior,
		"metricas": len(metricas_lista),
		"metricas_cohorte": len(cohortes_lista),
		"aseguradoras": len(aseguradoras_lista),
		"creados": 0,
		"actualizados": 0,
		"restatements": 0,
		"seguimientos": 0,
		"cohortes": 0,
		"cohortes_omitidos": 0,
		"dimensiones": 0,
		"seguimientos_dimension": 0,
		"reconciliaciones_ok": 0,
		"reconciliaciones_fallidas": 0,
		"reconciliaciones_omitidas": 0,
		"omitidos": 0,
		"errores": 0,
		"detalle_errores": [],
	}
	origen = origen if origen in ("Automatico", "Sincronizacion", "Manual") else "Automatico"
	cortes_del_run = set()
	for aseguradora in aseguradoras_lista:
		for metrica_clave in metricas_lista:
			# 1) Cierre del mes anterior (restatements si cambia tras cerrar).
			valor_cierre = _valor_metricas_para_corte(
				metrica_clave, rango_anterior[0], rango_anterior[1], aseguradora
			)
			if valor_cierre is not None:
				try:
					res = registrar_corte(
						metrica_clave=metrica_clave,
						valor=valor_cierre,
						periodo=periodo_anterior,
						desde=rango_anterior[0],
						hasta=rango_anterior[1],
						aseguradora=aseguradora,
						origen=origen,
						tipo_corte="Cierre",
						fecha_corte=ahora,
						notas=f"Cierre automático de {periodo_anterior}.",
					)
					try:
						cortes_del_run.add(
							(aseguradora, metrica_clave, periodo_anterior, "Cierre")
						)
					except Exception:
						pass
					accion = res.get("accion")
					if accion == "restatement":
						resumen["restatements"] += 1
					elif accion == "actualizado":
						resumen["actualizados"] += 1
					else:
						resumen["creados"] += 1
				except Exception as e:
					resumen["errores"] += 1
					resumen["detalle_errores"].append(
						{"metrica": metrica_clave, "aseguradora": aseguradora, "tipo": "Cierre", "error": str(e)[:200]}
					)
					frappe.log_error(
						title="IA: corte de cierre",
						message=f"{metrica_clave}/{aseguradora}: {frappe.get_traceback()}",
					)
			else:
				resumen["omitidos"] += 1

			if not incluir_seguimiento:
				continue

			# 2) Seguimiento del mes en curso (no duplica el mismo día).
			previo = ultimo_corte(
				metrica_clave,
				aseguradora=aseguradora,
				periodo=periodo_actual,
				tipo_corte="Seguimiento",
			)
			if previo and str(previo.get("fecha_corte") or "")[:10] == hoy.isoformat():
				resumen["omitidos"] += 1
				continue
			valor_seg = _valor_metricas_para_corte(
				metrica_clave, rango_actual[0], rango_actual[1], aseguradora
			)
			if valor_seg is None:
				resumen["omitidos"] += 1
				continue
			try:
				registrar_corte(
					metrica_clave=metrica_clave,
					valor=valor_seg,
					periodo=periodo_actual,
					desde=rango_actual[0],
					hasta=rango_actual[1],
					aseguradora=aseguradora,
					origen=origen,
					tipo_corte="Seguimiento",
					fecha_corte=ahora,
					notas=f"Seguimiento quincenal de {periodo_actual}.",
				)
				resumen["seguimientos"] += 1
				cortes_del_run.add(
					(aseguradora, metrica_clave, periodo_actual, "Seguimiento")
				)
			except Exception as e:
				resumen["errores"] += 1
				resumen["detalle_errores"].append(
					{"metrica": metrica_clave, "aseguradora": aseguradora, "tipo": "Seguimiento", "error": str(e)[:200]}
				)
				frappe.log_error(
					title="IA: corte de seguimiento",
					message=f"{metrica_clave}/{aseguradora}: {frappe.get_traceback()}",
				)

	# 3) Cohortes en maduración: Seguimiento por período reciente.
	for aseguradora in aseguradoras_lista:
		for metrica_clave in cohortes_lista:
			for periodo_p, rango_p in periodos_cohorte:
				previo = ultimo_corte(
					metrica_clave,
					aseguradora=aseguradora,
					periodo=periodo_p,
					tipo_corte="Seguimiento",
				)
				if (
					previo
					and str(previo.get("fecha_corte") or "")[:10] == hoy.isoformat()
				):
					resumen["cohortes_omitidos"] += 1
					continue
				valor = _valor_metricas_para_corte(
					metrica_clave,
					rango_p[0],
					rango_p[1],
					aseguradora,
					fecha_corte=ahora,
				)
				if valor is None:
					resumen["cohortes_omitidos"] += 1
					continue
				try:
					registrar_corte(
						metrica_clave=metrica_clave,
						valor=valor,
						periodo=periodo_p,
						desde=rango_p[0],
						hasta=rango_p[1],
						aseguradora=aseguradora,
						origen=origen,
						tipo_corte="Seguimiento",
						fecha_corte=ahora,
						notas=f"Cohorte {periodo_p} al corte {hoy.isoformat()}.",
					)
					resumen["cohortes"] += 1
					cortes_del_run.add(
						(aseguradora, metrica_clave, periodo_p, "Seguimiento")
					)
				except Exception as e:
					resumen["errores"] += 1
					resumen["detalle_errores"].append(
						{"metrica": metrica_clave, "aseguradora": aseguradora, "tipo": f"Cohorte {periodo_p}", "error": str(e)[:200]}
					)
					frappe.log_error(
						title="IA: corte de cohorte",
						message=f"{metrica_clave}/{aseguradora}/{periodo_p}: {frappe.get_traceback()}",
					)

	# 4) Cortes por dimensión según configuración.
	if incluir_dimensiones:
		try:
			configs = (
				list(dimensiones)
				if dimensiones is not None
				else _config_dimensiones_corte()
			)
		except Exception as e:
			configs = []
			resumen["errores"] += 1
			resumen["detalle_errores"].append(
				{"metrica": "", "aseguradora": "", "tipo": "Config dimensión", "error": str(e)[:200]}
			)
			frappe.log_error(
				title="IA: configuración de cortes por dimensión",
				message=frappe.get_traceback(),
			)
		if configs:
			_registrar_cortes_dimensiones(
				ahora, aseguradoras_lista, origen, incluir_seguimiento,
				configs, cortes_del_run, resumen, periodos_cohorte,
			)
	resumen["detalle_errores"] = resumen["detalle_errores"][:20]
	return resumen


def registrar_cortes_post_sincronizacion(ahora=None):
	"""Al terminar una sincronización: registra cierres del mes anterior."""
	return registrar_cortes_quincenales(
		ahora=ahora or now_datetime(),
		forzar=True,
		origen="Sincronizacion",
		incluir_seguimiento=False,
	)


def tarea_cortes_quincenales(ahora=None):
	"""Tarea diaria: en días 1 y 16 encola el barrido quincenal."""
	ahora = _como_dt(ahora)
	if ahora.day not in (1, 16):
		return {
			"ok": True,
			"omitido": True,
			"motivo": "Los cortes quincenales solo corren los días 1 y 16.",
			"fecha": str(ahora),
		}
	job_name = f"ia-cortes-quincenales-{ahora.date().isoformat()}"
	try:
		frappe.enqueue(
			"fc_molduplastic_frappe_ia.molduplastic_ia.calidad_datos.registrar_cortes_quincenales",
			queue="long",
			timeout=7200,
			job_name=job_name,
			ahora=ahora,
			forzar=True,
			origen="Automatico",
			incluir_seguimiento=True,
		)
		return {
			"ok": True,
			"encolado": True,
			"job_name": job_name,
			"fecha": str(ahora),
		}
	except Exception:
		frappe.log_error(
			title="IA: encolar cortes quincenales", message=frappe.get_traceback()
		)
		try:
			return registrar_cortes_quincenales(
				ahora=ahora, forzar=True, origen="Automatico", incluir_seguimiento=True
			)
		except Exception:
			frappe.log_error(
				title="IA: cortes quincenales directos", message=frappe.get_traceback()
			)
			return {"ok": False, "error": "No se pudieron registrar los cortes quincenales."}
