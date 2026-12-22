"""Punto 5: capa agregada materializada y caché semántica.

Dos niveles para no repetir consultas caras:

1. **Caché semántica** (Redis, TTL corto): la llave se calcula sobre el Query
   Spec ya validado y normalizado (orden de filtros y listas `in` no importan),
   el alcance efectivo de aseguradoras del usuario y la época de datos. Dos
   preguntas distintas que producen el mismo spec comparten resultado.
2. **Agregados materializados** (`IA Agregado`, TTL más largo): los resultados
   de consultas con `aggregations` se guardan en la base para sobrevivir un
   reinicio de Redis y servir a cualquier réplica. Solo aplica a agregados; los
   listados de piezas no se materializan.

La época (`epoch`) es el mecanismo de invalidación: al terminar una
sincronización, al tocar Pieza/Recoleccion/Taller o desde el panel, se genera
una época nueva y todas las llaves anteriores dejan de encontrarse. Un barrido
diario borra los agregados de épocas viejas o expirados.

En pruebas la capa está apagada salvo que se active
`frappe.flags.ia_cache_agregados = True`, para que un mock o datos de prueba no
se reutilicen entre casos.
"""

import hashlib
import json
import time
from copy import deepcopy
from datetime import date, datetime, timedelta
from decimal import Decimal

import frappe
from frappe.utils import now_datetime

VERSION_CAPA = "2026-12-19.1"

CLAVE_EPOCH = "molduplastic_ia:agregados:epoch"
CLAVE_STATS = "molduplastic_ia:agregados:stats"
PREFIJO_CACHE = "molduplastic_ia:semantica:"

CACHE_TTL_DEFECTO = 600
MATERIALIZADO_TTL_DEFECTO = 3600
MAX_FILAS_MATERIALIZAR = 500
TAMANO_MAX_RESULTADO = 2_000_000
STATS_TTL_SEG = 60 * 60 * 24 * 30


def _settings():
	try:
		return frappe.get_cached_doc("Molduplastic IA Settings")
	except Exception:
		return frappe._dict()


def _entero_settings(settings, campo, defecto, minimo=1, maximo=7 * 24 * 3600):
	valor = settings.get(campo) if settings else None
	try:
		numero = int(valor) if valor not in (None, "") else int(defecto)
	except (TypeError, ValueError):
		numero = int(defecto)
	return min(max(numero, minimo), maximo)


def _check_settings(settings, campo, defecto=1):
	valor = settings.get(campo) if settings else None
	if valor in (None, ""):
		return bool(defecto)
	try:
		return bool(int(valor))
	except (TypeError, ValueError):
		return bool(defecto)


def configuracion():
	settings = _settings()
	return {
		"cache_activa": _check_settings(settings, "cache_agregados_activa", 1),
		"cache_ttl_seg": _entero_settings(
			settings, "cache_agregados_ttl_seg", CACHE_TTL_DEFECTO, minimo=30, maximo=7 * 24 * 3600
		),
		"materializacion_activa": _check_settings(settings, "materializacion_activa", 1),
		"materializacion_ttl_seg": _entero_settings(
			settings,
			"materializacion_ttl_seg",
			MATERIALIZADO_TTL_DEFECTO,
			minimo=60,
			maximo=30 * 24 * 3600,
		),
		"max_limit": _entero_settings(settings, "max_limit", 500, minimo=1, maximo=5000),
	}


def _en_pruebas_sin_cache():
	return bool(
		getattr(frappe.flags, "in_test", False)
		and not getattr(frappe.flags, "ia_cache_agregados", False)
	)


def cache_habilitado():
	if _en_pruebas_sin_cache():
		return False
	return bool(configuracion().get("cache_activa"))


def materializacion_habilitada():
	if _en_pruebas_sin_cache():
		return False
	return bool(configuracion().get("materializacion_activa"))


def _cache():
	return frappe.cache()


def _cache_leer(clave):
	"""Lee sin dejar el ``None`` de un fallo en la caché local del wrapper.

	`RedisWrapper.get_value` guarda también los misses en `frappe.local.cache`;
	un `set_value` con TTL solo escribe Redis, así que en el mismo proceso el
	siguiente `get_value` seguiría viendo el `None` local. Con `expires=True`
	no se guarda en la caché local y la lectura siempre va a Redis.
	"""
	try:
		return _cache().get_value(clave, expires=True)
	except Exception:
		return None


