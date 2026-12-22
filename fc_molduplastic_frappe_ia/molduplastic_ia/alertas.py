"""Detección de alertas de negocio y armado del digest (puro, sin Frappe).

Las reglas configurables (`IA Regla Alerta`) se evalúan con funciones puras:
- caída de efectividad contra el período anterior;
- concentración de piezas pendientes en una dimensión;
- KPI por debajo de su meta (`IA Meta`);
- frescura de datos vencida;
- desviación de un presupuesto (`IA Presupuesto`).

El módulo no consulta la base ni envía correos: recibe cifras ya calculadas,
decide si hay alerta, su severidad y el texto explicativo; el digest se arma
como Markdown y HTML a partir de las alertas abiertas.
"""

import calendar
import datetime
import hashlib
import html
import re
import unicodedata

from fc_molduplastic_frappe_ia.molduplastic_ia import metas as _metas

TIPOS = {
	"caida_efectividad": "Caída de efectividad",
	"concentracion_pendientes": "Concentración de pendientes",
	"kpi_bajo_meta": "KPI bajo meta",
	"frescura_datos": "Frescura de datos",
	"desviacion_presupuesto": "Desviación de presupuesto",
}
TIPO_POR_ETIQUETA = {etiqueta: clave for clave, etiqueta in TIPOS.items()}
SEVERIDADES = ("Baja", "Media", "Alta")
_ORDEN_SEVERIDAD = {"Baja": 1, "Media": 2, "Alta": 3}
PERIODOS_REGLA = ("Mes actual", "Mes anterior", "Año actual")
DIMENSIONES = _metas.DIMENSIONES
MESES = (
	"enero", "febrero", "marzo", "abril", "mayo", "junio",
	"julio", "agosto", "septiembre", "octubre", "noviembre", "diciembre",
)


def _sin_acentos(texto):
	return "".join(
		c for c in unicodedata.normalize("NFD", str(texto or ""))
		if unicodedata.category(c) != "Mn"
	).lower()


def tipo_canonico(valor):
	"""Clave canónica del tipo de regla desde su etiqueta o su clave."""
	texto = str(valor or "").strip()
	if texto in TIPO_POR_ETIQUETA:
		return TIPO_POR_ETIQUETA[texto]
	clave = re.sub(r"[^a-z0-9_]+", "_", _sin_acentos(texto)).strip("_")
	return clave if clave in TIPOS else ""


def etiqueta_tipo(clave):
	return TIPOS.get(tipo_canonico(clave) or clave, str(clave or ""))


def severidad_maxima(*valores):
	"""Mayor severidad de las recibidas (Baja < Media < Alta)."""
	elegida = "Baja"
	for valor in valores:
		valor = str(valor or "").strip().capitalize()
		if valor in _ORDEN_SEVERIDAD and _ORDEN_SEVERIDAD[valor] > _ORDEN_SEVERIDAD[elegida]:
			elegida = valor
	return elegida


def _como_fecha(valor):
	if isinstance(valor, datetime.datetime):
		return valor.date()
	if isinstance(valor, datetime.date):
		return valor
	try:
		fromisoformat = getattr(datetime.date, "fromisoformat", None)
		if fromisoformat and isinstance(valor, str):
			return datetime.date.fromisoformat(valor[:10])
	except (ValueError, TypeError):
		pass
	return None


def _como_datetime(valor):
	if isinstance(valor, datetime.datetime):
		return valor.replace(tzinfo=None) if valor.tzinfo else valor
	if isinstance(valor, datetime.date):
		return datetime.datetime(valor.year, valor.month, valor.day)
	texto = str(valor or "").strip()
	if not texto:
		return None
	try:
		fecha = datetime.datetime.fromisoformat(texto.replace("Z", "+00:00"))
		return fecha.replace(tzinfo=None) if fecha.tzinfo else fecha
	except ValueError:
		fecha = _como_fecha(texto)
		if not fecha:
			return None
		return datetime.datetime(fecha.year, fecha.month, fecha.day)


def _fin_mes(anio, mes):
	return calendar.monthrange(anio, mes)[1]


def _mes_previo(anio, mes):
	if mes == 1:
		return anio - 1, 12
	return anio, mes - 1


