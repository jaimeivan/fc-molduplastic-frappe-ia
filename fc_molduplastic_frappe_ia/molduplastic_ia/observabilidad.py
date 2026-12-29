"""Observabilidad técnica separada de las alertas de negocio.

Registra eventos técnicos (interpretación, contrato, fallos de LLM, respuestas
vacías, fallbacks) en `IA Evento Observabilidad`, arma un resumen periódico en
`IA Resumen Observabilidad` y envía correo solo cuando hay alertas técnicas.
No usa `IA Alerta`, `IA Regla Alerta`, `motor_alertas` ni el digest de negocio.
"""

import datetime
import hashlib
import html
import json
import re
import unicodedata
from collections import Counter

import frappe
from frappe.utils import now_datetime

CAMPOS_EVENTO = (
	"name",
	"fecha_hora",
	"tipo_evento",
	"severidad",
	"estado",
	"consulta_id",
	"usuario",
	"aseguradora",
	"operacion",
	"clave",
	"veces",
	"primera_vez",
	"ultima_vez",
	"pregunta",
	"medida_esperada",
	"medida_final",
	"detalle_json",
)

CAMPOS_RESUMEN = (
	"name",
	"titulo",
	"frecuencia",
	"estado",
	"fecha_hora",
	"periodo_desde",
	"periodo_hasta",
	"total_consultas",
	"total_llamadas",
	"spec_rechazadas",
	"fallos",
	"fallbacks",
	"fallback_pct",
	"errores_contrato",
	"respuesta_vacia",
	"contrato_reparado",
	"medida_reparada",
	"desacuerdo_interpretacion",
	"alertas_count",
	"destinatarios",
	"error",
	"resumen",
	"metricas_json",
	"alertas_json",
)

TIPOS_EVENTO = (
	"spec_rechazada",
	"fallo_llm",
	"fallback",
	"contrato_incumplido",
	"contrato_reparado",
	"medida_reparada",
	"desacuerdo_interpretacion",
	"respuesta_vacia",
	"contexto_recuperado",
	"valor_catalogo_faltante",
	"aclaracion_emitida",
	"aclaracion_aceptada",
	"orquestacion_etapas",
	"invariante_roto",
	"reparacion_intentada",
	"reparacion_resultado",
	"estado_conflicto",
	"plan_calculo_ejecutado",
	"plan_calculo_rechazado",
	"lexico_asistido",
	"filtro_semantico_no_aplicado",
)

SEVERIDADES = {"Info": 1, "Advertencia": 2, "Critica": 3}

DEFAULTS_CONFIG = {
	"activa": True,
	"enviar_correo": False,
	"destinatarios": "",
	"umbral_spec_rechazada": 1,
	"umbral_fallos": 3,
	"umbral_fallback_pct": 5.0,
	"umbral_ambiguedad_pct": 50.0,
	"umbral_aclaracion_aceptada_pct": 25.0,
	"umbral_catalogo_pct": 20.0,
	"umbral_contrato_pct": 5.0,
	"umbral_reparacion_contrato_pct": 20.0,
	"umbral_interpretacion_pct": 10.0,
	"umbral_desacuerdo_pct": 10.0,
	"umbral_ejecucion_pct": 10.0,
	"umbral_retriever_cobertura_pct": 70.0,
	"retencion_dias": 90,
}

# En pruebas no se ensucia la tabla salvo que la prueba active la bandera.
def _permite_registrar():
	return not (
		getattr(frappe.flags, "in_test", False)
		and not getattr(frappe.flags, "ia_observabilidad", False)
	)


def _bool(valor, defecto=False):
	if valor in (None, ""):
		return defecto
	if isinstance(valor, str):
		return valor.strip().lower() not in ("0", "false", "no", "off", "")
	try:
		return bool(int(valor))
	except (TypeError, ValueError):
		return defecto


def _entero(valor, defecto):
	try:
		return int(float(valor))
	except (TypeError, ValueError):
		return int(defecto)


def _flotante(valor, defecto):
	try:
		return float(valor)
	except (TypeError, ValueError):
		return float(defecto)


def _valor_single(campo, defecto=None):
	"""Valor guardado del Single; distingue un 0 explícito de un campo ausente."""
	try:
		filas = frappe.db.sql(
			"SELECT value FROM `tabSingles` WHERE doctype = %s AND field = %s",
			("Molduplastic IA Settings", campo),
		)
	except Exception:
		return defecto
	if not filas:
		return defecto
	valor = filas[0][0]
	return defecto if valor in (None, "") else valor