def _cache_escribir(clave, valor, ttl=None):
	"""Escribe en Redis (con TTL opcional) limpiando primero la caché local."""
	try:
		cache = _cache()
		cache.delete_value(clave)
		if ttl:
			cache.set_value(clave, valor, expires_in_sec=int(ttl))
		else:
			cache.set_value(clave, valor)
		return True
	except Exception:
		return False


def _registrar_stat(clave, delta=1):
	"""Contador best-effort; un fallo de Redis nunca afecta una consulta."""
	try:
		stats = _cache_leer(CLAVE_STATS) or {}
		if not isinstance(stats, dict):
			stats = {}
		stats[clave] = stats.get(clave, 0) + delta
		_cache_escribir(CLAVE_STATS, stats, STATS_TTL_SEG)
	except Exception:
		pass


def epoch():
	"""Época de datos vigente. Cambia al invalidar la capa."""
	try:
		valor = _cache_leer(CLAVE_EPOCH)
		if valor:
			return str(valor)
		nuevo = f"{time.time_ns()}"
		_cache_escribir(CLAVE_EPOCH, nuevo)
		return nuevo
	except Exception:
		return "0"


def invalidar_cache(motivo=""):
	"""Invalida la caché semántica y los agregados sin borrar filas al instante."""
	nuevo = f"{time.time_ns()}-{frappe.generate_hash(length=6)}"
	fecha = str(now_datetime())
	_cache_escribir(CLAVE_EPOCH, nuevo)
	_registrar_stat("invalidaciones", 1)
	return {"ok": True, "epoch": nuevo, "motivo": str(motivo or "")[:140], "fecha": fecha}


def invalidar_por_documento(doc=None, method=None):
	"""Hook de doc_events: un cambio directo en Pieza/Recoleccion/Taller invalida."""
	try:
		doctype = getattr(doc, "doctype", "") or ""
		nombre = getattr(doc, "name", "") or ""
		return invalidar_cache(f"{method or 'doc'}:{doctype}:{nombre}"[:140])
	except Exception:
		return None


def _es_json(valor):
	return isinstance(valor, (dict, list, tuple, str, int, float, bool)) or valor is None


def _canon_valor(valor):
	if isinstance(valor, dict):
		return {str(clave): _canon_valor(valor[clave]) for clave in sorted(valor, key=str)}
	if isinstance(valor, (list, tuple)):
		items = list(valor)
		if items and isinstance(items[0], str):
			operador = items[0].lower()
			if operador in ("in", "not_in", "in_like") and len(items) == 2 and isinstance(items[1], list):
				valores = [_canon_valor(v) for v in items[1]]
				valores.sort(key=lambda v: json.dumps(v, sort_keys=True, ensure_ascii=False, default=str))
				return [items[0], valores]
			return [items[0]] + [_canon_valor(v) for v in items[1:]]
		if items and isinstance(items[0], (list, tuple, dict)):
			convertidos = [_canon_valor(v) for v in items]
			if all(isinstance(v, list) for v in items):
				convertidos.sort(
					key=lambda v: json.dumps(v, sort_keys=True, ensure_ascii=False, default=str)
				)
			return convertidos
		return [_canon_valor(v) for v in items]
	if isinstance(valor, (datetime, date)):
		return valor.isoformat()
	if isinstance(valor, Decimal):
		return float(valor)
	return valor


def _canon_filtros(filtros):
	if not isinstance(filtros, dict):
		return {}
	return {
		str(campo): _canon_valor(filtros[campo])
		for campo in sorted(filtros, key=str)
	}


def normalizar_spec(spec):
	"""Forma canónica del Query Spec que determina el resultado.

	Ignora `render_chart` (solo presentación) y ordena claves de filtros y
	valores de `in`/`in_like` (semánticamente equivalentes). El orden de
	`group_by`, `fields`, `aggregations` y `order_by` sí importa porque define
	las columnas y el resultado.
	"""
	spec = spec if isinstance(spec, dict) else {}
	agregaciones = []
	for agg in spec.get("aggregations") or []:
		if not isinstance(agg, dict):
			continue
		agregaciones.append({
			"func": str(agg.get("func") or "").lower(),
			"field": agg.get("field"),
			"alias": agg.get("alias"),
			"filtros": _canon_filtros(agg.get("filtros") or {}),
		})
	orden = []
	for item in spec.get("order_by") or []:
		if isinstance(item, dict):
			orden.append({
				"field": item.get("field"),
				"dir": str(item.get("dir") or "desc").lower(),
			})
	normalizado = {
		"doctype": spec.get("doctype") or "Pieza",
		"fields": list(spec.get("fields") or []),
		"filters": _canon_filtros(spec.get("filters") or {}),
		"aggregations": agregaciones,
		"group_by": list(spec.get("group_by") or []),
		"order_by": orden,
		"limit": spec.get("limit"),
	}
	if spec.get("min_ingresadas") is not None:
		normalizado["min_ingresadas"] = spec.get("min_ingresadas")
	return normalizado