def rango_de_regla(periodo, hoy=None):
	"""Rangos (actual, previo) de una regla de caída/concentración.

	Devuelve fechas `datetime.date`: para "Mes actual" el actual va del día 1 a
	hoy y el previo es el mes calendario anterior completo; "Mes anterior"
	compara dos meses completos; "Año actual" va del 1 de enero a hoy contra el
	mismo tramo del año anterior.
	"""
	hoy = _como_fecha(hoy) or datetime.date.today()
	periodo = periodo or "Mes actual"
	if periodo == "Mes anterior":
		anio_act, mes_act = _mes_previo(hoy.year, hoy.month)
		act_desde = datetime.date(anio_act, mes_act, 1)
		act_hasta = datetime.date(anio_act, mes_act, _fin_mes(anio_act, mes_act))
		anio_prev, mes_prev = _mes_previo(anio_act, mes_act)
		prev_desde = datetime.date(anio_prev, mes_prev, 1)
		prev_hasta = datetime.date(anio_prev, mes_prev, _fin_mes(anio_prev, mes_prev))
		return {
			"periodo": periodo,
			"actual": (act_desde, act_hasta),
			"previo": (prev_desde, prev_hasta),
		}
	if periodo == "Año actual":
		act_desde = datetime.date(hoy.year, 1, 1)
		act_hasta = hoy
		anio_prev = hoy.year - 1
		try:
			prev_hasta = datetime.date(anio_prev, hoy.month, hoy.day)
		except ValueError:
			prev_hasta = datetime.date(anio_prev, 2, 28)
		prev_desde = datetime.date(anio_prev, 1, 1)
		return {
			"periodo": periodo,
			"actual": (act_desde, act_hasta),
			"previo": (prev_desde, prev_hasta),
		}
	# Mes actual (default)
	act_desde = datetime.date(hoy.year, hoy.month, 1)
	act_hasta = hoy
	anio_prev, mes_prev = _mes_previo(hoy.year, hoy.month)
	prev_desde = datetime.date(anio_prev, mes_prev, 1)
	prev_hasta = datetime.date(anio_prev, mes_prev, _fin_mes(anio_prev, mes_prev))
	return {
		"periodo": "Mes actual",
		"actual": (act_desde, act_hasta),
		"previo": (prev_desde, prev_hasta),
	}


def rango_a_texto(rango):
	"""Rango de fechas (`date` o ISO) → (desde, hasta) con hora de día completo."""
	if not rango or len(rango) < 2:
		return None, None
	desde = _como_fecha(rango[0])
	hasta = _como_fecha(rango[1])
	if not desde or not hasta:
		return None, None
	return f"{desde.isoformat()} 00:00:00", f"{hasta.isoformat()} 23:59:59"


def periodo_legible(rango):
	"""Etiqueta breve del rango para mensajes de alerta."""
	if not rango or len(rango) < 2:
		return ""
	desde = _como_fecha(rango[0])
	hasta = _como_fecha(rango[1])
	if not desde:
		return ""
	if hasta and (desde.year != hasta.year or desde.month != hasta.month):
		return (
			f"del {desde.day} de {MESES[desde.month - 1]} de {desde.year} "
			f"al {hasta.day} de {MESES[hasta.month - 1]} de {hasta.year}"
		)
	fin = f" al {hasta.day} de {MESES[hasta.month - 1]} de {hasta.year}" if hasta else ""
	return f"del {desde.day} de {MESES[desde.month - 1]} de {desde.year}{fin}"