def config_observabilidad():
	"""Configuración efectiva de observabilidad (con valores seguros)."""
	cfg = dict(DEFAULTS_CONFIG)
	cfg["activa"] = _bool(_valor_single("observabilidad_activa", 1), True)
	cfg["enviar_correo"] = _bool(
		_valor_single("observabilidad_enviar_correo", 0), False
	)
	cfg["destinatarios"] = _valor_single("observabilidad_destinatarios", "") or ""
	cfg["umbral_spec_rechazada"] = _entero(
		_valor_single("observabilidad_umbral_spec_rechazada", 1), 1
	)
	cfg["umbral_fallos"] = _entero(
		_valor_single("observabilidad_umbral_fallos", 3), 3
	)
	cfg["umbral_fallback_pct"] = _flotante(
		_valor_single("observabilidad_umbral_fallback_pct", 5.0), 5.0
	)
	cfg["umbral_ambiguedad_pct"] = _flotante(
		_valor_single("observabilidad_umbral_ambiguedad_pct", 50.0), 50.0
	)
	cfg["umbral_aclaracion_aceptada_pct"] = _flotante(
		_valor_single("observabilidad_umbral_aclaracion_aceptada_pct", 25.0), 25.0
	)
	cfg["umbral_catalogo_pct"] = _flotante(
		_valor_single("observabilidad_umbral_catalogo_pct", 20.0), 20.0
	)
	cfg["umbral_contrato_pct"] = _flotante(
		_valor_single("observabilidad_umbral_contrato_pct", 5.0), 5.0
	)
	cfg["umbral_reparacion_contrato_pct"] = _flotante(
		_valor_single("observabilidad_umbral_reparacion_contrato_pct", 20.0), 20.0
	)
	cfg["umbral_interpretacion_pct"] = _flotante(
		_valor_single("observabilidad_umbral_interpretacion_pct", 10.0), 10.0
	)
	cfg["umbral_desacuerdo_pct"] = _flotante(
		_valor_single("observabilidad_umbral_desacuerdo_pct", 10.0), 10.0
	)
	cfg["umbral_ejecucion_pct"] = _flotante(
		_valor_single("observabilidad_umbral_ejecucion_pct", 10.0), 10.0
	)
	cfg["umbral_retriever_cobertura_pct"] = _flotante(
		_valor_single("observabilidad_umbral_retriever_cobertura_pct", 70.0), 70.0
	)
	cfg["retencion_dias"] = max(
		1, _entero(_valor_single("observabilidad_retencion_dias", 90), 90)
	)
	return cfg


def _como_dt(valor):
	if isinstance(valor, datetime.datetime):
		return valor
	if isinstance(valor, datetime.date):
		return datetime.datetime(valor.year, valor.month, valor.day)
	if isinstance(valor, str) and valor.strip():
		try:
			return datetime.datetime.fromisoformat(valor.strip().replace("Z", "+00:00")).replace(tzinfo=None)
		except ValueError:
			pass
	return None


def _dt_texto(valor):
	dt = _como_dt(valor)
	return dt.strftime("%Y-%m-%d %H:%M:%S") if dt else None


def _json_texto(valor):
	if isinstance(valor, str):
		return valor[:20000]
	try:
		return json.dumps(valor or {}, ensure_ascii=False, default=str)[:20000]
	except Exception:
		return "{}"


def _norm_clave(texto):
	return " ".join(
		"".join(
			c
			for c in unicodedata.normalize("NFD", str(texto or ""))
			if unicodedata.category(c) != "Mn"
		).lower().split()
	)


def _clave_evento(
	tipo_evento,
	consulta_id,
	operacion,
	pregunta,
	medida_esperada,
	medida_final,
	detalle,
	fecha_hora,
	clave=None,
):
	base = clave or "|".join(
		[
			str(tipo_evento or ""),
			str(operacion or ""),
			_norm_clave(pregunta)[:500],
			str(medida_esperada or ""),
			str(medida_final or ""),
			_norm_clave(_json_texto(detalle))[:500],
		]
	)
	dia = fecha_hora.strftime("%Y-%m-%d")
	return hashlib.md5(f"{base}|{dia}".encode("utf-8")).hexdigest()