def ambito_de_usuario(spec, user=None, alcance=None):
	"""Alcance efectivo (tenant) que el ejecutor aplicará a este spec.

	Se guarda el hash del WHERE + parámetros de `get_tenant_scope`, no el
	nombre del usuario: dos personas con la misma aseguradora comparten caché,
	y dos ámbitos distintos nunca se cruzan.
	"""
	from fc_molduplastic_frappe_ia.molduplastic_ia.permissions import get_tenant_scope

	user = user or frappe.session.user
	doctype = (spec or {}).get("doctype") or "Pieza"
	where, params = get_tenant_scope(doctype, user, alcance)
	material = where + "|" + json.dumps([str(p) for p in (params or [])], ensure_ascii=False)
	return {
		"doctype": doctype,
		"where": where,
		"params": [str(p) for p in (params or [])],
		"clave": hashlib.sha256(material.encode("utf-8")).hexdigest()[:20],
	}


def _clave_y_ambito(spec, user=None, alcance=None, epoca=None):
	ambito = ambito_de_usuario(spec, user, alcance)
	config = configuracion()
	base = {
		"version": VERSION_CAPA,
		"epoch": str(epoca if epoca is not None else epoch()),
		"ambito": ambito["clave"],
		"max_limit": config.get("max_limit"),
		"spec": normalizar_spec(spec),
	}
	clave = hashlib.sha256(
		json.dumps(base, sort_keys=True, ensure_ascii=False, default=str).encode("utf-8")
	).hexdigest()
	return clave, ambito


def clave_semantica(spec, user=None, alcance=None, epoca=None):
	"""Llave semántica pública (también la usan las pruebas y el panel)."""
	return _clave_y_ambito(spec, user, alcance, epoca)[0]


def _json_default(valor):
	if isinstance(valor, Decimal):
		return float(valor)
	if isinstance(valor, (datetime, date)):
		return valor.isoformat()
	return str(valor)


def _limpiar_resultado(resultado):
	resultado = resultado if isinstance(resultado, dict) else {}
	return {
		"columnas": resultado.get("columnas"),
		"filas": resultado.get("filas") or [],
		"cobertura": resultado.get("cobertura") or {},
	}


def _leer_cache(clave):
	dato = _cache_leer(PREFIJO_CACHE + clave)
	if not isinstance(dato, dict) or "resultado" not in dato:
		return None
	return dato


def _escribir_cache(clave, resultado, latencia_ms=0):
	try:
		config = configuracion()
		payload = {
			"resultado": deepcopy(_limpiar_resultado(resultado)),
			"generado_en": str(now_datetime()),
			"latencia_ms": int(latencia_ms or 0),
			"version": VERSION_CAPA,
		}
		return _cache_escribir(
			PREFIJO_CACHE + clave,
			payload,
			int(config.get("cache_ttl_seg") or CACHE_TTL_DEFECTO),
		)
	except Exception:
		return False


def _tabla_materializada():
	try:
		return bool(frappe.db.table_exists("IA Agregado"))
	except Exception:
		return False


def _leer_materializado(clave, epoca=None):
	if not _tabla_materializada():
		return None
	epoca = str(epoca if epoca is not None else epoch())
	ahora = now_datetime()
	try:
		filas = frappe.db.sql(
			"""
			SELECT resultado_json, latencia_ms
			FROM `tabIA Agregado`
			WHERE clave = %s AND epoch = %s AND expira_en >= %s
			LIMIT 1
			""",
			(clave, epoca, ahora),
			as_dict=True,
		)
	except Exception:
		return None
	if not filas:
		return None
	try:
		resultado = json.loads(filas[0].get("resultado_json") or "{}")
	except (TypeError, ValueError):
		return None
	if not isinstance(resultado, dict):
		return None
	try:
		frappe.db.sql(
			"UPDATE `tabIA Agregado` SET hits = hits + 1, ultimo_acceso = %s WHERE clave = %s",
			(ahora, clave),
		)
	except Exception:
		pass
	return {
		"resultado": resultado,
		"latencia_ms": int(filas[0].get("latencia_ms") or 0),
		"generado_en": str(ahora),
	}