def evaluar_caida_efectividad(
	actual_pct, previo_pct, umbral_pp=5.0, actual_ingresadas=0,
	previo_ingresadas=0, min_base=None, etiqueta_periodo="",
):
	"""Alerta cuando la efectividad cae al menos `umbral_pp` puntos porcentuales."""
	try:
		umbral = float(umbral_pp or 0)
	except (TypeError, ValueError):
		umbral = 0.0
	if actual_pct is None or previo_pct is None:
		return {
			"dispara": False,
			"motivo": "sin datos en el período actual o previo",
			"caida_pp": None,
			"valor": actual_pct,
			"valor_previo": previo_pct,
			"umbral": umbral,
		}
	piso = int(min_base or 0)
	if piso and (
		(actual_ingresadas or 0) < piso or (previo_ingresadas or 0) < piso
	):
		return {
			"dispara": False,
			"motivo": f"base insuficiente: se requieren {piso} piezas ingresadas en ambos períodos",
			"caida_pp": round(float(previo_pct) - float(actual_pct), 1),
			"valor": round(float(actual_pct), 1),
			"valor_previo": round(float(previo_pct), 1),
			"umbral": umbral,
		}
	caida = round(float(previo_pct) - float(actual_pct), 1)
	dispara = caida >= umbral if umbral else caida > 0
	severidad = "Alta" if caida >= max(umbral * 2, 10) else "Media"
	if not dispara:
		severidad = "Baja"
	tramo = f" {etiqueta_periodo}" if etiqueta_periodo else ""
	return {
		"dispara": bool(dispara),
		"motivo": "" if dispara else "la caída no alcanza el umbral",
		"caida_pp": caida,
		"valor": round(float(actual_pct), 1),
		"valor_previo": round(float(previo_pct), 1),
		"umbral": umbral,
		"severidad": severidad,
		"titulo": "Caída de efectividad",
		"mensaje": (
			f"La efectividad{tramo} cayó {caida:.1f} pp: "
			f"{float(actual_pct):.1f}% contra {float(previo_pct):.1f}% del período "
			f"anterior (umbral {umbral:.1f} pp)."
		),
	}


def evaluar_concentracion_pendientes(
	grupos, umbral_pct=60.0, min_total=1, dimension="región",
):
	"""Alerta cuando un grupo concentra al menos `umbral_pct` de las pendientes."""
	try:
		umbral = float(umbral_pct or 0)
	except (TypeError, ValueError):
		umbral = 0.0
	limpios = []
	for item in grupos or []:
		if isinstance(item, dict):
			nombre = item.get("grupo")
			valor = item.get("valor")
		elif isinstance(item, (list, tuple)) and len(item) >= 2:
			nombre, valor = item[0], item[1]
		else:
			continue
		try:
			valor = float(valor or 0)
		except (TypeError, ValueError):
			continue
		if valor > 0:
			limpios.append({"grupo": nombre, "valor": valor})
	total = sum(item["valor"] for item in limpios)
	if not total or total < int(min_total or 1):
		return {
			"dispara": False,
			"motivo": "no hay piezas pendientes suficientes",
			"total": total,
			"valor": 0.0,
			"umbral": umbral,
			"porcentaje": None,
			"grupos": limpios,
		}
	limpios.sort(key=lambda item: item["valor"], reverse=True)
	top = limpios[0]
	porcentaje = round(top["valor"] / total * 100, 1)
	top3 = round(sum(item["valor"] for item in limpios[:3]) / total * 100, 1)
	dispara = porcentaje >= umbral if umbral else porcentaje > 0
	severidad = "Alta" if porcentaje >= max(umbral + 15, 80) else "Media"
	if not dispara:
		severidad = "Baja"
	nombre_top = top.get("grupo")
	if nombre_top in (None, ""):
		nombre_top = "Sin dato"
	return {
		"dispara": bool(dispara),
		"motivo": "" if dispara else "ningún grupo alcanza el umbral de concentración",
		"total": round(total, 2),
		"valor": round(top["valor"], 2),
		"grupo": nombre_top,
		"porcentaje": porcentaje,
		"top3_pct": top3,
		"umbral": umbral,
		"grupos": limpios[:10],
		"severidad": severidad,
		"titulo": "Concentración de pendientes",
		"mensaje": (
			f"{nombre_top} concentra {porcentaje:.1f}% de las piezas pendientes "
			f"({int(round(top['valor'])):,} de {int(round(total)):,}) por "
			f"{dimension} (umbral {umbral:.1f}%)."
		),
	}