def registrar_evento(
	tipo_evento,
	severidad="Info",
	pregunta="",
	consulta_id="",
	operacion="",
	medida_esperada="",
	medida_final="",
	detalle=None,
	usuario=None,
	aseguradora="",
	clave=None,
	cuando=None,
):
	"""Registra o acumula un evento técnico (deduplicado por firma y día)."""
	if not tipo_evento:
		return ""
	try:
		if not _permite_registrar() or not config_observabilidad().get("activa"):
			return ""
		if not frappe.db.table_exists("IA Evento Observabilidad"):
			return ""
		ahora = _como_dt(cuando) or now_datetime()
		usuario = usuario or getattr(frappe.session, "user", None) or "Administrator"
		clave_calc = _clave_evento(
			tipo_evento,
			consulta_id,
			operacion,
			pregunta,
			medida_esperada,
			medida_final,
			detalle,
			ahora,
			clave=clave,
		)
		existente = frappe.db.get_value(
			"IA Evento Observabilidad",
			{"clave": clave_calc},
			["name", "veces", "severidad", "primera_vez"],
			as_dict=True,
		)
		detalle_txt = _json_texto(detalle if detalle is not None else {})
		if existente:
			doc = frappe.get_doc("IA Evento Observabilidad", existente["name"])
			doc.veces = int(existente.get("veces") or 0) + 1
			doc.ultima_vez = ahora
			doc.consulta_id = consulta_id or doc.consulta_id
			doc.usuario = usuario or doc.usuario
			doc.aseguradora = aseguradora or doc.aseguradora
			doc.operacion = operacion or doc.operacion
			doc.pregunta = (pregunta or doc.pregunta or "")[:2000]
			doc.medida_esperada = medida_esperada or doc.medida_esperada
			doc.medida_final = medida_final or doc.medida_final
			doc.detalle_json = detalle_txt
			sev_actual = doc.severidad or "Info"
			if SEVERIDADES.get(severidad or "Info", 1) > SEVERIDADES.get(sev_actual, 1):
				doc.severidad = severidad
			doc.save(ignore_permissions=True)
			return doc.name
		doc = frappe.get_doc(
			{
				"doctype": "IA Evento Observabilidad",
				"fecha_hora": ahora,
				"tipo_evento": str(tipo_evento)[:140],
				"severidad": severidad if severidad in SEVERIDADES else "Info",
				"estado": "Abierto",
				"consulta_id": str(consulta_id or "")[:140],
				"usuario": usuario,
				"aseguradora": aseguradora or None,
				"operacion": str(operacion or "")[:140],
				"clave": clave_calc,
				"veces": 1,
				"primera_vez": ahora,
				"ultima_vez": ahora,
				"pregunta": str(pregunta or "")[:2000],
				"medida_esperada": str(medida_esperada or "")[:140],
				"medida_final": str(medida_final or "")[:140],
				"detalle_json": detalle_txt,
			}
		).insert(ignore_permissions=True)
		return doc.name
	except Exception:
		try:
			frappe.log_error(
				title="IA observabilidad: registrar evento",
				message=frappe.get_traceback(),
			)
		except Exception:
			pass
		return ""


def _eventos_periodo(desde, hasta):
	if not frappe.db.table_exists("IA Evento Observabilidad"):
		return []
	try:
		return frappe.get_all(
			"IA Evento Observabilidad",
			filters={"fecha_hora": ["between", [_dt_texto(desde), _dt_texto(hasta)]]},
			fields=list(CAMPOS_EVENTO),
			limit_page_length=0,
		)
	except Exception:
		return []


def _logs_periodo(desde, hasta):
	try:
		return frappe.get_all(
			"IA API Log",
			filters={"fecha_hora": ["between", [_dt_texto(desde), _dt_texto(hasta)]]},
			fields=[
				"name", "consulta_id", "operacion", "estado", "es_fallback",
				"error", "modo_respuesta", "intencion",
			],
			limit_page_length=0,
		)
	except Exception:
		return []