def _escribir_materializado(clave, ambito, spec, resultado, latencia_ms, epoca=None):
	if not _tabla_materializada():
		return False
	if not spec.get("aggregations"):
		return False
	filas = resultado.get("filas") or []
	if len(filas) > MAX_FILAS_MATERIALIZAR:
		return False
	try:
		resultado_json = json.dumps(
			_limpiar_resultado(resultado),
			ensure_ascii=False,
			default=_json_default,
		)
	except (TypeError, ValueError):
		return False
	if len(resultado_json) > TAMANO_MAX_RESULTADO:
		return False
	config = configuracion()
	ahora = now_datetime()
	expira = ahora + timedelta(seconds=int(config.get("materializacion_ttl_seg") or MATERIALIZADO_TTL_DEFECTO))
	epoca = str(epoca if epoca is not None else epoch())
	spec_json = json.dumps(normalizar_spec(spec), ensure_ascii=False, sort_keys=True, default=str)
	try:
		frappe.db.sql(
			"""
			INSERT INTO `tabIA Agregado` (
				`name`, `clave`, `ambito`, `doctype`, `spec_json`, `resultado_json`,
				`epoch`, `generado_en`, `expira_en`, `latencia_ms`, `hits`,
				`ultimo_acceso`, `origen`, `creation`, `modified`, `owner`, `modified_by`
			) VALUES (
				%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, 0, %s, %s, %s, %s, %s, %s
			)
			ON DUPLICATE KEY UPDATE
				`ambito` = VALUES(`ambito`),
				`doctype` = VALUES(`doctype`),
				`spec_json` = VALUES(`spec_json`),
				`resultado_json` = VALUES(`resultado_json`),
				`epoch` = VALUES(`epoch`),
				`generado_en` = VALUES(`generado_en`),
				`expira_en` = VALUES(`expira_en`),
				`latencia_ms` = VALUES(`latencia_ms`),
				`ultimo_acceso` = VALUES(`ultimo_acceso`),
				`origen` = VALUES(`origen`),
				`modified` = VALUES(`modified`),
				`modified_by` = VALUES(`modified_by`)
			""",
			(
				clave,
				clave,
				ambito.get("clave") or "",
				ambito.get("doctype") or "Pieza",
				spec_json,
				resultado_json,
				epoca,
				ahora,
				expira,
				int(latencia_ms or 0),
				ahora,
				"consulta",
				ahora,
				ahora,
				"Administrator",
				"Administrator",
			),
		)
		return True
	except Exception:
		return False


def obtener(spec, user=None, alcance=None):
	"""Devuelve `{resultado, capa, clave}` si hay acierto; si no, None."""
	if not cache_habilitado():
		return None
	clave, ambito = _clave_y_ambito(spec, user, alcance)
	dato = _leer_cache(clave)
	if dato:
		latencia = int(dato.get("latencia_ms") or 0)
		_registrar_stat("hits_semantica", 1)
		if latencia:
			_registrar_stat("ahorro_ms", latencia)
		return {
			"resultado": deepcopy(dato["resultado"]),
			"capa": "semantica",
			"clave": clave,
		}
	if materializacion_habilitada() and (spec.get("aggregations") or []):
		mat = _leer_materializado(clave)
		if mat:
			_escribir_cache(clave, mat["resultado"], mat.get("latencia_ms") or 0)
			latencia = int(mat.get("latencia_ms") or 0)
			_registrar_stat("hits_materializado", 1)
			if latencia:
				_registrar_stat("ahorro_ms", latencia)
			return {
				"resultado": deepcopy(mat["resultado"]),
				"capa": "materializado",
				"clave": clave,
			}
	_registrar_stat("misses", 1)
	return None