def evaluar_kpi_bajo_meta(valor, meta, plan=None, etiqueta=""):
	"""Alerta cuando un KPI queda en Alerta o No cumple frente a su meta."""
	meta = meta if isinstance(meta, dict) else {}
	evaluacion = _metas.evaluar_meta(meta, valor, plan)
	etiqueta_valor = etiqueta or meta.get("etiqueta") or meta.get("metrica_clave") or "KPI"
	if not evaluacion or evaluacion.get("cumplimiento") == "—":
		return {
			"dispara": False,
			"motivo": "sin datos para evaluar el KPI",
			"valor": valor,
			"valor_meta": (evaluacion or {}).get("valor_meta"),
			"umbral": (evaluacion or {}).get("tolerancia"),
			"cumplimiento": "—",
			"severidad": "Baja",
		}
	estado = evaluacion.get("cumplimiento")
	dispara = estado in ("No cumple", "Alerta")
	severidad = "Alta" if estado == "No cumple" else ("Media" if estado == "Alerta" else "Baja")
	valor_meta = evaluacion.get("valor_meta")
	diferencia = evaluacion.get("diferencia")
	direccion = evaluacion.get("direccion") or "Mayor es mejor"
	unidad = (plan or {}).get("unidad") or "Número"
	from fc_molduplastic_frappe_ia.molduplastic_ia import metricas as _metricas

	texto_valor = _metricas.formatear_valor(valor, unidad)
	texto_meta = _metricas.formatear_valor(valor_meta, unidad)
	if direccion == "Menor es mejor":
		comparativo = "por encima de la meta" if (diferencia or 0) > 0 else "en la meta"
	elif direccion == "Neutral":
		comparativo = "fuera de la meta"
	else:
		comparativo = "por debajo de la meta" if (diferencia or 0) < 0 else "en la meta"
	if not dispara and estado == "Cumple":
		motivo = "el KPI cumple su meta"
	elif not dispara:
		motivo = ""
	else:
		motivo = ""
	return {
		"dispara": bool(dispara),
		"motivo": motivo,
		"valor": round(float(valor), 2) if valor is not None else None,
		"valor_meta": valor_meta,
		"umbral": evaluacion.get("tolerancia"),
		"diferencia": diferencia,
		"cumplimiento": estado,
		"direccion": direccion,
		"severidad": severidad,
		"titulo": f"KPI bajo meta: {etiqueta_valor}",
		"mensaje": (
			f"{etiqueta_valor}: {texto_valor} contra la meta {texto_meta} "
			f"({comparativo}); cumplimiento: {estado}."
			if dispara
			else f"{etiqueta_valor}: {texto_valor} contra la meta {texto_meta}; cumplimiento: {estado}."
		),
	}


def evaluar_frescura(ultima_fecha, ahora=None, limite_horas=36.0):
	"""Alerta cuando la última sincronización completada excede `limite_horas`."""
	try:
		limite = max(0.0, float(limite_horas or 0))
	except (TypeError, ValueError):
		limite = 36.0
	ahora_dt = _como_datetime(ahora) or datetime.datetime.now()
	ultima = _como_datetime(ultima_fecha)
	if not ultima:
		return {
			"dispara": True,
			"motivo": "sin sincronización completada registrada",
			"horas": None,
			"limite_horas": limite,
			"ultima": None,
			"severidad": "Alta",
			"titulo": "Frescura de datos",
			"mensaje": (
				"No hay una sincronización completada registrada; no se puede "
				"confirmar que los datos estén al día."
			),
		}
	horas = round((ahora_dt - ultima).total_seconds() / 3600, 1)
	dispara = horas > limite if limite else horas > 0
	severidad = "Alta" if limite and horas >= limite * 2 else "Media"
	if not dispara:
		severidad = "Baja"
	return {
		"dispara": bool(dispara),
		"motivo": "" if dispara else "los datos están dentro del límite de frescura",
		"horas": max(0.0, horas),
		"limite_horas": limite,
		"ultima": ultima.strftime("%Y-%m-%d %H:%M:%S"),
		"severidad": severidad,
		"titulo": "Frescura de datos",
		"mensaje": (
			f"La última actualización fue el {ultima.strftime('%d/%m/%Y %H:%M')}: "
			f"hace {max(0.0, horas):.1f} h (límite {limite:.1f} h)."
		),
	}