def resumir_periodo(desde, hasta):
	"""Agrega eventos técnicos y `IA API Log` del período."""
	desde_dt = _como_dt(desde) or (now_datetime() - datetime.timedelta(hours=24))
	hasta_dt = _como_dt(hasta) or now_datetime()
	eventos = _eventos_periodo(desde_dt, hasta_dt)
	logs = _logs_periodo(desde_dt, hasta_dt)

	por_tipo = Counter()
	por_severidad = Counter()
	eventos_total = 0
	top_errores_eventos = Counter()
	coberturas_retriever = []
	retriever_eventos = 0
	for ev in eventos:
		veces = max(1, int(ev.get("veces") or 1))
		tipo = str(ev.get("tipo_evento") or "")
		por_tipo[tipo] += veces
		por_severidad[str(ev.get("severidad") or "Info")] += veces
		eventos_total += veces
		try:
			detalle = json.loads(ev.get("detalle_json") or "{}")
		except Exception:
			detalle = {}
		if isinstance(detalle, dict):
			error = detalle.get("error") or detalle.get("motivo") or ""
			if tipo == "contexto_recuperado":
				cob = detalle.get("cobertura") if isinstance(detalle.get("cobertura"), dict) else {}
				pct = cob.get("pct")
				try:
					if pct is not None:
						coberturas_retriever.append(float(pct))
						retriever_eventos += 1
				except (TypeError, ValueError):
					pass
		else:
			error = ""
		if error:
			top_errores_eventos[str(error)[:300]] += veces

	total_llamadas = len(logs)
	consultas = {
		str(f.get("consulta_id"))
		for f in logs
		if f.get("consulta_id")
	}
	if not consultas:
		total_consultas = total_llamadas
	else:
		total_consultas = len(consultas)
	spec_rechazadas_log = sum(
		1 for f in logs if str(f.get("estado") or "") == "Spec rechazada"
	)
	fallos_log = sum(1 for f in logs if str(f.get("estado") or "") == "Fallo")
	fallbacks = sum(1 for f in logs if f.get("es_fallback"))
	fallback_pct = round(fallbacks * 100.0 / total_llamadas, 1) if total_llamadas else 0.0

	spec_rechazadas = max(spec_rechazadas_log, por_tipo.get("spec_rechazada", 0))
	fallos = max(fallos_log, por_tipo.get("fallo_llm", 0))
	top_errores = Counter()
	for f in logs:
		error = str(f.get("error") or "").strip()
		if error:
			top_errores[error[:300]] += 1
	for error, veces in top_errores_eventos.items():
		top_errores[error] += veces

	ambiguas = int(por_tipo.get("aclaracion_emitida", 0) or 0)
	aceptadas = int(por_tipo.get("aclaracion_aceptada", 0) or 0)
	catalogo = int(por_tipo.get("valor_catalogo_faltante", 0) or 0)
	contrato = int(por_tipo.get("contrato_incumplido", 0) or 0)
	contrato_reparado_n = int(por_tipo.get("contrato_reparado", 0) or 0)
	interpretacion = int(por_tipo.get("medida_reparada", 0) or 0) + int(
		por_tipo.get("desacuerdo_interpretacion", 0)
	)
	desacuerdos = int(por_tipo.get("desacuerdo_interpretacion", 0) or 0)
	ejecucion = int(por_tipo.get("respuesta_vacia", 0) or 0) + int(
		por_tipo.get("spec_rechazada", 0) or 0
	)
	conflictos_estado = int(por_tipo.get("estado_conflicto", 0) or 0)
	base = max(1, int(total_consultas or total_llamadas or 0))
	cobertura_pct = (
		round(sum(coberturas_retriever) / len(coberturas_retriever), 1)
		if coberturas_retriever
		else None
	)
	aceptacion_pct = round(aceptadas * 100.0 / ambiguas, 1) if ambiguas else None
	tasa_desacuerdo_pct = round(desacuerdos * 100.0 / base, 1)
	tasa_reparacion_contrato_pct = round(contrato_reparado_n * 100.0 / base, 1)

	def _tasa(n):
		return {
			"eventos": int(n),
			"tasa_pct": round(int(n) * 100.0 / base, 1),
		}

	tasas_categoria = {
		"ambiguedad": {
			"eventos": ambiguas,
			"aceptadas": aceptadas,
			"tasa_pct": round(ambiguas * 100.0 / base, 1),
			"aceptacion_pct": aceptacion_pct,
		},
		"catalogo": _tasa(catalogo),
		"contrato": {
			**_tasa(contrato),
			"reparados": contrato_reparado_n,
			"reparacion_pct": tasa_reparacion_contrato_pct,
		},
		"interpretacion": {
			**_tasa(interpretacion),
			"desacuerdos": desacuerdos,
			"desacuerdo_pct": tasa_desacuerdo_pct,
		},
		"ejecucion": _tasa(ejecucion),
		"fallback": {
			"eventos": int(fallbacks),
			"tasa_pct": fallback_pct,
		},
		"retriever": {
			"eventos": retriever_eventos,
			"cobertura_pct": cobertura_pct,
		},
	}
	return {
		"periodo_desde": desde_dt,
		"periodo_hasta": hasta_dt,
		"total_consultas": total_consultas,
		"total_llamadas": total_llamadas,
		"spec_rechazadas": spec_rechazadas,
		"fallos": fallos,
		"fallbacks": fallbacks,
		"fallback_pct": fallback_pct,
		"errores_contrato": por_tipo.get("contrato_incumplido", 0),
		"contrato_reparado": por_tipo.get("contrato_reparado", 0),
		"respuesta_vacia": por_tipo.get("respuesta_vacia", 0),
		"medida_reparada": por_tipo.get("medida_reparada", 0),
		"desacuerdo_interpretacion": por_tipo.get("desacuerdo_interpretacion", 0),
		"contexto_recuperado": por_tipo.get("contexto_recuperado", 0),
		"valor_catalogo_faltante": por_tipo.get("valor_catalogo_faltante", 0),
		"aclaracion_emitida": por_tipo.get("aclaracion_emitida", 0),
		"aclaracion_aceptada": por_tipo.get("aclaracion_aceptada", 0),
		"orquestacion_etapas": por_tipo.get("orquestacion_etapas", 0),
		"invariante_roto": por_tipo.get("invariante_roto", 0),
		"reparacion_intentada": por_tipo.get("reparacion_intentada", 0),
		"reparacion_resultado": por_tipo.get("reparacion_resultado", 0),
		"plan_calculo_ejecutado": por_tipo.get("plan_calculo_ejecutado", 0),
		"plan_calculo_rechazado": por_tipo.get("plan_calculo_rechazado", 0),
		"tasa_desacuerdo_pct": tasa_desacuerdo_pct,
		"tasa_reparacion_contrato_pct": tasa_reparacion_contrato_pct,
		"aclaracion_aceptada_pct": aceptacion_pct,
		"conflictos_estado": conflictos_estado,
		"retriever_eventos": retriever_eventos,
		"retriever_cobertura_pct": cobertura_pct,
		"tasas_categoria": tasas_categoria,
		"eventos_total": eventos_total,
		"eventos_por_tipo": dict(por_tipo),
		"eventos_por_severidad": dict(por_severidad),
		"top_errores": [
			{"error": error, "veces": veces}
			for error, veces in top_errores.most_common(10)
		],
	}