def guardar(spec, user=None, alcance=None, resultado=None, latencia_ms=0):
	"""Guarda el resultado en caché semántica y, si es agregado, materializado."""
	if not cache_habilitado():
		return None
	clave, ambito = _clave_y_ambito(spec, user, alcance)
	limpio = _limpiar_resultado(resultado)
	try:
		tamano = len(json.dumps(limpio, ensure_ascii=False, default=_json_default))
	except (TypeError, ValueError):
		return None
	if tamano > TAMANO_MAX_RESULTADO:
		return {"hit": False, "capa": "consulta", "clave": clave, "guardado": False, "motivo": "resultado_grande"}
	escrito = _escribir_cache(clave, limpio, latencia_ms)
	if escrito:
		_registrar_stat("escrituras", 1)
	materializado = False
	if materializacion_habilitada() and (spec.get("aggregations") or []):
		materializado = _escribir_materializado(clave, ambito, spec, limpio, latencia_ms)
		if materializado:
			_registrar_stat("materializaciones", 1)
	return {
		"hit": False,
		"capa": "consulta",
		"clave": clave,
		"guardado": bool(escrito),
		"materializado": bool(materializado),
	}


def limpiar_materializados(conservar_vigentes=True):
	"""Borra agregados expirados y de épocas anteriores (mantenimiento)."""
	if not _tabla_materializada():
		return {"ok": True, "eliminados": 0, "motivo": "tabla_inexistente"}
	epoca = str(epoch())
	ahora = now_datetime()
	try:
		if conservar_vigentes:
			filtro = "epoch <> %s OR expira_en < %s"
			params = (epoca, ahora)
			total = frappe.db.sql(
				f"SELECT COUNT(*) FROM `tabIA Agregado` WHERE {filtro}", params
			)[0][0]
			frappe.db.sql(f"DELETE FROM `tabIA Agregado` WHERE {filtro}", params)
		else:
			total = frappe.db.sql("SELECT COUNT(*) FROM `tabIA Agregado`")[0][0]
			frappe.db.sql("DELETE FROM `tabIA Agregado`")
	except Exception:
		return {"ok": False, "eliminados": 0}
	return {"ok": True, "eliminados": int(total or 0), "epoch": epoca}


def _stats_cache():
	try:
		stats = _cache_leer(CLAVE_STATS) or {}
		return stats if isinstance(stats, dict) else {}
	except Exception:
		return {}


def _stats_materializados():
	if not _tabla_materializada():
		return {"total": 0, "vigentes": 0, "expirados": 0, "hits": 0, "ultimo": None}
	epoca = str(epoch())
	ahora = now_datetime()
	try:
		fila = frappe.db.sql(
			"""
			SELECT COUNT(*) AS total,
			       SUM(CASE WHEN epoch = %s AND expira_en >= %s THEN 1 ELSE 0 END) AS vigentes,
			       SUM(hits) AS hits,
			       MAX(generado_en) AS ultimo
			FROM `tabIA Agregado`
			""",
			(epoca, ahora),
			as_dict=True,
		)[0]
	except Exception:
		return {"total": 0, "vigentes": 0, "expirados": 0, "hits": 0, "ultimo": None}
	total = int(fila.get("total") or 0)
	vigentes = int(fila.get("vigentes") or 0)
	return {
		"total": total,
		"vigentes": vigentes,
		"expirados": max(total - vigentes, 0),
		"hits": int(fila.get("hits") or 0),
		"ultimo": str(fila.get("ultimo") or "") or None,
	}


def estado():
	"""Estado de la capa para el panel administrativo."""
	config = configuracion()
	stats = _stats_cache()
	hits = int(stats.get("hits_semantica") or 0) + int(stats.get("hits_materializado") or 0)
	misses = int(stats.get("misses") or 0)
	total_consultas = hits + misses
	return {
		"ok": True,
		"version": VERSION_CAPA,
		"habilitado": cache_habilitado(),
		"materializacion_habilitada": materializacion_habilitada(),
		"config": config,
		"epoch": str(epoch()),
		"stats": {
			"hits_semantica": int(stats.get("hits_semantica") or 0),
			"hits_materializado": int(stats.get("hits_materializado") or 0),
			"misses": misses,
			"escrituras": int(stats.get("escrituras") or 0),
			"materializaciones": int(stats.get("materializaciones") or 0),
			"invalidaciones": int(stats.get("invalidaciones") or 0),
			"ahorro_ms": int(stats.get("ahorro_ms") or 0),
			"hit_rate_pct": round(hits / total_consultas * 100, 1) if total_consultas else None,
		},
		"materializados": _stats_materializados(),
	}


def tarea_mantenimiento():
	"""Tarea diaria: limpia agregados viejos/expirados sin tocar la vigente."""
	limpieza = limpiar_materializados(conservar_vigentes=True)
	return {"ok": True, "limpieza": limpieza, "epoch": str(epoch())}