def evaluar_desviacion_presupuesto(evaluacion, umbral_pct=None, etiqueta=""):
	"""Alerta cuando el forecast/real se desvía del presupuesto más de `umbral_pct`."""
	evaluacion = evaluacion if isinstance(evaluacion, dict) else {}
	if not evaluacion:
		return {
			"dispara": False,
			"motivo": "sin datos del presupuesto",
			"valor": None,
			"umbral": umbral_pct,
			"severidad": "Baja",
		}
	presupuestado = evaluacion.get("presupuestado")
	forecast = evaluacion.get("forecast")
	real = evaluacion.get("real")
	base = forecast if forecast is not None and evaluacion.get("forecast_metodo") == "run_rate" else real
	if base is None or presupuestado in (None, 0):
		return {
			"dispara": False,
			"motivo": "sin real o forecast para comparar",
			"valor": real,
			"valor_meta": presupuestado,
			"umbral": umbral_pct,
			"severidad": "Baja",
		}
	try:
		umbral = float(umbral_pct if umbral_pct not in (None, "") else (evaluacion.get("tolerancia_pct") or 10))
	except (TypeError, ValueError):
		umbral = 10.0
	var_pct = round((float(base) - float(presupuestado)) / float(presupuestado) * 100, 1)
	direccion = evaluacion.get("direccion") or "Mayor es mejor"
	if direccion == "Menor es mejor":
		desfavorable = var_pct >= umbral
	elif direccion == "Neutral":
		desfavorable = abs(var_pct) >= umbral
	else:
		desfavorable = var_pct <= -umbral
	dispara = bool(desfavorable)
	severidad = "Alta" if (abs(var_pct) >= max(umbral * 2, 10) or evaluacion.get("cumplimiento") == "No cumple") else "Media"
	if not dispara:
		severidad = "Baja"
	nombre = etiqueta or evaluacion.get("etiqueta") or "Presupuesto"
	unidad = evaluacion.get("unidad") or "Número"
	from fc_molduplastic_frappe_ia.molduplastic_ia import metricas as _metricas

	return {
		"dispara": dispara,
		"motivo": "" if dispara else "la desviación está dentro del umbral",
		"valor": round(float(base), 2),
		"valor_real": round(float(real), 2) if real is not None else None,
		"valor_forecast": round(float(forecast), 2) if forecast is not None else None,
		"valor_meta": round(float(presupuestado), 2),
		"desviacion_pct": var_pct,
		"umbral": umbral,
		"cumplimiento": evaluacion.get("cumplimiento") or "Sin datos",
		"severidad": severidad,
		"titulo": f"Presupuesto: {nombre}",
		"mensaje": (
			f"{nombre}: real {_metricas.formatear_valor(real, unidad)} / "
			f"presupuestado {_metricas.formatear_valor(presupuestado, unidad)}; "
			f"forecast {_metricas.formatear_valor(forecast, unidad)}; "
			f"desviación {var_pct:+.1f}% frente al presupuesto (umbral {umbral:.1f}%)."
		),
	}


def clave_alerta(regla, tipo, contexto="", metrica_clave=""):
	"""Identificador estable para deduplicar alertas repetidas del mismo hecho."""
	base = "|".join(
		[
			str(regla or ""),
			str(tipo_canonico(tipo) or tipo or ""),
			str(contexto or ""),
			str(metrica_clave or ""),
		]
	)
	return hashlib.sha1(base.encode("utf-8")).hexdigest()[:32]


def pregunta_sugerida(tipo, datos=None):
	"""Pregunta de seguimiento determinista para abrir el hallazgo en el chat."""
	datos = datos if isinstance(datos, dict) else {}
	clave = tipo_canonico(tipo) or tipo
	if clave == "caida_efectividad":
		return "¿Por qué bajó la efectividad?"
	if clave == "concentracion_pendientes":
		dimension = datos.get("dimension") or "región"
		return f"¿Cuántas piezas pendientes hay por {dimension}?"
	if clave == "kpi_bajo_meta":
		etiqueta = datos.get("etiqueta") or "efectividad"
		return f"¿Cómo va {etiqueta} contra su meta?"
	if clave == "frescura_datos":
		return "¿Cuándo fue la última actualización de la base?"
	if clave == "desviacion_presupuesto":
		etiqueta = datos.get("etiqueta") or "presupuesto"
		return f"¿Cómo va el presupuesto de {etiqueta}?"
	return "¿Qué alertas hay activas?"