def evaluar_alertas(resumen, cfg=None):
	"""Umbrales técnicos: devuelve alertas independientes de las de negocio."""
	cfg = cfg if isinstance(cfg, dict) else config_observabilidad()
	resumen = resumen if isinstance(resumen, dict) else {}
	alertas = []

	def _add(codigo, severidad, titulo, mensaje):
		alertas.append(
			{"codigo": codigo, "severidad": severidad, "titulo": titulo, "mensaje": mensaje}
		)

	umbral_spec = int(cfg.get("umbral_spec_rechazada") or 1)
	if int(resumen.get("spec_rechazadas") or 0) >= umbral_spec and int(resumen.get("spec_rechazadas") or 0) > 0:
		_add(
			"spec_rechazada",
			"Critica",
			"Spec rechazada en producción",
			f"{resumen.get('spec_rechazadas')} spec(s) rechazado(s) en el período.",
		)
	if int(resumen.get("errores_contrato") or 0) > 0:
		_add(
			"contrato_incumplido",
			"Critica",
			"Contrato semántico incumplido",
			f"{resumen.get('errores_contrato')} consulta(s) no cubrieron lo pedido.",
		)
	umbral_fallos = int(cfg.get("umbral_fallos") or 3)
	if int(resumen.get("fallos") or 0) >= umbral_fallos and int(resumen.get("fallos") or 0) > 0:
		_add(
			"fallos_llm",
			"Advertencia",
			"Fallos de LLM repetidos",
			f"{resumen.get('fallos')} fallo(s) de llamada en el período (umbral {umbral_fallos}).",
		)
	umbral_fallback = float(cfg.get("umbral_fallback_pct") or 5.0)
	if (
		int(resumen.get("total_llamadas") or 0) > 0
		and float(resumen.get("fallback_pct") or 0.0) > umbral_fallback
	):
		_add(
			"fallback_alto",
			"Advertencia",
			"Tasa de fallback alta",
			f"Fallback {resumen.get('fallback_pct')}% > {umbral_fallback}%.",
		)
	if int(resumen.get("respuesta_vacia") or 0) >= umbral_fallos and int(resumen.get("respuesta_vacia") or 0) > 0:
		_add(
			"respuesta_vacia",
			"Advertencia",
			"Respuestas vacías repetidas",
			f"{resumen.get('respuesta_vacia')} respuesta(s) vacía(s) en el período.",
		)
	reparaciones = int(resumen.get("medida_reparada") or 0) + int(
		resumen.get("desacuerdo_interpretacion") or 0
	)
	if reparaciones >= umbral_fallos and reparaciones > 0:
		_add(
			"interpretacion_reparada",
			"Advertencia",
			"Desacuerdos de interpretación repetidos",
			f"{reparaciones} desacuerdo(s)/reparación(es) de medida en el período.",
		)
	tasas = resumen.get("tasas_categoria") if isinstance(resumen.get("tasas_categoria"), dict) else {}
	umbrales_tasa = (
		("ambiguedad", "umbral_ambiguedad_pct", 50.0, "Tasa de ambigüedad alta"),
		("catalogo", "umbral_catalogo_pct", 20.0, "Tasa de fallos de catálogo alta"),
		("contrato", "umbral_contrato_pct", 5.0, "Tasa de contrato incumplido alta"),
		("interpretacion", "umbral_interpretacion_pct", 10.0, "Tasa de interpretación reparada alta"),
		("ejecucion", "umbral_ejecucion_pct", 10.0, "Tasa de fallos de ejecución alta"),
	)
	for categoria, clave_umbral, defecto, titulo in umbrales_tasa:
		umbral = float(cfg.get(clave_umbral) or defecto)
		dato = tasas.get(categoria) if isinstance(tasas.get(categoria), dict) else {}
		tasa = float(dato.get("tasa_pct") or 0)
		eventos = int(dato.get("eventos") or 0)
		if eventos > 0 and tasa >= umbral:
			_add(
				f"tasa_{categoria}",
				"Advertencia",
				titulo,
				f"{categoria}: {tasa}% ({eventos} evento(s)) ≥ umbral {umbral}%.",
			)
	if int(resumen.get("invariante_roto") or 0) > 0:
		_add(
			"invariante_roto",
			"Critica",
			"Invariante semántico roto",
			f"{resumen.get('invariante_roto')} evento(s) de invariante roto en el período.",
		)
	umm_acept = float(cfg.get("umbral_aclaracion_aceptada_pct") or 25.0)
	aceptacion = resumen.get("aclaracion_aceptada_pct")
	if (
		int(resumen.get("aclaracion_emitida") or 0) > 0
		and aceptacion is not None
		and float(aceptacion) < umm_acept
	):
		_add(
			"aclaracion_aceptada_baja",
			"Advertencia",
			"Tasa de aclaración aceptada baja",
			f"Aclaración aceptada {float(aceptacion):.1f}% < {umm_acept:.1f}%.",
		)
	umm_desc = float(cfg.get("umbral_desacuerdo_pct") or 10.0)
	if (
		int(resumen.get("desacuerdo_interpretacion") or 0) > 0
		and float(resumen.get("tasa_desacuerdo_pct") or 0) >= umm_desc
	):
		_add(
			"desacuerdo_interpretacion_alto",
			"Advertencia",
			"Desacuerdos interpretación/regla altos",
			f"Desacuerdos {float(resumen.get('tasa_desacuerdo_pct') or 0):.1f}% ≥ {umm_desc:.1f}%.",
		)
	umm_rep = float(cfg.get("umbral_reparacion_contrato_pct") or 20.0)
	if (
		int(resumen.get("contrato_reparado") or 0) > 0
		and float(resumen.get("tasa_reparacion_contrato_pct") or 0) >= umm_rep
	):
		_add(
			"reparacion_contrato_alta",
			"Advertencia",
			"Reparaciones de contrato altas",
			f"Reparaciones {float(resumen.get('tasa_reparacion_contrato_pct') or 0):.1f}% ≥ {umm_rep:.1f}%.",
		)
	umm_cob = float(cfg.get("umbral_retriever_cobertura_pct") or 70.0)
	cob = resumen.get("retriever_cobertura_pct")
	if (
		int(resumen.get("retriever_eventos") or 0) > 0
		and cob is not None
		and float(cob) < umm_cob
	):
		_add(
			"retriever_cobertura_baja",
			"Advertencia",
			"Cobertura del recuperador baja",
			f"Cobertura {float(cob):.1f}% < {umm_cob:.1f}%.",
		)
	return alertas


