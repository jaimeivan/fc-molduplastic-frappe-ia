"""Análisis de cierre tipo seguimiento (puro, sin Frappe).

El bloque «Seguimiento» responde cómo va el período, a dónde llegaría al cierre
y qué falta para cumplir la meta o el presupuesto. Este módulo no consulta la
base ni llama al modelo: recibe el valor ya calculado, el corte real de la
información, la meta/presupuesto que aplican y la serie histórica disponible, y
devuelve una estructura determinista lista para la lectura en código y para el
prompt del modelo.

Reglas de cálculo:
- La proyección usa los días con información disponible (`dias_con_datos`), no
  solo los días calendario transcurridos. Si el corte está viejo o hay muy pocos
  días con datos se marca `proyeccion_confiable=False` en vez de presentar un
  cierre como certeza.
- No se proyecta con base cero ni cuando el período ya está cerrado.
- La meta y el presupuesto se evalúan con su dirección y tolerancia reales.
- Para un período cerrado no hay proyección: se lee el resultado final, su
  cumplimiento y si fue sostenido o puntual frente al período anterior.
"""

import datetime

from fc_molduplastic_frappe_ia.molduplastic_ia import analisis as _calc
from fc_molduplastic_frappe_ia.molduplastic_ia import metas as _metas
from fc_molduplastic_frappe_ia.molduplastic_ia import presupuestos as _presupuestos

MIN_DIAS_PROYECCION = 3
MAX_REZAGO_DIAS = 7
REZAGO_CONFIANZA_MEDIA = 2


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


def _valor_numero(valor):
	if valor in (None, ""):
		return None
	try:
		return float(valor)
	except (TypeError, ValueError):
		return None


def _rango_fechas(rango):
	if isinstance(rango, dict):
		rango = (rango.get("desde"), rango.get("hasta"))
	if not isinstance(rango, (list, tuple)) or len(rango) < 2:
		return None
	desde = _fecha(rango[0])
	hasta = _fecha(rango[1])
	if not desde or not hasta or hasta < desde:
		return None
	return desde, hasta


def _direccion_efectiva(direccion):
	direccion = str(direccion or "Mayor es mejor")
	return direccion if direccion in _metas.DIRECCIONES else "Mayor es mejor"