def _texto_alerta(alerta):
	alerta = alerta if isinstance(alerta, dict) else {}
	partes = []
	titulo = str(alerta.get("titulo") or "").strip()
	severidad = str(alerta.get("severidad") or "Media").strip()
	if titulo:
		partes.append(f"### {severidad} — {titulo}")
	else:
		partes.append(f"### {severidad} — Alerta")
	mensaje = str(alerta.get("mensaje") or "").strip()
	if mensaje:
		partes.append(mensaje)
	datos = []
	if alerta.get("regla_etiqueta"):
		datos.append(f"Regla: {alerta.get('regla_etiqueta')}")
	if alerta.get("periodo_desde") or alerta.get("periodo_hasta"):
		datos.append(
			f"Período: {str(alerta.get('periodo_desde') or '')[:10]} a "
			f"{str(alerta.get('periodo_hasta') or '')[:10]}"
		)
	if alerta.get("pregunta_sugerida"):
		datos.append(f"Pregunta sugerida: {alerta.get('pregunta_sugerida')}")
	if alerta.get("conversacion"):
		datos.append(f"Conversación: {alerta.get('conversacion')}")
	if alerta.get("indicador"):
		datos.append(f"Indicador: {alerta.get('indicador')}")
	if datos:
		partes.append("\n".join(f"- {linea}" for linea in datos))
	return "\n\n".join(partes)


def construir_digest(alertas, frecuencia="Diario", fecha=None):
	"""Digest Markdown y HTML de las alertas abiertas."""
	fecha = _como_fecha(fecha) or datetime.date.today()
	frecuencia = frecuencia if frecuencia in ("Diario", "Semanal") else "Diario"
	lista = [dict(a) for a in (alertas or []) if isinstance(a, dict)]
	lista.sort(
		key=lambda a: (
			-_ORDEN_SEVERIDAD.get(str(a.get("severidad") or "Media").capitalize(), 2),
			str(a.get("fecha_hora") or ""),
		)
	)
	conteo = {"total": len(lista), "Alta": 0, "Media": 0, "Baja": 0}
	for alerta in lista:
		severidad = str(alerta.get("severidad") or "Media").capitalize()
		if severidad in conteo:
			conteo[severidad] += 1
	titulo = (
		f"Resumen de alertas de IA ({frecuencia}) — "
		f"{fecha.day} de {MESES[fecha.month - 1]} de {fecha.year}"
	)
	if lista:
		encabezado = (
			f"Hay {conteo['total']} alerta(s) activa(s): {conteo['Alta']} alta(s), "
			f"{conteo['Media']} media(s) y {conteo['Baja']} baja(s)."
		)
		cuerpo_md = "\n\n".join(_texto_alerta(alerta) for alerta in lista)
		markdown = f"**{titulo}**\n\n{encabezado}\n\n{cuerpo_md}"
		partes_html = [
			f"<p><strong>{html.escape(titulo)}</strong></p>",
			f"<p>{html.escape(encabezado)}</p>",
		]
		for alerta in lista:
			severidad = str(alerta.get("severidad") or "Media")
			titulo_alerta = f"{severidad} — {alerta.get('titulo') or 'Alerta'}"
			partes_html.append(f"<h3>{html.escape(titulo_alerta)}</h3>")
			if alerta.get("mensaje"):
				partes_html.append(f"<p>{html.escape(str(alerta.get('mensaje')))}</p>")
			detalles = []
			if alerta.get("regla_etiqueta"):
				detalles.append(f"Regla: {alerta.get('regla_etiqueta')}")
			if alerta.get("pregunta_sugerida"):
				detalles.append(f"Pregunta sugerida: {alerta.get('pregunta_sugerida')}")
			if alerta.get("conversacion"):
				detalles.append(f"Conversación: {alerta.get('conversacion')}")
			if alerta.get("indicador"):
				detalles.append(f"Indicador: {alerta.get('indicador')}")
			if detalles:
				partes_html.append(
					"<ul>"
					+ "".join(f"<li>{html.escape(linea)}</li>" for linea in detalles)
					+ "</ul>"
				)
		html_texto = "\n".join(partes_html)
	else:
		encabezado = "No hay alertas activas."
		markdown = f"**{titulo}**\n\n{encabezado}"
		html_texto = (
			f"<p><strong>{html.escape(titulo)}</strong></p>"
			f"<p>{html.escape(encabezado)}</p>"
		)
	return {
		"titulo": titulo,
		"frecuencia": frecuencia,
		"fecha": fecha.isoformat(),
		"conteo": conteo,
		"alertas": lista,
		"markdown": markdown,
		"html": html_texto,
	}