def _lista_destinatarios(texto):
	return [
		parte.strip()
		for parte in re.split(r"[,;\n]+", str(texto or ""))
		if parte.strip()
	]


def _texto_resumen(resumen, alertas, frecuencia="Diaria"):
	lineas = [
		f"Resumen de observabilidad técnica ({frecuencia})",
		(
			f"Período: {_dt_texto(resumen.get('periodo_desde'))} a "
			f"{_dt_texto(resumen.get('periodo_hasta'))}"
		),
		"",
		f"- Consultas: {resumen.get('total_consultas', 0)}",
		f"- Llamadas registradas: {resumen.get('total_llamadas', 0)}",
		f"- Spec rechazada: {resumen.get('spec_rechazadas', 0)}",
		f"- Fallos LLM: {resumen.get('fallos', 0)}",
		f"- Fallback: {resumen.get('fallbacks', 0)} ({resumen.get('fallback_pct', 0)}%)",
		f"- Contrato incumplido: {resumen.get('errores_contrato', 0)}",
		f"- Contrato reparado: {resumen.get('contrato_reparado', 0)}",
		f"- Respuestas vacías: {resumen.get('respuesta_vacia', 0)}",
		f"- Medida reparada: {resumen.get('medida_reparada', 0)}",
		f"- Desacuerdo de interpretación: {resumen.get('desacuerdo_interpretacion', 0)}",
		f"- Contexto semántico recuperado: {resumen.get('contexto_recuperado', 0)}",
		f"- Valores de catálogo faltantes: {resumen.get('valor_catalogo_faltante', 0)}",
		f"- Aclaraciones emitidas/aceptadas: {resumen.get('aclaracion_emitida', 0)}/{resumen.get('aclaracion_aceptada', 0)}",
		f"- Invariantes rotos: {resumen.get('invariante_roto', 0)} · reparaciones intentadas: {resumen.get('reparacion_intentada', 0)}",
		f"- Retriever: {resumen.get('retriever_eventos', 0)} evento(s), cobertura {resumen.get('retriever_cobertura_pct')}%",
		f"- Aclaración aceptada: {resumen.get('aclaracion_aceptada_pct')}% · desacuerdos interpretación/regla: {resumen.get('tasa_desacuerdo_pct', 0)}% · reparaciones contrato: {resumen.get('tasa_reparacion_contrato_pct', 0)}%",
		f"- Conflictos de estado conversacional: {resumen.get('conflictos_estado', 0)}",
	]
	tasas = resumen.get("tasas_categoria") or {}
	if isinstance(tasas, dict) and tasas:
		lineas.append(
			"Tasas por categoría: "
			+ "; ".join(
				f"{k}={v.get('tasa_pct', 0)}%"
				for k, v in tasas.items()
				if isinstance(v, dict)
			)
		)
	if alertas:
		lineas.extend(["", "Alertas técnicas:"])
		for alerta in alertas:
			lineas.append(
				f"- [{alerta.get('severidad')}] {alerta.get('titulo')}: {alerta.get('mensaje')}"
			)
	top = resumen.get("top_errores") or []
	if top:
		lineas.extend(["", "Errores más frecuentes:"])
		for item in top:
			lineas.append(f"- {item.get('veces')}× {item.get('error')}")
	return "\n".join(lineas)