def evaluar_corte(
	rango, hoy=None, fecha_corte=None, min_dias=MIN_DIAS_PROYECCION,
	max_rezago=MAX_REZAGO_DIAS,
):
	"""Corte real de información y confianza de la proyección.

	`hoy` es la fecha de calendario de la consulta; `fecha_corte` es hasta qué
	día llega la información disponible. Devuelve días del período,
	transcurridos, con datos, restantes, rezago y nivel de confianza.
	"""
	fechas = _rango_fechas(rango)
	if not fechas:
		return None
	desde, hasta = fechas
	hoy = _fecha(hoy) or datetime.date.today()
	dias_del_periodo = (hasta - desde).days + 1
	en_curso = hasta > hoy
	if hoy < desde:
		dias_transcurridos = 0
		fecha_calendario = desde
	elif hoy >= hasta:
		dias_transcurridos = dias_del_periodo
		fecha_calendario = hasta
	else:
		dias_transcurridos = (hoy - desde).days + 1
		fecha_calendario = hoy

	corte_pedido = _fecha(fecha_corte)
	if not en_curso:
		corte_efectivo = hasta
		dias_con_datos = dias_del_periodo if hoy >= desde else 0
		rezago_dias = 0
	elif corte_pedido is None:
		corte_efectivo = fecha_calendario
		dias_con_datos = dias_transcurridos
		rezago_dias = 0
	else:
		corte_efectivo = min(corte_pedido, fecha_calendario)
		if corte_efectivo < desde:
			dias_con_datos = 0
		else:
			dias_con_datos = (corte_efectivo - desde).days + 1
		rezago_dias = max(0, (fecha_calendario - corte_efectivo).days)

	dias_restantes = 0
	if en_curso and hoy <= hasta:
		dias_restantes = max(0, (hasta - max(hoy, desde)).days)
	elif hoy < desde and en_curso:
		dias_restantes = dias_del_periodo

	motivo = ""
	if not en_curso:
		confianza = "Alta" if dias_con_datos > 0 else "Sin datos"
		confiable = False
		motivo = "el período ya está cerrado"
	elif dias_con_datos <= 0:
		confianza = "Sin datos"
		confiable = False
		motivo = "no hay datos del período hasta el corte"
	elif dias_con_datos < int(min_dias):
		confianza = "Baja"
		confiable = False
		motivo = f"hay menos de {int(min_dias)} días con datos"
	elif rezago_dias > int(max_rezago):
		confianza = "Baja"
		confiable = False
		motivo = f"el corte de datos tiene {rezago_dias} días de rezago"
	elif rezago_dias > 0 or dias_con_datos < 7:
		confianza = "Media"
		confiable = True
		motivo = (
			f"el corte de datos tiene {rezago_dias} días de rezago"
			if rezago_dias > 0
			else "hay pocos días con datos"
		)
	else:
		confianza = "Alta"
		confiable = True

	return {
		"en_curso": bool(en_curso),
		"rango": {"desde": desde.isoformat(), "hasta": hasta.isoformat()},
		"dias_del_periodo": dias_del_periodo,
		"dias_transcurridos": dias_transcurridos,
		"dias_con_datos": dias_con_datos,
		"dias_restantes": dias_restantes,
		"fecha_corte": corte_efectivo.isoformat(),
		"rezago_dias": rezago_dias,
		"confianza": confianza,
		"min_dias": int(min_dias),
		"proyeccion_confiable": bool(confiable),
		"motivo": motivo,
	}


def _normalizar_meta(meta):
	if not isinstance(meta, dict):
		return None
	valor = _valor_numero(
		meta.get("valor_meta", meta.get("meta_valor", meta.get("valor")))
	)
	if valor is None:
		return None
	tolerancia = _valor_numero(meta.get("tolerancia")) or 0.0
	return {
		"name": meta.get("name") or "",
		"etiqueta": meta.get("etiqueta") or "",
		"origen": meta.get("origen") or "IA Meta",
		"valor_meta": valor,
		"tolerancia": max(0.0, tolerancia),
		"direccion": _direccion_efectiva(meta.get("direccion")),
	}


def _distancia(actual, objetivo, direccion):
	"""Faltante hacia el objetivo y sentido de la brecha."""
	actual = _valor_numero(actual)
	objetivo = _valor_numero(objetivo)
	if actual is None or objetivo is None:
		return {"faltante": None, "brecha": None, "sentido": ""}
	brecha = round(actual - objetivo, 4)
	if direccion == "Menor es mejor":
		faltante = max(0.0, brecha)
		sentido = "por encima" if brecha > 0 else ("en la meta" if brecha == 0 else "por debajo")
	elif direccion == "Neutral":
		faltante = abs(brecha)
		sentido = "en la meta" if brecha == 0 else "fuera de la meta"
	else:
		faltante = max(0.0, -brecha)
		sentido = "por debajo" if brecha < 0 else ("en la meta" if brecha == 0 else "por encima")
	return {"faltante": round(faltante, 4), "brecha": brecha, "sentido": sentido}