def _html_resumen(markdown):
	lineas = []
	for linea in str(markdown or "").splitlines():
		if linea.startswith("- "):
			lineas.append(f"<li>{html.escape(linea[2:])}</li>")
		elif linea.strip():
			lineas.append(f"<p>{html.escape(linea)}</p>")
	return "<div>" + "".join(lineas) + "</div>"


def _enviar_correo(resumen, alertas, cfg, forzar=False):
	destinatarios = _lista_destinatarios(cfg.get("destinatarios"))
	if not alertas or not destinatarios:
		return False, ""
	if not forzar and not cfg.get("enviar_correo"):
		return False, ""
	texto = _texto_resumen(resumen, alertas, frecuencia="Observabilidad")
	try:
		frappe.sendmail(
			recipients=destinatarios,
			subject="[Molduplastic IA] Observabilidad técnica: "
			+ ", ".join(a.get("codigo") for a in alertas),
			message=_html_resumen(texto),
			now=True,
		)
		return True, ""
	except Exception as exc:
		try:
			frappe.log_error(
				title="IA observabilidad: enviar correo",
				message=frappe.get_traceback(),
			)
		except Exception:
			pass
		return False, str(exc)[:300]


def exportar_dataset_clasificador(limite=500):
	"""Exporta trazas técnicas para evaluar un futuro clasificador (Fase 10 opcional).

	No entrena ni aplica ningún modelo: devuelve filas supervisables con la
	lectura determinista, el contexto recuperado, los candidatos, la opción
	elegida y la señal de aclaración para decidir más adelante si hace falta.
	"""
	try:
		filas = frappe.get_all(
			"IA Evento Observabilidad",
			filters={
				"tipo_evento": [
					"in",
					[
						"orquestacion_etapas", "aclaracion_emitida",
						"aclaracion_aceptada", "estado_conflicto",
					],
				],
			},
			fields=list(CAMPOS_EVENTO),
			order_by="fecha_hora desc",
			limit_page_length=max(1, min(int(limite or 500), 2000)),
		)
	except Exception:
		return {"ok": False, "filas": [], "total": 0}
	salida = []
	for fila in filas:
		try:
			detalle = json.loads(fila.get("detalle_json") or "{}")
		except Exception:
			detalle = {}
		decision = detalle.get("decision") if isinstance(detalle, dict) else {}
		decision = decision if isinstance(decision, dict) else detalle
		salida.append(
			{
				"pregunta": fila.get("pregunta") or "",
				"consulta_id": fila.get("consulta_id") or "",
				"tipo_evento": fila.get("tipo_evento") or "",
				"fecha_hora": _dt_texto(fila.get("fecha_hora")),
				"esqueleto": decision.get("esqueleto") if isinstance(decision, dict) else None,
				"recuperacion": decision.get("recuperacion") if isinstance(decision, dict) else None,
				"candidatos": decision.get("candidatos") if isinstance(decision, dict) else None,
				"opcion_elegida": decision.get("opcion_elegida") if isinstance(decision, dict) else None,
				"aclaracion": decision.get("aclaracion") if isinstance(decision, dict) else None,
				"detalle": detalle,
			}
		)
	return {"ok": True, "filas": salida, "total": len(salida)}


def limpiar_eventos_antiguos(dias=None, ahora=None):
	"""Borra eventos crudos fuera de la retención configurada."""
	cfg = config_observabilidad()
	dias = max(1, int(dias if dias is not None else cfg.get("retencion_dias") or 90))
	if not frappe.db.table_exists("IA Evento Observabilidad"):
		return 0
	ahora = _como_dt(ahora) or now_datetime()
	corte = ahora - datetime.timedelta(days=dias)
	try:
		antes = frappe.db.count(
			"IA Evento Observabilidad",
			{"fecha_hora": ["<", _dt_texto(corte)]},
		)
		if antes:
			frappe.db.delete(
				"IA Evento Observabilidad",
				{"fecha_hora": ["<", _dt_texto(corte)]},
			)
		return int(antes)
	except Exception:
		return 0