def _evaluar_meta(meta, valor, direccion):
	meta = _normalizar_meta(meta)
	valor = _valor_numero(valor)
	if not meta or valor is None:
		return None
	ev = _metas.evaluar_meta(
		{"meta_valor": meta["valor_meta"], "tolerancia": meta["tolerancia"]},
		valor,
		{"direccion": direccion},
	)
	if not ev:
		return None
	distancia = _distancia(valor, meta["valor_meta"], direccion)
	return {
		**meta,
		"valor": valor,
		"cumplimiento": ev.get("cumplimiento") or "—",
		"diferencia": ev.get("diferencia"),
		"brecha": distancia["brecha"],
		"sentido": distancia["sentido"],
		"faltante": distancia["faltante"],
		"direccion": direccion,
		"valor_meta": ev.get("valor_meta", meta["valor_meta"]),
		"tolerancia": ev.get("tolerancia", meta["tolerancia"]),
	}


def _serie_limpia(serie):
	puntos = []
	for item in serie or []:
		if isinstance(item, dict):
			etiqueta = item.get("periodo")
			valor = _valor_numero(item.get("valor"))
		elif isinstance(item, (list, tuple)) and len(item) >= 2:
			etiqueta, valor = item[0], _valor_numero(item[1])
		else:
			etiqueta, valor = None, _valor_numero(item)
		if valor is not None:
			puntos.append((etiqueta, valor))
	return puntos


def _resumen_tendencia(serie):
	puntos = _serie_limpia(serie)
	if len(puntos) < 2:
		return None
	primero, ultimo = puntos[0][1], puntos[-1][1]
	diferencia = round(ultimo - primero, 4)
	if abs(diferencia) < 0.0001:
		direccion = "estable"
	elif diferencia > 0:
		direccion = "creciente"
	else:
		direccion = "decreciente"
	salida = {
		"periodos": len(puntos),
		"direccion": direccion,
		"primero": primero,
		"ultimo": ultimo,
		"diferencia": diferencia,
		"valores": [valor for _, valor in puntos],
	}
	lineal = _calc.pronostico_lineal(puntos) if len(puntos) >= 3 else None
	if lineal:
		salida["lineal"] = {
			"pendiente": lineal.get("pendiente"),
			"tendencia": lineal.get("tendencia"),
			"confianza": lineal.get("confianza"),
		}
	return salida


def _proyeccion(
	tipo, unidad, direccion, actual, corte, componentes=None, es_aditiva=True,
):
	"""Proyección de cierre con los días con datos y, si aplica, su rango."""
	salida = {
		"disponible": False,
		"confiable": False,
		"valor": None,
		"rango": None,
		"metodo": "run_rate",
		"motivo": "",
	}
	if not corte or not corte.get("en_curso"):
		salida["motivo"] = "el período ya está cerrado"
		return salida
	dias_con_datos = int(corte.get("dias_con_datos") or 0)
	total = int(corte.get("dias_del_periodo") or 0)
	transcurridos = int(corte.get("dias_transcurridos") or 0)
	if dias_con_datos <= 0 or total <= 0:
		salida["motivo"] = "no hay días con datos para proyectar"
		return salida
	if dias_con_datos < int(corte.get("min_dias") or MIN_DIAS_PROYECCION):
		salida["motivo"] = (
			f"hay menos de {int(corte.get('min_dias') or MIN_DIAS_PROYECCION)} días con datos"
		)
		return salida
	actual = _valor_numero(actual)
	es_pct = unidad == "Porcentaje"
	if es_pct:
		comp = componentes if isinstance(componentes, dict) else {}
		numerador = _valor_numero(comp.get("numerador"))
		denominador = _valor_numero(comp.get("denominador"))
		if numerador is not None and denominador is not None:
			if denominador <= 0:
				salida["motivo"] = "la base de la efectividad es cero"
				return salida
			valor = round(numerador / denominador * 100, 1)
			salida.update({"disponible": True, "valor": valor})
		elif actual is not None and actual > 0:
			salida.update({"disponible": True, "valor": actual})
		else:
			salida["motivo"] = "sin base suficiente para proyectar el porcentaje"
			return salida
	else:
		if not es_aditiva:
			salida["metodo"] = "no_aditiva"
			salida["motivo"] = "la medida no es acumulable para proyectar con run-rate"
			return salida
		if actual is None or actual <= 0:
			salida["motivo"] = "sin avance registrado en el corte"
			return salida
		valor = actual / dias_con_datos * total
		# Rango: el límite conservador usa todos los días calendario
		# transcurridos; el activo usa solo los días con datos. Si el corte está
		# al día ambos coinciden y no se inventa un rango.
		base_calendario = max(transcurridos, dias_con_datos)
		conservador = actual / base_calendario * total if base_calendario else valor
		bajo, alto = sorted((round(conservador, 1), round(valor, 1)))
		salida.update(
			{
				"disponible": True,
				"valor": round(valor, 1),
				"rango": [bajo, alto] if abs(alto - bajo) > 0.05 else None,
			}
		)
	salida["confiable"] = bool(corte.get("proyeccion_confiable"))
	if not salida["confiable"]:
		salida["motivo"] = corte.get("motivo") or "proyección poco confiable"
	return salida


def _cumplimiento_de_valor(meta_out, valor, direccion, presupuesto_eval=None):
	"""Estado proyectado frente a la meta o, si no hay meta, al presupuesto."""
	valor = _valor_numero(valor)
	if valor is None:
		return None, None
	if meta_out:
		ev = _metas.evaluar_meta(
			{"meta_valor": meta_out["valor_meta"], "tolerancia": meta_out["tolerancia"]},
			valor,
			{"direccion": direccion},
		)
		if ev:
			estado = ev.get("cumplimiento") or "—"
			if direccion == "Neutral":
				return estado, None
			return estado, estado in ("Cumple", "En meta")
	if presupuesto_eval:
		presupuestado = _valor_numero(presupuesto_eval.get("presupuestado"))
		tolerancia = _valor_numero(presupuesto_eval.get("meta_tolerancia")) or 0.0
		if presupuestado is not None:
			ev = _metas.evaluar_meta(
				{"meta_valor": presupuestado, "tolerancia": tolerancia},
				valor,
				{"direccion": direccion},
			)
			if ev:
				estado = ev.get("cumplimiento") or "—"
				if direccion == "Neutral":
					return estado, None
				return estado, estado in ("Cumple", "En meta")
	return None, None


def construir(
	tipo="conteo", unidad="Número", direccion="Mayor es mejor", actual=None,
	rango=None, hoy=None, fecha_corte=None, meta=None, presupuesto=None,
	serie=None, es_aditiva=True, componentes=None, real_anterior=None,
	cierre=None, riesgo=None, alertas=None, min_dias=MIN_DIAS_PROYECCION,
	max_rezago=MAX_REZAGO_DIAS,
):
	"""Estructura completa de «Seguimiento» para el análisis ya calculado.

	`rango` es el horizonte del período a evaluar (el mes/trimestre/año completo
	cuando el período actual está en curso). `presupuesto` es el documento o dict
	de `IA Presupuesto` que aplica; internamente se evalúa con
	`presupuestos.evaluar_presupuesto`.
	"""
	corte = evaluar_corte(
		rango, hoy=hoy, fecha_corte=fecha_corte,
		min_dias=min_dias, max_rezago=max_rezago,
	)
	if not corte:
		return None
	direccion = _direccion_efectiva(direccion)
	actual = _valor_numero(actual)
	if actual is None:
		return None

	meta_out = _evaluar_meta(meta, actual, direccion) if meta else None
	proy = _proyeccion(
		tipo, unidad, direccion, actual, corte,
		componentes=componentes, es_aditiva=es_aditiva,
	)
	presupuesto_out = None
	if isinstance(presupuesto, dict):
		pres_eval = dict(presupuesto)
		pres_eval["unidad"] = unidad
		pres_eval["direccion"] = direccion
		forecast = proy.get("valor") if proy.get("disponible") else None
		forecast_metodo = "run_rate" if forecast is not None else None
		ev = _presupuestos.evaluar_presupuesto(
			pres_eval,
			actual,
			forecast=forecast,
			hoy=hoy,
			real_anterior=real_anterior,
			dias_con_datos=corte.get("dias_con_datos") if corte.get("en_curso") else None,
			forecast_metodo=forecast_metodo,
		)
		if ev:
			ev["etiqueta"] = (
				presupuesto.get("etiqueta") or presupuesto.get("name") or "Presupuesto"
			)
			ev["unidad"] = unidad
			ev["direccion"] = direccion
			presupuesto_out = ev

	estado_proy, alcanza = _cumplimiento_de_valor(
		meta_out, proy.get("valor") if proy.get("disponible") and proy.get("confiable") else None,
		direccion, presupuesto_out,
	)
	proy["cumplimiento"] = estado_proy
	proy["alcanza"] = alcanza

	# Ritmo necesario hacia la meta (o el presupuesto si no hay meta).
	objetivo = None
	objetivo_tipo = ""
	if meta_out:
		valor_objetivo = meta_out["valor_meta"]
		objetivo = meta_out
		objetivo_tipo = "meta"
	elif presupuesto_out:
		valor_objetivo = _valor_numero(presupuesto_out.get("presupuestado"))
		objetivo = presupuesto_out
		objetivo_tipo = "presupuesto"
	else:
		valor_objetivo = None
	distancia = (
		_distancia(actual, valor_objetivo, direccion)
		if valor_objetivo is not None
		else {"faltante": None, "brecha": None, "sentido": ""}
	)
	ritmo = None
	if objetivo is not None and direccion != "Neutral":
		dias_restantes = int(corte.get("dias_restantes") or 0)
		dias_con_datos = int(corte.get("dias_con_datos") or 0)
		faltante = distancia["faltante"]
		requiere = None
		if corte.get("en_curso") and dias_restantes > 0 and faltante is not None:
			requiere = round(faltante / dias_restantes, 2)
		ritmo_actual = None
		if es_aditiva and dias_con_datos > 0:
			ritmo_actual = round(actual / dias_con_datos, 2)
		ritmo = {
			"objetivo": objetivo_tipo,
			"valor_objetivo": valor_objetivo,
			"faltante": faltante,
			"brecha": distancia["brecha"],
			"sentido": distancia["sentido"],
			"dias_restantes": dias_restantes,
			"requiere_por_dia": requiere,
			"ritmo_actual_por_dia": ritmo_actual,
		}

	tendencia = _resumen_tendencia(serie)

	cierre_out = dict(cierre) if isinstance(cierre, dict) else {}
	if not corte.get("en_curso") and objetivo is not None and tendencia:
		# ¿El cumplimiento de este período también se dio en el anterior?
		anterior = tendencia["valores"][-2]
		estado_ant, alcanza_ant = _cumplimiento_de_valor(
			meta_out, anterior, direccion, presupuesto_out,
		)
		cierre_out["cumplimiento_anterior"] = estado_ant
		if meta_out:
			cumple_actual = meta_out.get("cumplimiento") in ("Cumple", "En meta")
		elif presupuesto_out:
			cumple_actual = presupuesto_out.get("cumplimiento_real") in ("Cumple", "En meta")
		else:
			cumple_actual = None
		if cumple_actual is True and alcanza_ant is not None:
			cierre_out["sostenibilidad"] = (
				"sostenido" if alcanza_ant else "puntual"
			)

	salida = {
		"en_curso": bool(corte.get("en_curso")),
		"tipo": tipo,
		"unidad": unidad,
		"direccion": direccion,
		"actual": actual,
		"corte": corte,
		"meta": meta_out,
		"presupuesto": presupuesto_out,
		"proyeccion": proy,
		"ritmo": ritmo,
		"tendencia": tendencia,
		"cierre": cierre_out or None,
		"riesgo": riesgo,
		"alertas": list(alertas or []),
	}
	return salida