def ejecutar_revision(
	horas=24,
	frecuencia="Diaria",
	ahora=None,
	forzar=False,
	enviar_correo=None,
):
	"""Genera el resumen técnico y envía correo solo si hay alertas."""
	cfg = config_observabilidad()
	if not forzar and not cfg.get("activa"):
		return {"ok": True, "omitido": True, "motivo": "observabilidad inactiva"}
	ahora_dt = _como_dt(ahora) or now_datetime()
	desde_dt = ahora_dt - datetime.timedelta(hours=max(1, int(horas or 24)))
	resumen = resumir_periodo(desde_dt, ahora_dt)
	alertas = evaluar_alertas(resumen, cfg)
	enviado = False
	error = ""
	if enviar_correo is False:
		enviado = False
	else:
		enviado, error = _enviar_correo(
			resumen,
			alertas,
			cfg,
			forzar=bool(enviar_correo) or bool(forzar and cfg.get("enviar_correo")),
		)
	sin_datos = not resumen.get("eventos_total") and not resumen.get("total_llamadas")
	if enviado:
		estado = "Enviado"
	elif sin_datos and not alertas:
		estado = "Sin novedades"
	else:
		estado = "Generado"
	titulo = f"Observabilidad técnica {frecuencia.lower()} — {ahora_dt.strftime('%Y-%m-%d')}"
	doc = None
	if frappe.db.table_exists("IA Resumen Observabilidad"):
		try:
			doc = frappe.get_doc(
				{
					"doctype": "IA Resumen Observabilidad",
					"titulo": titulo,
					"frecuencia": frecuencia if frecuencia in ("Diaria", "Semanal") else "Diaria",
					"estado": estado,
					"fecha_hora": ahora_dt,
					"periodo_desde": desde_dt,
					"periodo_hasta": ahora_dt,
					"total_consultas": int(resumen.get("total_consultas") or 0),
					"total_llamadas": int(resumen.get("total_llamadas") or 0),
					"spec_rechazadas": int(resumen.get("spec_rechazadas") or 0),
					"fallos": int(resumen.get("fallos") or 0),
					"fallbacks": int(resumen.get("fallbacks") or 0),
					"fallback_pct": float(resumen.get("fallback_pct") or 0),
					"errores_contrato": int(resumen.get("errores_contrato") or 0),
					"respuesta_vacia": int(resumen.get("respuesta_vacia") or 0),
					"contrato_reparado": int(resumen.get("contrato_reparado") or 0),
					"medida_reparada": int(resumen.get("medida_reparada") or 0),
					"desacuerdo_interpretacion": int(
						resumen.get("desacuerdo_interpretacion") or 0
					),
					"alertas_count": len(alertas),
					"destinatarios": ", ".join(_lista_destinatarios(cfg.get("destinatarios"))),
					"error": error,
					"resumen": _texto_resumen(resumen, alertas, frecuencia=frecuencia),
					"metricas_json": _json_texto(
						{
							k: v
							for k, v in resumen.items()
							if k not in ("periodo_desde", "periodo_hasta")
						}
					),
					"alertas_json": _json_texto(alertas),
				}
			).insert(ignore_permissions=True)
		except Exception:
			frappe.log_error(
				title="IA observabilidad: guardar resumen",
				message=frappe.get_traceback(),
			)
	try:
		limpiar_eventos_antiguos(ahora=ahora_dt)
	except Exception:
		pass
	if not getattr(frappe.flags, "in_test", False) or getattr(
		frappe.flags, "ia_candidatos", False
	):
		try:
			from fc_molduplastic_frappe_ia.molduplastic_ia import evaluacion_continua
			evaluacion_continua.capturar_candidatos_observabilidad(
				desde=desde_dt, hasta=ahora_dt
			)
		except Exception:
			pass
	return {
		"ok": True,
		"estado": estado,
		"resumen": doc.name if doc else "",
		"enviado": enviado,
		"error": error,
		"alertas": alertas,
		"metricas": {
			k: v
			for k, v in resumen.items()
			if k not in ("periodo_desde", "periodo_hasta")
		},
	}


def tarea_observabilidad_diaria():
	try:
		return ejecutar_revision(horas=24, frecuencia="Diaria")
	except Exception:
		frappe.log_error(
			title="IA observabilidad: tarea diaria",
			message=frappe.get_traceback(),
		)
		return {"ok": False, "error": "Falló la revisión diaria de observabilidad."}


def tarea_observabilidad_semanal():
	try:
		return ejecutar_revision(horas=24 * 7, frecuencia="Semanal")
	except Exception:
		frappe.log_error(
			title="IA observabilidad: tarea semanal",
			message=frappe.get_traceback(),
		)
		return {"ok": False, "error": "Falló la revisión semanal de observabilidad."}
